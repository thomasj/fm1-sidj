#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Muting makes no click: made-up tunes (nothing sounding; a held low triangle, plain and filtered) on both chips, on
one core and two, with voice 1 muted and back (REC) again and again. No jump from one sample to the next may be much
above the note's own. A real tune's drums hide a click from such a check; these do not.

  tests/mute_click.py [HOST_APP]         (default build/host/sidj_host)
"""
import os
import subprocess
import sys
import tempfile
import wave
from concurrent.futures import ThreadPoolExecutor

APP = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "build/host/sidj_host")
LIMIT = 0.004                               # of full scale (the note's own: 0.0014; a click was 0.006 to 0.2)
NOTE = [(0, 0x40), (1, 4), (5, 0), (6, 0xF0), (4, 0x11)]
TUNES = {"silence": [(24, 0x0F)], "triangle": [(24, 0x0F)] + NOTE,
         "filtered": [(22, 0x30), (23, 0xF1), (24, 0x1F)] + NOTE}


def psid(regs, m8580):
    code = [b for r, v in regs for b in (0xA9, v, 0x8D, r, 0xD4)] + [0x60, 0x60]   # init; play: RTS
    play = 0x1000 + len(code) - 1
    h = bytearray(0x7C)
    h[0:4], h[5], h[7], h[8], h[10], h[12], h[13], h[15], h[17] = b"PSID", 2, 0x7C, 0x10, 0x10, play >> 8, play & 255, 1, 1
    h[0x16:0x1A], h[0x77] = b"MUTE", 0x24 if m8580 else 0x14
    return bytes(h) + bytes([0, 0x10] + code)


def jump(path):
    with wave.open(path) as w:
        n, step, b = w.getsampwidth(), w.getsampwidth() * w.getnchannels(), w.readframes(w.getnframes())
    a = [int.from_bytes(b[i:i + n], "little", signed=True) / (1 << (8 * n - 1)) for i in range(0, len(b), step)]
    return max(abs(y - x) for x, y in zip(a, a[1:])), len(a)


def run(case):
    name, m8580, pipe = case
    with tempfile.TemporaryDirectory() as d:
        with open(d + "/t.sid", "wb") as f:
            f.write(psid(TUNES[name], m8580))
        with open(d + "/s", "w") as f:
            f.write(f"sid {d}/t.sid 3000\nwait 200\ntap PLAY\nwait 1500\nwav m.wav\nwait 200\n"
                    + "".join(f"tap REC\nwait {w}\n" for w in (237, 241, 90, 253, 119, 247, 30, 239)) + "wavstop\n")
        r = subprocess.run([APP, d + "/s", d], capture_output=True, text=True, env={**os.environ, "SIDJ_PIPE": pipe})
        if r.returncode:
            return case, None, 0
        return (case, *jump(d + "/m.wav"))


bad = 0
with ThreadPoolExecutor(4) as ex:
    for (name, m, pipe), j, n in ex.map(run, [(t, m, p) for t in TUNES for m in (0, 1) for p in "01"]):
        ok = j is not None and j < LIMIT and n > 60000
        bad += not ok
        print(f"  {'ok  ' if ok else 'FAIL'} mute, {name}, {'8580' if m else '6581'}, {int(pipe) + 1} core{'s' if pipe == '1' else ''}: "
              + (f"biggest jump {j:.4f}" if j is not None else "the host app failed"))
print("mute_click " + ("FAIL" if bad else "PASS"))
sys.exit(bad > 0)
