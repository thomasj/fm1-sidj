#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-only
# SiDJ host tests: the SID engine against reSID 0.16, the 6510, the SID file parser, the
# C64 environment, the remix, the ASID sink, the storage, and the whole app in the simulator
# (tests/scenarios/*.in, output in build/scenarios/). HVSC at $HVSC (default ~/Music/C64Music)
# gives the scenarios real tunes; without it they play the tune c64_test writes.
# $FM1_OFFICIAL, M-VAVE's FM-1.fwsc, adds the update entry's way back to the official firmware.
# $FM1_STOCK, M-VAVE's V15 and V16 packages (space-separated), adds them to the rescue tool's test.
set -e
cd "$(dirname "$0")/.."
CC="${CC:-cc}"                              # the C builds here fail on any warning (-Werror), the emulator's too
HVSC="${HVSC:-$HOME/Music/C64Music}"
mkdir -p build/host build/scenarios
echo "== sid_ref_test"
make -s test
echo "== stems_test (the voices as stems: each its voice alone, the three add up to the output)"
$CC -O2 -Wall -Werror -Wextra -std=c11 -Isid -o build/host/stems_test tests/stems_test.c sid/sid.c sid/sid_tables.c -lm
build/host/stems_test
echo "== cpu_test (the 6510 core against the 6502 functional test)"
$CC -O2 -Wall -Werror -Wextra -std=c11 -o build/host/cpu_test tests/cpu_test.c firmware/src/c64/cpu6502.c
build/host/cpu_test
echo "== sidfile_test"
$CC -O2 -Wall -Werror -Wextra -std=c11 -o build/host/sidfile_test tests/sidfile_test.c firmware/src/c64/sidfile.c
build/host/sidfile_test
echo "== c64_test (interrupts, timers, banking, the KERNAL replacement)"
$CC -O2 -Wall -Werror -Wextra -std=c11 -o build/host/c64_test tests/c64_test.c firmware/src/c64/c64.c firmware/src/c64/cpu6502.c firmware/src/c64/sidfile.c
build/host/c64_test
echo "== beat_test (the tune's beat for the MIDI clock: grids found, folded, refused)"
$CC -O2 -Wall -Werror -Wextra -std=c11 -o build/host/beat_test tests/beat_test.c firmware/src/app/beat.c
build/host/beat_test
echo "== remix_test"
$CC -O2 -Wall -Werror -Wextra -std=c11 -o build/host/remix_test tests/remix_test.c firmware/src/app/remix.c
build/host/remix_test
echo "== asid_test (the ASID sink against the protocol's message layout)"
$CC -O2 -Wall -Werror -Wextra -std=c11 -o build/host/asid_test tests/asid_test.c firmware/src/app/asid.c
build/host/asid_test
echo "== enc_test (the encoder decoder: one click, one step, slow or fast)"
$CC -O2 -Wall -Werror -Wextra -std=c11 -o build/host/enc_test tests/enc_test.c
build/host/enc_test
echo "== bt_sbc_same_test (the Bluetooth stream from the mono mix: joint stereo's frames, byte for byte)"
if [ -f build/gen/fm1-base/bt/br/bt_sbc.c ]; then
    $CC -O2 -Wall -Werror -std=c11 -Ibuild/gen -Ibuild/gen/fm1-base/bt/br -o build/host/bt_sbc_same_test tests/bt_sbc_same_test.c
    build/host/bt_sbc_same_test
    echo "== bt_keep_lock_test (the first core gives up waiting for a stalled second core's frame lock)"
    $CC -O2 -Wall -Werror -Wno-unused-function -std=c11 -o build/host/bt_keep_lock_test tests/bt_keep_lock_test.c
    build/host/bt_keep_lock_test
else
    echo "  skip (run ./build.sh first: it makes the patched fm1-base in build/gen)"
fi
echo "== storage_test"
$CC -O1 -w -Ifirmware/src -o build/host/storage_test tests/storage_test.c
build/host/storage_test
$CC -O1 -Wall -Werror -Wextra -Wno-unused-function -std=c11 -o build/host/songs_test tests/songs_test.c
build/host/songs_test
echo "== host scenarios"
host/build_host.sh
SID1="$HVSC/MUSICIANS/H/Hubbard_Rob/Commando.sid"
SID2="$HVSC/MUSICIANS/G/Galway_Martin/Wizball.sid"
SID3="$HVSC/MUSICIANS/J/JVD/Double_2SID.sid"
SID4="$HVSC/MUSICIANS/G/Galway_Martin/Arkanoid.sid"   # an RSID
SID5="$HVSC/MUSICIANS/D/Data/Banditti_2SID.sid"       # a 2SID RSID (refused)
SID6="$HVSC/MUSICIANS/A/Acrouzet/Astrolabe_Mono_3SID.sid"
if [ ! -f "$SID1" ]; then SID1=build/host/synth.sid; SID2=build/host/synth.sid; SID3=build/host/synth.sid; SID4=build/host/synth.sid; SID5=build/host/synth.sid; SID6=build/host/synth.sid; echo "  (no HVSC: playing the test tune)"; fi
# a song as the computer sends it compressed: the head plain, the rest raw deflate (store_space.in)
python3 -c "
import sys, zlib
d = open(sys.argv[1], 'rb').read(); c = zlib.compressobj(9, zlib.DEFLATED, -15)
open('build/host/song1.z', 'wb').write(d[:0x7E] + c.compress(d[0x7E:]) + c.flush())" "$SID1"
SID1SIZE=$(wc -c < "$SID1" | tr -d ' ')
# a made-up 2SID PSID that first reads a SID back 3 s in, after the load's look ahead (2sid_edges.in)
python3 -c "
d = bytearray(0xbc); d[0:4] = b'PSID'; d[5] = 3; d[7] = 0x7c; d[8] = d[0xa] = d[0xc] = 0x10; d[0xd] = 0x20
d[0xf] = d[0x11] = 1; d[0x7a] = 0x50; d[0x16:0x1f] = b'Late Read'; d[0x36:0x3f] = b'Zed Zzzzz'   # (last in the list)
d[0x7c:0x7c + 21] = bytes([0xa9,0x0f,0x8d,0x18,0xd4,0xa9,0x20,0x8d,0x01,0xd4,0xa9,0xf0,0x8d,0x06,0xd4,0xa9,0x41,0x8d,0x04,0xd4,0x60])
d[0x9c:0x9c + 15] = bytes([0xe6,0xfb,0xa5,0xfb,0x8d,0x02,0xd4,0xc9,0x96,0xd0,0x03,0xad,0x1b,0xd4,0x60])
open('build/host/lateread_2sid.sid', 'wb').write(d)"
SID7=build/host/lateread_2sid.sid
# and a made-up one-SID PSID whose play routine writes without end (2sid_edges.in: ASID switched on mid-half)
python3 -c "
d = bytearray(0xbc); d[0:4] = b'PSID'; d[5] = 3; d[7] = 0x7c; d[8] = d[0xa] = d[0xc] = 0x10; d[0xd] = 0x20
d[0xf] = d[0x11] = 1; d[0x16:0x1b] = b'Dense'; d[0x36:0x3f] = b'Zed Tests'
d[0x7c:0x7c + 21] = bytes([0xa9,0x0f,0x8d,0x18,0xd4,0xa9,0x20,0x8d,0x01,0xd4,0xa9,0xf0,0x8d,0x06,0xd4,0xa9,0x41,0x8d,0x04,0xd4,0x60])
d[0x9c:0x9c + 10] = bytes([0xe6,0xfb,0xa5,0xfb,0x8d,0x02,0xd4,0x4c,0x20,0x10])
open('build/host/dense.sid', 'wb').write(d)"
SID8=build/host/dense.sid
# and one whose play routine writes voice 1's sustain and release only every 16th call (queue_lfo.in: a write still
# queued at a pause)
python3 -c "
d = bytearray(0xbc); d[0:4] = b'PSID'; d[5] = 3; d[7] = 0x7c; d[8] = d[0xa] = d[0xc] = 0x10; d[0xd] = 0x20
d[0xf] = d[0x11] = 1; d[0x16:0x1c] = b'Sparse'; d[0x36:0x3f] = b'Zed Tests'
d[0x7c:0x7c + 21] = bytes([0xa9,0x0f,0x8d,0x18,0xd4,0xa9,0x20,0x8d,0x01,0xd4,0xa9,0xf0,0x8d,0x06,0xd4,0xa9,0x41,0x8d,0x04,0xd4,0x60])
d[0x9c:0x9c + 14] = bytes([0xe6,0xfb,0xa5,0xfb,0x29,0x0f,0xd0,0x05,0xa9,0xf0,0x8d,0x06,0xd4,0x60])
open('build/host/sparse.sid', 'wb').write(d)"
SID9=build/host/sparse.sid
for s in tests/scenarios/*.in; do
    out="build/scenarios/$(basename "$s" .in).sidj"
    sed -e "s#@SID1@#$SID1#g" -e "s#@SID2@#$SID2#g" -e "s#@SID3@#$SID3#g" -e "s#@SID4@#$SID4#g" -e "s#@SID5@#$SID5#g" -e "s#@SID6@#$SID6#g" -e "s#@SID7@#$SID7#g" -e "s#@SID8@#$SID8#g" -e "s#@SID9@#$SID9#g" -e "s#@SID1SIZE@#$SID1SIZE#g" "$s" > "$out"
    echo "-- $s"
    build/host/sidj_host "$out" build/scenarios
done
# the same scenarios under AddressSanitizer and UndefinedBehaviorSanitizer: an out-of-bounds write
# in the UI or the engine lands in the C64's RAM on the FM-1 (the scopes' correlation once did)
echo "== host scenarios, sanitized"
if $CC -O1 -g -fsanitize=address,undefined -fno-omit-frame-pointer -std=c99 -w -DSIDJ_HOST -DSIDJ_VERSION='"san"' -Ifirmware/src -Isid -Ibuild/gen \
       -o build/host/sidj_host_san host/sidj_host.c sid/sid.c sid/sid_tables.c firmware/src/app/engine.c \
       firmware/src/app/remix.c firmware/src/app/asid.c firmware/src/c64/cpu6502.c firmware/src/c64/c64.c \
       firmware/src/c64/sidfile.c -lm 2>/dev/null; then
    san=0
    for out in build/scenarios/*.sidj; do
        if build/host/sidj_host_san "$out" build/scenarios 2>&1 | grep -E "ERROR: AddressSanitizer|runtime error"; then
            echo "  sanitizer: $out"; san=1
        fi
    done
    [ $san = 0 ] && echo "sanitized scenarios clean" || { echo "SANITIZER FAIL"; exit 1; }
else
    echo "  (no sanitizers with $CC: skipped)"
fi
# the two-core pipeline (engine.c eng_half: the chips a half behind the C64), run in place here: the scenarios hold,
# and a tune's playback is the same audio as on one core, byte for byte
echo "== host scenarios, the two-core pipeline"
for out in build/scenarios/*.sidj; do
    SIDJ_PIPE=1 build/host/sidj_host "$out" build/scenarios > build/host/pipe.log 2>&1 || { cat build/host/pipe.log; echo "PIPELINE FAIL: $out"; exit 1; }
done
for t in "$SID1" "$SID4"; do
    for p in 0 1; do
        printf 'sid %s 300\nwait 100\ntap PLAY\nwav pipe%s.wav\nwait 8000\n' "$t" $p > build/host/pipe$p.sidj
        SIDJ_PIPE=$p build/host/sidj_host build/host/pipe$p.sidj build/host > build/host/pipe.log 2>&1
    done
    grep -q "^host: [1-9][0-9]* halves through the pipeline" build/host/pipe.log || { echo "PIPELINE FAIL: not taken for $t"; exit 1; }
    cmp -s build/host/pipe0.wav build/host/pipe1.wav || { echo "PIPELINE FAIL: other audio for $t"; exit 1; }
done
# SID+CLK: a load on two cores runs the tune a second ahead (its chip reads) and starts it again: the tempo found and
# the clock's beats are the same as on one core, which does not look ahead
CLK2="$HVSC/MUSICIANS/A/Acrouzet/Pine_Tree_Runway.sid"   # (a CIA tune, 3 calls a frame)
[ -f "$CLK2" ] || CLK2="$SID1"
for t in "$SID1" "$CLK2"; do
    for p in 0 1; do
        printf 'sid %s\nturn K2 3\nwait 300\ntap PLAY\nwav clk%s.wav\nwait 8000\nclicks clk%s.beats\nexpect clk_bpm >-1\n' "$t" $p $p > build/host/clk$p.sidj
        SIDJ_PIPE=$p build/host/sidj_host build/host/clk$p.sidj build/host | grep -o "clk_bpm [0-9]*" > build/host/clk$p.bpm
    done
    grep -q "clk_bpm [1-9]" build/host/clk0.bpm && [ -s build/host/clk0.beats ] || { echo "PIPELINE FAIL: no tempo found for $t"; exit 1; }
    cmp -s build/host/clk0.bpm build/host/clk1.bpm && cmp -s build/host/clk0.beats build/host/clk1.beats ||
        { echo "PIPELINE FAIL: another tempo or beats on two cores for $t: $(cat build/host/clk0.bpm) / $(cat build/host/clk1.bpm)"; exit 1; }
done
echo "pipeline: scenarios hold, the same audio as one core, the same tempo and beats"
echo "== mute_click (a voice muted and back fades: no jump in the sound)"
python3 tests/mute_click.py || exit 1
# random remixing, the same for a seed every run: each chip as its remix wants it, and the same remix on one core, on
# two and with each burst of CCs spread (tests/fuzz_remix.py; a longer search: --seeds 500 --start 1000)
echo "== fuzz_remix (CCs, bursts, SID switches, pauses: the chips and the remix agree)"
python3 tests/fuzz_remix.py > build/host/fuzz.log 2>&1 || { grep -v "^  ok" build/host/fuzz.log; echo "FUZZ FAIL"; exit 1; }
tail -1 build/host/fuzz.log
if [ -d "$HVSC/MUSICIANS" ]; then
    echo "== hvsc_play (a few tunes through the host player, no faults)"
    make -s sidplay
    for t in "H/Hubbard_Rob/Monty_on_the_Run.sid" "T/Tel_Jeroen/Cybernoid_II.sid" "E/Emotional_Mozes/Gods_Gift.sid" "J/JVD/Double_2SID.sid" "B/Bogas_Ed/Ducks_Ahoy.sid"; do
        [ -f "$HVSC/MUSICIANS/$t" ] && build/host/sidplay "$HVSC/MUSICIANS/$t" -t 5 -q | tail -2 | head -1
    done
fi
# the browser emulator: built and run headless (needs Emscripten and node)
if command -v emcc >/dev/null && command -v node >/dev/null; then
    echo "== emu_test (the browser emulator, headless in node)"
    web/emu/build.sh > build/host/emu-build.log 2>&1 || { cat build/host/emu-build.log; echo "web/emu/build.sh failed"; exit 1; }
    node tests/emu_test.mjs "$SID1"
    echo "== site_test (the site's song module against the device's song store, in the emulator)"
    node tests/site_test.mjs "$SID1" "$SID2" "$HVSC"
else
    echo "  skip emu_test (needs emcc and node)"
fi
# the update path, against the firmware package (Felucca's tests; needs ./build.sh first)
PY="${PYTHON:-python3}"
[ -x .venv/bin/python3 ] && PY=.venv/bin/python3
if [ -f build/sidj.fwsc ]; then
    echo "== ota_test (the update entry, against build/sidj.fwsc)"
    $CC -O1 -w -o build/host/ota_test tests/ota_test.c && build/host/ota_test build/sidj.fwsc
    if [ -n "$FM1_OFFICIAL" ]; then          # M-VAVE's FM-1.fwsc (V15 or V16; not redistributable, so not in the tree)
        echo "== ota_test (the way back: the official package, $FM1_OFFICIAL)"
        build/host/ota_test "$FM1_OFFICIAL"
    fi
    if [ -f "${AC79_SDK:-$HOME/fw-AC79_AIoT_SDK}/cpu/wl82/tools/uboot.boot" ]; then
        echo "== ldr_test (the update loader: an old app replaced by the package)"
        export AC79_SDK="${AC79_SDK:-$HOME/fw-AC79_AIoT_SDK}"
        head -c 100000 build/sidj.bin > build/host/old_app.bin
        "$PY" tools/fm1pkg_make.py build/host/old_app.bin build/loader/ota.bin build/host/old.fwsc >/dev/null
        $CC -O1 -w -o build/host/ldr_test tests/ldr_test.c && build/host/ldr_test build/host/old.fwsc build/sidj.fwsc
    else
        echo "  skip ldr_test (needs the AC79 SDK, as the build)"
    fi
    echo "== install_test (the command-line installer against a simulated FM-1)"
    "$PY" tests/install_test.py
else
    echo "  skip update-path tests (no build/sidj.fwsc: run ./build.sh)"
fi
python3 tests/inflate_test.py                 # the song unpacker against zlib
"$PY" tests/rescue_test.py                   # the rescue tool; $FM1_STOCK: M-VAVE's V15 and V16 too
echo "all tests passed"
