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
import struct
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
        # V1.1b mod set: dt2icons dropped by owner ("I don't need it"),
        # sampfix (busy-clear Fix A) added. dt2icons.json + its SOURCE.json
        # pin stay in the tree as pinned history; it is no longer selected.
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


# sampfix (Fix A, owner-approved 2026-12-19): the defer family (defer-A/B/C
# at 0x40064F90/0x40065022/0x400650BE) sets the owner busy byte
# ($6c(ctx)+$268) via set_busy but never resets it -- the only two busy-clear
# sites are gated and do not fire on a fresh-boot sample load -- so busy stays
# stuck and the SYN-page SAMP turn only walks the list cursor instead of
# opening the context layer (a page round-trip heals it by reconstructing the
# owner with +$268 zeroed). The fix is a busy-clear trampoline in the CAVE
# spare (the 56 B of zeros after the fixed 80 B entry wrapper at 0x4028DA70)
# plus three 6 B jsr repoints at the defer tails, so each defer clears busy
# FIRST (so the notify clear-slots tail-jumps into sees it clear) then runs
# the original clear-slots. Trampoline hand-assembled with the pinned
# m68k-linux-gnu-as and objdump -D round-trip verified instruction-for-
# instruction; it leaves the stack exactly as the original clear-slots call
# left it, so each defer epilogue is byte-for-byte unchanged.
SAMPFIX_TRAMP_VA = 0x4028DAC0            # CAVE + 80 (0x4028DA70 + 0x50)
SAMPFIX_TRAMP = ('206f0004' '42280268' '4ef940055ca6')
SAMPFIX_DEFER_TAILS = (0x4006500C, 0x400650A8, 0x40065160)
SAMPFIX_TAIL_STOCK = '4eb940055ca6'      # jsr clear-slots (0x40055CA6)
SAMPFIX_TAIL_NEW = '4eb94028dac0'        # jsr sampfix_tramp


class SampfixSpec(unittest.TestCase):
    def test_sampfix_spec_content(self):
        spec = v11.load('sampfix')
        self.assertEqual(len(spec['edits']), 4)
        edits = {e['va']: e for e in spec['edits']}
        # The trampoline: 14 B in the CAVE spare; stock is zero there.
        tramp = edits[SAMPFIX_TRAMP_VA]
        self.assertEqual(tramp['stock'], '00' * 14)
        self.assertEqual(tramp['new'], SAMPFIX_TRAMP)
        self.assertEqual(len(bytes.fromhex(SAMPFIX_TRAMP)), 14)
        # The three defer-tail repoints (defer-A/B/C).
        for va in SAMPFIX_DEFER_TAILS:
            edit = edits[va]
            self.assertEqual(edit['stock'], SAMPFIX_TAIL_STOCK)
            self.assertEqual(edit['new'], SAMPFIX_TAIL_NEW)
            self.assertEqual(len(bytes.fromhex(edit['stock'])), 6)
            self.assertEqual(len(bytes.fromhex(edit['new'])), 6)
        guards = {g['va']: g['bytes'] for g in spec['guards']}
        self.assertEqual(guards[SAMPFIX_TRAMP_VA], '00' * 14)
        for va in SAMPFIX_DEFER_TAILS:
            self.assertEqual(guards[va], SAMPFIX_TAIL_STOCK)

    def test_sampfix_pin_matches_file(self):
        pins = json.loads((v11.SPECS_V11_DIR/'SOURCE.json').read_text())['files']
        data = (v11.SPECS_V11_DIR/'sampfix.json').read_bytes()
        self.assertEqual(pins['sampfix.json']['sha256'],
                         hashlib.sha256(data).hexdigest())


# Final bytes of the dt2icons icon stub (80 B region: 78 B code + 2 B nop
# pad, T table 4-aligned after). Hand-encoded per the Task-2 ruling: 8-bit
# branches only, objdump -D round-trip verified instruction-for-instruction
# at 0x467A0000 (Task 4). The shared `addql #4,%sp` at 0x06 drops the stub's
# own jsr ret (sp -> the saved d2-d4 block base, the stock epilogue's frame);
# done2 is then the bare stock early-return epilogue (0x4005933C:
# moveml/lea/rts). The done2-side second `588f` shipped by Task 4 was a
# final-review defect (moveml read the wrong slots and rts jumped into the
# caller's frame); fixed to a nop -- the bhis target 0x42 is unchanged and
# the blob length/offsets are untouched. The draw path replicates the stock
# case tail (0x400592D6..0x40059336) byte-for-byte with the descriptor
# pointer in d1 (stock uses d0; d1 is free under the hook).
DT2ICONS_STUB = ('0c400004' '633a' '588f' '0c40000a' '6234' '41f9467a0050'
                 '5b80' '22300c00' '42af0020' '5384' '5483' '2f44001c'
                 '2f410014' '2f430018' '2f420010' '4cd7001c' '4fef000c'
                 '4ef9401157fc' '4e75' '4e71' '4cd7001c' '4fef000c' '4e75'
                 '4e71')

DT2ICONS_CHUNK_VA = 0x467A0000
DT2ICONS_TABLE_OFF = 0x50        # 6 descriptor-pointer longwords
DT2ICONS_DESC_OFF = 0x68         # 4 descriptors x 28 B
DT2ICONS_PLANES_OFF = 0xD8       # 8 plane slots x 44 B (ZERO in spec blob)
DT2ICONS_BLOB_LEN = 568

DT2ICONS_HOOK_STOCK = '7204b280657e'   # moveq #4,%d1; cmpl %d0,%d1; bcss
DT2ICONS_HOOK_NEW = '4eb9467a0000'     # jsr 0x467A0000 (stub at chunk offset 0)
DT2ICONS_EPILOGUE_STOCK = '4cd7001c4fef000c4e75'  # 0x4005933C early return

# Donor pins (spike B §Q3; donor file offset = donor_va - 0x40000400; donor
# bytes live only in /Users/nikov/IA/build/v1.1-spike/donor-dt2/, pinned here
# as sha256 and injected at build time). NOTE: oneshot_mask, werp_pattern,
# repitch_pattern and grid_pattern are byte-identical in the donor (all
# 11 rows = 0xfe000000: rectangular mask / solid-bar patterns) — verified by
# glyph decode (pattern & mask) against the spike B §Q3 decoded art.
DT2ICONS_DONOR_SHA = '57bb4dfa8df07d846adc72fdb4fb0d3cd3c5680c524bf498338460207e008e7d'
DT2ICONS_DONOR_PLANES = [
    ('oneshot_pattern', 0x402FEA60,
     '06fa5446e2aa05b445d8a6ba7040ce0994f4bbf24cfb60e83425ec24ce8c8acc'),
    ('oneshot_mask', 0x402FEA34,
     '4e30298b57918a3d527bc2a9a043fc197e03f7e9dec1b0354ecc6577ecbda3ba'),
    ('werp_pattern', 0x402EFA74,
     '4e30298b57918a3d527bc2a9a043fc197e03f7e9dec1b0354ecc6577ecbda3ba'),
    ('werp_mask', 0x402EFAA0,
     '9a4941255bd01884d86eddb9247237d9a26e7cdf90f298504668405a85893604'),
    ('repitch_pattern', 0x402F8580,
     '4e30298b57918a3d527bc2a9a043fc197e03f7e9dec1b0354ecc6577ecbda3ba'),
    ('repitch_mask', 0x402F85AC,
     'ce9c960b8c103b316d0dc355d232fa26933c325ab241cade691c48b4b698f0de'),
    ('grid_pattern', 0x402F37DC,
     '4e30298b57918a3d527bc2a9a043fc197e03f7e9dec1b0354ecc6577ecbda3ba'),
    ('grid_mask', 0x402F3808,
     'bb2389e098779e3a791b42c1c517681ccfba765fb17939966ed272a2871eae87'),
]


class Dt2iconsSpec(unittest.TestCase):
    def test_dt2icons_stub_shape(self):
        data = bytes.fromhex(DT2ICONS_STUB)
        self.assertEqual(len(data), 80)
        self.assertEqual(len(data) % 4, 0)

    def test_dt2icons_spec_content(self):
        # dt2icons is no longer in SPECS_V11 (dropped for V1.1b, owner
        # 2026-12-19); the spec + its SOURCE.json pin stay in the tree as
        # pinned history and verify_pins() still enforces the pin. Read the
        # file directly so the history content check survives without
        # re-selecting the mod.
        spec = json.loads(_spec_path('dt2icons').read_text())
        # Hook edit: 6 B jsr over the stock bound-check trio.
        self.assertEqual(len(spec['edits']), 1)
        edit = spec['edits'][0]
        self.assertEqual(edit['va'], 0x400592B8)
        self.assertEqual(edit['stock'], DT2ICONS_HOOK_STOCK)
        self.assertEqual(edit['new'], DT2ICONS_HOOK_NEW)
        self.assertEqual(len(bytes.fromhex(edit['stock'])), 6)
        self.assertEqual(len(bytes.fromhex(edit['new'])), 6)
        # Guards: hook site (mirrors the edit) + the early-return epilogue
        # done2 replicates.
        guards = {g['va']: g['bytes'] for g in spec['guards']}
        self.assertEqual(guards[0x400592B8], DT2ICONS_HOOK_STOCK)
        self.assertEqual(guards[0x4005933C], DT2ICONS_EPILOGUE_STOCK)
        # Chunk: code.va, blob length/alignment, stub at offset 0.
        code = spec['code']
        self.assertEqual(code['va'], DT2ICONS_CHUNK_VA)
        blob = bytes.fromhex(code['blob'])
        self.assertEqual(len(blob), DT2ICONS_BLOB_LEN)
        self.assertEqual(len(blob) % 4, 0)
        self.assertEqual(blob[:0x50], bytes.fromhex(DT2ICONS_STUB))
        # T: descriptor pointer table, index = id-5; Werp/Stretch and
        # Grid/Slice share descriptors (owner decision 3).
        desc_va = DT2ICONS_CHUNK_VA + DT2ICONS_DESC_OFF
        plane_va = DT2ICONS_CHUNK_VA + DT2ICONS_PLANES_OFF
        table = [int.from_bytes(blob[DT2ICONS_TABLE_OFF + 4*i:
                                      DT2ICONS_TABLE_OFF + 4*i + 4], 'big')
                 for i in range(6)]
        self.assertEqual(table, [desc_va + 28*k
                                 for k in (0, 1, 1, 2, 3, 3)])
        # D: 4 descriptors x 28 B {vtable, h=11, w=7, rowWords=1, pattern,
        # mask, flag=0}; pattern/mask VAs are the slot VAs.
        for i in range(4):
            off = DT2ICONS_DESC_OFF + 28*i
            fields = struct.unpack('>IIIIIII', blob[off:off + 28])
            self.assertEqual(fields, (0x4020650C, 0x0B, 0x07, 1,
                                      plane_va + 44*(2*i),
                                      plane_va + 44*(2*i + 1), 0))
        # P: 8 plane slots x 44 B, ZERO in the spec blob (donor injection).
        self.assertEqual(blob[DT2ICONS_PLANES_OFF:], b'\x00' * 352)
        # Labels: chunk-relative landmarks consistent with the layout.
        labels = spec['labels']
        self.assertEqual(labels['entry'], DT2ICONS_CHUNK_VA)
        self.assertEqual(labels['table'],
                         DT2ICONS_CHUNK_VA + DT2ICONS_TABLE_OFF)
        # Assets: donor file pin + 8 plane pins in slot order.
        assets = spec['assets']
        self.assertEqual(assets['donor_sha256'], DT2ICONS_DONOR_SHA)
        planes = assets['planes']
        self.assertEqual(len(planes), 8)
        for entry, (name, donor_va, sha) in zip(planes,
                                                DT2ICONS_DONOR_PLANES):
            self.assertEqual(entry['name'], name)
            self.assertEqual(entry['donor_va'], donor_va)
            self.assertEqual(entry['sha256'], sha)

    def test_dt2icons_pin_matches_file(self):
        pins = json.loads((v11.SPECS_V11_DIR/'SOURCE.json').read_text())['files']
        data = (v11.SPECS_V11_DIR/'dt2icons.json').read_bytes()
        self.assertEqual(pins['dt2icons.json']['sha256'],
                         hashlib.sha256(data).hexdigest())


if __name__ == '__main__':
    unittest.main()