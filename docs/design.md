# SiDJ design

What the firmware is, what it is built from, how it works, and the decisions taken along the
way. No code here comes from the device's vendor (the Bluetooth radio's start-up values, data, come from the firmware M-VAVE publishes under Apache-2.0) and nothing from anyone's employer. The user manual
is the README; the FM-1 itself is described in [platform.md](platform.md), and the choice of
SID engine in [engine-choice.md](engine-choice.md).

## Goal

The FM-1 as a SID file player. A .sid file (PSID or RSID, versions 1 to 4, as in the High
Voltage SID Collection) is loaded into an emulated C64's memory, its init and play routines
run on an emulated 6510, and every write the tune makes to the SID is sent, with its cycle,
to an *output*:

| Output | Transport |
| --- | --- |
| emulated SID (a fixed-point port of reSID 0.16) | the FM-1's audio jack, and USB audio to a computer: the mix, or the mix and each voice |
| ASID (SysEx, one message per chip and frame) | USB-MIDI to real SID hardware (a SidStation, a TherapSID, a TeensyROM, a USBSID-Pico) through a MIDI host |
| both at once | the emulation for monitoring, ASID to the real chip |
| SID+CLK: the emulated SID and a MIDI clock | the audio jack and USB audio as above, and a MIDI clock in time with the tune on USB-MIDI |

On the way to the output the writes pass through the *remix*: the panel's overrides of pitch,
waveform, envelope, pulse width and filter ([README, Remix](../README.md#remix)).

## What it is built from

| Piece | Origin | Licence |
| --- | --- | --- |
| Platform: linker script, crt0, HAL headers, lcd, gfx, libc, usb (device), midi_uart, storage, ota, the update loader, the package tools and the installer | [Felucca](https://github.com/hugelton/Felucca) by way of [X0X](https://github.com/charlesvestal/fm1-x0x) | GPL-3.0-only |
| Boot, ISRs, main loop, panel map, the `plat.h` boundary, the host simulator and the browser emulator pattern | after X0X | GPL-3.0-only |
| SID engine `sid/` (reSID 0.16 in fixed-point C, bit-exact test against the original) | written for the FM-1 | GPL-2.0-or-later |
| Everything else: the 6510, the C64, the SID file loader, the player, the remix, ASID, the song store, the UI | written for SiDJ | GPL-3.0-only |

[LICENSING.md](../LICENSING.md) has the file-by-file list.

## The player environment

A SID player has to cope with anything in HVSC, so the C64 is more than a routine called once
per frame:

- **Interrupts in the 6510 core**: IRQ and NMI lines, the I flag, the vectors at $FFFA /
  $FFFE. RSID tunes return from init and live in their own interrupt handlers; PSID tunes
  are called by the player, but many install an IRQ handler of their own anyway.
- **Memory banking**: $00 / $01 and the KERNAL / BASIC / I/O / character ROM windows, so
  that a tune's writes to $D400 reach the SID only when I/O is banked in, and reads of the
  ROM areas return something sensible.
- **A minimal KERNAL replacement**, written for this project (no ROM images): reset and
  interrupt vectors, an IRQ entry that saves the registers and jumps through $0314, an NMI
  entry that returns, the default $0314 / $0318 handlers that acknowledge the CIA and VIC
  and RTI, and the few zero-page and vector defaults tunes rely on. Any other KERNAL address
  reads as RTS, so a tune that calls a KERNAL routine gets a harmless return. BASIC tunes are
  refused.
- **CIA 1 and 2 timers and the VIC raster interrupt**: a CIA-speed PSID tune is called at the
  timer's rate (the KERNAL's default of about 60 Hz unless init changes it, multi-speed tunes
  up to at least 38x), a raster tune at the frame rate; RSID tunes get both as real
  interrupts. The VIC's bad lines stall the CPU.
- **Cycle placement**: an I/O access happens at its own cycle in the instruction, so a timer
  read is what a real CIA shows then; an NMI that arrives in an instruction's last cycle, or
  from a store to CIA 2, waits one more instruction, as on the 6510; RTS and RTI make their
  dummy read, and CIA 2's serial register keeps what was written. NMI sample players depend on
  all of it (an RTI kept at $DD0C acknowledges the CIA by reading $DD0D).
- **PAL and NTSC**: 985248 Hz and 19656 cycles per frame, or 1022727 Hz and 17095. The
  SID's sampling follows the clock. The file's flags choose.
- **One SID, or two in a PSID**: a 2SID PSID plays on two cores; a 2SID RSID and a 3SID tune
  are refused when added and when played. Measured on the FM-1 (October 2026, one core), the
  6510 and the C64 cost about 25 % of the audio budget and each emulated SID about 28 %: one SID
  ran at about 53 %, two at 81 to 93 % with peaks over 100 %, three overloaded it. With the chips
  on the second core (December 2026) and a PSID's idle loop skipped (its 6510 about 7 %), 15
  random 2SID PSIDs ran at 49 to 71 % with no xruns; two chips take the second core about 8.3 ms
  of a half's 11.6. A 2SID RSID (its own sample playback, often) reached 113 %, so it stays out.
  A 2SID tune needs the second core and is refused without it, and also when it reads a chip back
  (that keeps the engine on one core); it is not sent over ASID (ASID keeps one core too) and has
  no USB voices. Should the second core stop mid-song, SID 2 goes silent. The two chips are mixed
  to mono, each at half, as USB audio and the speaker carry one channel. Each SID has its own
  remix (`rxs[]`); `EDIT` or CC 109 picks the one the controls act on (`eng_rsel`): SID 1, SID 2, or both
  (`ENG_RSEL_BOTH`: the change is made on SID 1, then SID 2's same setting copied from it), and the
  scope rows split in two, SID 2's voices in the second half.
  The C64 core still maps a third SID (the host tools use it for the reference check), but the
  firmware never loads such a file.

The C64 runs continuously in cycle-counted chunks of 2048 cycles rather than being called
once per frame: PSID and RSID tunes share one path, a driver assembled into free RAM calling
play from the interrupt the file asks for. Time passes lazily: the CIAs and the VIC catch up
at the next event, or at an I/O access's own cycle. A PSID tune's driver ends in an idle loop,
marked with a jam opcode so that the CPU core stops there without a test of its own: with no
interrupt to take, the loop's turns up to the next event are counted at once, which gives the
same cycles as stepping them. A PSID tune spends most of its frame there; on the FM-1 its load
fell from about 55 % to about 37 %. RSID tunes keep a plain JMP (a tune may read the driver's
bytes) and run exactly as before, at the same load. The SID writes of 4181 HVSC tunes are
identical with and without it.

## Outputs

A chunk's output is the write log, `(cycle, chip, register, value)` in order, after the remix.

- **Emulated**: each write lands on the emulated SID at its cycle while the samples between
  are rendered, 24-bit stereo out of the I2S buffer.
- **USB audio**: the same samples as a class-compliant UAC1 input, 16-bit at 44.1 kHz,
  resampled to the computer's USB clock so nothing drifts. USB:MIX sends the mix; USB:5CH adds
  the three voices as stems (each voice's share of the filter is kept, so the three add up to
  the mix). It comes at the chip's own level, before MASTER. While a Bluetooth speaker streams it
  is silent: recording on top of streaming took 4 (USB:MIX) to 13 (USB:5CH) points of the budget.
- **ASID** (`firmware/src/app/asid.c`): the writes of a frame packed into one SysEx per chip
  after the ASID protocol (<https://github.com/thomasj/asid-protocol>): masks, MSBs and data
  in ASID register order (the sink can also send 0x50 / 0x51 for a second and third chip,
  unused since SiDJ sends one SID over ASID), 0x32 with the chip's model at load, 0x4C / 0x4D at play /
  pause. Only registers that changed since the receiver last got them are sent; a gate off
  and on within a frame uses the second control slot, and a third value flushes early. The
  frame ends exactly at the raster wrap (the C64 reports the cycle). A resume after a pause
  sends the whole image, since receivers reset at 0x4D. RSID tunes are never sent (they drive
  the whole C64 at their own cycles, often with samples); they play on the emulated SID.
- **Bluetooth speaker** (`firmware/src/app/bt_speaker.c`, initially contributed by chaosz5050):
  the FM-1's own radio with fm1-base's BR/EDR stack, a git submodule (`third_party/fm1-base`).
  After MASTER, each half buffer is encoded as SBC and sent over A2DP. SiDJ's mix is mono, so a
  patch (`third_party/patches/fm1-base-sbc-same.patch`) encodes the stereo stream from one channel,
  at less of the budget. The speaker takes exactly 44,100 frames a second, and the FM-1's audio
  clock runs at 44,117.6, so while it streams the engine renders one frame less in every 2500:
  no resampler is needed. The jack and USB audio are silent meanwhile, and the speed cap is
  100 % unless the chips run on the second core (below), where the frames are also encoded. The
  remembered speakers and their pairing keys are saved after the settings, in the same object.

## The second core

SiDJ uses the chip's second core (`hal/fm1_cpu1.h`), paused between jobs.
It also runs the stock power-up (the 1.4 V rail on the DC-DC, `fm1_supply_stock` in
`hal/fm1_sys.h`): without it, the radio connecting to a speaker made the first core misread its
RAM and crash. It is on by default (`SIDJ_CPU2=0` builds one core). Some FM-1s cannot run the
second core reliably: a failure drops to one core until power-off.

- **The chips a half behind the C64** (`engine.c` `eng_half`): the C64's writes go through a queue
  (1024 entries, each with its chip cycle). For each half buffer, the second core renders the
  chips from what is queued, while the first core runs the C64 on for the next half. The two
  256-frame calls then mix the rendered half. Played alone, a tune gives the same audio, byte for
  byte, as on one core (`tests/run_tests.sh` checks it on the host, where the job runs in place).
- **Where it stays on one core**: a tune that reads a chip back (its oscillator 3 or envelope 3;
  32 of 4,138 tunes, A Mind Is Born among them), ASID output, USB audio's five channels, and
  while paused or loading. A load runs the tune a second ahead silently to see whether it reads
  a chip (its reads show by then), then starts it again, so the second core takes it from its
  first half.
- **Bluetooth**: the SBC frames are encoded by the first core while the second renders the
  chips; the second takes any left after its chips (fm1-base's `bt/br/bt_keep.c`). Both cores
  take a frame under a lock; the first waits for it a short while at most, so a stalled second
  core cannot hang the audio interrupt (the patch in `third_party/patches`, `tests/bt_keep_lock_test.c`).
- **A job's limit**: the first core waits 20 ms for a job at most (a half is 11.6 ms; the longest
  measured, a 2SID tune remixed at 150 %, about 6 ms; `tools/fm1_sid.py stats` shows the longest
  since the last report). A core past it is given up: the half is rendered on the first core and
  the FM-1 stays on one core until power-off.
- **The remix in the queue**: the remix's writes go to the queue's end, after what the C64 wrote
  before them (also across a pause), and the LFOs step per chunk, about 91 samples, as on one core.
- **The limits it lifts** (`engine.c` `two_cores`, read live): an RSID's tempo, fader and LFOs
  (`eng_deck_locked`), and the 100 % cap while streaming (`eng_speed_cap`). Both hold only while
  the chips run on the second core, so a tune that reads a chip back and a second core given up
  keep the one-core limits; the deck goes back within them. While the
  second core renders a half, the first refills the queue's slots it has taken, so the C64 can
  run a whole half ahead even at 150 % (Platform Hopping writes about 1,400 times in two halves
  then).
- **Measured** (December 2026, load on one core → two): Platform Hopping 86 → 47 %, Grand Piano
  81 → 41 %, Wonderland X 81 → 45 %, Commando 37 → 28 %; A Mind Is Born, on one core, 58 → 57 %.
  Streaming to a speaker adds about 2 points (about 6 on one core). At 150 % with the three LFOs
  and the filter swept, streaming: Platform Hopping 75 % (peak 82), Grand Piano 70 % (79),
  Wonderland X 62 % (68), Commando 32 %. On one core, Platform Hopping remixed while streaming at
  100 % already overran (99 %, peak 106).

## The MIDI clock

The full behaviour is in [midi.md](midi.md#midi-clock); the design in short:

- **The beat comes from the tune** (`firmware/src/app/beat.c`): at load the C64 runs ahead
  silently, the player's calls are counted by their bursts of writes, and each voice's note
  starts are noted by call. The grid is the longest row (or swing pair of rows) nearly all note
  starts land on; the beat is four rows or, for a tune in threes, six; halved or doubled into
  70..180 BPM. The tune then starts over, so the clock begins with its first row.
- **Pulses at their cycles**: the engine puts each pulse into the chunk's write log at its tune
  cycle, so it is rendered at the sample it belongs to. TIMER5 sends each byte when that sample
  plays, not when the block is rendered, and USB carries it at its next poll.
- **Kept clocks** (`clkstore.c`): the tempo found, its ratio and offset, or a tempo set by hand,
  per song and subsong by MD5, in a flash object of their own, written at the next quiet moment.
- **Following a clock**: incoming pulses are timestamped as they arrive. The tune's own pulses
  (not sent) are paired with them by number; the tune's speed is the ratio of the two spacings,
  steered by the timing error, so its beats land on the clock's. The incoming spacing is measured
  over a bar against USB's jitter.

## Songs on the device

HVSC files are mostly 2 to 20 KB. The store is a pool of 384 KB with a small index: name, author, released
(the header's own strings), songs, default song, the song lengths per subsong, and the file. The
index and the files are read in place through the XIP window. The pool is append-only with an
in-place delete flag; compacting fetches, wipes and re-sends. The firmware never moves data.

| Flash | Size | What |
| --- | --- | --- |
| 0x93000-0xF2FFF | 384 KB | the songs |
| 0xF3000-0xF4FFF | 8 KB | the kept clocks |
| 0xF5000-0xF6FFF | 8 KB | the panel calibration |
| 0xF7000-0xFBFFF | 20 KB | the update loader's staging |
| 0xFC000-0xFDFFF | 8 KB | the settings |

Up to 1.3 the pool was 0xA0000-0xDBFFF, with the clocks at 0x97000, the calibration at 0xDC000
and the staging at 0xE0000. A new boot copies the clocks and the calibration up and erases a loader
left at the old place; songs stay at 0xA0000 until the pool is compacted.

From 0xEA000 the flash is M-VAVE's patch area. The pool's last 36 KB, the clocks, the calibration
and the staging are all inside it: the price of one continuous pool. SiDJ does not ask before using
it, since installing custom firmware is at the user's own risk, and the README says saved patches
can be lost.

The staging's address is free: the update record names it, and the chip's boot code follows. It has
to stay above 0xA9000, or installing V16 would overwrite its own update record, and a pulled cable
could not resume.

A computer compresses a song before sending it: the first 0x7E bytes stay plain, since the list
reads the PSID header in place, and the rest is raw deflate, about 55 % of the size on HVSC tunes.
The FM-1 unpacks it when the song loads (`app/inflate.c`), in the main loop, while the audio goes on. Nothing is
compressed on the device; `get` and the web page's read give the file back as it was added.

Song lengths come from HVSC's `Songlengths.md5`: the sender looks the file's MD5 up and sends
the lengths with the file, so the player can show the time and stop at the end of the song;
it then waits for the user to pick the next one with SELECT (or play it again with PLAY). A
file without a known length plays until the user skips it.

The transfer is SysEx over USB-MIDI, `F0 7D 'S' cmd payload F7` with the payload packed 7
bytes into 8: info, entry, put (begin, data, end with a CRC), get, delete, wipe, play, and for
testing stats, output, rx and usb. `tools/fm1_sid.py` and the web page
(`web/site/fm1songs.js`) both speak it. A screen reader's frames, `F0 7D 53 52 ...`, share the
prefix and go to `announce.c` first.

## The screen reader

For [fm1-reader](https://github.com/charlesvestal/fm1-reader): `announce.c` (fm1-base's, unchanged)
answers a reader's HELLO with SiDJ's name and the link to its words file, and sends nothing until one
comes. `speak()` in `ui.c` compares the screen with the last frame and says what changed: the screen
and page with their values on WHERE or a change, a knob's value as it turns (only the turned knob's,
not values the tune moves itself), the song list's row, the song loaded, play and pause, and the
remix's switches; every message goes too, warnings kept whole. The status line's fields are recorded
as they are drawn, so what is said is what is shown. The screen's text goes as it is: `firmware/words.tsv`,
built by `gen_words.py` into `web/words/<fingerprint>.json` and published with the site, says how to
read it. Nothing is said while ASID streams (a song playing with output ASID or both), so a real
chip's timing comes first; and `usb.c` finishes an ASID message before a reader's starts, so neither
is cut.

## The user interface

Two modes, SONGS (the list in the store) and PLAYER (the tune on screen: three voices with a
scope each, the filter, the remix's state), SEQ between them. The controls are in the README.
Loading another song starts clean: every override off, the tempo at 100 % and the vinyl fader
at 0. The same song loaded again (from its start, or another subsong) keeps all of them.

## Host side

The whole app builds on the Mac as a simulator driven by a script (audio to WAV, screen to
PNG, the lights to text, expectations that make scenarios tests); a `sidplay` host program
renders a .sid to WAV. The browser emulator (`web/emu`) is the same simulator as WebAssembly
with the panel on a page: songs added from the page, the ASID stream to Web MIDI.

## Tests

- The SID engine against reSID 0.16, sample by sample.
- 6510: Klaus Dormann's functional test plus an interrupt test.
- The SID file parser, the C64 (interrupts, timers, banking, the KERNAL replacement), the
  remix, the ASID sink, the storage, the encoder, the beat finder, the song unpacker against
  zlib, the rescue tool against a fake update mode.
- Scenarios in the simulator (the songs, the player, the remix, ASID, the MIDI clock out and
  in, the screen reader with `said` checks), with HVSC tunes when HVSC is on the machine (the files are not committed: HVSC's own
  terms).
- Muting and unmuting makes no click (`tests/mute_click.py`): the largest jump in the sound of a held
  note, on both chips, on one core and two.
- Random remixing (`tests/fuzz_remix.py`): each seed's sequence of controls leaves each chip as its
  remix wants it, and sounds the same on one core and on two.
- The full test on the FM-1 itself ([full-test.md](full-test.md)): every feature, and the audio load
  against a baseline.
- The update path against the package: the update entry, the loader, the installer.
- The browser emulator headless in node.
- What the screen reader can say (`speakdump` and every scenario's SAYs) through fm1-reader's audit:
  real words, no symbols, warnings that say what did not happen.
- The C64 against libsidplayfp's own C64 (README, Verification): the SID write sequences of
  random HVSC tunes compared, with a logging SID in place of the emulation.

## Build

Docker with the JieLi toolchain (Linux x86-64 only), the AC79 SDK's three boot files, Python
with Pillow and fonttools; mido and python-rtmidi for the tools. See the README.

## How the FM-1 reaches a real SID

The FM-1 is a USB *device*: Felucca's HAL drives the AC791N's USB controller in device mode
only, and the TRS jack is MIDI in only. So the tune's writes leave as ASID on the USB-MIDI
port, and the receiver (a SidStation, a TherapSID, a TeensyROM, a USBSID-Pico, any ASID
player) hangs off a **USB MIDI host**: a MIDI host box, or a computer, phone or Raspberry Pi
routing the port.
Nothing is written for any one receiver; the same SysEx stream serves them all.

- What is lost: ASID is per frame, with no cycle positions within it, so digi tunes and tunes
  that depend on write order within a frame sound different from the emulation. For most of
  HVSC the difference is small.
- The FM-1 as a USB host was considered and dropped: the SDK's host layer is binary-only,
  which a GPL firmware cannot link (a register-level driver would have to be written, as
  Felucca did for device mode), and whether the board can supply VBUS is unknown.

Tested on a SidStation.

## Decisions

- **The C64 runs continuously** (above) rather than being called once per frame, and the
  KERNAL replacement is sparse (bytes at the real addresses, RTS elsewhere) rather than an
  8 KB image.
- **The reference check**: libsidplayfp built from source with a logging SID in place of the
  emulation prints the SID writes its own C64 makes; the (register, value) sequences are
  compared with this player's. Audio envelopes were compared first and found too sensitive to
  the SID emulations' differences to say anything about the environment.
- **Bad lines** are emulated (whole, at the start of the line) after the reference showed an
  RSID digi tune losing interrupts to them.
- **Cycle placement** (above) came from Dabke 8580, which hung: its NMI jumps through CIA 1's
  timer and returns through CIA 2's serial register. Coffee Bunker, Friday Night at the Ward and
  Beat Cut were broken the same way; all four match the reference now.
- **The floating waveform DAC** is a SiDJ option on the reSID port, off by default, so the
  bit-exact test against reSID 0.16 stands.
- **Profile on the device**: the Mac's timings misled. A temporary tick counter in the audio
  interrupt showed the C64 and the SID at about a third of the budget each for a sample-heavy
  tune; the divides in the waveform averages were the largest single cost.
- **The CPU clock after V16's boot loader**: M-VAVE's V16 leaves the chip at 320 MHz, V15's at
  360, and a custom firmware keeps whichever the FM-1 last had. SiDJ sets V15's clock up at boot
  ([platform.md](platform.md)), so its load figures hold on every FM-1.
- **Not yet**: streaming from the computer (a jukebox: a folder played file by file through a
  RAM slot, without filling the flash).
