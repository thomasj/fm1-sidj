#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""SiDJ's full test: the host tests, then the FM-1 itself over USB, end to end. About 30 minutes.

  tools/full_test.py                       everything (the FM-1 on USB; the speaker on for the Bluetooth part)
  tools/full_test.py --install PKG         install PKG first (a .fwsc), then test it
  tools/full_test.py --only remix,usb      some sections only (see --list)
  tools/full_test.py --no-host --no-bt --soak 2 --quick

Sections, in order:
  host       tests/run_tests.sh (unit tests, the host scenarios one core and two, the sanitizers, the site)
  golden     the corpus (tests/data/full-test-corpus.txt and the test tunes) through the host app, 8 s each,
             on one core and two: the same audio both ways, and the same as the stored hashes
             (tests/data/full-test-golden.json; --golden-update stores the new ones)
  device     the identity, the songs backed up (build/full-test/<time>/backup), the crash record, the cores
  store      the test tunes added (each fetched back and compared byte for byte); a 2SID RSID and a 3SID refused
  formats    every tune plays: PSID and RSID, PAL and NTSC, 6581 and 8580, VBI and CIA from 0.4x to 16x, an
             IRQ-only PSID, samples, a subsong; BASIC refused; the load and no xruns for each
  deck       the tempo (25 to 150 %) and the fader (-8 to +8 %) on a heavy PSID and a heavy RSID, as the
             cores allow (an RSID's deck and the streaming cap need two)
  remix      every remix control over MIDI CCs, checked exactly: the tune played from its start with no remix,
             then with each control, and the registers the FM-1 sends (ASID) compared with what the control
             must give, frame by frame (the other voices unchanged); the LFOs; a note held; CC 108
  outputs    SID (audio, no ASID), ASID (ASID, silent), both, SID+CLK (MIDI Start and a clock at the tune's
             tempo, following the deck); an RSID sends no ASID
  transport  MIDI Start, Stop and Continue in
  clockin    a clock coming in: the tune follows it (SID+CLK)
  usb        USB audio recorded: the mix (2 channels) and the voices (5), the tempo held to 100 % there
  bt         the speaker: streaming, USB silent meanwhile, the load plain and remixed at 150 %, the tempo cap
             as the cores allow, disconnected again, USB audio back
  twosid     2SID PSIDs (two cores): both SIDs in the mix (each heard alone), each remixed (CC 109 picks it)
             at 150 %, no ASID and no USB voices for them, streaming plain and remixed; on one core refused
  soak       the heaviest case for minutes (remixed at 150 %, streaming when it can): no xruns, no crash
  end        the crash record and the second core as at the start; the test tunes deleted, the FM-1 as found

Each tune plays for a few seconds from its start, never whole. The report goes to build/full-test/<time>/:
report.md, results.json, and manifest.json (the firmware, the commit, every tune's path, MD5, subsong and
seconds), so a later run plays the same data. Every measured load is guarded: a peak of 95 % fails, and so
does a case 2 points (mean) or 4 points (peak) above the baseline in tests/data/full-test-load.json
(--load-update stores a new one); the report also compares the loads with the previous run.
The exit status is 1 if a check failed.
Needs ffmpeg (USB audio) and the HVSC (--hvsc, default ~/Music/C64Music).
"""
import argparse
import hashlib
import json
import math
import re
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import fm1_sid as F                         # noqa: E402  (the protocol)
import coremidi_ready                       # noqa: E402
import mido                                 # noqa: E402

SECTIONS = ["host", "golden", "device", "store", "formats", "deck", "remix", "outputs", "transport", "clockin", "usb", "bt",
            "twosid", "soak", "end"]

# ---- the test tunes (HVSC paths); "role" says what each is for
TUNES = [
    # the heavy set (most are on a FM-1 already; added if not)
    dict(key="ph", path="MUSICIANS/L/Lft/Platform_Hopping.sid", role="RSID, heavy (the worst case)"),
    dict(key="gp", path="MUSICIANS/M/Mahoney/Stocketitts_Grand_Piano.sid", role="RSID, heavy, samples"),
    dict(key="amib", path="MUSICIANS/L/Lft/A_Mind_Is_Born.sid", role="RSID that reads the SID back (one core)"),
    dict(key="wx", path="MUSICIANS/S/Swallow/Wonderland_X_part_1.sid", role="PSID, heavy"),
    dict(key="commando", path="MUSICIANS/H/Hubbard_Rob/Commando.sid", role="PSID, VBI, 19 subsongs"),
    dict(key="ninja", path="MUSICIANS/D/Daglish_Ben/Last_Ninja.sid", role="PSID, 35 KB, 11 subsongs"),
    # formats
    dict(key="arkanoid", path="MUSICIANS/G/Galway_Martin/Arkanoid.sid", role="RSID, samples"),
    dict(key="ntsc", path="MUSICIANS/B/Bogas_Ed/Park_Patrol.sid", role="PSID, NTSC"),
    dict(key="m8580", path="MUSICIANS/I/Imaic/Top_Secret.sid", role="PSID, 8580"),
    dict(key="irq", path="MUSICIANS/A/Android/Clocktune.sid", role="PSID, play address 0 (its own IRQ)"),
    # speeds (CIA timer, measured with build/host/sidplay)
    dict(key="x0.4", path="MUSICIANS/F/Fulton_Douglas/Pat_the_Hat.sid", role="CIA 0.4x"),
    dict(key="x2", path="MUSICIANS/N/Nordischsound/Goatbeat.sid", role="CIA 2x"),
    dict(key="x3", path="MUSICIANS/A/Acrouzet/Pine_Tree_Runway.sid", role="CIA 3x"),
    dict(key="x4", path="MUSICIANS/F/Finn/Legendary.sid", role="CIA 4x"),
    dict(key="x4.9", path="MUSICIANS/Y/Yuro/Reactor.sid", role="CIA 4.9x"),
    dict(key="x8", path="MUSICIANS/J/Jammer/ReTriggered.sid", role="CIA 8x"),
    dict(key="x9.6", path="MUSICIANS/R/Rami_Jon/Maniac.sid", role="CIA 9.6x"),
    dict(key="x11", path="MUSICIANS/T/TheK/Fuldans.sid", role="CIA 11x"),
    dict(key="x12", path="MUSICIANS/M/Morton_Adam/Insane_Speed.sid", role="CIA 12x"),
    dict(key="x16", path="MUSICIANS/B/Booker/Chujnia_jak_chuj.sid", role="CIA 16x"),
    dict(key="x18", path="MUSICIANS/D/DaFunk/Fourteen_Towers.sid", role="CIA 18x"),
    dict(key="x36", path="MUSICIANS/L/Lisney_James/Sheep_in_Space.sid", role="CIA 36x"),
    dict(key="x38", path="MUSICIANS/L/Lee_Steve/Falcon_Patrol.sid", role="CIA 38x"),
    dict(key="x72", path="MUSICIANS/J/Jammer/Warped_Speeds.sid", role="CIA 72x (the fastest in the HVSC)"),
    # refused
    dict(key="basic", path="MUSICIANS/B/Bond_Alan/One_Voice_Tune_2_BASIC.sid", role="RSID BASIC: refused at play"),
    dict(key="2sid", path="MUSICIANS/J/JVD/Double_2SID.sid", role="PSID v3 2SID (two cores)", two_sid=True),
    dict(key="2sid_jf", path="MUSICIANS/S/Sonic/Jupiter_Fracture_2SID.sid", role="PSID 2SID, the heavier (two cores)",
         two_sid=True),
    dict(key="2sid_rsid", path="MUSICIANS/D/Data/Banditti_2SID.sid", role="RSID 2SID: refused when added", refuse=True),
    dict(key="3sid", path="MUSICIANS/A/Acrouzet/Astrolabe_Mono_3SID.sid", role="PSID v4 3SID: refused when added",
         refuse=True),
]
HEAVY = ["ph", "gp", "wx", "amib", "commando", "ninja"]
REMIX_TUNES = ["m8580", "irq"]             # the filter and all three voices busy from the first second (host write logs)

ASID_REG = [0x00, 0x01, 0x02, 0x03, 0x05, 0x06, 0x07, 0x08, 0x09, 0x0a, 0x0c, 0x0d, 0x0e, 0x0f,
            0x10, 0x11, 0x13, 0x14, 0x15, 0x16, 0x17, 0x18, 0x04, 0x0b, 0x12, 0x04, 0x0b, 0x12]
LOAD_CEILING = 95.0                         # a peak this high (% of the audio deadline) fails on its own
LOAD_MEAN_SLACK, LOAD_PEAK_SLACK = 2.0, 4.0  # points above the baseline (tests/data/full-test-load.json) that fail
PAL_FRAME = 312 * 63 / 985248
NTSC_FRAME = 263 * 65 / 1022727


def cia_speed(path, sub):
    """The CIA timer's speed (x the PAL/NTSC frame) the host player sees after 1 s; None where the header says VBI."""
    d = Path(path).read_bytes()
    if d[:4] == b"PSID" and not (int.from_bytes(d[0x12:0x16], "big") >> (min(sub, 32) - 1) & 1):
        return None
    try:
        t = subprocess.run([str(ROOT / "build/host/sidplay"), str(path), "-s", str(sub), "-t", "1", "-q", "-o", "/dev/null"],
                           capture_output=True, text=True, errors="replace", timeout=30).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.search(r"CIA1 A latch (\d+)", t)
    if not m:
        return None
    return round((17045 if "NTSC" in t.split("\n")[0] else 19705) / max(int(m.group(1)), 1), 2)


def git_commit():
    try:
        c = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=ROOT, capture_output=True,
                               text=True).stdout.strip()
        return c + (" (with uncommitted changes)" if dirty else "")
    except OSError:
        return "?"


# ---- the firmware's own numbers, read from its source (so the test follows it)
def src(path):
    return (ROOT / path).read_text()


def cdef(path, name):
    m = re.search(rf"#define {name}\s+(0x[0-9a-fA-F]+|\d+)", src(path))
    if not m:
        raise SystemExit(f"full_test: no {name} in {path}")
    return int(m.group(1), 0)


def carray(path, name):
    m = re.search(rf"{name}\[[^\]]*\]\s*=\s*\{{([^}}]*)\}}", src(path))
    if not m:
        raise SystemExit(f"full_test: no {name} in {path}")
    return [int(x, 0) for x in re.findall(r"0x[0-9a-fA-F]+|\d+", re.sub(r"/\*.*?\*/", "", m.group(1), flags=re.S))]


TEMPO_MIN, TEMPO_MAX = cdef("firmware/src/app/engine.h", "ENG_TEMPO_MIN"), cdef("firmware/src/app/engine.h", "ENG_TEMPO_MAX")
VINYL_MAX = cdef("firmware/src/app/engine.h", "ENG_VINYL_MAX")
OCT_MAX, FINE_MAX = cdef("firmware/src/app/remix.h", "RX_OCT_MAX"), cdef("firmware/src/app/remix.h", "RX_FINE_MAX")
CUT_ONE = cdef("firmware/src/app/remix.h", "RX_CUTOFF_ONE")
SEMI_Q12 = carray("firmware/src/app/remix.c", "SEMI_Q12")
CENT_Q15 = carray("firmware/src/app/remix.c", "CENT_Q15")
CUT_EXP = carray("firmware/src/app/ui.c", "CUT_EXP")
C0_PAL_Q8 = cdef("firmware/src/app/remix.c", "C0_PAL_Q8")


# the CC mappings (firmware/src/app/ui.c cc_send)
def cc_zone(v, n): return v * n // 128
def cc_tune_or(v, mx): return ((v - 1) * mx + 63) // 126 if v else -1
def cc_mid(v, mx): return int((v - 64) * mx / 64) if v < 64 else (v - 64) * mx // 63
def cc_tempo(v): return TEMPO_MIN + v * (100 - TEMPO_MIN) // 64 if v <= 64 else 100 + (v - 64) * (TEMPO_MAX - 100) // 63
def cc_cut_scale(v):
    o, x = v // 16 - 4, CUT_ONE * CUT_EXP[v % 16] >> 8
    return x << o if o >= 0 else x >> -o


def clamp(v, lo, hi): return lo if v < lo else hi if v > hi else v


# ---- the remix's register transform (firmware/src/app/remix.c remix_derive), for checking it exactly
def new_rx():
    return dict(v=[dict(wave=None, sr_ovr=0, sr_val=0, mute=0, pw=None, adsr={}, oct=0, fine=0, filt=None)
                   for _ in range(3)], cut_mode="scale", cut_scale=CUT_ONE, cut_off=0, res_off=0, fm_ovr=0, fm_val=0)


def derive(t, rx):
    out = list(t)
    for v in range(3):
        b, x = 7 * v, rx["v"][v]
        f = t[b] | t[b + 1] << 8
        if (t[b + 4] & 0xF0) != 0x80:                       # pure noise keeps its pitch
            c = x["fine"]
            cs = (c + 49) // 100 if c >= 0 else -((-c + 49) // 100)
            c -= cs * 100
            if c:
                f = (f * CENT_Q15[clamp(c, -50, 50) + 50]) >> 15
            k = x["oct"] * 12 + cs
            if k:
                o = k // 12
                f = (f * SEMI_Q12[k - o * 12]) >> 12
                f = f << o if o > 0 else f >> -o
        f = min(f, 0xFFFF)
        out[b], out[b + 1] = f & 0xFF, f >> 8
        if x["pw"] is not None:
            out[b + 2], out[b + 3] = x["pw"] & 0xFF, x["pw"] >> 8
        c = t[b + 4]
        if x["wave"] is not None and (c & 0x70):
            c = (c & 0x0F) | x["wave"]
        if x["sr_ovr"]:
            c = (c & ~x["sr_ovr"]) | (x["sr_val"] & x["sr_ovr"])
        if x["mute"]:
            c &= 0x0F
        out[b + 4] = c & 0xFF
        a = x["adsr"]
        out[b + 5] = (a["a"] << 4 if "a" in a else t[b + 5] & 0xF0) | (a["d"] if "d" in a else t[b + 5] & 0x0F)
        out[b + 6] = (a["s"] << 4 if "s" in a else t[b + 6] & 0xF0) | (a["r"] if "r" in a else t[b + 6] & 0x0F)
    fc = (t[0x15] & 7) | t[0x16] << 3
    if rx["cut_mode"] == "offset":
        fc = clamp(fc + rx["cut_off"], 0, 0x7FF)
    else:
        fc = min(fc * rx["cut_scale"] // CUT_ONE, 0x7FF)
    out[0x15], out[0x16] = fc & 7, fc >> 3
    route, res = t[0x17] & 7, clamp((t[0x17] >> 4) + rx["res_off"], 0, 15)
    for v in range(3):
        if rx["v"][v]["filt"] is not None:
            route = (route & ~(1 << v)) | (rx["v"][v]["filt"] << v)
    out[0x17] = res << 4 | (t[0x17] & 8) | route
    if rx["fm_ovr"]:
        out[0x18] = (t[0x18] & ~rx["fm_ovr"]) | (rx["fm_val"] & rx["fm_ovr"])
    return out


# the remix cases: (name, [(channel, cc, value)], the state change it must make)
def remix_cases():
    cases = []
    def voice(name, cc, val, fn, v=0):
        cases.append((f"{name} (voice {v + 1})", [(v, cc, val)], fn))
    voice("pulse width 2048", 70, 64, lambda r: r["v"][0].__setitem__("pw", cc_tune_or(64, 0xFFF)))
    for nm, cc, key in (("attack", 73, "a"), ("decay", 75, "d"), ("sustain", 76, "s"), ("release", 72, "r")):
        voice(f"{nm} 15", cc, 127, lambda r, k=key: r["v"][0]["adsr"].__setitem__(k, 15))
    voice("octave +1", 77, 82, lambda r: r["v"][0].__setitem__("oct", cc_zone(82, 2 * OCT_MAX + 1) - OCT_MAX))
    voice("octave -2", 77, 30, lambda r: r["v"][1].__setitem__("oct", cc_zone(30, 2 * OCT_MAX + 1) - OCT_MAX), v=1)
    voice("fine +50 cents", 78, 127, lambda r: r["v"][0].__setitem__("fine", cc_mid(127, FINE_MAX)))
    voice("fine -25 cents", 78, 32, lambda r: r["v"][2].__setitem__("fine", cc_mid(32, FINE_MAX)), v=2)
    for nm, val, bits in (("pulse", 38, 0x40), ("triangle", 64, 0x10), ("sawtooth", 90, 0x20), ("noise", 115, 0x80)):
        voice(f"waveform {nm}", 79, val, lambda r, b=bits: r["v"][0].__setitem__("wave", b))
    voice("sync on", 80, 110, lambda r: (r["v"][0].__setitem__("sr_ovr", 2), r["v"][0].__setitem__("sr_val", 2)))
    voice("sync off", 80, 64, lambda r: (r["v"][0].__setitem__("sr_ovr", 2), r["v"][0].__setitem__("sr_val", 0)))
    voice("ring on", 81, 110, lambda r: (r["v"][1].__setitem__("sr_ovr", 4), r["v"][1].__setitem__("sr_val", 4)), v=1)
    voice("mute", 82, 127, lambda r: r["v"][1].__setitem__("mute", 1), v=1)
    voice("solo", 83, 127, lambda r: [r["v"][k].__setitem__("mute", int(k != 2)) for k in range(3)], v=2)
    voice("through the filter", 84, 110, lambda r: r["v"][0].__setitem__("filt", 1))
    voice("around the filter", 84, 64, lambda r: r["v"][1].__setitem__("filt", 0), v=1)
    cases.append(("cutoff x2 (scaling)", [(0, 74, 80)], lambda r: r.__setitem__("cut_scale", cc_cut_scale(80))))
    cases.append(("cutoff x0.5 (scaling)", [(0, 74, 48)], lambda r: r.__setitem__("cut_scale", cc_cut_scale(48))))
    cases.append(("cutoff +500 (adding)", [(0, 102, 127), (0, 74, 64 + 15)],
                  lambda r: (r.__setitem__("cut_mode", "offset"), r.__setitem__("cut_off", cc_mid(64 + 15, 0x7FF)))))
    cases.append(("resonance -10", [(0, 71, 20)], lambda r: r.__setitem__("res_off", cc_mid(20, 15))))
    for nm, cc, bit in (("low-pass", 103, 0x10), ("band-pass", 104, 0x20), ("high-pass", 105, 0x40)):
        cases.append((f"{nm} on", [(0, cc, 110)], lambda r, b=bit: (r.__setitem__("fm_ovr", b), r.__setitem__("fm_val", b))))
        cases.append((f"{nm} off", [(0, cc, 64)], lambda r, b=bit: (r.__setitem__("fm_ovr", b), r.__setitem__("fm_val", 0))))
    cases.append(("several at once", [(0, 77, 82), (1, 79, 90), (2, 82, 127), (0, 74, 80), (0, 71, 98)],
                  lambda r: (r["v"][0].__setitem__("oct", 1), r["v"][1].__setitem__("wave", 0x20),
                             r["v"][2].__setitem__("mute", 1), r.__setitem__("cut_scale", cc_cut_scale(80)),
                             r.__setitem__("res_off", cc_mid(98, 15)))))
    return cases


# ---- the report
class Report:
    def __init__(self, folder):
        self.folder = folder
        self.rows = []
        self.t0 = time.time()
        folder.mkdir(parents=True, exist_ok=True)
        self.md = open(folder / "report.md", "w")
        self.md.write(f"# SiDJ full test, {time.strftime('%Y-%m-%d %H:%M')}\n\n")

    def section(self, name):
        print(f"\n== {name}")
        self.md.write(f"\n## {name}\n\n")
        self.md.flush()

    def add(self, status, name, detail="", **data):
        line = f"{status:4s} {name}" + (f": {detail}" if detail else "")
        print("  " + line)
        self.md.write(f"- **{status}** {name}" + (f": {detail}" if detail else "") + "\n")
        self.md.flush()
        self.rows.append(dict(status=status, name=name, detail=detail, **data))

    def check(self, ok, name, detail="", **data):
        self.add("PASS" if ok else "FAIL", name, detail, **data)
        return ok

    def note(self, line):
        print("  " + line)
        self.md.write(line + "\n\n")

    def table(self, head, rows):
        self.md.write("\n| " + " | ".join(head) + " |\n|" + "---|" * len(head) + "\n")
        for r in rows:
            self.md.write("| " + " | ".join(str(x) for x in r) + " |\n")
        self.md.write("\n")
        self.md.flush()

    def close(self):
        n = {s: sum(1 for r in self.rows if r["status"] == s) for s in ("PASS", "FAIL", "SKIP", "INFO")}
        mins = (time.time() - self.t0) / 60
        summary = f"{n['PASS']} passed, {n['FAIL']} failed, {n['SKIP']} skipped, in {mins:.0f} min"
        self.md.write(f"\n## Summary\n\n{summary}\n")
        if n["FAIL"]:
            self.md.write("\nFailed:\n\n" + "".join(f"- {r['name']}: {r['detail']}\n" for r in self.rows if r["status"] == "FAIL"))
        self.md.close()
        (self.folder / "results.json").write_text(json.dumps(self.rows, indent=1))
        print(f"\nfull test: {summary}\n  report: {self.folder / 'report.md'}")
        return n["FAIL"] == 0


# ---- the FM-1
class FM1:
    def __init__(self, port):
        self.port = port
        self.dev = F.Device(port)
        coremidi_ready.wait()
        name = [n for n in mido.get_input_names() if port.lower() in n.lower()][0]
        self.lock = threading.Lock()
        self.msgs = []                      # (time, mido message): what the FM-1 sends (ASID, its clock)
        self.inp = mido.open_input(name, callback=self._got)
        self.refused = 0                    # plays refused at first (a load still under way)
        self.out = mido.open_output([n for n in mido.get_output_names() if port.lower() in n.lower()][0])

    def _got(self, m):
        if m.type in ("sysex", "clock", "start", "stop", "continue"):
            with self.lock:
                self.msgs.append((time.time(), m))

    def since(self, t0):
        with self.lock:
            return [(t, m) for t, m in self.msgs if t >= t0]

    def trim(self):
        with self.lock:
            cut = time.time() - 120
            self.msgs = [x for x in self.msgs if x[0] >= cut]

    def ask(self, *a, **k):
        return self.dev.ask(*a, **k)

    def cc(self, ch, num, val):
        self.out.send(mido.Message("control_change", channel=ch, control=num, value=val))

    def rt(self, kind):
        self.out.send(mido.Message(kind))

    def stats_raw(self):
        return self.dev.ask(F.STATS)

    def stats(self, seconds=3.0):
        """The load over a window of SECONDS, and the state."""
        self.dev.ask(F.STATS)
        time.sleep(seconds)
        r = self.dev.ask(F.STATS)
        s = dict(mean=(r[0] | r[1] << 8) / 10, peak=(r[2] | r[3] << 8) / 10, xruns=struct.unpack("<I", r[4:8])[0],
                 output=r[8], playing=r[9], nsid=r[11], frames=struct.unpack("<I", r[12:16])[0])
        if len(r) >= 37:
            s["usb_streaming"] = r[16]
        if len(r) >= 55:
            s.update(ntsc=r[51], tempo=r[53], pitch=(r[54] - 256 if r[54] > 127 else r[54]))
        if len(r) >= 65:
            s.update(following=r[58], follow_err_ms=struct.unpack("<i", bytes(r[59:63]))[0] / 1000,
                     follow_speed=(r[63] | r[64] << 8) / 40.96)
        if len(r) >= 83:
            s.update(bt_streaming=r[65], bt_state=r[66])
        if len(r) >= 95:
            s.update(core2=r[83], core2_why=r[84], jobs=struct.unpack("<I", bytes(r[85:89]))[0])
        if len(r) >= 220:                   # the MIDI clock out: on, looked for, its BPM, pulses since its Start
            s.update(clk_on=r[212], clk_tried=r[213], clk_bpm=(r[214] | r[215] << 8) / 10,
                     clk_pulses=struct.unpack("<I", bytes(r[216:220]))[0])
        if len(r) >= 152:
            s.update(crash=struct.unpack("<I", bytes(r[96:100]))[0] if r[95] else 0,
                     core2_faults=struct.unpack("<I", bytes(r[144:148]))[0] if r[95] else 0)
        return s

    def entries(self):
        return F.entries(self.dev)

    def play(self, k, sub=0, tries=1):
        for i in range(tries):              # (refused while a load is still under way: tries > 1 waits for it)
            if self.dev.ask(F.PLAY, bytes([k & 0xFF, k >> 8, sub & 0xFF]))[0] == 0:
                if i:
                    self.refused += i
                return True
            time.sleep(0.5)
        return False

    def output(self, mode):
        return self.dev.ask(F.OUTPUT, bytes([mode]))[0] == 0

    def usb(self, mode):
        return self.dev.ask(F.USB, bytes([mode]))[0] == 0

    def bt(self, row):                      # row from 1; 0 disconnects
        return self.dev.ask(F.BT, bytes([row - 1 if row else 0x7F]))[0] == 0


# ---- ASID frames: the register image the FM-1 sends, frame by frame
def asid_frames(msgs, t0, period, nframes):
    """The images in time slots of PERIOD from the first whole image (a load) after T0: [(img, known)] * nframes."""
    stream = [(t, bytes(m.data)) for t, m in msgs if m.type == "sysex" and len(m.data) > 10 and m.data[0] == 0x2D
              and m.data[1] == 0x4E and t >= t0]
    start = None
    for i, (t, d) in enumerate(stream):
        n = sum(bin(d[2 + k]).count("1") for k in range(4))
        if n >= 25:                         # a whole image: the receiver was reset (a load)
            start = i
            break
    if start is None:
        return None
    img, known = [0] * 25, [False] * 25
    frames, ts = [], stream[start][0]
    slot = 0
    for t, d in stream[start:]:
        idx = round((t - ts) / period)
        while slot < idx and len(frames) < nframes:
            frames.append((list(img), list(known)))
            slot += 1
        if len(frames) >= nframes:
            break
        mask, msb, vals, p = d[2:6], d[6:10], d[10:], 0
        for s in range(28):
            if mask[s // 7] >> (s % 7) & 1:
                v = vals[p] | ((msb[s // 7] >> (s % 7) & 1) << 7)
                p += 1
                reg = ASID_REG[s]
                img[reg], known[reg] = v, True
    while len(frames) < nframes:
        frames.append((list(img), list(known)))
    return frames


SKIP = 30                                   # frames before the comparison: the controls go in at 0.25 s


def compare_frames(base, got, rx, skip=SKIP):
    """Mismatches between derive(base) and GOT, per register; registers the base never had are left out."""
    bad, n = {}, 0
    for i in range(skip, min(len(base), len(got)) - 2):
        b, bk = base[i]
        g, gk = got[i]
        want = derive(b, rx)
        for reg in range(25):
            if not bk[reg] or not gk[reg]:
                continue
            n += 1
            if want[reg] != g[reg]:
                bad[reg] = bad.get(reg, 0) + 1
    return bad, n


# ---- USB audio
def record_usb(path, seconds):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "avfoundation", "-i", ":SiDJ FM-1",
                        "-t", str(seconds), str(path)], capture_output=True, text=True, timeout=seconds + 30)
    if r.returncode or not path.exists():
        return None
    d = path.read_bytes()                   # (by hand: more than 2 channels come as WAVE_FORMAT_EXTENSIBLE, which wave refuses)
    ch, i = struct.unpack("<H", d[22:24])[0], 12
    raw = b""
    while i + 8 <= len(d):
        tag, size = d[i:i + 4], struct.unpack("<I", d[i + 4:i + 8])[0]
        if tag == b"data":
            raw = d[i + 8:i + 8 + size]
            break
        i += 8 + size + (size & 1)
    raw = raw[:len(raw) // (2 * ch) * 2 * ch]
    n = len(raw) // (2 * ch)
    samples = struct.unpack(f"<{len(raw) // 2}h", raw)
    peaks = []
    for c in range(ch):
        pk = max((abs(x) for x in samples[c::ch]), default=0)
        peaks.append(20 * math.log10(pk / 32768) if pk else -120.0)
    return dict(channels=ch, frames=n, peaks_db=[round(p, 1) for p in peaks])


# ---- the test
class FullTest:
    def __init__(self, a):
        self.a = a
        self.out = ROOT / "build" / "full-test" / time.strftime("%Y%m%d-%H%M%S")
        self.r = Report(self.out)
        self.fm = None
        self.songs = {}                     # key -> index on the FM-1
        self.added = []                     # names added by the test (deleted at the end)
        self.start = {}
        self.two = False
        self.quick = a.quick

    def t(self, full, quick):               # a duration, shorter with --quick
        return quick if self.quick else full

    def want(self, name):
        return (not self.a.only or name in self.a.only) and not (name == "host" and self.a.no_host) \
            and not (name in ("bt",) and self.a.no_bt)

    def run(self):
        r = self.r
        r.note(f"Options: {' '.join(sys.argv[1:]) or '(none)'}")
        self.manifest = dict(started=time.strftime("%Y-%m-%d %H:%M:%S"), options=sys.argv[1:], commit=git_commit(),
                             tunes=[], golden=None, firmware=None)
        if self.want("host"):
            self.host()
        if self.want("golden"):
            try:
                self.golden()
            except Exception as e:  # noqa: BLE001
                r.add("FAIL", "golden: stopped", f"{type(e).__name__}: {e}")
        needs_device = any(self.want(s) for s in SECTIONS[SECTIONS.index("store"):-1])
        if needs_device:
            try:
                if self.a.install:
                    self.install()
                self.fm = FM1(self.a.port)
                self.device()
                self.ensure_songs()
                for s in SECTIONS[SECTIONS.index("formats"):-1]:
                    if self.want(s):
                        try:
                            getattr(self, s)()
                        except SystemExit as e:
                            r.add("FAIL", f"{s}: stopped", str(e))
                        except Exception as e:  # noqa: BLE001 (the rest goes on)
                            r.add("FAIL", f"{s}: stopped", f"{type(e).__name__}: {e}")
                            self.restore()
            finally:
                if self.fm:
                    self.end()
        (self.out / "manifest.json").write_text(json.dumps(self.manifest, indent=1))
        self.guard_load()
        self.compare_previous()
        return r.close()

    def restore(self):                       # after a section stopped: the FM-1 as the next one expects it
        try:
            self.reset_remix()
            self.fm.output(0)
            self.fm.usb(0)
            time.sleep(4)
        except Exception:  # noqa: BLE001
            pass

    # -- the load guard: every measured case against the stored baseline, and a ceiling
    def guard_load(self):
        r = self.r
        cases = [x for x in r.rows if "mean" in x]
        if not cases:
            return
        r.section("load guard")
        ref_p = ROOT / "tests/data/full-test-load.json"
        ref = json.loads(ref_p.read_text()) if ref_p.exists() else {}
        rows, worse, over = [], [], []
        for x in cases:
            b = ref.get(x["name"])
            if x["peak"] >= LOAD_CEILING:
                over.append(f"{x['name']} peak {x['peak']:.1f} %")
            if b:
                dm, dp = x["mean"] - b["mean"], x["peak"] - b["peak"]
                rows.append((x["name"], f"{b['mean']:.1f}", f"{x['mean']:.1f}", f"{dm:+.1f}", f"{b['peak']:.1f}",
                             f"{x['peak']:.1f}", f"{dp:+.1f}"))
                if dm > LOAD_MEAN_SLACK or dp > LOAD_PEAK_SLACK:
                    worse.append(f"{x['name']} {dm:+.1f} mean, {dp:+.1f} peak")
        r.check(not over, f"no case peaks at {LOAD_CEILING} % or more", "; ".join(over) or f"{len(cases)} cases")
        if (not ref and not self.a.only) or self.a.load_update:   # (a baseline from a whole run only)
            ref_p.write_text(json.dumps({x["name"]: dict(mean=x["mean"], peak=x["peak"]) for x in cases}, indent=1))
            r.add("INFO", "load baseline stored", f"{len(cases)} cases in {ref_p.relative_to(ROOT)}")
            return
        r.check(not worse, f"no load above the baseline (+{LOAD_MEAN_SLACK} mean, +{LOAD_PEAK_SLACK} peak)",
                "; ".join(worse) or f"{len(rows)} cases compared, {len(cases) - len(rows)} new")
        r.table(["case", "mean baseline", "mean now", "change", "peak baseline", "peak now", "change"], rows)

    # -- the previous run: the same checks' loads side by side
    def compare_previous(self):
        runs = sorted(p for p in self.out.parent.glob("*/results.json") if p.parent != self.out)
        if not runs:
            return
        prev = {x["name"]: x for x in json.loads(runs[-1].read_text())}
        rows = []
        for x in self.r.rows:
            p = prev.get(x["name"])
            if p and "mean" in x and "mean" in p:
                rows.append((x["name"], f"{p['mean']:.1f}", f"{x['mean']:.1f}", f"{x['mean'] - p['mean']:+.1f}",
                             f"{p.get('peak', 0):.1f}", f"{x.get('peak', 0):.1f}"))
            if p and p["status"] != x["status"] and x["status"] in ("PASS", "FAIL"):
                self.r.note(f"Changed since {runs[-1].parent.name}: {x['name']}: {p['status']} -> {x['status']}")
        if rows:
            self.r.section(f"compared with the previous run ({runs[-1].parent.name})")
            self.r.table(["check", "load before", "load now", "change", "peak before", "peak now"], rows)

    # -- golden: the host app's audio, one core and two, against the stored hashes
    def golden(self):
        r = self.r
        r.section("golden: the host app's audio")
        host = ROOT / "build/host/sidj_host"
        if not host.exists():
            r.add("SKIP", "golden", "no build/host/sidj_host (tests/run_tests.sh builds it)")
            return
        corpus = [l.strip() for l in (ROOT / "tests/data/full-test-corpus.txt").read_text().splitlines()
                  if l.strip() and not l.startswith("#")]
        corpus += [tu["path"] for tu in TUNES if not tu.get("refuse") and tu["path"] not in corpus]
        work = self.out / "golden"
        work.mkdir(exist_ok=True)

        def one(i_t):
            i, t = i_t
            f = Path(self.a.hvsc) / t
            if not f.exists():
                return t, None
            data = f.read_bytes()
            res = {"md5": hashlib.md5(data).hexdigest()}
            two_sids = F.nsids(data) == 2   # (a 2SID PSID plays on two cores only: its one-core hashes are the two's)
            for mode, env in (() if two_sids else (("one", {}),)) + (("two", {"SIDJ_PIPE": "1"}),):
                sc = work / f"{i}-{mode}.sidj"
                sc.write_text(f"sid {f} 300\nwait 100\ntap PLAY\nwav {i}-{mode}.wav\nwait 8000\n")
                p = subprocess.run([str(host), str(sc), str(work)], capture_output=True, text=True, errors="replace", timeout=300,
                                   env={**__import__("os").environ, **env})
                w = work / f"{i}-{mode}.wav"
                res[mode] = hashlib.md5(w.read_bytes()).hexdigest() if p.returncode == 0 and w.exists() else None
                if mode == "two":
                    res["piped"] = "halves through the pipeline" in p.stdout + p.stderr and " 0 halves" not in p.stdout + p.stderr
                w.unlink(missing_ok=True)
                sc.unlink(missing_ok=True)
                # SID+CLK: the tempo found at the load and the clock's beats (frames of the recording); a load runs a
                # tune a second ahead on two cores, which must not change what the look for the tempo finds
                sc.write_text(f"sid {f}\nturn K2 3\nwait 300\ntap PLAY\nwav {i}-{mode}-clk.wav\nwait 8000\n"
                              f"clicks {i}-{mode}.beats\nexpect clk_bpm >-1\n")
                p = subprocess.run([str(host), str(sc), str(work)], capture_output=True, text=True, errors="replace", timeout=300,
                                   env={**__import__("os").environ, **env})
                bt = work / f"{i}-{mode}.beats"
                m = re.search(r"clk_bpm (-?\d+)", p.stdout)
                res[mode + "_clk"] = (int(m.group(1)) if m else None,
                                      hashlib.md5(bt.read_bytes()).hexdigest() if bt.exists() else None,
                                      len(bt.read_text().split()) if bt.exists() else 0)
                for x in (bt, work / f"{i}-{mode}-clk.wav", sc):
                    x.unlink(missing_ok=True)
            if two_sids:
                res["one"], res["one_clk"] = res["two"], res["two_clk"]
            return t, res
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(8) as ex:
            got = dict(ex.map(one, enumerate(corpus)))
        ref_p = ROOT / "tests/data/full-test-golden.json"
        ref = json.loads(ref_p.read_text()) if ref_p.exists() else {}
        played = {t: v for t, v in got.items() if v}
        faults = [t for t, v in played.items() if not v["one"] or not v["two"]]
        split = [t for t, v in played.items() if v["one"] and v["two"] and v["one"] != v["two"]]
        r.check(not faults, "every corpus tune plays in the host app", f"{len(played)} tunes"
                + (f"; failed: {', '.join(faults[:5])}" if faults else ""))
        r.check(not split, "two cores give the same audio as one", f"{sum(v.get('piped', 0) for v in played.values())} "
                f"through the pipeline" + (f"; differ: {', '.join(split[:5])}" if split else ""))
        nclk = [t for t, v in played.items() if v["one_clk"][0] is None or v["two_clk"][0] is None]
        csplit = [t for t, v in played.items() if t not in nclk and v["one_clk"][:2] != v["two_clk"][:2]]
        found = sum(1 for v in played.values() if v["one_clk"][0])
        r.check(not nclk and not csplit, "SID+CLK: the same tempo and beats on two cores (a second looked ahead) as on one",
                f"{found} of {len(played)} tunes with a tempo" + (f"; no answer: {', '.join(nclk[:5])}" if nclk else "")
                + (f"; differ: {', '.join(Path(t).stem + ' ' + str(played[t]['one_clk'][0]) + '/' + str(played[t]['two_clk'][0]) for t in csplit[:5])}" if csplit else ""))
        self.host_bpm = {t: v["one_clk"][0] for t, v in played.items()}
        if not ref or self.a.golden_update:
            ref_p.write_text(json.dumps({t: {"md5": v["md5"], "audio": v["one"], "bpm_x10": v["one_clk"][0],
                                             "beats": v["one_clk"][1]} for t, v in sorted(played.items())}, indent=1))
            r.add("INFO", "golden hashes stored", f"{len(played)} tunes in {ref_p.relative_to(ROOT)}")
        else:
            changed = [t for t, v in played.items() if t in ref and ref[t]["md5"] == v["md5"] and ref[t]["audio"] != v["one"]]
            other = [t for t, v in played.items() if t in ref and ref[t]["md5"] != v["md5"]]
            new = [t for t in played if t not in ref]
            same_file = [t for t in played if t in ref and ref[t]["md5"] == played[t]["md5"] and "beats" in ref[t]]
            tchanged = [t for t in same_file if (ref[t]["bpm_x10"], ref[t]["beats"]) != tuple(played[t]["one_clk"][:2])]
            r.check(not tchanged, "SID+CLK: the same tempo and beats as stored", f"{len(same_file) - len(tchanged)} the same"
                    + (f", {len(tchanged)} changed: " + ", ".join(f"{Path(t).stem} {ref[t]['bpm_x10'] / 10}->"
                       f"{(played[t]['one_clk'][0] or 0) / 10} BPM" for t in tchanged[:8]) if tchanged else "")
                    + ("" if same_file else " (none stored yet)"))
            add = [t for t in played if t in ref and ref[t]["md5"] == played[t]["md5"] and "beats" not in ref[t]]
            if add:                         # (the tempo stored next to hashes from before it was kept; one core: no look ahead)
                for t in add:
                    ref[t]["bpm_x10"], ref[t]["beats"] = played[t]["one_clk"][:2]
                ref_p.write_text(json.dumps(dict(sorted(ref.items())), indent=1))
                r.add("INFO", "SID+CLK tempo stored", f"{len(add)} tunes added to {ref_p.relative_to(ROOT)}")
            r.check(not changed, "the same audio as the stored hashes", f"{len(played) - len(changed) - len(new) - len(other)} "
                    f"the same" + (f", {len(changed)} changed: {', '.join(changed[:8])}" if changed else "")
                    + (f", {len(new)} new" if new else "") + (f", {len(other)} other files in this HVSC" if other else ""))
        self.manifest["golden"] = {t: v["md5"] for t, v in played.items()}

    # -- host
    def host(self):
        r = self.r
        r.section("host: tests/run_tests.sh")
        log = self.out / "run_tests.log"
        t0 = time.time()
        p = subprocess.run(["tests/run_tests.sh"], cwd=ROOT, stdout=open(log, "w"), stderr=subprocess.STDOUT)
        tail = log.read_text().strip().splitlines()[-1:] or [""]
        r.check(p.returncode == 0, "the host tests", f"{tail[0]} ({(time.time() - t0) / 60:.1f} min, {log.name})")

    def install(self):
        r = self.r
        r.section("install")
        p = subprocess.run([sys.executable, "tools/fm1_install.py", "--yes", self.a.install], cwd=ROOT,
                           capture_output=True, text=True)
        done = [l for l in p.stdout.replace("\r", "\n").splitlines() if l.startswith("done")]
        r.check(p.returncode == 0 and bool(done), f"installed {Path(self.a.install).name}", done[0] if done else p.stdout[-300:])
        time.sleep(8)

    # -- device
    def device(self):
        r, fm = self.r, self.fm
        r.section("device")
        p = subprocess.run([sys.executable, "tools/fm1_install.py", "--info"], cwd=ROOT, capture_output=True, text=True)
        r.add("INFO", "identity", " ".join(p.stdout.split())[:200])
        self.manifest["firmware"] = " ".join(p.stdout.split())[:300]
        if self.a.install:
            self.manifest["package"] = dict(path=self.a.install, md5=hashlib.md5(Path(self.a.install).read_bytes()).hexdigest())
        size, used, n = F.do_info(fm.dev)
        self.used0 = used
        r.add("INFO", "songs", f"{n} songs, {used * 100 // size} % of {size // 1024} KB")
        bk = self.out / "backup"
        F.do_backup(fm.dev, bk)
        r.check(len(list(bk.glob("*.sid"))) == n, "songs backed up", str(bk.relative_to(ROOT)))
        s = fm.stats(1)
        self.start = s
        self.two = bool(s.get("core2"))
        r.add("INFO", "second core", "on" if self.two else f"off (reason {s.get('core2_why', '?')})")
        r.add("INFO", "crash record", f"#{s.get('crash', 0)}")
        r.add("INFO", "Bluetooth at the start", "streaming" if s.get("bt_streaming") else f"state {s.get('bt_state')}")
        if s.get("bt_streaming"):           # (USB audio is silent while it streams: the sections below record it; bt connects)
            fm.bt(0)
            time.sleep(3)
            r.add("INFO", "the speaker disconnected for the test", f"streaming {fm.stats(0.2).get('bt_streaming')}")
        fm.output(0)
        fm.usb(0)

    # -- store
    def ensure_songs(self):
        r, fm = self.r, self.fm
        r.section("store")
        sl = F.Songlengths(self.a.hvsc)
        names = {e[3]: e[0] for e in fm.entries()}
        for tu in TUNES:
            p = Path(self.a.hvsc) / tu["path"]
            if not p.exists():
                r.add("SKIP", tu["key"], f"not in the HVSC: {tu['path']}")
                continue
            data = p.read_bytes()
            tu["data"] = data
            _, lens = sl.lookup(data)
            start = data[0x10] << 8 | data[0x11]
            tu["sub"] = start               # the start song, or the longest if it is shorter than 20 s
            if lens and start <= len(lens) and lens[start - 1] < 200:
                tu["sub"] = max(range(len(lens)), key=lambda i: lens[i]) + 1
            tu["len_s"] = lens[tu["sub"] - 1] / 10 if lens and tu["sub"] <= len(lens) else None
            tu["speed"] = cia_speed(p, tu["sub"])
            self.manifest["tunes"].append(dict(key=tu["key"], path=tu["path"], md5=hashlib.md5(data).hexdigest(),
                                               subsong=tu["sub"], length_s=tu["len_s"], cia_speed=tu["speed"],
                                               role=tu["role"]))
            tu["name"] = F.hvsc_str(data[0x16:0x36])
            if tu.get("refuse"):
                md5, lens = sl.lookup(data)
                try:
                    F.send_song(fm.dev, data, lens[:F.MAX_LEN], md5)
                    r.check(False, f"{tu['key']} refused when added", "the FM-1 kept it")
                    self.added.append(tu["name"])
                except SystemExit as e:
                    r.check("3SID or 2SID RSID" in str(e), f"{tu['key']} refused when added", str(e))
                continue
            if tu["name"] in names:
                continue
            md5, lens = sl.lookup(data)
            try:
                F.send_song(fm.dev, data, lens[:F.MAX_LEN], md5)
                self.added.append(tu["name"])
            except SystemExit as e:
                r.check(False, f"{tu['key']} added", str(e))
        live = fm.entries()
        names = {e[3]: e[0] for e in live}
        for tu in TUNES:
            if "name" in tu and not tu.get("refuse") and tu["name"] in names:
                self.songs[tu["key"]] = names[tu["name"]]
        r.add("INFO", "test tunes", f"{len(self.songs)} on the FM-1, {len(self.added)} added for the test")
        ok = 0
        for tu in TUNES:                    # each fetched back, as it was added
            k = self.songs.get(tu["key"])
            if k is None or tu["name"] not in self.added:
                continue
            back = F.fetch_song(fm.dev, k)
            ok += back == tu["data"]
            if back != tu["data"]:
                r.check(False, f"{tu['key']} fetched back", "not the same bytes")
        r.check(ok == sum(1 for tu in TUNES if tu.get("name") in self.added and not tu.get("refuse")),
                "the added tunes fetched back byte for byte", f"{ok} files")

    def song(self, key):
        if key not in self.songs:
            raise SystemExit(f"no {key} on the FM-1")
        return self.songs[key]

    def play(self, key, sub=0, wait=4.0):
        if not self.fm.play(self.song(key), sub, tries=10):
            raise SystemExit(f"the FM-1 would not play {key}")
        time.sleep(wait)

    def reset_remix(self):
        self.fm.cc(0, 108, 127)
        time.sleep(0.3)

    def measure(self, label, key, remix150=False):
        """The load of KEY (plain, or remixed at 150 %): a row for the tables."""
        fm = self.fm
        self.play(key, wait=self.t(5, 3))
        if remix150:
            self.remix_on(127)
        x0 = fm.stats(0.2)["xruns"]
        s = fm.stats(self.t(5, 3))
        if remix150:
            self.reset_remix()
        return dict(label=label, key=key, mean=s["mean"], peak=s["peak"], xruns=s["xruns"] - x0,
                    tempo=s.get("tempo"), playing=s["playing"])

    def remix_on(self, tempo_cc=127):       # the heavy remix: three LFOs, the filter, the tempo
        fm = self.fm
        for ch, (target, rate, depth, shape) in enumerate([(70, 100, 50, 0), (40, 90, 110, 40), (110, 70, 100, 64)]):
            fm.cc(ch, 87, target); fm.cc(ch, 85, rate); fm.cc(ch, 86, depth); fm.cc(ch, 88, shape)
        fm.cc(1, 79, 38); fm.cc(2, 84, 110); fm.cc(0, 71, 100); fm.cc(0, 103, 110); fm.cc(0, 106, tempo_cc)
        fm.cc(0, 74, 80)
        time.sleep(0.5)

    # -- formats
    def formats(self):
        r, fm = self.r, self.fm
        r.section("formats and speeds")
        rows = []
        for tu in TUNES:
            if tu.get("refuse") or tu["key"] not in self.songs:
                continue
            if tu.get("two_sid") and not self.two:
                played = fm.play(self.songs[tu["key"]], tu.get("sub", 0), tries=1)
                r.check(not played, f"{tu['key']}: 2SID refused at play on one core", "the FM-1 played it" if played else "refused")
                continue
            played = fm.play(self.songs[tu["key"]], tu.get("sub", 0), tries=1 if tu["key"] == "basic" else 10)
            if tu["key"] == "basic":
                r.check(not played, "RSID BASIC refused at play", "refused" if not played else "the FM-1 played it")
                continue
            time.sleep(self.t(4, 3))
            s0 = fm.stats(0.2)
            s = fm.stats(self.t(3, 2))
            adv = s["frames"] - s0["frames"]
            ok = s["playing"] and adv > 0 and s["xruns"] == s0["xruns"]
            extra = ""
            if tu["key"] == "ntsc":
                ok = ok and s.get("ntsc") == 1
                extra = f", clock {'NTSC' if s.get('ntsc') else 'PAL'}"
            if tu.get("speed"):
                extra += f", CIA {tu['speed']}x"
            r.check(ok, f"{tu['key']}: {tu['role']} (song {tu.get('sub')})", f"load {s['mean']:.1f} % (peak {s['peak']:.1f}), "
                    f"{adv} frames in the window, xruns {s['xruns'] - s0['xruns']}{extra}", mean=s["mean"], peak=s["peak"])
            rows.append((tu["key"], tu["role"], tu.get("sub"), tu.get("speed") or "VBI", s["mean"], s["peak"],
                         s["xruns"] - s0["xruns"]))
        if "commando" in self.songs:        # a subsong
            fm.play(self.songs["commando"], 3, tries=10)
            time.sleep(3)
            s = fm.stats(2)
            r.check(s["playing"] == 1, "a subsong (Commando, song 3)", f"playing {s['playing']}")
        r.table(["tune", "what", "song", "CIA speed", "load %", "peak %", "xruns"], rows)

    # -- deck
    def deck(self):
        r, fm = self.r, self.fm
        r.section("deck: tempo and fader")
        rows = []
        for key in ("wx", "ph"):
            if key not in self.songs:
                continue
            rsid = key == "ph"
            self.play(key, wait=3)
            time.sleep(1.5)                  # (past the first second: an RSID's deck needs two cores running it)
            for v in (0, 21, 43, 64, 85, 106, 127):
                fm.cc(0, 106, v)
                time.sleep(0.6)
                s = fm.stats(self.t(3, 2))
                want = 100 if (rsid and not self.two) else cc_tempo(v)
                r.check(s.get("tempo") == want and s["xruns"] == self.last_x(s), f"{key} tempo CC {v}",
                        f"tempo {s.get('tempo')} % (want {want}), load {s['mean']:.1f} % peak {s['peak']:.1f}",
                        mean=s["mean"], peak=s["peak"])
                rows.append((key, f"tempo {want} %", s["mean"], s["peak"]))
            fm.cc(0, 106, 64)
            for v in (0, 32, 96, 127):
                fm.cc(0, 107, v)
                time.sleep(0.6)
                s = fm.stats(self.t(2, 1))
                want = 0 if (rsid and not self.two) else cc_mid(v, VINYL_MAX)
                r.check(s.get("pitch") == want, f"{key} fader CC {v}", f"pitch {s.get('pitch', 0) / 10:+.1f} % (want {want / 10:+.1f})")
                rows.append((key, f"fader {want / 10:+.1f} %", s["mean"], s["peak"]))
            fm.cc(0, 107, 64)
            self.reset_remix()
        r.table(["tune", "deck", "load %", "peak %"], rows)

    def last_x(self, s):                    # (xruns: compared with the start of the section)
        if not hasattr(self, "_x"):
            self._x = s["xruns"]
        ok = self._x
        self._x = s["xruns"]
        return ok if s["xruns"] == ok else -1

    # -- remix
    def remix(self):
        r, fm = self.r, self.fm
        r.section("remix: every control, checked against the registers (ASID)")
        key = next((k for k in REMIX_TUNES if k in self.songs), "commando")
        fm.output(2)                         # ASID and the chips
        time.sleep(0.5)
        n = int(self.t(4.0, 2.5) / PAL_FRAME)

        def capture(ccs=(), tune=None):      # the tune from its start, the remix reset; the controls 0.25 s in
            t0 = time.time()
            fm.play(self.song(tune or key), tries=10)          # (the same song again keeps its remix: hence CC 108, on its own, since
            time.sleep(0.1)                  # CCs that arrive together go on in a fixed order with the reset last)
            fm.cc(0, 108, 127)
            time.sleep(0.15)
            for ch, num, val in ccs:
                fm.cc(ch, num, val)
            time.sleep(n * PAL_FRAME + 2.0)
            return asid_frames(fm.since(t0), t0, PAL_FRAME, n)

        bases = {}                           # tunes whose registers repeat exactly: the filter one, and all voices
        for tk in REMIX_TUNES:
            if tk not in self.songs:
                continue
            b1, b2 = capture(tune=tk), capture(tune=tk)
            if not b1 or not b2:
                r.check(False, f"ASID from the FM-1 ({tk})", "no whole image after a load: is it sending ASID?")
                continue
            bad, cmp_n = compare_frames(b1, b2, new_rx())
            nbad = sum(bad.values())
            ok = nbad <= cmp_n * 0.002
            r.check(ok, f"the same tune twice gives the same registers ({tk})",
                    f"{nbad} of {cmp_n} differ" + (f" (registers {sorted(bad)})" if bad else ""))
            if ok:
                bases[tk] = b1
        if not bases:
            r.add("SKIP", "the exact remix checks", "no tune's registers repeat; only the LFO checks follow")
            b1 = capture()
            if not b1:
                fm.output(0)
                return
            bases[key] = b1
            exact = False
        else:
            exact = True
            key = next(iter(bases))
        base = bases[key]

        def predicted(b, rx):                # the register values the control must change in the window
            used = [reg for reg in range(25) if any(f[1][reg] for f in b)]
            return sum(1 for i in range(SKIP, len(b) - 2) for reg in used if derive(b[i][0], rx)[reg] != b[i][0][reg])

        for name, ccs, fn in (remix_cases() if exact else []):
            rx = new_rx()
            fn(rx)
            tune = max(bases, key=lambda tk: predicted(bases[tk], rx))   # the tune that shows it most
            b = bases[tune]
            got = capture(ccs, tune)
            if any(num == 102 for _, num, _ in ccs):
                fm.cc(0, 102, 0)             # (the cutoff mode outlives a load: back to scaling)
            if not got:
                r.check(False, name, "no ASID after the load")
                continue
            bad, cmp_n = compare_frames(b, got, rx)
            nbad = sum(bad.values())
            changed = predicted(b, rx)
            name = f"{name} on {tune}"
            if changed == 0 and nbad == 0:
                r.add("SKIP", name, "the tune gives this control nothing to change in the window")
                continue
            r.check(nbad <= cmp_n * 0.01 and changed > 0, name,
                    f"{changed} register values changed as they must, {nbad} of {cmp_n} not as derived"
                    + (f" (registers {', '.join(f'{x:02x}' for x in sorted(bad))})" if bad else ""))
        # the LFOs: the target moves against the tune, the other voices stay
        for name, target, regs in (("LFO on pitch", 70, (0, 1)), ("LFO on pulse width", 40, (2, 3)),
                                   ("LFO on cutoff", 110, (0x15, 0x16))):
            got = capture([(0, 87, target), (0, 85, 100), (0, 86, 110), (0, 88, 0)])
            if not got:
                r.check(False, name, "no ASID")
                continue
            m = n - SKIP - 2
            moved = sum(1 for i in range(SKIP, n - 2) if any(got[i][0][x] != base[i][0][x] for x in regs))
            still = sum(1 for i in range(SKIP, n - 2) if any(got[i][0][x] != base[i][0][x] for x in range(7, 21) if base[i][1][x]))
            r.check(moved > m * 0.3 and still <= m * 0.02, name, f"the target moved in {moved} of {m} frames, the other voices in {still}")
        # a note held on channel 1 (set mode): voice 1 at the note's pitch, but where the tune plays noise (its own pitch)
        n_note = 69 - 12                     # A4 (remix_note_freq; the panel's octave at 0)
        o, semi = n_note // 12, n_note % 12
        f_want = min(((C0_PAL_Q8 * SEMI_Q12[semi]) >> 12 << o) >> 8, 0xFFFF)
        t0 = time.time()
        fm.play(self.song(key), tries=10)
        time.sleep(0.1)
        fm.cc(0, 108, 127)
        time.sleep(0.4)
        fm.out.send(mido.Message("note_on", channel=0, note=69, velocity=100))
        time.sleep(n * PAL_FRAME + 0.5)
        fm.out.send(mido.Message("note_off", channel=0, note=69))
        time.sleep(1.0)
        got = asid_frames(fm.since(t0), t0, PAL_FRAME, n)
        held = [f for f, k in (got or [])[SKIP:n - 2] if (f[4] & 0xF0) != 0x80]
        at = [f for f in held if (f[0] | f[1] << 8) == f_want]
        octs = sorted({round(math.log2((f[0] | f[1] << 8) / f_want)) for f in held if f[0] | f[1] << 8})
        r.check(bool(held) and len(at) == len(held), "a note held (A4, set mode): voice 1 at its pitch",
                f"{len(at)} of {len(held)} tonal frames at {f_want:#06x}" + ("" if len(at) == len(held) else
                f" (octaves off: {octs}; is the panel's octave at 0?)"))
        # CC 108: everything back
        got = capture([(0, 77, 82), (1, 82, 127), (0, 74, 80), (0, 108, 127)])
        bad, cmp_n = compare_frames(base, got, new_rx()) if got else ({0: 1}, 1)
        r.check(sum(bad.values()) <= cmp_n * 0.002, "CC 108 puts everything back", f"{sum(bad.values())} of {cmp_n} differ")
        fm.output(0)

    # -- outputs
    def outputs(self):
        r, fm = self.r, self.fm
        r.section("outputs")
        rec = self.out / "out.wav"
        for mode, name in ((0, "SID"), (1, "ASID"), (2, "both"), (3, "SID+CLK")):
            fm.output(mode)
            self.play("commando", wait=self.t(5, 4) if mode == 3 else 2.5)
            t0 = time.time()
            a = record_usb(rec, 3)
            got = fm.since(t0)
            asid = sum(1 for _, m in got if m.type == "sysex" and m.data[:2] == (0x2D, 0x4E))
            clocks = sum(1 for _, m in got if m.type == "clock")
            loud = a and max(a["peaks_db"]) > -50
            if a is None:
                r.add("SKIP", f"{name}: USB audio", "ffmpeg could not record (is SiDJ FM-1 an input?)")
            want_asid, want_loud = mode in (1, 2), mode != 1
            r.check((asid > 30) == want_asid and (a is None or bool(loud) == want_loud), f"output {name}",
                    f"{asid} ASID frames in 3 s, USB audio peak {max(a['peaks_db']) if a else '?'} dB, {clocks} clock pulses")
            if mode == 3:
                def clock_bpm(sec=2.0):      # the clock's BPM over a steady window, from its pulses' times
                    t1 = time.time()
                    time.sleep(sec)
                    ts = [t for t, m in fm.since(t1) if m.type == "clock"]
                    return (len(ts) - 1) / (ts[-1] - ts[0]) / 24 * 60 if len(ts) > 24 else 0.0
                bpm = clock_bpm()
                starts = sum(1 for _, m in fm.since(t0 - 6) if m.type == "start")
                c = fm.stats(0.1)
                r.check(70 <= bpm <= 190, "SID+CLK: a clock at the tune's tempo", f"{bpm:.1f} BPM, MIDI Start {starts}x "
                        f"(the FM-1: clock {'on' if c.get('clk_on') else 'off'}, looked {c.get('clk_tried')}, "
                        f"{c.get('clk_bpm')} BPM found, {c.get('clk_pulses')} pulses made)")
                fm.cc(0, 106, 127)
                time.sleep(1.0)
                bpm2 = clock_bpm()
                r.check(bpm > 0 and abs(bpm2 / bpm - TEMPO_MAX / 100) < 0.03,
                        f"SID+CLK: the clock follows the tempo ({TEMPO_MAX} %)",
                        f"{bpm2:.1f} BPM ({bpm2 / bpm if bpm else 0:.3f}x)")
                fm.cc(0, 106, 64)
                fm.cc(0, 107, 127)           # the fader too
                time.sleep(1.0)
                bpm3 = clock_bpm()
                want = 1 + cc_mid(127, VINYL_MAX) / 1000
                r.check(bpm > 0 and abs(bpm3 / bpm - want) < 0.015, "SID+CLK: the clock follows the fader (+8 %)",
                        f"{bpm3:.1f} BPM ({bpm3 / bpm if bpm else 0:.3f}x, want {want:.3f}x)")
                self.reset_remix()
                self.play("commando", wait=self.t(5, 4))   # the same song again: the clock again
                bpm4 = clock_bpm()
                r.check(bpm4 > 0 and abs(bpm4 - bpm) < 1, "SID+CLK: the same song played again has its clock", f"{bpm4:.1f} BPM")
                # the tempo the FM-1 finds at each test tune's load (its start song), against the host app's (golden):
                # the same look on the same emulation, so the same answer (an RSID, or none found: 0 on both)
                ref = getattr(self, "host_bpm", None)
                if ref is None:
                    gp = ROOT / "tests/data/full-test-golden.json"
                    ref = {t: v.get("bpm_x10") for t, v in json.loads(gp.read_text()).items()} if gp.exists() else {}
                rows, off = [], []
                for tu in TUNES:
                    if tu.get("refuse") or tu["key"] == "basic" or tu["key"] not in self.songs or ref.get(tu["path"]) is None:
                        continue
                    if not fm.play(self.songs[tu["key"]], 0, tries=10):
                        off.append(f"{tu['key']} not played")
                        continue
                    c = {}
                    for _ in range(40):     # the look runs at the load: until the tune plays
                        time.sleep(0.25)
                        c = fm.stats(0.05)
                        if c.get("playing"):
                            break
                    got, want = round((c.get("clk_bpm") or 0) * 10), ref[tu["path"]] or 0
                    rows.append(f"{tu['key']} {got / 10:g}")
                    if got != want:
                        off.append(f"{tu['key']} {got / 10:g} (host {want / 10:g})")
                self.manifest["tempo_found"] = rows
                r.check(rows and not off, "SID+CLK: the tempo found at each load is the host app's",
                        f"{len(rows)} tunes, {sum(1 for x in rows if not x.endswith(' 0'))} with a tempo: " + ", ".join(rows)
                        + (f"; DIFFER: {', '.join(off)}" if off else ""))
        fm.output(1)                         # an RSID sends no ASID
        self.play("ph", wait=3)
        t0 = time.time()
        time.sleep(2)
        asid = sum(1 for _, m in fm.since(t0) if m.type == "sysex" and m.data[:2] == (0x2D, 0x4E))
        a = record_usb(rec, 2)
        r.check(asid == 0 and (a is None or max(a["peaks_db"]) > -50), "an RSID on ASID: no ASID, the emulated SID plays",
                f"{asid} ASID frames, USB peak {max(a['peaks_db']) if a else '?'} dB")
        fm.output(0)

    # -- transport
    def transport(self):
        r, fm = self.r, self.fm
        r.section("MIDI Start, Stop, Continue")
        self.play("commando", wait=2)
        fm.rt("stop"); time.sleep(1.0)
        s1 = fm.stats(0.5)
        fm.rt("continue"); time.sleep(1.0)
        s2 = fm.stats(0.5)
        fm.rt("stop"); time.sleep(0.5)
        fm.rt("start"); time.sleep(2.0)
        s3 = fm.stats(0.5)
        r.check(not s1["playing"] and s2["playing"] and s3["playing"], "Stop pauses, Continue goes on, Start plays",
                f"playing {s1['playing']} {s2['playing']} {s3['playing']}")

    # -- clock in
    def clockin(self):
        r, fm = self.r, self.fm
        r.section("a clock coming in (SID+CLK)")
        fm.output(3)
        self.play("commando", wait=5)        # (the beat found)
        stop = threading.Event()

        def send(bpm=125.0):
            fm.rt("start")
            dt, nxt = 60 / bpm / 24, time.perf_counter()
            while not stop.is_set():
                nxt += dt
                while time.perf_counter() < nxt:
                    time.sleep(0.0005)
                fm.rt("clock")
        th = threading.Thread(target=send, daemon=True)
        th.start()
        time.sleep(self.t(8, 6))
        s = fm.stats(2)
        stop.set()
        th.join()
        r.check(bool(s.get("following")) and abs(s.get("follow_err_ms", 99)) < 5, "the tune follows a 125 BPM clock",
                f"following {s.get('following')}, {s.get('follow_err_ms', 0):+.1f} ms off, speed {s.get('follow_speed', 0):.1f} %")
        time.sleep(3)
        s = fm.stats(1)
        r.check(not s.get("following"), "the clock gone: the tune on its own again", f"following {s.get('following')}")
        fm.rt("stop")
        fm.output(0)

    # -- usb
    def usb(self):
        r, fm = self.r, self.fm
        r.section("USB audio")
        rec = self.out / "usb.wav"
        fm.usb(0)
        time.sleep(3)
        self.play("ninja" if "ninja" in self.songs else "commando", wait=2)
        a = record_usb(rec, 3)
        if a is None:
            r.add("SKIP", "USB audio", "ffmpeg could not record from SiDJ FM-1")
            return
        r.check(a["channels"] == 2 and max(a["peaks_db"]) > -50, "USB:MIX: 2 channels with the mix", f"{a}")
        fm.usb(1)
        time.sleep(4)                        # (the FM-1 reconnects)
        self.play("ninja" if "ninja" in self.songs else "commando", wait=2)
        a = record_usb(rec, 3)
        ok = a is not None and a["channels"] == 5 and max(a["peaks_db"][:2]) > -50 and max(a["peaks_db"][2:]) > -60
        r.check(ok, "USB:5CH: the mix and three voices", f"{a}")
        fm.cc(0, 106, 127)
        time.sleep(0.8)
        s = fm.stats(1)
        r.check(s.get("tempo") == 100, "USB:5CH: the tempo held to 100 %", f"tempo {s.get('tempo')} %")
        self.reset_remix()
        fm.usb(0)
        time.sleep(4)

    # -- bluetooth
    def bt_connect(self):
        fm = self.fm
        for _ in range(3):
            fm.bt(self.a.speaker)
            for _ in range(30):
                time.sleep(1)
                if fm.stats(0.1).get("bt_streaming"):
                    return True
        return False

    def bt(self):
        r, fm = self.r, self.fm
        r.section("Bluetooth")
        self.play("commando", wait=1)
        if not self.bt_connect():
            r.check(False, "streaming to the speaker", "did not connect (is the speaker on and remembered as row "
                    f"{self.a.speaker}?)")
            return
        r.check(True, "streaming to the speaker")
        a = record_usb(self.out / "bt-usb.wav", 2)
        if a:
            r.check(max(a["peaks_db"]) < -80, "USB audio silent while streaming", f"peak {max(a['peaks_db'])} dB")
        self.play("commando", wait=2)
        fm.cc(0, 106, 127)
        time.sleep(0.8)
        s = fm.stats(1)
        want = TEMPO_MAX if self.two else 100
        r.check(s.get("tempo") == want, "the tempo while streaming", f"{s.get('tempo')} % (want {want}: "
                f"{'two cores' if self.two else 'one core'})")
        self.reset_remix()
        rows = []
        for key in HEAVY:
            if key in self.songs:
                for rm in (False, True):
                    m = self.measure("bt", key, rm)
                    rows.append(m)
                    r.check(m["xruns"] == 0 and m["playing"], f"streaming {key}{' remixed at 150 %' if rm else ''}",
                            f"load {m['mean']:.1f} % peak {m['peak']:.1f}, tempo {m['tempo']} %, xruns {m['xruns']}",
                            mean=m["mean"], peak=m["peak"])
        self.bt_rows = rows
        fm.bt(0)
        for _ in range(15):
            time.sleep(1)
            if not fm.stats(0.1).get("bt_streaming"):
                break
        s = fm.stats(0.5)
        r.check(not s.get("bt_streaming"), "disconnected over USB", f"state {s.get('bt_state')}")
        time.sleep(2)
        self.play("commando", wait=2)
        a = record_usb(self.out / "bt-usb2.wav", 2)
        if a:
            r.check(max(a["peaks_db"]) > -50, "USB audio back after streaming", f"peak {max(a['peaks_db'])} dB")

    # -- 2SID
    def twosid(self):
        r, fm = self.r, self.fm
        r.section("2SID")
        keys = [tu["key"] for tu in TUNES if tu.get("two_sid") and tu["key"] in self.songs]
        if not keys:
            r.add("SKIP", "2SID", "no 2SID test tune on the FM-1")
            return
        if not self.two:                    # (formats checks the refusal)
            r.add("SKIP", "2SID", "one core: 2SID tunes are refused")
            return
        sid2 = lambda on: (fm.cc(0, 109, 64 if on else 0), time.sleep(0.3))   # CC 109: the SID remixed (thirds: 1, 2, both)
        rows = []
        for key in keys:
            self.play(key, wait=2)
            s = fm.stats(0.5)
            r.check(s["nsid"] == 2 and s["playing"], f"{key}: plays with two SIDs", f"nsid {s['nsid']}, playing {s['playing']}")
            a = record_usb(self.out / f"{key}.wav", 3)
            if a:
                r.check(a["channels"] == 2 and min(a["peaks_db"]) > -50, f"{key}: on USB", f"peaks {a['peaks_db']} dB")
            for rm in (False, True):
                if rm:                      # both SIDs remixed: SID 1's LFOs, filter and tempo, then SID 2's the same
                    self.play(key, wait=2)
                    self.remix_on(127)
                    sid2(True)
                    self.remix_on(127)
                    sid2(False)
                x0 = fm.stats(0.2)["xruns"]
                st = fm.stats(self.t(5, 3))
                m = dict(label="2sid", key=key, mean=st["mean"], peak=st["peak"], xruns=st["xruns"] - x0,
                         tempo=st.get("tempo"), playing=st["playing"])
                rows.append(m)
                r.check(m["xruns"] == 0 and m["playing"], f"{key}{' both SIDs remixed at 150 %' if rm else ''}",
                        f"load {m['mean']:.1f} % peak {m['peak']:.1f}, tempo {m['tempo']} %, xruns {m['xruns']}",
                        mean=m["mean"], peak=m["peak"])
            self.reset_remix()
        key = keys[0]
        self.play(key, wait=2)              # the mix (mono) has both: SID 1 muted, SID 2 still heard; both muted, silence
        for ch in range(3):
            fm.cc(ch, 82, 127)
        time.sleep(0.5)
        a = record_usb(self.out / f"{key}-sid1-muted.wav", 3)
        sid2(True)
        for ch in range(3):
            fm.cc(ch, 82, 127)
        time.sleep(0.5)
        b = record_usb(self.out / f"{key}-both-muted.wav", 2)
        if a and b:
            r.check(max(a["peaks_db"]) > -50 and max(b["peaks_db"]) < -60, "SID 2 heard alone, and both muted silent "
                    "(CC 82; CC 109 at 64 for SID 2)", f"SID 1 muted {max(a['peaks_db'])} dB, both {max(b['peaks_db'])} dB")
        self.reset_remix()
        sid2(False)
        fm.output(1)                        # ASID only: a 2SID tune plays on the emulated SIDs, as an RSID
        self.play(key, wait=2)
        a = record_usb(self.out / f"{key}-asid.wav", 2)
        if a:
            r.check(max(a["peaks_db"]) > -50, "ASID output: a 2SID tune plays here (no ASID)", f"peaks {a['peaks_db']} dB")
        fm.output(0)
        fm.usb(1)                           # USB:5CH: the mix, no voices
        time.sleep(4)
        self.play(key, wait=2)
        a = record_usb(self.out / f"{key}-5ch.wav", 3)
        if a:
            r.check(a["channels"] == 5 and min(a["peaks_db"][:2]) > -50 and max(a["peaks_db"][2:]) < -80,
                    "USB:5CH: the mix, no voices for a 2SID tune", f"peaks {a['peaks_db']} dB")
        fm.usb(0)
        time.sleep(4)
        if self.want("bt") and self.bt_connect():   # streaming: plain and remixed
            for k in keys:
                for rm in (False, True):
                    m = self.measure("2sid-bt", k, rm)
                    rows.append(m)
                    r.check(m["xruns"] == 0 and m["playing"], f"streaming {k}{' remixed at 150 %' if rm else ''}",
                            f"load {m['mean']:.1f} % peak {m['peak']:.1f}, tempo {m['tempo']} %, xruns {m['xruns']}",
                            mean=m["mean"], peak=m["peak"])
            fm.bt(0)
            for _ in range(15):
                time.sleep(1)
                if not fm.stats(0.1).get("bt_streaming"):
                    break
        elif self.want("bt"):
            r.add("SKIP", "2SID streaming", "the speaker did not connect")
        r.table(["case", "tune", "load %", "peak %", "tempo %", "xruns"],
                [(m["label"], m["key"], m["mean"], m["peak"], m["tempo"], m["xruns"]) for m in rows])

    # -- soak
    def soak(self):
        r, fm = self.r, self.fm
        mins = self.a.soak
        if mins <= 0:
            r.add("SKIP", "soak", "--soak 0")
            return
        r.section(f"soak: {mins} min of the heaviest case")
        streaming = False
        if self.want("bt"):
            streaming = self.bt_connect()
        key = "ph" if "ph" in self.songs else "wx"
        self.play(key, wait=3)
        time.sleep(1.5)
        self.remix_on(127)
        x0 = fm.stats(0.2)["xruns"]
        worst, means, t_end, t_start = 0.0, [], time.time() + mins * 60, time.time()
        windows, xr, restarted = [], x0, False   # (each 10 s: the load, its xruns, a restart in it)
        while time.time() < t_end:
            s = fm.stats(10)
            worst = max(worst, s["peak"])
            means.append(s["mean"])
            windows.append((f"{time.time() - t_start:.0f} s", s["mean"], s["peak"], s["xruns"] - xr, "yes" if restarted else "",
                            s.get("tempo"), "yes" if s.get("bt_streaming") else ""))
            xr, restarted = s["xruns"], False
            fm.trim()
            if not s["playing"]:             # (the end of the tune: again, the remix kept)
                fm.play(self.song(key), tries=10)
                restarted = True
                time.sleep(2)
        s = fm.stats(1)
        self.reset_remix()
        at = [w for w in windows if w[3]]
        r.check(s["xruns"] == x0, f"{key} remixed at 150 %{', streaming' if streaming else ''}, {mins} min",
                f"load {sum(means) / max(len(means), 1):.1f} % mean, worst {worst:.1f} %, xruns {s['xruns'] - x0}"
                + (f" (in the windows at {', '.join(w[0] + (' after a restart' if w[4] else '') for w in at)})" if at else ""))
        r.table(["window end", "load %", "peak %", "xruns", "restarted", "tempo %", "streaming"], windows)
        if streaming and not self.start.get("bt_streaming"):
            fm.bt(0)

    # -- end
    def end(self):
        r, fm = self.r, self.fm
        r.section("end")
        try:
            self.reset_remix()
            fm.output(0)
            fm.usb(0)                        # (no MIDI Stop here: a Stop held by the FM-1 keeps its clock out quiet)
            s = fm.stats(1)
            r.check(s.get("crash", 0) == self.start.get("crash", 0), "no new crash",
                    f"crash record #{s.get('crash', 0)} (at the start #{self.start.get('crash', 0)})")
            if self.two:
                r.check(bool(s.get("core2")), "the second core still on", f"jobs {s.get('jobs')}, "
                        f"faults {s.get('core2_faults', 0)}")
            for name in self.added:          # the test tunes go again
                names = {e[3]: e[0] for e in fm.entries()}
                if name in names:
                    fm.ask(F.DELETE, bytes([names[name] & 0xFF, names[name] >> 8]))
            n = len(fm.entries())
            r.add("INFO", "the test tunes deleted", f"{len(self.added)}; {n} songs on the FM-1")
            size, used, n = F.do_info(fm.dev)
            bk = self.out / "backup"
            if self.added and used > getattr(self, "used0", used) + 16384 and len(list(bk.glob("*.sid"))) == n:
                F.do_compact(fm.dev, None)   # (deleted space comes back only so: every song fetched, the pool wiped, put back)
                live = fm.entries()
                same = sum(F.fetch_song(fm.dev, k) == (bk / f"{k + 1:02d}.sid").read_bytes() for k, *_ in live)
                size, used, n = F.do_info(fm.dev)
                r.check(same == len(live) == len(list(bk.glob("*.sid"))), "the pool compacted, every song as backed up",
                        f"{same} of {len(live)} songs identical, {used * 100 // size} % used")
            if self.start.get("bt_streaming") and not fm.stats(0.1).get("bt_streaming"):
                self.bt_connect()
            rows = getattr(self, "bt_rows", [])
            if rows:
                r.table(["streaming", "tune", "load %", "peak %", "tempo %", "xruns"],
                        [("remixed 150 %" if m["tempo"] != 100 else "plain", m["key"], m["mean"], m["peak"], m["tempo"],
                          m["xruns"]) for m in rows])
        except Exception as e:  # noqa: BLE001
            r.add("FAIL", "end: the FM-1 put back", f"{type(e).__name__}: {e}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--install", help="install this package (.fwsc) first")
    ap.add_argument("--only", type=lambda s: s.split(","), help="sections, comma-separated (see --list)")
    ap.add_argument("--list", action="store_true", help="the sections and the tunes, then exit")
    ap.add_argument("--no-host", action="store_true", help="leave out tests/run_tests.sh")
    ap.add_argument("--no-bt", action="store_true", help="leave out the speaker")
    ap.add_argument("--speaker", type=int, default=1, help="the Bluetooth screen's row of the speaker (1: the last)")
    ap.add_argument("--soak", type=int, default=5, help="minutes of the heaviest case (0: none)")
    ap.add_argument("--quick", action="store_true", help="shorter windows (about half the time)")
    ap.add_argument("--golden-update", action="store_true", help="store this run's host audio as the golden hashes")
    ap.add_argument("--load-update", action="store_true", help="store this run's loads as the baseline (after an intended change)")
    ap.add_argument("--port", default="FM-1")
    ap.add_argument("--hvsc", default=str(Path.home() / "Music/C64Music"))
    a = ap.parse_args()
    if a.list:
        print("sections:", ", ".join(SECTIONS))
        for tu in TUNES:
            print(f"  {tu['key']:9s} {tu['role']:45s} {tu['path']}")
        print(f"remix cases: {len(remix_cases())} exact, 3 LFOs, a note, CC 108")
        return 0
    if a.only:
        bad = [s for s in a.only if s not in SECTIONS]
        if bad:
            raise SystemExit(f"full_test: no section {', '.join(bad)} (one of {', '.join(SECTIONS)})")
    return 0 if FullTest(a).run() else 1


if __name__ == "__main__":
    sys.exit(main())
