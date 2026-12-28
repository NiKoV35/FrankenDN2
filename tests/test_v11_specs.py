"""specs_v11 loader contracts: pin discipline before any V1.1 spec lands.

Mirrors tests/test_v1_specs.py's pattern for the vendored dnfw loader, with
one difference: the V1.1 specs are frankendn2-original (own SOURCE.json
pins, no dnfw provenance), and they land one-per-task (Tasks 2-4), so the
tests here are written to stay valid across that rollout: absence-conditional
where a spec has not landed yet, fixture-based for the drift/missing-pin
paths that must hold from the first task.
"""

import hashlib
import importlib.util
import json
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


v11 = _load('v11_specs', ROOT/'port/mods/specs_v11.py')


def _spec_path(mod_id):
    return v11.SPECS_V11_DIR/f'{mod_id}.json'


class V11Specs(unittest.TestCase):
    def test_specs_v11_ids(self):
        # V1.1 mod set: groupsep + uileds + sampfix. dt2icons was dropped
        # by owner 2026-12-19 ("I don't need it") and its spec, pin and the
        # donor-injection machinery were removed from the tree 2026-12-28;
        # the historical records (the emulator record; git history keeps the
        # old V1.1 manifests) keep its story.
        self.assertEqual(v11.SPECS_V11, ('groupsep', 'uileds', 'sampfix'))

    def test_load_rejects_unknown_mod_id(self):
        with self.assertRaises(ValueError):
            v11.load('nosuchmod')

    def test_unlanded_spec_refuses_to_load(self):
        # Task-1 state: nothing pinned yet, so load() must refuse. Once a
        # spec lands (Tasks 2-4) its content tests take over and this skips.
        for mod_id in v11.SPECS_V11:
            if _spec_path(mod_id).exists():
                continue
            with self.assertRaises(ValueError):
                v11.load(mod_id)

    def test_drifted_pin_refuses_load_and_verify(self):
        # Self-contained fixture: a groupsep.json with a wrong pin in a
        # throwaway copy of the tree. Proves the drift path from Task 1,
        # before the real spec exists.
        with tempfile.TemporaryDirectory() as directory:
            mods = Path(directory)/'mods'
            shutil.copytree(ROOT/'port/mods', mods)
            copy = _load('v11_specs_copy', mods/'specs_v11.py')
            (mods/'specs_v11/groupsep.json').write_text('{}')
            source = json.loads((mods/'specs_v11/SOURCE.json').read_text())
            source['files']['groupsep.json'] = {'sha256': '0'*64,
                                                'source': 'test fixture'}
            (mods/'specs_v11/SOURCE.json').write_text(json.dumps(source))
            with self.assertRaises(ValueError):
                copy.load('groupsep')
            with self.assertRaises(ValueError):
                copy.verify_pins()

    def test_missing_pin_refuses_to_load(self):
        with tempfile.TemporaryDirectory() as directory:
            mods = Path(directory)/'mods'
            shutil.copytree(ROOT/'port/mods', mods)
            copy = _load('v11_specs_copy', mods/'specs_v11.py')
            (mods/'specs_v11/groupsep.json').write_text('{}')
            # SOURCE.json keeps its empty files map: no pin for groupsep.
            with self.assertRaises(ValueError):
                copy.load('groupsep')

    def test_verify_pins_passes_when_all_three_landed(self):
        missing = [mod_id for mod_id in v11.SPECS_V11
                   if not _spec_path(mod_id).exists()]
        if missing:
            self.skipTest(f'specs not yet landed: {missing}')
        self.assertIsNone(v11.verify_pins())


# Final bytes of the groupsep stub edit, verified by objdump -D round-trip
# against the plan's listing (8-bit branches; hand-encoded, see ledger).
GROUPSEP_STOCK = ('202f00040c800000000a62100c8000000004670470014e75'
                  '70024e7570004e75000000000000')
GROUPSEP_NEW = ('202f00040c800000000a62160c8000000004670662087001'
                '4e7570034e7570024e7570004e75')


# uileds, DS0059 root-cause fix (2026-12-19): the 76 B LED wrapper and the
# LedHandler slot retarget are GONE -- the deep claim path was the
# exception's root cause. The mod is now two immediate-only patches to
# FUN_400FA408's shared-tail dark-writes: the [UP]/[DOWN] arrow LEDs
# (ids 15/16) flip from stock's per-frame off-white (pea 0x71 / pea 0x1)
# to lit magenta (pea 0x61 / pea 0x2); the id immediates and the SET_LED
# call layout are untouched -- zero added stack depth, the handler path
# V1.0-identical plus the immediates. UNGATED by owner decision: the
# dark-write runs in the pattern view AND bank selection, so the arrows
# light magenta in both. The 16 B guards are the stock windows around each
# site (both pea immediates + the id pea + the SET_LED call start), so
# drift in the id or the call layout is caught even though the edit itself
# is 8 bytes (two pea immediates).
UILEDS_DARK_STOCK = '4878007148780001'     # pea #0x71 (white); pea #0x1 (off)
UILEDS_DARK_NEW = '4878006148780002'       # pea #0x61 (magenta); pea #0x2 (lit)
UILEDS_GUARD_ID15 = '48780071487800014878000f2f004e93'
UILEDS_GUARD_ID16 = '4878007148780001487800102f004e93'


class UiledsSpec(unittest.TestCase):
    def test_uileds_spec_content(self):
        spec = v11.load('uileds')
        self.assertEqual(len(spec['edits']), 2)
        edits = {e['va']: e for e in spec['edits']}
        # The two shared-tail dark-write sites: [UP] id 15 @0x400FA630,
        # [DOWN] id 16 @0x400FA646 -- the same 8-byte immediate flip at both.
        for site in (0x400FA630, 0x400FA646):
            edit = edits[site]
            self.assertEqual(edit['stock'], UILEDS_DARK_STOCK)
            self.assertEqual(edit['new'], UILEDS_DARK_NEW)
            self.assertEqual(len(bytes.fromhex(edit['stock'])), 8)
            self.assertEqual(len(bytes.fromhex(edit['new'])), 8)
        guards = {g['va']: g['bytes'] for g in spec['guards']}
        self.assertEqual(guards[0x400FA630], UILEDS_GUARD_ID15)
        self.assertEqual(guards[0x400FA646], UILEDS_GUARD_ID16)
        # The wrapper/retarget era is gone: nothing targets the group-stub
        # padding or the LedHandler vtable slot any more.
        self.assertNotIn(0x40338730, edits)
        self.assertNotIn(0x4020097C, edits)

    def test_uileds_pin_matches_file(self):
        pins = json.loads((v11.SPECS_V11_DIR/'SOURCE.json').read_text())['files']
        data = (v11.SPECS_V11_DIR/'uileds.json').read_bytes()
        self.assertEqual(pins['uileds.json']['sha256'],
                         hashlib.sha256(data).hexdigest())


class GroupsepSpec(unittest.TestCase):
    def test_groupsep_spec_content(self):
        spec = v11.load('groupsep')
        self.assertEqual(len(spec['edits']), 1)
        edit = spec['edits'][0]
        self.assertEqual(edit['va'], 0x40338708)
        self.assertEqual(edit['stock'], GROUPSEP_STOCK)
        self.assertEqual(edit['new'], GROUPSEP_NEW)
        self.assertEqual(len(bytes.fromhex(GROUPSEP_STOCK)), 38)
        self.assertEqual(len(bytes.fromhex(GROUPSEP_NEW)), 38)
        guards = {g['va']: g['bytes'] for g in spec['guards']}
        self.assertEqual(guards[0x40338708], GROUPSEP_STOCK)
        self.assertEqual(guards[0x40059274], '4ef947a5e16c')

    def test_groupsep_pin_matches_file(self):
        pins = json.loads((v11.SPECS_V11_DIR/'SOURCE.json').read_text())['files']
        data = (v11.SPECS_V11_DIR/'groupsep.json').read_bytes()
        self.assertEqual(pins['groupsep.json']['sha256'],
                         hashlib.sha256(data).hexdigest())


# sampfix -- two fixes, both hardware-trialled:
#
# Fix A (busy-clear, owner-approved 2026-12-19, shipped V1.1b): the defer
# family (defer-A/B/C at 0x40064F90/0x40065022/0x400650BE) sets the owner
# busy byte ($6c(ctx)+$268) via set_busy but never resets it -- the only two
# busy-clear sites are gated and do not fire on a fresh-boot sample load --
# so busy stays stuck and the SYN-page SAMP turn only walks the list cursor
# instead of opening the context layer (a page round-trip heals it by
# reconstructing the owner with +$268 zeroed). The fix is a busy-clear
# trampoline in the CAVE spare (the 56 B of zeros after the fixed 80 B entry
# wrapper at 0x4028DA70) plus three 6 B jsr repoints at the defer tails, so
# each defer clears busy FIRST (so the notify clear-slots tail-jumps into
# sees it clear) then runs the original clear-slots. Trampoline hand-
# assembled with the pinned m68k-linux-gnu-as and objdump -D round-trip
# verified instruction-for-instruction; the jmp tail leaves the stack
# exactly as the original clear-slots call left it, so each defer epilogue
# is byte-for-byte unchanged.
#
# Fix B (graft registration, 2026-12-27, shipped V1.1c; V1.1d 2026-12-28):
# the same symptom on a freshly loaded sample machine has a second root
# cause -- the get-pair hand-out delivers the stock pair, so the page never
# reaches the opened state (registry node + view slots) and the D-turn node
# walker keeps offering the boot stock view. The fix is a rebuilt source-
# page-route block (604 B at runtime cave VA 0x47ABF174, file 0x399310)
# plus seven 4 B repoints wiring the stock open/get/destroy paths and the
# route cache into it; source_page_register replicates the open path's five
# field writes at the first hand-out of the cached graft pair. V1.1d adds
# the counterbook the stock open path gives at 0x4005E8BE when it installs
# page+0xC0 -- `addq.l #1,8(wrapper)` (52a90008): without it the first page
# switch releases a +8 the cache still owns (measured underflow to
# 0xFFFFFFFF -> release-fn1 use-after-free -> EXCEPTION DS0059 on hardware,
# the two regressions the owner reported after the V1.1c flash).
SAMPFIX_TRAMP_VA = 0x4028DAC0            # CAVE + 80 (0x4028DA70 + 0x50)
SAMPFIX_TRAMP = ('206f0004' '42280268' '4ef940055ca6')
SAMPFIX_DEFER_TAILS = (0x4006500C, 0x400650A8, 0x40065160)
SAMPFIX_TAIL_STOCK = '4eb940055ca6'      # jsr clear-slots (0x40055CA6)
SAMPFIX_TAIL_NEW = '4eb94028dac0'        # jsr sampfix_tramp

# Fix B: the seven route repoints (4 B target words) and the 604 B rebuilt
# route block (0x40399710 = file 0x399310 = runtime cave 0x47ABF174).
SAMPFIX_REPOINT_VAS = (0x4005E846, 0x4005D150, 0x4019E9C4, 0x403A939C,
                       0x403A93A6, 0x403A9360, 0x403A9406)
SAMPFIX_REPOINT_TARGETS = {'47abf274', '47abf29c', '47abf3a0', '47abf3bc',
                           '47abf3c0', '47abf3c8', '47abf174'}
SAMPFIX_CAVE_VA = 0x40399710
SAMPFIX_CAVE_LEN = 604                   # 600 B stock spare + 4 B (V1.1d)
SAMPFIX_CAVE_PROLOGUE = '4e56ffd0'       # link.w %a6,#-48
SAMPFIX_CAVE_REFCOUNT_FIX = '52a90008'   # addq.l #1,8(%a1) -- V1.1d


class SampfixSpec(unittest.TestCase):
    def test_sampfix_spec_content(self):
        spec = v11.load('sampfix')
        self.assertEqual(len(spec['edits']), 12)
        edits = {e['va']: e for e in spec['edits']}
        # Fix A -- the trampoline: 14 B in the CAVE spare; stock is zero.
        tramp = edits[SAMPFIX_TRAMP_VA]
        self.assertEqual(tramp['stock'], '00' * 14)
        self.assertEqual(tramp['new'], SAMPFIX_TRAMP)
        self.assertEqual(len(bytes.fromhex(SAMPFIX_TRAMP)), 14)
        # Fix A -- the three defer-tail repoints (defer-A/B/C).
        for va in SAMPFIX_DEFER_TAILS:
            edit = edits[va]
            self.assertEqual(edit['stock'], SAMPFIX_TAIL_STOCK)
            self.assertEqual(edit['new'], SAMPFIX_TAIL_NEW)
            self.assertEqual(len(bytes.fromhex(edit['stock'])), 6)
            self.assertEqual(len(bytes.fromhex(edit['new'])), 6)
        # Fix B -- the seven route repoints: 4 B target words into the
        # rebuilt block, nothing else in the edit set.
        self.assertEqual(set(edits) - {SAMPFIX_TRAMP_VA, SAMPFIX_CAVE_VA}
                         - set(SAMPFIX_DEFER_TAILS), set(SAMPFIX_REPOINT_VAS))
        targets = set()
        for va in SAMPFIX_REPOINT_VAS:
            edit = edits[va]
            self.assertEqual(len(bytes.fromhex(edit['new'])), 4)
            targets.add(edit['new'])
        self.assertEqual(targets, SAMPFIX_REPOINT_TARGETS)
        # Fix B -- the rebuilt route block: 604 B in the verified zero
        # spare; block prologue + the V1.1d graft-wrapper +8 page-slot
        # refcount increment (exactly once).
        cave = edits[SAMPFIX_CAVE_VA]
        self.assertEqual(cave['stock'], '00' * SAMPFIX_CAVE_LEN)
        cave_new = bytes.fromhex(cave['new'])
        self.assertEqual(len(cave_new), SAMPFIX_CAVE_LEN)
        self.assertTrue(cave_new.startswith(
            bytes.fromhex(SAMPFIX_CAVE_PROLOGUE)))
        self.assertEqual(cave['new'].count(SAMPFIX_CAVE_REFCOUNT_FIX), 1)
        # Guards mirror every edit: 12 guards, one per edit VA.
        guards = {g['va']: g['bytes'] for g in spec['guards']}
        self.assertEqual(set(guards), set(edits))
        self.assertEqual(guards[SAMPFIX_TRAMP_VA], '00' * 14)
        self.assertEqual(guards[SAMPFIX_CAVE_VA], '00' * SAMPFIX_CAVE_LEN)
        for va in SAMPFIX_DEFER_TAILS:
            self.assertEqual(guards[va], SAMPFIX_TAIL_STOCK)
        for va in SAMPFIX_REPOINT_VAS:
            self.assertEqual(guards[va], edits[va]['stock'])

    def test_sampfix_pin_matches_file(self):
        pins = json.loads((v11.SPECS_V11_DIR/'SOURCE.json').read_text())['files']
        data = (v11.SPECS_V11_DIR/'sampfix.json').read_bytes()
        self.assertEqual(pins['sampfix.json']['sha256'],
                         hashlib.sha256(data).hexdigest())


if __name__ == '__main__':
    unittest.main()