#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Songs on the FM-1 running SiDJ: list, send, fetch, delete and play .sid files over USB-MIDI.

  tools/fm1_sid.py list
  tools/fm1_sid.py put SONG.sid [SONG2.sid ...]        (files or directories; sent in sorted order)
  tools/fm1_sid.py get N OUT.sid                        (N as `list` numbers them, from 1)
  tools/fm1_sid.py backup DIR                           (every song, as DIR/01.sid, 02.sid, ...)
  tools/fm1_sid.py delete N
  tools/fm1_sid.py bt [ROW]                             (connect the Bluetooth screen's row, 1 the last speaker; 0 disconnects)
  tools/fm1_sid.py play N [SUBSONG]
  tools/fm1_sid.py compact                              (fetch everything live, wipe the pool, send it back)
  tools/fm1_sid.py wipe                                 (erase the whole pool)
  tools/fm1_sid.py output 0|1|2|3                       (the output: SID, ASID, both, SID and MIDI clock; not saved)
  tools/fm1_sid.py stats [SECONDS]                      (the audio load: mean and worst half buffer, once a second)
  tools/fm1_sid.py usb 0|1                              (USB audio: the mix, or the mix and the voices; not saved)
  tools/fm1_sid.py rx PARAM [VOICE] [VALUE]             (a remix event, as the panel sends it: tempo 0 100 is +100 %,
                                                         lfo_target 1 1 targets voice 2's LFO one step on; reset)
  --port PATTERN picks the MIDI port (default: the first whose name contains FM-1)
  --hvsc DIR     the HVSC root (default ~/Music/C64Music): Songlengths.md5 gives each file its song lengths
Songs are sent compressed when the firmware takes that; `get` and `compact` give the file back as it was.

Protocol (firmware/src/app/songs.c): F0 7D 'S' cmd payload F7, the payload packed 7 data bytes
-> 8 MIDI bytes (a byte of the seven high bits first). Needs mido and python-rtmidi.
"""
import argparse
import hashlib
import os
import re
import struct
import sys
import time
import zlib
from pathlib import Path

import mido

import coremidi_ready

INFO, ENTRY, PUT_BEGIN, PUT_DATA, PUT_END, GET, DELETE, WIPE, PLAY, STATS, OUTPUT, RX, USB, BT = range(1, 15)
MAX_LEN = 64


def pack7(data):
    out = bytearray()
    for i in range(0, len(data), 7):
        chunk = data[i:i + 7]
        out.append(sum((b >> 7) << j for j, b in enumerate(chunk)))
        out.extend(b & 0x7F for b in chunk)
    return bytes(out)


def unpack7(data):
    out = bytearray()
    i = 0
    while i < len(data):
        hi = data[i]
        i += 1
        for j in range(7):
            if i >= len(data):
                break
            out.append(data[i] | ((hi >> j) & 1) << 7)
            i += 1
    return bytes(out)


def crc16(data):
    c = 0
    for b in data:
        c ^= b << 8
        for _ in range(8):
            c = ((c << 1) ^ 0x1021) if c & 0x8000 else c << 1
        c &= 0xFFFF
    return c


class Device:
    def __init__(self, pattern):
        coremidi_ready.wait()
        names = [n for n in mido.get_output_names() if pattern.lower() in n.lower()]
        if not names:
            raise SystemExit(f"no MIDI port matching {pattern!r}; outputs: {mido.get_output_names()}")
        self.out = mido.open_output(names[0])
        self.inp = mido.open_input([n for n in mido.get_input_names() if pattern.lower() in n.lower()][0])
        self.port = names[0]

    def ask(self, cmd, payload=b"", timeout=3.0, tries=3):
        for attempt in range(tries):
            self.out.send(mido.Message("sysex", data=bytes([0x7D, ord("S"), cmd]) + pack7(payload)))
            t0 = time.time()
            while time.time() - t0 < timeout:
                for m in self.inp.iter_pending():
                    d = bytes(m.data) if m.type == "sysex" else b""
                    if len(d) >= 3 and d[0] == 0x7D and d[1] == ord("S") and d[2] == (0x40 | cmd):
                        return unpack7(d[3:])
                time.sleep(0.002)
            if attempt + 1 < tries:
                sys.stderr.write(f"\n  no answer to command {cmd}, sending it again ({attempt + 2}/{tries})\n")
        raise SystemExit(f"no answer to command {cmd} from {self.port}. Is the FM-1 running SiDJ, and not busy "
                         f"writing flash or updating? Try again; --port picks another MIDI port.")


class Songlengths:
    """HVSC's DOCUMENTS/Songlengths.md5: md5 of the file -> song lengths in deciseconds"""
    def __init__(self, hvsc):
        self.table = {}
        p = Path(hvsc).expanduser() / "DOCUMENTS" / "Songlengths.md5"
        if not p.exists():
            return
        for line in p.read_text(errors="replace").splitlines():
            m = re.match(r"([0-9a-f]{32})=(.*)", line)
            if not m:
                continue
            lens = []
            for t in m.group(2).split():
                mm = re.match(r"(\d+):(\d+)(?:\.(\d+))?", t)
                if mm:
                    ds = (int(mm.group(1)) * 60 + int(mm.group(2))) * 10 + (int((mm.group(3) or "0")[:1]))
                    lens.append(min(ds, 65535))
            self.table[m.group(1)] = lens

    def lookup(self, data):
        md5 = hashlib.md5(data).hexdigest()
        return md5, self.table.get(md5, [])


def nsids(data):
    """the SIDs a file asks for, as the player's parser (sidfile.c) reads the header's second and
    third SID address (version 3 and 4): even, $D420 to $DFE0, not $D800 to $DDF0"""
    ok = lambda b: 0x42 <= b <= 0xFE and b & 1 == 0 and not 0x80 <= b <= 0xDF
    ver = data[4] << 8 | data[5]
    second = ver >= 3 and len(data) > 0x7A and ok(data[0x7A])
    third = ver >= 4 and len(data) > 0x7B and ok(data[0x7B])
    return 1 + second + (second and third)


def refused(data):
    """why the FM-1 does not take a tune (as songs.c), or None: it plays one SID, or two in a PSID"""
    if nsids(data) > 2:
        return f"a {nsids(data)}SID tune (SiDJ plays one SID, or a 2SID PSID)"
    if nsids(data) == 2 and data[:4] == b"RSID":
        return "a 2SID RSID (SiDJ plays one SID, or a 2SID PSID)"
    return None


def hvsc_str(b):
    return b.split(b"\0")[0].decode("latin-1")


Z_HEAD = 0x7E              # a compressed song's plain start: the PSID header and the load address


def pack_song(data):
    """The bytes to store: the head as it is, the rest raw deflate; None if that saves nothing."""
    c = zlib.compressobj(9, zlib.DEFLATED, -15)
    z = data[:Z_HEAD] + c.compress(data[Z_HEAD:]) + c.flush()
    return z if len(z) < len(data) else None


def unpack_song(stored):
    return stored[:Z_HEAD] + zlib.decompress(stored[Z_HEAD:], -15)


def do_info(dev):
    r = dev.ask(INFO)
    size, used = struct.unpack("<II", r[:8])
    n = r[8] | r[9] << 8
    dev.version = r[14] if len(r) > 14 else 1
    return size, used, n


def entries(dev):
    _, _, n = do_info(dev)
    out = []
    for k in range(n):
        r = dev.ask(ENTRY, bytes([k & 0xFF, k >> 8]))
        if r[0]:
            continue
        stored = struct.unpack("<I", r[1:5])[0]
        nlen = r[5]
        lens = [r[6 + 2 * i] | r[7 + 2 * i] << 8 for i in range(nlen)]
        s = r[6 + 2 * nlen:]
        raw = s[96] | s[97] << 8 if len(s) >= 98 else 0
        out.append((k, raw or stored, lens, hvsc_str(s[0:32]), hvsc_str(s[32:64]), hvsc_str(s[64:96]), stored))
    return out


def fmt_len(ds):
    return f"{ds // 600}:{ds // 10 % 60:02d}"


def do_list(dev):
    size, used, n = do_info(dev)
    print(f"  {n} songs, {used * 100 // size}% of {size // 1024} KB used")
    for k, sz, lens, name, author, released, stored in entries(dev):
        ln = " ".join(fmt_len(x) for x in lens) if lens else "?"
        print(f"  {k + 1:3d}. {name:32s} {author:24s} {sz:6d} B  {ln}" + (f"  ({stored} B stored)" if stored != sz else ""))


def send_song(dev, data, lens, md5, name="", quiet=True):
    """A file into the store, compressed if the firmware takes that."""
    if getattr(dev, "version", None) is None:
        do_info(dev)
    packed = pack_song(data) if dev.version >= 2 else None
    stored = packed or data
    hdr = struct.pack("<IB", len(stored), len(lens)) + bytes.fromhex(md5) + b"".join(struct.pack("<H", x) for x in lens)
    if packed:
        hdr += struct.pack("<H", len(data))
    if dev.ask(PUT_BEGIN, hdr)[0]:
        raise SystemExit(f"{name}: the FM-1 refused the file ({len(data)} bytes; the limit is 61440)")
    for off in range(0, len(stored), 256):
        chunk = stored[off:off + 256]
        for attempt in range(3):
            r = dev.ask(PUT_DATA, off.to_bytes(3, "little") + chunk, timeout=4.0)
            if r[0] == 0 and int.from_bytes(r[1:4], "little") == off:
                break
            if r[0] == 1:
                sys.stderr.write("\n  the FM-1 has no transfer open: starting it again\n")
                if dev.ask(PUT_BEGIN, hdr)[0]:
                    raise SystemExit("the FM-1 refused the file")
        else:
            raise SystemExit(f"chunk at {off} not accepted")
        if not quiet:
            sys.stdout.write(f"\r  {name}: {100 * (off + len(chunk)) // len(stored):3d}%")
            sys.stdout.flush()
    crc = crc16(stored).to_bytes(2, "little")
    status = dev.ask(PUT_END, crc, timeout=30.0)[0]
    if not quiet:
        print()
    if status:
        raise SystemExit("the FM-1 did not keep the file: " + {1: "no transfer", 2: "bytes missing", 3: "CRC mismatch", 4: "too big",
                                                             5: "the pool is full (try `compact`)", 6: "flash write failed",
                                                             7: "a 3SID or 2SID RSID tune (SiDJ plays one SID, or a 2SID PSID)"}.get(status, str(status)))
    return len(stored)


def put_one(dev, path, songlengths, quiet=False):
    data = Path(path).read_bytes()
    if data[:4] not in (b"PSID", b"RSID"):
        print(f"  {path}: not a SID file, skipped")
        return False
    if refused(data):
        print(f"  {path}: {refused(data)}, skipped")
        return False
    md5, lens = songlengths.lookup(data)
    lens = lens[:MAX_LEN]
    stored = send_song(dev, data, lens, md5, Path(path).name, quiet)
    print(f"  {Path(path).name}: {len(data)} bytes, {stored} stored, {len(lens)} song length(s){'' if lens else ' (not in Songlengths.md5)'}")
    return True


def do_put(dev, paths, songlengths):
    files = []
    for p in paths:
        p = Path(p)
        if p.is_dir():
            files += sorted(x for x in p.rglob("*.sid"))
        else:
            files.append(p)
    for f in files:
        put_one(dev, f, songlengths)


def fetch_song(dev, k):
    """The song's file, as it was added."""
    r = dev.ask(ENTRY, bytes([k & 0xFF, k >> 8]))
    if r[0]:
        raise SystemExit(f"no song {k + 1}")
    size = struct.unpack("<I", r[1:5])[0]
    s = r[6 + 2 * r[5]:]
    raw = s[96] | s[97] << 8 if len(s) >= 98 else 0
    data = bytearray()
    while len(data) < size:
        want = min(256, size - len(data))
        r = dev.ask(GET, bytes([k & 0xFF, k >> 8]) + len(data).to_bytes(3, "little") + want.to_bytes(2, "little"))
        if len(r) < 3 or int.from_bytes(r[0:3], "little") != len(data):
            raise SystemExit("bad answer while reading")
        data += r[3:]
    return unpack_song(bytes(data)) if raw else bytes(data)


def do_get(dev, k, path):
    data = fetch_song(dev, k)
    Path(path).write_bytes(data)
    print(f"  song {k + 1} -> {path} ({len(data)} bytes)")


def do_backup(dev, folder):
    d = Path(folder)
    d.mkdir(parents=True, exist_ok=True)
    live = entries(dev)
    for k, sz, lens, name, author, released, stored in live:
        (d / f"{k + 1:02d}.sid").write_bytes(fetch_song(dev, k))
    print(f"  {len(live)} songs -> {d}")


def do_compact(dev, songlengths):
    live = entries(dev)
    tmp = []
    for k, sz, lens, name, author, released, stored in live:
        tmp.append((fetch_song(dev, k), lens))
    print(f"  {len(tmp)} songs fetched; wiping the pool")
    if dev.ask(WIPE, b"WIPE", timeout=60.0)[0]:
        raise SystemExit("wipe failed")
    for data, lens in tmp:
        send_song(dev, data, lens, hashlib.md5(data).hexdigest())
    print("  done")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", default="FM-1")
    ap.add_argument("--hvsc", default=os.environ.get("HVSC", "~/Music/C64Music"))
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    p = sub.add_parser("put"); p.add_argument("files", nargs="+")
    p = sub.add_parser("get"); p.add_argument("n", type=int); p.add_argument("out")
    p = sub.add_parser("backup"); p.add_argument("dir")
    p = sub.add_parser("delete"); p.add_argument("n", type=int)
    p = sub.add_parser("play"); p.add_argument("n", type=int); p.add_argument("subsong", type=int, nargs="?", default=0)
    sub.add_parser("compact")
    sub.add_parser("wipe")
    p = sub.add_parser("output"); p.add_argument("mode", type=int, choices=[0, 1, 2, 3])
    p = sub.add_parser("stats"); p.add_argument("seconds", type=int, nargs="?", default=5)
    p = sub.add_parser("bt"); p.add_argument("row", type=int, nargs="?", default=1)
    p = sub.add_parser("usb"); p.add_argument("mode", type=int, choices=[0, 1])
    p = sub.add_parser("rx"); p.add_argument("param"); p.add_argument("voice", type=int, nargs="?", default=0)
    p.add_argument("value", type=int, nargs="?", default=0)
    a = ap.parse_args()
    dev = Device(a.port)
    if a.cmd == "list":
        do_list(dev)
    elif a.cmd == "put":
        do_put(dev, a.files, Songlengths(a.hvsc))
    elif a.cmd == "get":
        do_get(dev, a.n - 1, a.out)
    elif a.cmd == "backup":
        do_backup(dev, a.dir)
    elif a.cmd == "delete":
        if dev.ask(DELETE, bytes([(a.n - 1) & 0xFF, (a.n - 1) >> 8]))[0]:
            raise SystemExit("delete failed")
        print(f"  song {a.n} deleted")
    elif a.cmd == "play":
        if dev.ask(PLAY, bytes([(a.n - 1) & 0xFF, (a.n - 1) >> 8, a.subsong & 0xFF]))[0]:
            raise SystemExit("the FM-1 could not play it")
    elif a.cmd == "compact":
        do_compact(dev, Songlengths(a.hvsc))
    elif a.cmd == "bt":
        r = dev.ask(BT, bytes([a.row - 1 if a.row else 0x7F]))[0]
        if r:
            raise SystemExit("no such row on the Bluetooth screen" if a.row else "this firmware cannot disconnect over USB")
        print(f"  connecting to row {a.row}" if a.row else "  disconnecting")
    elif a.cmd == "usb":
        if dev.ask(USB, bytes([a.mode]))[0]:
            raise SystemExit("the FM-1 refused the setting")
        print("  USB audio:", "the mix and the voices (5 channels)" if a.mode else "the mix (2 channels)", "- the FM-1 reconnects")
    elif a.cmd == "rx":
        names = rx_params()
        if a.param == "reset":
            param = 255
        elif a.param.upper() in names:
            param = names[a.param.upper()]
        else:
            raise SystemExit("rx: one of reset, " + ", ".join(n.lower() for n in names))
        if dev.ask(RX, bytes([param, a.voice]) + struct.pack("<i", a.value))[0]:
            raise SystemExit("the FM-1 refused the event")
    elif a.cmd == "output":
        if dev.ask(OUTPUT, bytes([a.mode]))[0]:
            raise SystemExit("the FM-1 refused the output")
    elif a.cmd == "stats":
        dev.ask(STATS)                                      # restart the window
        for _ in range(a.seconds):
            time.sleep(1.0)
            r = dev.ask(STATS)
            mean, peak = r[0] | r[1] << 8, r[2] | r[3] << 8
            xruns, frames = struct.unpack("<I", r[4:8])[0], struct.unpack("<I", r[12:16])[0]
            print(f"  load {mean / 10:5.1f} % mean, {peak / 10:5.1f} % peak   output {['SID', 'ASID', 'BOTH', 'SID+CLK'][r[8]] if r[8] < 4 else r[8]}  "
                  f"{'playing' if r[9] else 'stopped'}  {r[11]} SID  frame {frames}  xruns {xruns}")
            if len(r) >= 37:                                # USB audio, firmware with it
                pk, un, ov, mi, st = struct.unpack("<5I", r[17:37])
                print(f"        USB audio {'streaming' if r[16] else 'idle':9s}  packets {pk}  underruns {un}  "
                      f"overruns {ov}  missed {mi}  stalls {st}")
            if len(r) >= 51:                                # the MASTER pot
                lo, hi, jumps, reads, gain = r[37] | r[38] << 8, r[39] | r[40] << 8, *struct.unpack("<2I", r[41:49]), r[49] | r[50] << 8
                print(f"        MASTER  reading {lo}..{hi} of 1023  jumps {jumps} of {reads} reads  gain {gain} of 4096")
            if len(r) >= 55:                                # the clock and the deck
                vin = r[54] - 256 if r[54] > 127 else r[54]
                print(f"        clock {'NTSC' if r[51] else 'PAL'}  tempo {r[53]} %  pitch {vin / 10:+.1f} %")
            if len(r) >= 57 and (r[55] or r[56]):           # the supplies set at boot
                print(f"        supplies VDC14 {1.25 + 0.05 * r[55]:.2f} V (level {r[55]})  SYSVDD {0.93 + 0.03 * r[56]:.2f} V (level {r[56]})"
                      f"  1.4 V rail on the {'DC-DC' if r[52] & 2 else 'LDO'}"
                      + ("  stock start-up" + (f" (read back wrong: {r[52] >> 2})" if r[52] >> 2 else "") if r[52] & 1 else ""))
            if len(r) >= 58:                                # the system clock, after M-VAVE's boot loader
                print(f"        clock   360 MHz{' (raised from 320: V16 boot loader)' if r[57] else ''}")
            if len(r) >= 65 and r[58]:
                err = struct.unpack("<i", bytes(r[59:63]))[0] / 1000
                print(f"        following a clock: {err:+.1f} ms off it, speed {(r[63] | r[64] << 8) / 40.96:.1f} %")
            if len(r) >= 83 and (r[65] or r[66]):
                states = ["off", "scanning", "found", "none", "connecting", "connected", "setting up", "streaming",
                          "refused", "no last", "failed", "ready"]
                name = bytes(r[67:83]).split(b"\0")[0].decode("ascii", "replace")
                print(f"        Bluetooth: {'streaming to a speaker' if r[65] else 'not streaming'}  state "
                      f"{states[r[66]] if r[66] < len(states) else r[66]}  first speaker {name or '-'}")
            if len(r) >= 95:                                # the second core
                why = ["", "misread", "late", "barred", "fault", "silent"] + [""] * 249 + ["not in this build"]
                jobs, inline = struct.unpack("<2I", bytes(r[85:93]))
                state = "on" if r[83] else f"off ({why[r[84]] if r[84] < len(why) else r[84]})" if r[84] else "off"
                print(f"        second core {state}  jobs {jobs}  SBC frames on the first core {inline}  "
                      f"stack {r[93] | r[94] << 8} B")
            if len(r) >= 164:
                vc, vf, vn = struct.unpack("<3I", bytes(r[152:164]))
                print(f"        vectors the second core's start changed {vc}  paused between jobs {vf}"
                      + (f" ({vn} did not stop)" if vn else ""))
            if len(r) >= 180:
                mr, rq, cp, rj = struct.unpack("<4I", bytes(r[164:180]))
                print(f"        mailbox  request {rq}  complete {cp}  rejected {rj}  last refused {mr}")
            if len(r) >= 192:
                n, wt, pt = struct.unpack("<3I", bytes(r[180:192]))
                if n:
                    print(f"        first core per job: waiting {wt / n / 24:.1f} us  pausing {pt / n / 24:.1f} us  ({n} jobs)")
            if len(r) >= 224 and r[83]:
                print(f"        longest second-core job {struct.unpack('<I', bytes(r[220:224]))[0]} us"
                      "  (the limit 20000 us)")
            if len(r) >= 212:
                p = struct.unpack("<5I", bytes(r[192:212]))
                if p[4]:
                    budget = 512 / 44100 * 1e6 / 100      # us per point of a half (render_block's budget)
                    parts = [p[k] / p[4] / 24 / budget for k in range(4)]
                    print(f"        render parts (points): SID {parts[0]:.1f}  MASTER {parts[1]:.1f}  feed {parts[2]:.2f}  "
                          f"clear {parts[3]:.2f}  ({p[4]} halves)")
            if len(r) >= 220 and (r[212] or r[213]):        # the MIDI clock out
                print(f"        MIDI clock out: {'on' if r[212] else 'off'}  tempo {(r[214] | r[215] << 8) / 10:.1f} BPM found  "
                      f"{struct.unpack('<I', bytes(r[216:220]))[0]} pulses since its Start")
            if len(r) >= 152 and r[95]:                     # the last crash, kept over the restart
                w = struct.unpack("<14I", bytes(r[96:152]))
                print(f"        last crash  #{w[0]}  vector {w[1]}  pc {w[2]:08x}  rets {w[3]:08x}  emu {w[4]:08x}  "
                      f"dbg {w[5]:08x}  sp {w[6]:08x}  at {w[7] / 1000:.1f} s  branches "
                      + " ".join(f"{x:08x}" for x in w[8:12]) + f"  second core faults {w[12]} (pc {w[13]:08x})")
    elif a.cmd == "wipe":
        if dev.ask(WIPE, b"WIPE", timeout=60.0)[0]:
            raise SystemExit("wipe failed")
        print("  the pool is empty")


def rx_params():
    """The remix parameters by name (tempo, vinyl, lfo_rate ...), read from firmware/src/app/engine.h's
    RX_P_* enum so the two cannot drift apart."""
    import re
    src = (Path(__file__).resolve().parent.parent / "firmware/src/app/engine.h").read_text()
    body = src[src.index("enum { RX_P_"):]
    body = body[:body.index("};")]
    body = re.sub(r"/\*.*?\*/", "", body, flags=re.S)
    return {n[5:]: i for i, n in enumerate(re.findall(r"RX_P_[A-Z_0-9]+", body))}


if __name__ == "__main__":
    main()
