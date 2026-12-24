# The full test

`tools/full_test.py` tests SiDJ end to end: the host tests, then an FM-1 over USB. It takes about
30 minutes. The release dry run (`tools/release.sh X.Y.Z --dry-run`) offers to run it on the
package it built.

```
.venv/bin/python3 tools/full_test.py                          # everything
.venv/bin/python3 tools/full_test.py --install build/sidj.fwsc
.venv/bin/python3 tools/full_test.py --only remix,usb         # some sections (--list names them)
.venv/bin/python3 tools/full_test.py --no-host --no-bt --soak 0 --quick
```

It needs the FM-1 on a USB data cable, the HVSC in ~/Music/C64Music (or `--hvsc`), and ffmpeg for
USB audio. For the Bluetooth part, the speaker is on and is the Bluetooth screen's first row (or
`--speaker N`). The report goes to build/full-test/TIME/report.md, with results.json beside it.
It exits with 1 if a check failed.

Every tune plays for a few seconds from its start, never whole. It plays its start song, or its
longest subsong if the start song is under 20 seconds. manifest.json records what ran: the
firmware, the commit, and each tune's HVSC path, MD5, subsong, length and CIA speed. A later run
then plays the same data, and its report compares the loads with the previous run.

Performance is guarded too. Every case it measures (each tune, each tempo and fader setting, the
streaming cases) has its mean and peak load checked: a peak of 95 % or more fails, and so does a
case more than 2 points (mean) or 4 points (peak) above the baseline in
tests/data/full-test-load.json. The first run stores the baseline; after an intended change,
`--load-update` stores a new one. Any xrun (a missed audio deadline) fails as well.

The FM-1 is left as it was found: the songs are backed up first (into the report's folder), the
tunes the test adds are deleted again, and the output, USB mode, remix and speaker are put back.

## What it covers

| Section | Checks |
|---|---|
| host | tests/run_tests.sh: unit tests, the scenarios on one core and two, the sanitizers, the site |
| golden | the corpus (tests/data/full-test-corpus.txt plus the test tunes, about 140) through the host app, 8 s each, on one core and two: the same audio both ways, and the same as the stored hashes in tests/data/full-test-golden.json (`--golden-update` stores new ones after an intended change). On SID+CLK, the tempo found at the load and the clock's beats: the same on two cores (where a load runs the tune a second ahead) as on one, and the same as stored |
| device | identity and version, the songs backed up, the crash record and the second core at the start |
| store | the test tunes added and fetched back byte for byte; a 2SID RSID and a 3SID (PSID v4) tune refused |
| formats | every test tune plays without xruns, with its load: PSID and RSID, PAL and NTSC, 6581 and 8580, VBI and CIA timing at 0.4x, 2x, 3x, 4x, 4.9x, 8x, 9.6x, 11x, 12x, 16x, 18x, 36x, 38x and 72x (the fastest in the HVSC), a PSID with its own IRQ, samples, a tune that reads the SID back, a subsong; a BASIC RSID refused |
| deck | tempo 25 to 150 % and the fader -8 to +8 % on a heavy PSID and a heavy RSID; the RSID's deck works only with two cores |
| remix | every remix CC compared exactly with the registers the FM-1 sends over ASID (pulse width, ADSR, octave, fine, the four waveforms, sync, ring, mute, solo, filter routing, cutoff in both modes, resonance, LP/BP/HP, several at once); the LFOs on pitch, pulse width and cutoff; a held note; CC 108 |
| outputs | SID (audio, no ASID), ASID (ASID, silent), both, SID+CLK (a clock at the tune's tempo, following the tempo and the fader, again on the same song); the tempo the FM-1 finds for each test tune equals the host app's; an RSID sends no ASID |
| transport | MIDI Stop, Continue and Start |
| clockin | the tune follows a 125 BPM clock (SID+CLK) and lets go when it stops |
| usb | USB audio recorded as the mix (2 channels) and as the voices (5), with the tempo held to 100 % in 5CH |
| bt | streaming starts, USB audio is silent meanwhile, the tempo cap, the heavy tunes plain and remixed at 150 % without xruns, a disconnect over USB, USB audio back |
| twosid | two 2SID PSIDs (two cores): both SIDs in the mix on USB (each heard alone, both muted silent), each SID remixed at 150 % (CC 109 picks it) without xruns, ASID output plays them on the emulated SIDs, USB:5CH gives the mix and no voices, streaming plain and remixed; on one core they are refused |
| soak | the heaviest case (Platform Hopping remixed at 150 %, streaming) for `--soak` minutes (5) without xruns |
| end | no new crash, the second core still on, the FM-1 put back (the pool compacted and checked against the backup if the test left it fuller) |

PSID and RSID v3/v4 files in the HVSC all ask for a second SID, so those versions are checked as
2SID PSIDs that play, a 2SID RSID and a 3SID tune refused. The remix checks play the tune twice without a remix first: if its registers do not repeat
exactly, only the LFO checks run.
