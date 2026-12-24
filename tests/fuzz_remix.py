#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""The remix fuzz test: random remixing, the same every run for a seed, checked three ways.

Each seed makes one sequence of MIDI CCs (single ones and bursts in one pass of the UI), SID switches (CC 109 and
EDIT: SID 1, SID 2, both), the top row's mutes (GLO + EDIT, a channel, REC + a channel), pauses (PLAY, MIDI Stop
and Continue) and gaps of 0 to 100 ms, often a change just after PLAY. The sequence ends
with the LFOs off and the song playing. It then runs in the host simulator three ways:

  one     one core, the bursts as they are
  two     two cores (SIDJ_PIPE=1), the bursts as they are
  spread  two cores, each burst sent as single CCs 2 ms apart

and must hold, in each run, that every register of each SID's chip is what its remix wants (`synced`: nothing
lost, nothing late, nothing undone) and, across the runs, that the remix ended in the same state (`dump`: no CC
lost or sent to the wrong SID, whatever the timing). A failing seed is written to build/fuzz/ as a scenario,
and with --shrink cut down to the fewest steps that still fail.

  tests/fuzz_remix.py                    the seeds run_tests.sh runs
  tests/fuzz_remix.py --seeds 500        a longer search (new seeds: --start 1000)
  tests/fuzz_remix.py --seed 17 --shrink one seed, cut down
"""
import argparse, os, random, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOST = os.path.join(ROOT, 'build/host/sidj_host')
OUT = os.path.join(ROOT, 'build/fuzz')

VOICE_CC = [70, 73, 75, 76, 72, 77, 78, 79, 80, 81, 82, 83, 84, 85, 86, 87, 88]
GLOBAL_CC = [74, 71, 102, 103, 104, 105, 106]
# the runs: one core, two, two with the bursts spread (a 2SID tune plays on two cores only: one core plays SID 1)
MODES = {1: (('one', 0, False), ('two', 1, False), ('spread', 1, True)), 2: (('two', 1, False), ('spread', 1, True))}
# seeds that once found a bug (run every time, besides --seeds from --start): 1 a paused write merged into an
# older one, 4 5 11 31 a burst's solo / reset / SID reordered, 22 26 a change just after PLAY undone, 1071 1260 a
# remix write lost while the chips waited (with imm's writes not merged), 46 54 68 both; 12 84 a button's mute
# overtaking a burst's CCs still waiting, 44 a press refused by the engine's queue the burst left full
KNOWN = [1, 4, 5, 11, 12, 22, 26, 31, 44, 46, 54, 68, 84, 1071, 1260]
WAITS = [0, 0, 1, 2, 3, 5, 8, 12, 20, 40, 100]
TOP = ['FX', 'SEL', 'ENV', 'LFO', 'EDIT', 'GLO']   # the top row (the mutes: SID 1's voices, SID 2's)


def psid(name, init, play, sid2=0):
    """a made-up PSID: init at $1000, play at $1030 (author 'Zed Tests': last in the list)"""
    d = bytearray(0x7c + 0x30 + len(play))
    d[0:4] = b'PSID'; d[5] = 3; d[7] = 0x7c; d[8] = d[0xa] = d[0xc] = 0x10; d[0xd] = 0x30
    d[0xf] = d[0x11] = 1; d[0x7a] = sid2
    d[0x16:0x16 + len(name)] = name; d[0x36:0x3f] = b'Zed Tests'
    d[0x7c:0x7c + len(init)] = bytes(init)
    d[0xac:0xac + len(play)] = bytes(play)
    return bytes(d)


def tunes():
    """three made-up tunes: dense (voice 1's pulse width at every call, as fast as the C64 runs), sparse (voice 1's
    sustain every 16th call) and a 2SID one (SID 2 at $D500, both pulse widths every call, the sustain every 16th)"""
    init1 = [0xa9, 0x0f, 0x8d, 0x18, 0xd4, 0xa9, 0x20, 0x8d, 0x01, 0xd4, 0xa9, 0xf0, 0x8d, 0x06, 0xd4,
             0xa9, 0x41, 0x8d, 0x04, 0xd4, 0x60]
    init2 = [0xa9, 0x0f, 0x8d, 0x18, 0xd4, 0x8d, 0x18, 0xd5, 0xa9, 0x20, 0x8d, 0x01, 0xd4, 0x8d, 0x01, 0xd5,
             0xa9, 0xf0, 0x8d, 0x06, 0xd4, 0x8d, 0x06, 0xd5, 0xa9, 0x41, 0x8d, 0x04, 0xd4, 0x8d, 0x04, 0xd5, 0x60]
    dense = [0xe6, 0xfb, 0xa5, 0xfb, 0x8d, 0x02, 0xd4, 0x4c, 0x30, 0x10]          # (no RTS: a jam, writing)
    sparse = [0xe6, 0xfb, 0xa5, 0xfb, 0x29, 0x0f, 0xd0, 0x05, 0xa9, 0xf0, 0x8d, 0x06, 0xd4, 0x60]
    two = [0xe6, 0xfb, 0xa5, 0xfb, 0x8d, 0x02, 0xd4, 0x8d, 0x02, 0xd5, 0x29, 0x0f, 0xd0, 0x05,
           0xa9, 0xf0, 0x8d, 0x06, 0xd4, 0x60]
    os.makedirs(OUT, exist_ok=True)
    t = {}
    for key, name, init, play, s2 in (('dense', b'Fuzz Dense', init1, dense, 0),
                                      ('sparse', b'Fuzz Sparse', init1, sparse, 0),
                                      ('2sid', b'Fuzz 2SID', init2, two, 0x50)):
        path = os.path.join(OUT, f'fuzz_{key}.sid')
        with open(path, 'wb') as f:
            f.write(psid(name, init, play, s2))
        t[key] = path
    return t


def cc(r, nsid):
    """one random CC: (status, number, value)"""
    if nsid == 2 and r.random() < 0.12:
        return (0xB0, 109, r.choice([0, 64, 127, r.randrange(128)]))   # (thirds: SID 1, SID 2, both)
    if r.random() < 0.2:
        n = r.choice(GLOBAL_CC)
        ch = 0
    else:
        n = r.choice(VOICE_CC)
        ch = r.randrange(3)
    v = r.choice([0, 64, 127, r.randrange(128), r.randrange(128)])
    if n == 106:
        v = r.randrange(40, 128)          # (the tempo: not so slow the sequence stalls)
    return (0xB0 | ch, n, v)


def make(seed, steps):
    """seed -> (tune, steps): each step a list of script lines (the shrinker drops whole steps)"""
    r = random.Random(seed)
    tune = r.choice(['dense', 'sparse', '2sid', '2sid'])
    nsid = 2 if tune == '2sid' else 1
    out = []
    if r.random() < 0.6:                  # an LFO or three running, on a random target
        for v in range(3):
            if r.random() < 0.6:
                out.append([f'midi B{v:X} 57 {r.choice([0x30, 0x50, 0x70]):02X}',   # target: pw, pitch, cutoff
                            f'midi B{v:X} 56 {r.randrange(20, 128):02X}',
                            f'midi B{v:X} 55 {r.randrange(128):02X}'])
    for _ in range(steps):
        k = r.random()
        if k < 0.35:
            out.append(['midi %02X %02X %02X' % cc(r, nsid)])
        elif k < 0.55:
            msgs = [cc(r, nsid) for _ in range(r.randrange(2, 41))]
            out.append(['midis ' + ' '.join('%02X %02X %02X' % m for m in msgs)])
        elif k < 0.75:
            act = r.choice(['tap PLAY', 'midi FC 00 00', 'midi FB 00 00'])
            after = ['midi %02X %02X %02X' % cc(r, nsid)] if r.random() < 0.6 else []
            out.append([act, f'wait {r.randrange(0, 13)}'] + after)
        elif k < 0.78:
            out.append(['midi B0 6C 7F'])  # CC 108: everything back to the tune
        elif k < 0.86:                     # the buttons: EDIT, GLO + EDIT (the mutes), a top row one, REC + one
            top = r.choice(TOP)
            w = 'wait 40'                  # (a press as a hand's, a tap's 40 ms: the panel may wait for CCs first)
            out.append(r.choice([['tap EDIT'], ['press GLO', w, 'press EDIT', w, 'release EDIT', w, 'release GLO', w],
                                 ['press EDIT', w, 'press GLO', w, 'release GLO', w, 'release EDIT', w], [f'tap {top}'],
                                 ['press REC', w, f'tap {top}', 'release REC', w]]))
        else:
            out.append([f'wait {r.choice(WAITS)}'])
    return tune, nsid, out


def script(tune_path, nsid, steps, spread):
    lines = [f'sid {tune_path} 3000', 'tap PLAY', 'wait 1500', 'expect playing 1', f'expect nsid {nsid}']
    for st in steps:
        for ln in st:
            if spread and ln.startswith('midis '):
                b = ln.split()[1:]
                lines += [f'midi {b[i]} {b[i + 1]} {b[i + 2]}' for i in range(0, len(b), 3)]
            else:
                lines.append(ln)
    # the end: the LFOs off on each SID, playing, a while for it all to land
    for s in range(nsid):
        if nsid == 2:
            lines.append(f'midi B0 6D {0x40 if s else 0:02X}')
        lines += [f'midi B{v:X} 57 00' for v in range(3)]
        lines.append('wait 30')
    lines += ['resume', 'wait 400', 'synced', 'dump']
    return '\n'.join(lines) + '\n'


def run(text, pipe, name):
    path = os.path.join(OUT, name + '.sidj')
    with open(path, 'w') as f:
        f.write(text)
    env = dict(os.environ, SIDJ_PIPE='1' if pipe else '0')
    p = subprocess.run([HOST, path, OUT], capture_output=True, text=True, env=env)
    state = next((ln.strip() for ln in p.stdout.splitlines() if ln.strip().startswith('state ')), None)
    fails = [ln.strip() for ln in p.stdout.splitlines() if 'FAIL' in ln]
    if p.returncode not in (0, 1) or state is None:
        fails.append(f'host exit {p.returncode}: ' + (p.stdout + p.stderr)[-400:])
    return state, fails, path


def check(seed, tune, nsid, steps, paths, keep=True):
    """-> a list of problems (empty: the seed holds)"""
    probs, states = [], {}
    for mode, pipe, spread in MODES[nsid]:
        name = f'seed{seed}_{mode}' if keep else f'shrink_{mode}'
        st, fails, path = run(script(paths[tune], nsid, steps, spread), pipe, name)
        states[mode] = st
        probs += [f'{mode}: {x}' for x in fails]
    if 'one' in states and states['one'] != states['two']:
        probs.append('one and two cores end in different remix states:\n    ' + diff(states['one'], states['two']))
    if states['two'] != states['spread']:
        probs.append('a burst and the same CCs spread end in different remix states:\n    ' + diff(states['two'], states['spread']))
    return probs


def diff(a, b):
    if a is None or b is None:
        return f'{a!r} / {b!r}'
    x, y = a.split(), b.split()
    sect, out = '', []
    for i, (p, q) in enumerate(zip(x, y)):
        if p.startswith('sid') or p.startswith('v') and p[1:].isdigit():
            sect = p if p.startswith('sid') else sect.split(' ')[0] + ' ' + p
        if p != q:
            out.append(f'{sect} {x[i - 1] if not p[0].isalpha() else ""}{p} vs {q}'.strip())
    return '; '.join(out[:8]) or 'length differs'


def ddmin(items, fails):
    """the fewest items that still fail (delta debugging)"""
    n = 2
    while len(items) >= 2:
        size = max(1, len(items) // n)
        for i in range(0, len(items), size):
            trial = items[:i] + items[i + size:]
            if fails(trial):
                items, n = trial, max(n - 1, 2)
                break
        else:
            if size == 1:
                break
            n = min(len(items), n * 2)
    return items


def shrink(seed, tune, nsid, steps, paths):
    """the fewest steps that still fail, then the fewest messages in each burst left"""
    def fails(st):
        return bool(check(seed, tune, nsid, st, paths, keep=False))
    steps = ddmin(steps, fails)
    for k, st in enumerate(steps):
        if len(st) != 1 or not st[0].startswith('midis '):
            continue
        b = st[0].split()[1:]
        msgs = [' '.join(b[i:i + 3]) for i in range(0, len(b), 3)]
        def burst(m, k=k):
            return 'midis ' + ' '.join(m) if m else 'wait 0'
        msgs = ddmin(msgs, lambda m: fails(steps[:k] + [[burst(m)]] + steps[k + 1:]))
        steps = steps[:k] + [[burst(msgs)]] + steps[k + 1:]
    return steps


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--seeds', type=int, default=100, help='how many seeds (default 100, and the KNOWN ones)')
    ap.add_argument('--start', type=int, default=1, help='the first seed')
    ap.add_argument('--seed', type=int, help='one seed only')
    ap.add_argument('--steps', type=int, default=40, help='steps a sequence (default 40)')
    ap.add_argument('--shrink', action='store_true', help='cut a failing seed down to its fewest steps')
    a = ap.parse_args()
    if not os.path.exists(HOST):
        sys.exit('fuzz: no build/host/sidj_host (host/build_host.sh)')
    paths = tunes()
    seeds = [a.seed] if a.seed is not None else list(range(a.start, a.start + a.seeds))
    if a.seed is None and a.start == 1:
        seeds += [k for k in KNOWN if k not in seeds]
    bad = 0
    for seed in seeds:
        tune, nsid, steps = make(seed, a.steps)
        probs = check(seed, tune, nsid, steps, paths)
        if not probs:
            print(f'  ok   seed {seed} ({tune}, {len(steps)} steps)')
            continue
        bad += 1
        print(f'  FAIL seed {seed} ({tune}): ' + '\n    '.join(probs))
        print(f'       scenarios: build/fuzz/seed{seed}_*.sidj')
        if a.shrink:
            small = shrink(seed, tune, nsid, steps, paths)
            for mode, pipe, spread in MODES[nsid]:
                with open(os.path.join(OUT, f'seed{seed}_min_{mode}.sidj'), 'w') as f:
                    f.write(script(paths[tune], nsid, small, spread))
            print(f'       cut down to {len(small)} steps: build/fuzz/seed{seed}_min_*.sidj')
            for st in small:
                print('         ' + ' / '.join(ln if len(ln) < 90 else ln[:87] + '...' for ln in st))
    print(f'fuzz: {len(seeds) - bad} of {len(seeds)} seeds hold' + (', FAILED' if bad else ''))
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
