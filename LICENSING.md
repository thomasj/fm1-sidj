# SiDJ licensing

SiDJ is free software. The firmware as a whole is licensed under the GNU General Public
License, version 3 only (`GPL-3.0-only`, text in `LICENSE`). The SID engine in `sid/` is a
derivative of reSID 0.16 and stays under reSID's licence, GPL-2.0-or-later, which is
compatible with distributing the combined firmware under GPL-3.0. If you distribute
SiDJ, or firmware derived from it, you must give your recipients its complete
corresponding source under the same licence.

Copyright (C) 2026 Thomas Jansson, except as listed below. Much of the code was written with AI
coding tools at the author's direction, then reviewed and tested by the author; it is licensed
as a whole under the terms above.

## Where the code comes from

| What | Origin | Licence |
| --- | --- | --- |
| `sid/sid.c`, `sid/sid.h` | C port of reSID 0.16 by Dag Lem (<http://www.zimmers.net/anonftp/pub/cbm/crossplatform/emulators/resid/>), Copyright (C) 2004 Dag Lem, written for the FM-1 by Thomas Jansson. SiDJ's additions, each off by default: waveform averaging, the voice tap and stems, the floating waveform DAC, the per-voice output mute | GPL-2.0-or-later |
| `sid/sid_tables.c` | generated from reSID 0.16's combined-waveform samples and filter curves by `tools/gen_sid_tables.cc` | GPL-2.0-or-later |
| `third_party/resid-0.16/` | reSID 0.16, unmodified except for the removal of autotools helper scripts; the reference the tests compare against | GPL-2.0-or-later (`third_party/licenses/GPL-2.0.txt`) |
| `firmware/app.ld`, `firmware/crt0.S`, `firmware/hal/`, `firmware/loader/`, `firmware/src/{libc,lcd,gfx,usb,midi_uart,storage,ota}.c` | [Felucca](https://github.com/hugelton/Felucca), Copyright (C) 2026 Leo Kuroshita (@kurogedelic), Hügelton Instruments, as changed in [X0X](https://github.com/charlesvestal/fm1-x0x) by charlesvestal (taken at X0X 03bbd4d, 2026-10-07); SiDJ's changes are listed below | GPL-3.0-only |
| `firmware/src/app/{panel,plat_fm1,main_fm1}.c`, `firmware/src/app/plat.h`, `firmware/src/sidj.c`, `host/sidj_host.c` | after X0X's `panel.c`, `plat_fm1.c`, `main_fm1.c`, `plat.h`, `x0x.c` and `host/x0x_host.c`, after Felucca's `main.c` / `audio.c` / `panel.c` | GPL-3.0-only |
| `tools/build.py`, `build.sh`, `tools/fm1pkg_make.py`, `tools/lz4blk.py`, `tools/get_toolchain.sh`, `tools/fm1_install.py`, `tools/fm1_rescue.*`, `tools/fm1_debug.py`, `tools/gen_font.py`, `tests/{ota_test,ldr_test,storage_test,enc_test}.c`, `tests/install_test.py`, `tests/target_budget.py` | Felucca, by way of X0X; `build.py` adapted | GPL-3.0-only |
| `firmware/src/c64/cpu6502.c` and its header | SiDJ: the documented and undocumented opcodes with cycle counts, IRQ / NMI and the bus hooks | GPL-3.0-only |
| `firmware/src/c64/{c64,sidfile}.c` and headers, `firmware/src/app/{engine,remix,ui,songs,settings,asid,beat,clkstore,inflate}.c` and headers, `host/sidplay.c`, `tools/fm1_sid.py`, `tools/{full_test,coremidi_ready,hvsc_scan}.py`, `tools/fm1_record.swift`, `tools/{release,site_shots}.sh`, `tests/{sidfile,c64,remix,asid,beat,stems,cpu,songs,bt_sbc_same,bt_keep_lock}_test.c`, `tests/{rescue_test,inflate_test,fuzz_remix,mute_click}.py`, `tests/data/`, `tests/scenarios/`, `docs/` | SiDJ | GPL-3.0-only |
| `web/emu/` (`sidj_web.c`, `worklet.js`, `index.html`, `build.sh`) | after X0X's browser emulator (`x0x_web.c`, its worklet and page) | GPL-3.0-only |
| `firmware/src/announce.c`, `tools/gen_words.py` | the screen reader's firmware side, from [fm1-base](https://github.com/charlesvestal/fm1-base) by Charles Vestal (taken at fm1-base 698e2cb, 2026-11-05, copied as [fm1-reader](https://github.com/charlesvestal/fm1-reader)'s `tools/sync_announce.sh`), unchanged | MPL-2.0 (`third_party/licenses/MPL-2.0.txt`), compatible with the GPL |
| `firmware/words.tsv`, `web/words/` | SiDJ: what its screen's words mean, and the words files built from it | GPL-3.0-only |
| `web/site/fm1pkg.js` | Felucca's web updater, Copyright (C) 2026 Leo Kuroshita (@kurogedelic), Hügelton Instruments, unchanged | GPL-3.0-only |
| `web/site/fm1ota.js` | Felucca's web updater, Copyright (C) 2026 Leo Kuroshita (@kurogedelic), Hügelton Instruments; SiDJ's change: the handshake asks for the whole identity (`HS_FULL`) when the plain answer is NAME_ and three digits | GPL-3.0-only |
| `web/site/index.html`, `tools/make_site.py` | SiDJ, after Felucca's installer page and `make_site.py` | GPL-3.0-only |
| `web/site/fm1songs.js`, `tests/{emu_test,site_test}.mjs`, `tests/scenarios/store.in` | SiDJ | GPL-3.0-only |
| `firmware/src/app/bt_speaker.c`, the Bluetooth speaker screen in `ui.c`, its settings in `settings.c`, its feed in `main_fm1.c` | contributed by chaosz5050 (Chaosz), Copyright (C) 2026 Chaosz; changed for SiDJ by Thomas Jansson | GPL-3.0-only |
| `firmware/hal/fm1_cpu1.h`, `fm1_cpu1.S`, `fm1_cpu1_stop.h` | the second core, from [felucca-bsp](https://github.com/hugelton/felucca-bsp)'s `chip/` as fm1-base pins it: Kerem Kilic (Ellic Studio, from [Melodee](https://github.com/keremimo/melodee), MPL-2.0 by agreement on felucca-bsp#5), Charles Vestal, Leo Kuroshita; SiDJ's changes: its own chip headers, no flash gate, the stacks in SiDJ's spare RAM | MPL-2.0 (`third_party/licenses/MPL-2.0.txt`), compatible with the GPL |
| `third_party/patches/fm1-base-*.patch` | SiDJ's changes to fm1-base's Bluetooth stack (the stereo stream encoded from SiDJ's mono mix, at less of the FM-1's time, and the lock that lets both cores encode it), applied at build time | as the files they change: GPL-3.0-only OR MPL-2.0; Apache-2.0 for AOSP's `sbc/sbc_encoder.c`, marked as changed |
| `tests/{sid_ref_test,sid_quality_test}.cc`, `tools/gen_sid_tables.*` | SiDJ | GPL-2.0-or-later (they include reSID) |

### Changed from Felucca and X0X

- `usb.c`: a SysEx sent from the MIDI queue (ASID) is finished before one from the SysEx queue starts,
  and that queue holds a whole screen-reader message (128 packets). USB audio's five-channel mode with the voices' channel names, its descriptors patched
  in RAM, the audio streaming interface listed before MIDI (as in Felucca 1.5.1), SiDJ's USB
  names, MIDI clock in timed as it arrives, MIDI out sent during the audio render, and USB audio
  silent while a Bluetooth speaker streams.
- `midi_uart.c`: MIDI clock in from the jack.
- `gfx.c`: SiDJ's colours (one set, no themes), the voices' colours and the remix gold, and text
  kept to a range of columns (the Player's scrolling title).
- `tools/gen_font.py`: Latin-1 in the text sizes, and plain digits when Pillow has no raqm.
- `tools/fm1pkg_make.py`: SiDJ's package identity as the default.
- `hal/fm1_encoder.h` (new): the encoder part of `fm1_input.h`, with Felucca's later detent
  fix; `hal/fm1_input.h` uses it.
- `hal/fm1_input.h`: a dim glow on the buttons that do something, lit while the next column's word shifts
  in (no wait); `hal/fm1_irq.h`: `fm1_irq_unmask` (the Bluetooth radio's interrupt); `app.ld`: 8 KiB of the
  pool given to RAM for the Bluetooth stack.
- The second core, as felucca-bsp has it: `hal/fm1_irq.h` hands its faults to `fm1_cpu1.h`, `hal/fm1_vec.S`
  resumes after one (Melodee's, MPL-2.0), `hal/fm1_sys.h` holds it before every reset and update, and
  `app.ld` links its loop into the RAM code and uses the 8 KiB above it as spare RAM.
- `hal/fm1_sys.h`: the VDC14 / SYSVDD supply raise, from X0X's later commits, and PLL2 set up for
  360 MHz after M-VAVE's V16 boot loader.
- `hal/fm1_flash.h`: the switch to that clock, and SiDJ's flash ranges.
- `storage.c`: SiDJ's object map, and moving its objects from the old places.
- `lcd.c`: the panel's whole setup as M-VAVE's firmware sends it (porch, gate, VCOM, supplies, 60 Hz, both
  gamma curves), for the newer FM-1s' screen; the values are M-VAVE's V15 (Apache-2.0), as felucca-bsp and
  fm1-base send them, found by Jake Handy.
- `ota.c`: the plain update handshake gets the name, `_` and three digits, which M-UPGRADE 3.11 accepts;
  the handshake with body 01 gets the whole identity, and `tools/fm1_install.py` asks for it (PERF-1's
  scheme, as in fm1-base).
- `app/main_fm1.c`: the boot guard is reset when its counts are ones this build could not have left, since
  X0X and fm1-base use the same magic word (after fm1-base); while streaming to Bluetooth, the render gives
  the speaker its 44,100 frames a second itself.
- `ota.c`, `loader/ldr_core.c`: a package whose flash.bin is not this board's size is refused
  (from Felucca 1.6.1). M-VAVE's V16 package is taken as well as V15's. The loader is staged at
  0xF7000, and one left at the old place is erased at boot.
- `loader/loader.c`: a stub for that erase.
- `tools/fm1_rescue.*`: takes V15 and V16 and writes the one whose boot loader the FM-1 has.
- `tests/{ota_test,ldr_test,storage_test}.c`, `tests/install_test.py`: follow these changes.

Everything else from them is unchanged, apart from `tools/build.py`, adapted as listed above.

## The tunes that come with the site

`web/site/songs/Debut_and_Credit.sid` and `web/site/songs/TwinCross.sid` are Thomas Jansson's
(tubesockor's) own tunes, as released in HVSC and on CSDb, included by their author so the web
page and the emulator have something to play. They are music, not part of the firmware, and not
under the GPL: free to play and to share unmodified with SiDJ; for anything else, ask the author.

## Third-party material

| What | Licence | Where |
| --- | --- | --- |
| Barlow Semi Condensed by Jeremy Tribby: the screen's font, rasterised at build time | SIL OFL 1.1 | `assets/fonts/BarlowSemiCondensed-*.ttf`, `assets/fonts/Barlow-OFL.txt` |
| Terminus by Dimitar Zhekov: the 12-pixel monospace face, always built in, and an alternative font set (`SIDJ_FONTSET=terminus`) | SIL OFL 1.1 | `assets/fonts/ter-*.bdf`, `assets/fonts/Terminus-LICENSE.txt` |
| 6502 functional test by Klaus Dormann (<https://github.com/Klaus2m5/6502_65C02_functional_tests>): the binary the 6510 core is checked against by `tests/cpu_test.c`; host tests only, not in the firmware | GPL-3.0-or-later | `third_party/6502_functional_test/` |
| [fm1-base](https://github.com/charlesvestal/fm1-base) by Charles Vestal and others, a git submodule (`third_party/fm1-base`, with [felucca-bsp](https://github.com/hugelton/felucca-bsp) as its own): the Bluetooth stack the speaker output is built on (`bt/br`, `bt/ble`) and the radio's drivers (`bsp/chip`); `third_party/fm1-base/LICENSING.md` has the account of every part | the stack `GPL-3.0-only OR MPL-2.0` (SiDJ takes it under GPL-3.0-only); its resampler and packet pacing (`bt/br/bt_rate.c`, `bt_pace.c`; SiDJ's build uses neither) and the radio drivers MPL-2.0, compatible with the GPL | `third_party/fm1-base/LICENSE`, `third_party/licenses/MPL-2.0.txt` |
| Inside fm1-base's stack: AOSP's SBC encoder (Copyright 1999-2012 Broadcom Corporation, AOSP) | Apache-2.0 | `third_party/fm1-base/bt/br/sbc/`, `third_party/licenses/Apache-2.0.txt` |
| Inside fm1-base's stack: micro-ecc by Kenneth MacKay, the pairing's keys | BSD-2-Clause | `third_party/fm1-base/bt/br/uECC*`, `third_party/fm1-base/LICENSES/BSD-2-Clause-micro-ecc.txt` |
| Inside felucca-bsp: the radio's start-up tables, the register writes of JieLi's `rf_init` as M-VAVE's stock V15 firmware runs it (M-VAVE publishes that firmware under Apache-2.0 in [fm1_open](https://github.com/m-vave/fm1_open)), and JieLi's radio calibration rewritten in C | Apache-2.0 | `third_party/fm1-base/bsp/chip/ble_rf_tables_v15.h`, `fm1_rf_cal.h`; `third_party/fm1-base/bsp/NOTICE` |
| JieLi AC79 SDK (<https://gitee.com/Jieli-Tech/fw-AC79_AIoT_SDK>): three unmodified files go into every `.fwsc` package, `uboot.boot` (first-stage boot loader), `cfg_tool.bin` (chip configuration) and `eq_cfg_hw.bin` (hardware EQ table); read from an SDK checkout at build time, not in this tree | Apache-2.0 | `third_party/licenses/Apache-2.0.txt` |

## The C64 environment

No Commodore ROM is used or needed. The KERNAL's part in playing a tune (the interrupt
entries, the default handlers, the vectors, a harmless return for everything else) is a small
replacement written for this project (`firmware/src/c64/c64.c`), placed at the real KERNAL's
addresses so tunes that jump into the KERNAL's interrupt code land where they expect. The
tune's own code comes from the user's .sid file, loaded as data at run time; it is not part of
the firmware image. The HVSC file format description (`SID_file_format.txt`) was the reference
for `sidfile.c`; no player source was used.

## ASID and the remix

The ASID output is written from the protocol description
(<https://github.com/thomasj/asid-protocol>). The remix is new code for SiDJ, building on the ASID
and remix ideas the author wrote for [TherapSID](https://github.com/twistedelectrons/TherapSID).

## What is not here

- No M-VAVE code. The one vendor-derived part is data: the radio's start-up register writes in
  felucca-bsp (above), recorded from the V15 firmware M-VAVE publishes under Apache-2.0. The
  installer's "return to official" path installs a package you downloaded yourself.
- No code or material from the author's employer. Everything in this tree is either the
  open-source work listed above or written for this project.
- No Commodore ROMs, and no SID tunes apart from the author's two above: the tunes are the
  user's files (HVSC's are not redistributed here; the tests play the ones on your disk when
  they are there).
- Felucca's and X0X's non-GPL assets (icon set, panel photo, drum samples) are not part of
  this tree.

## Trademarks

"M-VAVE" and "FM-1" are trademarks of their owners. "SID" and "Commodore" are trademarks of their
owners. SiDJ is independent firmware and is not affiliated with or endorsed by any of
them, nor by Hügelton Instruments, the authors of X0X, the High Voltage SID Collection, or the
makers of the SidStation, TherapSID, TeensyROM or USBSID-Pico.
