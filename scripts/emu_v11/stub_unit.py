#!/usr/bin/env python3
"""V1.1 stub unit -- call the mod entry points directly, off the UI path.

The browse-list and LED mods are hand-assembled m68k; a wrong branch sense or
epilogue puts separators on the wrong ids or crashes the list (Review
Focus 1). This script pins their observable contracts on the booted machine:

* presence -- every patched/runtime byte sequence the specs pin is where the
  image says it is, at runtime, after boot propagation (the groupsep stub in
  the R028 runtime-copy window, the two uileds dark-write immediate flips in
  the LED handler, the directjump slot word untouched at 0x4020097C -- the
  DS0059 fix removed the old wrapper/retarget);
* the groupsep vector -- the brief's expected sequence, called through
  Kit.call with the V1.1 LIST order {0,2,1,3,5,6,7,8,9,10,4} plus the
  defensive ids 11/255/-1 (ruling: the brief's vector is the list-order
  sequence; the per-id raw mapping is asserted alongside it).

Run with the pinned digikit's venv:

    DIGIKIT=<pinned clone> $DIGIKIT/.venv/bin/python -u \
        scripts/emu_v11/stub_unit.py --image ~/IA/build/v1.1-stage/expanded/main-os.bin

Exit: 0 all contracts hold; 1 a contract failed (the BAD lines say which);
2 environment (boot, specs, image missing) -- nothing was proven.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import emu_env  # noqa: E402

# The V1.1 machine-list order (thread A) and the two sweep vectors.
LIST_ORDER = [0, 2, 1, 3, 5, 6, 7, 8, 9, 10, 4]
LIST_EXPECT = [1, 1, 1, 1, 2, 2, 2, 2, 2, 2, 3, 0, 0, 0]     # the brief's exact sequence
RAW_IDS = list(range(12)) + [255, -1]
RAW_EXPECT = [1, 1, 1, 1, 3, 2, 2, 2, 2, 2, 2, 0, 0, 0]      # per-id: 0-3->1, 4->3, 5-10->2, else 0


def va(v) -> int:
    """A spec VA field: hex string or int."""
    return int(v, 0) if isinstance(v, str) else int(v)


def spec_edit_bytes(spec: dict, target: int) -> bytes:
    for e in spec['edits']:
        if va(e['va']) == target:
            return bytes.fromhex(e['new'])
    raise KeyError(f'spec has no edit at {target:#x}')


def check(results, name, ok, detail=''):
    results.append((name, ok, detail))
    print(f'{"ok " if ok else "BAD"} {name}' + (f' -- {detail}' if detail else ''), flush=True)
    return ok


def presence_checks(k, specs, results):
    """Every spec-pinned byte sequence, where the image says, at runtime."""
    try:
        _presence_checks(k, specs, results)
    except Exception as exc:                                       # noqa: BLE001
        check(results, 'presence checks executable', False,
              f'{type(exc).__name__}: {exc} (a stub/chunk missing or unmapped?)')


def _presence_checks(k, specs, results):
    h = k.h
    gsep = specs['groupsep']
    want = spec_edit_bytes(gsep, 0x40338708)
    got = h.r(emu_env.GROUPSTUB_RUNTIME, len(want))
    check(results, 'groupsep stub @0x47a5e16c', got == want,
          f'{len(want)} B' + ('' if got == want else f' got {got.hex()}'))

    # uileds (DS0059 fix): the wrapper/retarget era is gone -- the two
    # dark-write immediate flips are in the LED handler itself, and the
    # directjump slot word must still be directjump's (no retarget).
    uileds = specs['uileds']
    for site, label in ((0x400FA630, 'id15 [UP]'), (0x400FA646, 'id16 [DOWN]')):
        want = spec_edit_bytes(uileds, site)
        got = h.r(site, len(want))
        check(results, f'uileds {label} dark-write @0x{site:08x}', got == want,
              f'{len(want)} B' + ('' if got == want else f' got {got.hex()}'))

    got = h.r(0x4020097C, 4)
    check(results, 'ptn-leds slot untouched (no uileds retarget) @0x4020097c',
          got == bytes.fromhex('467900a4'), f'got {got.hex()}')


def group_sweep(k, results):
    """The groupsep contract: the brief's list-order vector and the raw map."""
    try:
        got_list = [k.call(emu_env.GROUPSTUB_RUNTIME, [i]) for i in LIST_ORDER + [11, 255, -1]]
        check(results, 'groupsep vector (V1.1 list order + 11/255/-1)', got_list == LIST_EXPECT,
              f'got {got_list} want {LIST_EXPECT}')
        got_raw = [k.call(emu_env.GROUPSTUB_RUNTIME, [i]) for i in RAW_IDS]
        check(results, 'groupsep per-id map (raw ids)', got_raw == RAW_EXPECT,
              f'got {got_raw} want {RAW_EXPECT}')
    except Exception as exc:                                       # noqa: BLE001
        check(results, 'group sweep executable', False, f'{type(exc).__name__}: {exc}')


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument('--image', type=pathlib.Path, required=True,
                   help="the build's expanded/main-os.bin (the form the harness can boot, ruling B6)")
    p.add_argument('--out', type=pathlib.Path, default=None,
                   help='run-record dir (default: <image dir>/emu_v11/stub-unit)')
    args = p.parse_args()

    image = args.image.resolve()
    if not image.is_file():
        print(f'FAIL: no image at {image}', file=sys.stderr)
        return 2
    out = (args.out or image.parent / 'emu_v11' / 'stub-unit').resolve()
    out.mkdir(parents=True, exist_ok=True)
    record = {'script': 'stub_unit.py', 'image': str(image),
              'image_sha256': emu_env.sha256_file(image)}

    specs_dir = emu_env.specs_dir()
    try:
        specs = {name: json.loads((specs_dir / f'{name}.json').read_text())
                 for name in ('groupsep', 'uileds')}
    except (OSError, ValueError) as exc:
        print(f'FAIL: cannot read the V1.1 specs: {exc}', file=sys.stderr)
        return 2

    cfkit = emu_env.import_cfkit()          # verifies the pinned fingerprint first
    k = emu_env.boot_kit(cfkit, image, out)

    results = []
    presence_checks(k, specs, results)
    group_sweep(k, results)

    bad = [name for name, ok, _ in results if not ok]
    record['checks'] = [{'name': n, 'ok': ok, 'detail': d} for n, ok, d in results]
    record['exit'] = 1 if bad else 0
    emu_env.write_run_record(out, record)
    if bad:
        print(f'stub_unit: FAIL ({len(bad)} of {len(results)} checks)')
        return 1
    print(f'stub_unit: PASS ({len(results)} checks)')
    return 0


if __name__ == '__main__':
    sys.exit(main())