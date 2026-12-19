#!/usr/bin/env python3
"""V1.1 LED peek -- the uileds contract, observed at the LED cache.

The uileds patch (DS0059 root-cause fix, 2026-12-19) flips the two stock
per-frame dark-writes of [UP]/[DOWN] (LED ids 15/16 -> panel channels
14/15) from off-white to lit magenta 0x61 -- immediate-only, zero added
stack depth, the handler path otherwise V1.0-identical. The patch is
UNGATED by owner decision: the dark-write runs wherever the LED handler
reaches its shared tail -- the PTN pattern view AND bank selection -- so
the arrows light magenta in both; outside the view (baseline/closed) the
handler never reaches the tail and the arrows stay dark.

The peek reads the LED cache (0x466B7420, one byte per channel: the last
colour sent) after each navigation step, mirroring emu_directjump.py's leds
case step-for-step -- and cross-checking channel 3 (the PATTERN LED, id 4)
against the vectors that harness pinned on hardware-proven V1.0:
build [71 61 01 83 71], stock [71 71 01 83 71]. If ch3 matches, the
navigation ran identically on both images, and the ch14/15 verdicts ride on
that.

Keys: [PTN] is not in cfkit's KEYS (it has no name there); its key event code
is 23 = port 2, bit 6 (code = port*8 + bit + 1), i.e. the raw (ch, bit)
(2, 6) -- the same keycode emu_directjump drives.

Run with the pinned digikit's venv:

    DIGIKIT=<pinned clone> $DIGIKIT/.venv/bin/python -u \
        scripts/emu_v11/led_peek.py \
        --image ~/IA/build/v1.1-stage/expanded/main-os.bin \
        --stock ~/IA/build/v1.1-controls/sections/section_3_MAIN_OS.bin

Exit: 0 every expectation held on both images; 1 a mismatch (the BAD lines
say which); 2 environment -- nothing was proven.
"""

from __future__ import annotations

import argparse
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import emu_env  # noqa: E402

LED_CACHE = emu_env.LED_CACHE        # 0x466B7420
PTN = (2, 6)                         # key event code 23 -> (port 2, bit 6)
CH_ARROWS = (14, 15)                 # LED ids 15/16 -> channels 14/15
CH_PATTERN = 3                       # LED id 4 (PATTERN) -- the navigation cross-check
MAGENTA = 0x61
OFF = 0x01

# emu_directjump.py's pinned ch3 vectors, contexts: pattern view, after UP,
# closed, bank selection, reopen+DOWN.
CH3_BUILD = [0x71, 0x61, 0x01, 0x83, 0x71]
CH3_STOCK = [0x71, 0x71, 0x01, 0x83, 0x71]


def peek(k) -> dict:
    buf = k.h.r(LED_CACHE, 16)
    return {'ch3': buf[CH_PATTERN],
            'ch14': buf[CH_ARROWS[0]], 'ch15': buf[CH_ARROWS[1]]}


def run_sequence(k) -> list:
    """The emu_directjump leds-case navigation, step for step. -> [(name, peek)]."""
    k.h.run(200_000_000)             # settle the main screen
    k.tap('NO', 60_000_000)          # dismiss any dialog, defensively
    out = [('baseline', peek(k))]
    k.tap(PTN, 60_000_000)
    out.append(('pattern view', peek(k)))
    k.tap('UP', 60_000_000)
    out.append(('after UP', peek(k)))
    k.tap('NO', 60_000_000)
    out.append(('closed', peek(k)))
    h = k.h
    h.press((2, 0), 6_000_000)       # [FUNC] held ...
    h.tap(PTN)                       # ... + [PTN] taps bank selection open
    h.release((2, 0), 10_000_000)
    h.run(60_000_000)
    out.append(('bank selection', peek(k)))
    k.tap('NO', 60_000_000)
    k.tap(PTN, 60_000_000)
    k.tap('DOWN', 60_000_000)
    out.append(('reopen+DOWN', peek(k)))
    return out


def check(results, name, ok, detail=''):
    results.append((name, ok, detail))
    print(f'{"ok " if ok else "BAD"} {name}' + (f' -- {detail}' if detail else ''), flush=True)
    return ok


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument('--image', type=pathlib.Path, required=True,
                   help="the V1.1 build's expanded/main-os.bin (ruling B6 form)")
    p.add_argument('--stock', type=pathlib.Path, required=True,
                   help='the stock control image (section_3_MAIN_OS.bin form)')
    p.add_argument('--out', type=pathlib.Path, default=None,
                   help='run-record dir (default: <image dir>/emu_v11/led-peek)')
    args = p.parse_args()

    image, stock = args.image.resolve(), args.stock.resolve()
    for path, what in ((image, 'image'), (stock, 'stock')):
        if not path.is_file():
            print(f'FAIL: no {what} at {path}', file=sys.stderr)
            return 2
    out = (args.out or image.parent / 'emu_v11' / 'led-peek').resolve()
    out.mkdir(parents=True, exist_ok=True)
    record = {'script': 'led_peek.py', 'image': str(image),
              'image_sha256': emu_env.sha256_file(image),
              'stock': str(stock), 'stock_sha256': emu_env.sha256_file(stock)}

    cfkit = emu_env.import_cfkit()
    k = emu_env.boot_kit(cfkit, image, out / 'build')
    build = run_sequence(k)
    record['build'] = {n: p_ for n, p_ in build}

    k2 = emu_env.boot_kit(cfkit, stock, out / 'stock')
    stkl = run_sequence(k2)
    record['stock'] = {n: p_ for n, p_ in stkl}

    results = []
    # ch3 first: the navigation-equivalence proof. If these diverge, every
    # ch14/15 verdict below is untrustworthy -- say so loudly.
    b_ch3 = [p_['ch3'] for _, p_ in build[1:]]
    s_ch3 = [p_['ch3'] for _, p_ in stkl[1:]]
    check(results, 'build ch3 vector == emu_directjump want', b_ch3 == CH3_BUILD,
          f'got {[hex(v) for v in b_ch3]} want {[hex(v) for v in CH3_BUILD]}')
    check(results, 'stock ch3 vector == emu_directjump want', s_ch3 == CH3_STOCK,
          f'got {[hex(v) for v in s_ch3]} want {[hex(v) for v in CH3_STOCK]}')
    if b_ch3 != CH3_BUILD or s_ch3 != CH3_STOCK:
        print('led_peek: navigation diverged from the pinned V1.0 case -- '
              'LED verdicts below are not meaningful until it does', file=sys.stderr)

    # The arrows: build's flipped dark-writes light 0x61 wherever the
    # handler reaches them -- pattern view, after UP, reopen+DOWN, AND bank
    # selection (ungated, owner decision 2026-12-19); stock never does.
    arrows_build = {n: (p_['ch14'], p_['ch15']) for n, p_ in build}
    arrows_stock = {n: (p_['ch14'], p_['ch15']) for n, p_ in stkl}
    for name in ('baseline', 'closed'):
        check(results, f'build arrows dark outside the view: {name}',
              arrows_build[name] == (OFF, OFF), f'got {arrows_build[name]}')
        check(results, f'stock arrows dark: {name}',
              arrows_stock[name] == (OFF, OFF), f'got {arrows_stock[name]}')
    for name in ('pattern view', 'after UP', 'reopen+DOWN', 'bank selection'):
        check(results, f'build arrows magenta (pattern view / bank selection): {name}',
              arrows_build[name] == (MAGENTA, MAGENTA), f'got {arrows_build[name]}')
        check(results, f'stock arrows dark: {name}',
              arrows_stock[name] == (OFF, OFF), f'got {arrows_stock[name]}')

    bad = [n for n, ok, _ in results if not ok]
    record['exit'] = 1 if bad else 0
    emu_env.write_run_record(out, record)
    if bad:
        print(f'led_peek: FAIL ({len(bad)} of {len(results)} checks)')
        return 1
    print('led_peek: PASS (arrows 0x61 in the pattern view and bank selection; ch3 navigation matches V1.0)')
    return 0


if __name__ == '__main__':
    sys.exit(main())