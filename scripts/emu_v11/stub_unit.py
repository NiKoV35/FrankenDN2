#!/usr/bin/env python3
"""V1.1 stub unit -- call the three mod entry points directly, off the UI path.

The browse-list and LED mods are hand-assembled m68k; a wrong branch sense or
epilogue puts separators/icons on the wrong ids or crashes the list (Review
Focus 1). This script pins their observable contracts on the booted machine:

* presence -- every patched/runtime byte sequence the specs pin is where the
  image says it is, at runtime, after boot propagation (the groupsep stub in
  the R028 runtime-copy window, the two uileds dark-write immediate flips in
  the LED handler, the directjump slot word untouched at 0x4020097C -- the
  DS0059 fix removed the old wrapper/retarget -- the icon hook, and the whole
  dt2icons chunk: stub code, T table, descriptors with vtable/geometry/flag
  fields, and all eight plane slots sha-matching their spec pins -- the pins
  are the build's own record of the donor bytes, so no donor file is needed
  here);
* the groupsep vector -- the brief's expected sequence, called through
  Kit.call with the V1.1 LIST order {0,2,1,3,5,6,7,8,9,10,4} plus the
  defensive ids 11/255/-1 (ruling: the brief's vector is the list-order
  sequence; the per-id raw mapping is asserted alongside it);
* the icon stub's skip path -- ids 0..4 on a synthetic frame: bare rts to the
  planted return word, d0/d2/d3/d4 preserved, A7 consumed exactly one return
  word, and not one byte of the frame window written (Review Focus 1);
* the icon stub's done2 path -- ids > 10 unsigned, plus id=-1 (blss
  tests X/Z: unsigned 0xFFFFFFFF is not < 4, so -1 falls through to
  done2 too): the bare stock early-return epilogue at the saved-block
  base -- d2-d4 restored from the block, the drawer ret popped, zero
  window writes (final-review finding 1: previously byte-pinned only,
  never driven);
* the icon stub's draw path -- ids 5..10 through the stub's real code AND
  the stock tail function at 0x401157fc: the T-table descriptor for the id
  is staged into the frame, d2 points at a zeroed SPARE stand-in so the
  stock function takes its early-exit branch, and the run returns cleanly
  through the planted drawer-ret slot (final-review finding 1).

Run with the pinned digikit's venv:

    DIGIKIT=<pinned clone> $DIGIKIT/.venv/bin/python -u \
        scripts/emu_v11/stub_unit.py --image ~/IA/build/v1.1-stage/expanded/main-os.bin

Exit: 0 all contracts hold; 1 a contract failed (the BAD lines say which);
2 environment (boot, specs, image missing) -- nothing was proven.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import struct
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import emu_env  # noqa: E402

# The V1.1 machine-list order (thread A) and the two sweep vectors.
LIST_ORDER = [0, 2, 1, 3, 5, 6, 7, 8, 9, 10, 4]
LIST_EXPECT = [1, 1, 1, 1, 2, 2, 2, 2, 2, 2, 3, 0, 0, 0]     # the brief's exact sequence
RAW_IDS = list(range(12)) + [255, -1]
RAW_EXPECT = [1, 1, 1, 1, 3, 2, 2, 2, 2, 2, 2, 0, 0, 0]      # per-id: 0-3->1, 4->3, 5-10->2, else 0

# dt2icons chunk geometry (pinned by the spec's own labels/descriptors).
CHUNK = emu_env.DT2ICONS_CHUNK          # 0x467A0000
T_OFF, PLANE_OFF = 0x50, 0xD8
VTABLE, H, W, ROW_WORDS = 0x4020650C, 11, 7, 1
ID_TO_PLANES = {5: 'oneshot', 6: 'werp', 7: 'werp', 8: 'repitch', 9: 'grid', 10: 'grid'}

# The synthetic frame for the icon stub lives in cfkit's SPARE, clear of
# CALL_SP (0x46A80000), CALL_RET (0x46A8F000) and RING0 (0x46B00000).
SP0 = 0x46A91000
WIN_LO, WIN_HI = SP0 - 64, SP0 + 192

# done2/draw frames (final-review fix wave): two return words -- the stub's
# own jsr ret at [SP0] and the drawer ret at [SP0+16] (the stock frame's
# P+12 slot that done2's rts and the stock tail function's rts pop). The
# saved d2-d4 block sits at [SP0+4..SP0+15]. D2PTR is a zeroed SPARE region:
# the draw path stages d2 there as the %a4 row-object stand-in, so the stock
# tail function takes its early-exit branch and returns without dereferencing
# anything unplantable.
DONE2_IDS = [11, 255, -1]        # id=-1 joins done2: blss tests X/Z, unsigned 0xFFFFFFFF is not < 4
DRAW_IDS = [5, 6, 7, 8, 9, 10]
D2PTR = 0x46A92000               # zeroed SPARE stand-in for %a4 (clear of SP0/CALL_*/RING0)
D2_MARK, D3_MARK, D4_MARK = 0xD2D2D2D2, 0xD3D3D3D3, 0xD4D4D4D4


def va(v) -> int:
    """A spec VA field: hex string or int."""
    return int(v, 0) if isinstance(v, str) else int(v)


def spec_edit_bytes(spec: dict, target: int) -> bytes:
    for e in spec['edits']:
        if va(e['va']) == target:
            return bytes.fromhex(e['new'])
    raise KeyError(f'spec has no edit at {target:#x}')


def dt2_descriptor_pairing(got: bytes, labels: dict):
    """The dt2icons descriptor contract, per machine id, through the runtime T
    table: T[id-5] IS that id's descriptor VA. Werp+Stretch (ids 6/7) and
    Grid+Slice (ids 9/10) share one descriptor each (owner ruling: faithful
    donor art), so the six T entries carry four distinct descriptors -- the
    old positional walk (DESC_OFFS[i] <-> id 5+i) mispaired ids 7-10
    (Task 10 finding; the spec's own blob pins the shared six). Pure, so
    tests/test_stub_unit.py runs it on the spec blob without an emulator.
    -> (t, desc_ok, pair_ok)."""
    t = struct.unpack('>6I', got[T_OFF:T_OFF + 24])
    if not all(CHUNK <= v < CHUNK + len(got) for v in t):
        return t, False, False
    desc_ok, pair_ok = True, True
    for i in range(6):
        off = t[i] - CHUNK
        vt, hh, ww, rw, pat, mask, flag = struct.unpack('>7I', got[off:off + 28])
        desc_ok &= (vt, hh, ww, rw, flag) == (VTABLE, H, W, ROW_WORDS, 0)
        # the descriptor must point at its id's pattern+mask plane slots
        names = {n for n, v in labels.items() if v in (pat, mask)}
        want = {f'plane_{ID_TO_PLANES[5 + i]}_pattern', f'plane_{ID_TO_PLANES[5 + i]}_mask'}
        pair_ok &= names == want
    return t, desc_ok, pair_ok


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

    got = h.r(0x400592B8, 6)
    check(results, 'icon hook jsr @0x400592b8', got == bytes.fromhex('4eb9467a0000'),
          f'got {got.hex()}')

    dt2 = specs['dt2icons']
    blob = bytes.fromhex(dt2['code']['blob'])
    got = h.r(CHUNK, len(blob))
    check(results, 'dt2icons chunk present', len(got) == len(blob), f'{len(blob)} B')
    check(results, 'dt2icons stub code @chunk+0', got[:T_OFF] == blob[:T_OFF],
          'first 0x50 B' + ('' if got[:T_OFF] == blob[:T_OFF] else ' DIFFER'))

    labels = {name: va(v) for name, v in dt2['labels'].items() if name.startswith('plane_')}
    t, desc_ok, pair_ok = dt2_descriptor_pairing(got, labels)
    in_chunk = all(CHUNK <= v < CHUNK + len(blob) for v in t)
    check(results, 'T table (6 descriptor VAs in-chunk)', in_chunk,
          ' '.join(f'{v:#x}' for v in t))

    planes_ok = True
    for p in dt2['assets']['planes']:
        o = va(dt2['labels'][f'plane_{p["name"]}']) - CHUNK   # the label IS the slot VA
        slot = got[o:o + emu_env.PLANE_BYTES]
        planes_ok &= hashlib.sha256(slot).hexdigest() == p['sha256']
    check(results, 'dt2icons descriptors (vtable/geometry/flag)', desc_ok)
    check(results, 'dt2icons descriptor->plane pairing (T[id-5] order)', pair_ok)
    check(results, 'dt2icons 8 plane slots sha-match spec pins', planes_ok,
          'byte-identical to the build-time donor injection' if planes_ok else 'DRIFT')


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


def icon_stub_skip(k, cfkit, mc, results):
    """ids 0..4: bare rts, registers preserved, zero writes, one ret word."""
    h, uc = k.h, k.h.uc
    try:
        for ident in range(5):
            _icon_stub_one(k, h, uc, cfkit, mc, ident, results)
    except Exception as exc:                                       # noqa: BLE001
        check(results, 'icon stub skip path executable', False, f'{type(exc).__name__}: {exc}')


def _icon_stub_one(k, h, uc, cfkit, mc, ident, results):
    """One synthetic-frame call of the icon stub for a single id (ids 0..4)."""
    saved = [uc.reg_read(x) for x in cfkit.REGS]
    pc_saved = uc.reg_read(mc.UC_M68K_REG_PC)
    plant = b''.join(emu_env.be(0xA5A50000 + i) for i in range((WIN_HI - WIN_LO) // 4))
    h.w(WIN_LO, plant)
    h.w(SP0, emu_env.be(cfkit.CALL_RET))       # the planted return word at [sp+0]
    uc.reg_write(mc.UC_M68K_REG_D0, ident)
    for reg, v in (('D2', 0xD2D2D2D2), ('D3', 0xD3D3D3D3), ('D4', 0xD4D4D4D4)):
        uc.reg_write(getattr(mc, f'UC_M68K_REG_{reg}'), v)
    uc.reg_write(mc.UC_M68K_REG_A7, SP0)
    before = h.r(WIN_LO, WIN_HI - WIN_LO)
    k.h.fastemu.run_until(h.m, emu_env.DT2ICONS_CHUNK, cfkit.CALL_RET, 5_000_000)
    pc = uc.reg_read(mc.UC_M68K_REG_PC)
    a7 = uc.reg_read(mc.UC_M68K_REG_A7)
    d0 = uc.reg_read(mc.UC_M68K_REG_D0)
    d2 = uc.reg_read(mc.UC_M68K_REG_D2)
    d3 = uc.reg_read(mc.UC_M68K_REG_D3)
    d4 = uc.reg_read(mc.UC_M68K_REG_D4)
    after = h.r(WIN_LO, WIN_HI - WIN_LO)
    for x, v in zip(cfkit.REGS, saved):
        uc.reg_write(x, v)
    uc.reg_write(mc.UC_M68K_REG_PC, pc_saved)
    ok = (pc == cfkit.CALL_RET and a7 == SP0 + 4 and d0 == ident
          and (d2, d3, d4) == (0xD2D2D2D2, 0xD3D3D3D3, 0xD4D4D4D4)
          and before == after)
    detail = f'pc={pc:#x} a7={a7:#x} d0={d0} writes={"none" if before == after else "YES"}'
    check(results, f'icon stub id={ident}: rts-to-CALL_RET, regs kept, no writes', ok, detail)


def icon_stub_done2(k, cfkit, mc, results):
    """done2 (ids > 10 unsigned, plus id=-1 -- blss tests X/Z, so unsigned
    0xFFFFFFFF is not < 4 and -1 falls through to done2): the bare stock
    early-return epilogue (moveml/lea/rts) at the saved-block base.
    Final-review finding 1: previously byte-pinned only; the shipped second
    addq made the epilogue run at sp+4 -- restoring the wrong slots and
    rts-ing into the caller's frame -- so this path is now driven on a
    synthetic frame."""
    h, uc = k.h, k.h.uc
    try:
        for ident in DONE2_IDS:
            _done2_one(k, h, uc, cfkit, mc, ident, results)
    except Exception as exc:                                       # noqa: BLE001
        check(results, 'done2 path executable', False, f'{type(exc).__name__}: {exc}')


def _done2_one(k, h, uc, cfkit, mc, ident, results):
    """One synthetic-frame call of the icon stub's done2 routing."""
    saved = [uc.reg_read(x) for x in cfkit.REGS]
    pc_saved = uc.reg_read(mc.UC_M68K_REG_PC)
    h.w(WIN_LO, b''.join(emu_env.be(0xA5A50000 + i) for i in range((WIN_HI - WIN_LO) // 4)))
    h.w(SP0, emu_env.be(cfkit.CALL_RET)
        + emu_env.be(D2_MARK) + emu_env.be(D3_MARK) + emu_env.be(D4_MARK)
        + emu_env.be(cfkit.CALL_RET))     # jsr ret | saved d2-d4 | drawer ret
    uc.reg_write(mc.UC_M68K_REG_D0, ident & 0xFFFFFFFF)
    for reg, v in (('D2', D2_MARK), ('D3', D3_MARK), ('D4', D4_MARK)):
        uc.reg_write(getattr(mc, f'UC_M68K_REG_{reg}'), v)
    uc.reg_write(mc.UC_M68K_REG_A7, SP0)
    before = h.r(WIN_LO, WIN_HI - WIN_LO)
    k.h.fastemu.run_until(h.m, emu_env.DT2ICONS_CHUNK, cfkit.CALL_RET, 5_000_000)
    pc = uc.reg_read(mc.UC_M68K_REG_PC)
    a7 = uc.reg_read(mc.UC_M68K_REG_A7)
    d0 = uc.reg_read(mc.UC_M68K_REG_D0)
    d2 = uc.reg_read(mc.UC_M68K_REG_D2)
    d3 = uc.reg_read(mc.UC_M68K_REG_D3)
    d4 = uc.reg_read(mc.UC_M68K_REG_D4)
    after = h.r(WIN_LO, WIN_HI - WIN_LO)
    for x, v in zip(cfkit.REGS, saved):
        uc.reg_write(x, v)
    uc.reg_write(mc.UC_M68K_REG_PC, pc_saved)
    want_a7 = SP0 + 20                      # done2: jsr ret + 12-B saved block
    ok = (pc == cfkit.CALL_RET and a7 == want_a7
          and d0 == (ident & 0xFFFFFFFF) and (d2, d3, d4) == (D2_MARK, D3_MARK, D4_MARK)
          and before == after)
    detail = (f'pc={pc:#x} a7={a7:#x} d0={d0:#x} done2 '
              f'writes={"none" if before == after else "YES"}')
    check(results, f'icon stub id={ident}: done2 routing -- '
                   'clean rts, d2-d4 restored, no writes', ok, detail)


def icon_stub_draw(k, cfkit, mc, results):
    """The draw path (ids 5..10) through the stub's real code AND the stock
    tail function. Final-review finding 1: previously byte-pinned and
    statically paired only. d2 points at a zeroed SPARE stand-in, so the
    stock function takes its early-exit branch and rts back through the
    planted drawer-ret slot; the staged descriptor proves the per-id
    T-table selection dynamically."""
    h, uc = k.h, k.h.uc
    try:
        h.w(D2PTR, b'\0' * 64)
        for ident in DRAW_IDS:
            _draw_one(k, h, uc, cfkit, mc, ident, results)
    except Exception as exc:                                       # noqa: BLE001
        check(results, 'draw path executable', False, f'{type(exc).__name__}: {exc}')


def _draw_one(k, h, uc, cfkit, mc, ident, results):
    """One synthetic-frame draw-path call of the icon stub for a single id."""
    saved = [uc.reg_read(x) for x in cfkit.REGS]
    pc_saved = uc.reg_read(mc.UC_M68K_REG_PC)
    h.w(WIN_LO, b''.join(emu_env.be(0xA5A50000 + i) for i in range((WIN_HI - WIN_LO) // 4)))
    h.w(SP0, emu_env.be(cfkit.CALL_RET)
        + emu_env.be(D2_MARK) + emu_env.be(D3_MARK) + emu_env.be(D4_MARK)
        + emu_env.be(cfkit.CALL_RET))
    uc.reg_write(mc.UC_M68K_REG_D0, ident)
    for reg, v in (('D2', D2PTR), ('D3', D3_MARK), ('D4', D4_MARK)):
        uc.reg_write(getattr(mc, f'UC_M68K_REG_{reg}'), v)
    uc.reg_write(mc.UC_M68K_REG_A7, SP0)
    k.h.fastemu.run_until(h.m, emu_env.DT2ICONS_CHUNK, cfkit.CALL_RET, 5_000_000)
    pc = uc.reg_read(mc.UC_M68K_REG_PC)
    a7 = uc.reg_read(mc.UC_M68K_REG_A7)
    d2 = uc.reg_read(mc.UC_M68K_REG_D2)
    d3 = uc.reg_read(mc.UC_M68K_REG_D3)
    d4 = uc.reg_read(mc.UC_M68K_REG_D4)
    want_desc = int.from_bytes(h.r(emu_env.DT2ICONS_CHUNK + T_OFF + 4 * (ident - 5), 4), 'big')
    staged = struct.unpack('>4I', h.r(SP0 + 20, 16))   # d2 | descriptor | d3+2 | d4-1
    for x, v in zip(cfkit.REGS, saved):
        uc.reg_write(x, v)
    uc.reg_write(mc.UC_M68K_REG_PC, pc_saved)
    ok = (pc == cfkit.CALL_RET and a7 == SP0 + 20
          and (d2, d3, d4) == (D2_MARK, D3_MARK, D4_MARK)
          and staged == (D2PTR, want_desc,
                         (D3_MARK + 2) & 0xFFFFFFFF, (D4_MARK - 1) & 0xFFFFFFFF))
    detail = (f'pc={pc:#x} a7={a7:#x} desc={staged[1]:#x} T[{ident - 5}]={want_desc:#x}'
              + ('' if ok else f' staged={tuple(f"{x:#x}" for x in staged)}'))
    check(results, f'icon stub id={ident} draw: T[{ident - 5}] descriptor staged, '
                   'clean rts through the stock tail', ok, detail)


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
                 for name in ('groupsep', 'uileds', 'dt2icons')}
    except (OSError, ValueError) as exc:
        print(f'FAIL: cannot read the V1.1 specs: {exc}', file=sys.stderr)
        return 2

    cfkit = emu_env.import_cfkit()          # verifies the pinned fingerprint first
    import unicorn.m68k_const as mc
    k = emu_env.boot_kit(cfkit, image, out)

    results = []
    presence_checks(k, specs, results)
    group_sweep(k, results)
    icon_stub_skip(k, cfkit, mc, results)
    icon_stub_done2(k, cfkit, mc, results)
    icon_stub_draw(k, cfkit, mc, results)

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