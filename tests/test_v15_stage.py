"""V1.5 stage contracts -- the V1.4 set + lfowaves (dnfw's LFO-waves mod:
seven new LFO waveforms -- STEP, PULS, NOIS, TRAP and three swappable
wavetables -- after RAND, with waveform-derived glyphs; upstream
hardware-passed 2026-09-17; Approach A: the upstream blob placed
byte-identical at its assembled VAs, stamp V1.5).

Synthetic class (always runs): argument-refusal paths of
``build(v15=True, ...)``, including the v11/v12/v13/v14 pairwise
exclusions with v15.

Real-parent class (skipIf; R028 parent present on this machine -- a silent
skip is a defect): one shared full V1.5 build serves the contract tests --
identity/mod order (ten mods, lfowaves last), the six-extent chunk map
(lfowaves first, dst ascending), the version-scoped reservation's src chain
(first chunk at copier + 160; V1.4 stays at copier + 128 -- provably
scoped), copier 136 B (N == 6) + bootstrap jmp retarget, stamp uniqueness
(b'V1.5'), every spec edit landed (the three plockfix>sampfix
supersessions pinned as in V1.4; lfowaves adds none), the lfowaves blob
verbatim at its placed src with 0x46780000 riding in the copier's extent
table (the Approach A image-side contract -- the dst VA is a runtime VA,
outside the image's range), determinism, the flipped-guard refusal path,
and the carry-over invariants (the V1.4 nine mods byte-identical to a
same-session V1.4 build; the p-lock fix's bytes intact in the V1.5 image).
"""

import hashlib
import importlib.util
import json
import os
import re
import shutil
import struct
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


stage = _load_module('v15_stage', ROOT/'port/mods/build_dn2_v1_mods.py')
v1_specs = _load_module('v1_specs_v15stage', ROOT/'port/mods/specs.py')
v11_specs = _load_module('v11_specs_v15stage', ROOT/'port/mods/specs_v11.py')
v13_specs = _load_module('v13_specs_v15stage', ROOT/'port/mods/specs_v13.py')
v14_specs = _load_module('v14_specs_v15stage', ROOT/'port/mods/specs_v14.py')
v15_specs = _load_module('v15_specs_v15stage', ROOT/'port/mods/specs_v15.py')

# Real R028 parent (env-overridable, house style of
# tests/test_v1_stage.py / tests/test_v1_scan.py).
PARENT = Path(os.environ.get('DN2_R028_DIR', '/Users/nikov/IA/build/r028-p2'))

BASE = stage.BASE
STAMP_OFF = stage.v1_image.STAMP_VA - BASE
JMP_OFF = stage.v1_image.BOOTSTRAP_JMP_VA - BASE

# Build order: the V1.4 set (nine mods) then lfowaves -- specs_v15's one
# mod, last (SPECS_V12 + SPECS_V11 + SPECS_V13 + SPECS_V14 + SPECS_V15).
MOD_IDS = ['directjump', 'midiarp', 'reloadconfirm', 'lfolength',
           'groupsep', 'uileds', 'sampfix', 'sysmeter', 'plockfix',
           'lfowaves']

# The six chunk dst VAs, ascending (the chunk_map order). lfowaves's
# 0x46780000 is the runtime VA the copier's sixth extent targets -- the
# Approach A placement of the hardware-passed upstream blob.
EXPECTED_CHUNK_DST = {'lfowaves': 0x46780000, 'directjump': 0x46790000,
                      'sysmeter': 0x467A0000, 'lfolength': 0x467B0000,
                      'midiarp': 0x467D0000, 'reloadconfirm': 0x467E0000}
EXPECTED_CHUNK_ORDER = ['lfowaves', 'directjump', 'sysmeter', 'lfolength',
                        'midiarp', 'reloadconfirm']

# The V1.5 reservation (plan Global Constraints; Task 4's scoped table).
RESERVATION_V15 = 160

# The p-lock fix's byte-level contract (carried from tests/test_v14_stage.py:
# V1.5 inherits the V1.4 set, so these bytes must survive untouched).
DEFER_TAIL_VAS = (1074155532, 1074155688, 1074155872)   # 0x4006500C/A8/0x40065160
STOCK_TAIL = '4eb940055ca6'
TRAMPOLINE = (1076419264, '206f0004422802684ef940055ca6')   # 0x4028DAC0, 14 B
FIXB_SITE = (1074128966, '47abf274')                       # 0x4005E846


class V15BuildArgumentsSynthetic(unittest.TestCase):
    """build(v15=True, ...) argument discipline -- no parent."""

    def setUp(self):
        tmp = Path(tempfile.mkdtemp(prefix='dn2-v15-stage-'))
        self.addCleanup(shutil.rmtree, tmp, True)
        self.parent = tmp/'parent'
        self.out = tmp/'out'

    def test_v15_without_parent_refuses(self):
        with self.assertRaises(FileNotFoundError):
            stage.build(self.parent, self.out, v15=True)

    def test_v15_with_mods_refuses(self):
        # No partial V1.5 selection: the build is the full mod set or nothing.
        with self.assertRaisesRegex(ValueError, 'mods'):
            stage.build(self.parent, self.out, v15=True, mods='lfowaves')

    def test_v15_with_proof_zone_refuses(self):
        with self.assertRaisesRegex(ValueError, 'proof'):
            stage.build(self.parent, self.out, v15=True, proof_zone=True)

    def test_v11_and_v15_mutually_exclusive(self):
        with self.assertRaisesRegex(ValueError, 'mutually exclusive'):
            stage.build(self.parent, self.out, v11=True, v15=True)

    def test_v12_and_v15_mutually_exclusive(self):
        with self.assertRaisesRegex(ValueError, 'mutually exclusive'):
            stage.build(self.parent, self.out, v12=True, v15=True)

    def test_v13_and_v15_mutually_exclusive(self):
        with self.assertRaisesRegex(ValueError, 'mutually exclusive'):
            stage.build(self.parent, self.out, v13=True, v15=True)

    def test_v14_and_v15_mutually_exclusive(self):
        with self.assertRaisesRegex(ValueError, 'mutually exclusive'):
            stage.build(self.parent, self.out, v14=True, v15=True)


class V15StageRealParent(unittest.TestCase):
    """Full V1.5 build contracts against the real R028 parent.
    MUST run where the parent exists -- a silent skip is a defect. One
    shared build serves the contract tests; determinism, the carry-over
    and the refusal path get their own builds."""

    @classmethod
    def setUpClass(cls):
        missing = [p for p in (PARENT/'main-os.bin', PARENT/'build-receipt.json',
                               PARENT/'ram_map.txt', PARENT/'fn_new_map.txt',
                               PARENT/'expanded/main-os.bin')
                   if not p.is_file()]
        if missing:
            raise unittest.SkipTest(
                'R028 parent absent: '
                f'{", ".join(str(p) for p in missing)}')
        cls.directory = Path(tempfile.mkdtemp(prefix='dn2-v15-stage-'))
        cls.addClassCleanup(shutil.rmtree, cls.directory, True)
        cls.out = cls.directory/'build'
        cls.doc = stage.build(PARENT, cls.out, v15=True)
        cls.staged = (cls.out/'main-os.bin').read_bytes()
        cls.intended = (cls.out/'expanded/main-os.bin').read_bytes()

    @staticmethod
    def _spec(mod_id):
        if mod_id in v15_specs.SPECS_V15:
            return v15_specs.load(mod_id)
        if mod_id in v14_specs.SPECS_V14:
            return v14_specs.load(mod_id)
        if mod_id in v13_specs.SPECS_V13:
            return v13_specs.load(mod_id)
        if mod_id in v11_specs.SPECS_V11:
            return v11_specs.load(mod_id)
        return v1_specs.load(mod_id)

    def test_build_identity_and_mod_order(self):
        doc = self.doc
        self.assertEqual(doc['build'], 'V1.5')
        # The staged image re-expands to the intended projection (the
        # stage's own contract, re-checked independently).
        self.assertEqual(stage.reexpand(self.staged), self.intended)
        self.assertEqual([m['id'] for m in doc['mods_applied']], MOD_IDS)
        for entry in doc['mods_applied']:
            spec = self._spec(entry['id'])
            self.assertEqual(entry['edits'], spec['edits'])
            self.assertEqual(entry['guards'], spec['guards'])

    def test_six_extent_chunk_map_and_placement(self):
        doc = self.doc
        chunk_map = doc['chunk_map']
        self.assertEqual(len(chunk_map), 6)
        # dst ascending: lfowaves's 0x46780000 sorts first.
        self.assertEqual([e['id'] for e in chunk_map], EXPECTED_CHUNK_ORDER)
        for entry in chunk_map:
            self.assertEqual(int(entry['dst_va'], 16),
                             EXPECTED_CHUNK_DST[entry['id']])
        lfowaves = chunk_map[0]
        self.assertEqual(lfowaves['dst_va'], '0x46780000')
        spec = v15_specs.load('lfowaves')
        blob = bytes.fromhex(spec['code']['blob'])
        self.assertEqual(len(blob), 2740)
        self.assertEqual(lfowaves['bytes'], len(blob))
        self.assertEqual(lfowaves['sha256'], hashlib.sha256(blob).hexdigest())

        # The reservation is version-scoped: V1.5 reserves 160 B (the
        # six-extent copier uses 136 B), every other build keeps 128.
        self.assertEqual(stage.v1_copier.reservation('V1.5'), RESERVATION_V15)
        self.assertEqual(stage.v1_copier.reservation(None), 128)
        self.assertEqual(stage.v1_copier.reservation('V1.4'), 128)

        # Copier at the parent image end (computed, not hardcoded); the
        # src chain derives from the reservation: the first chunk sits at
        # copier + 160, each later src at the previous src + size (aligned).
        parent_image_end = BASE + (PARENT/'expanded/main-os.bin').stat().st_size
        self.assertEqual(int(doc['placement']['copier'], 16), parent_image_end)
        copier_va = int(doc['copier']['va'], 16)
        self.assertEqual(copier_va, parent_image_end)
        cursor = copier_va + RESERVATION_V15
        for entry in chunk_map:
            src = int(entry['src_va'], 16)
            self.assertEqual(src, cursor,
                             f"{entry['id']} src_va is not on the "
                             'reservation-derived chain')
            cursor = (src + entry['bytes'] + 3) & ~3
            spec = self._spec(entry['id'])
            blob = bytes.fromhex(spec['code']['blob'])
            off = src - BASE
            self.assertEqual(self.intended[off:off + len(blob)], blob,
                             f"{entry['id']} blob not verbatim at its src VA")

        # The copier over the six placed extents, at the V1.5 budget.
        triples = sorted((int(e['src_va'], 16), int(e['dst_va'], 16),
                          e['bytes']) for e in chunk_map)
        expected_copier = stage.v1_copier.generate(
            triples, max_bytes=RESERVATION_V15)
        self.assertEqual(doc['copier']['bytes'], len(expected_copier))
        self.assertEqual(doc['copier']['sha256'],
                         hashlib.sha256(expected_copier).hexdigest())
        self.assertEqual(self.intended[copier_va - BASE:
                                       copier_va - BASE + len(expected_copier)],
                         expected_copier)

    def test_copier_is_six_extents_and_retargets_bootstrap(self):
        doc = self.doc
        self.assertEqual(doc['copier']['bytes'], 136)   # 64 B code + 6x12 B
        copier_va = int(doc['copier']['va'], 16)
        off = copier_va - BASE
        # move.l #6,%d1 at copier+0x0C -- the extent count the copier loops.
        self.assertEqual(self.intended[off + 0x0C:off + 0x12],
                         b'\x22\x3c' + struct.pack('>I', 6))
        # The default 128 B budget would refuse the six-extent copier: the
        # V1.5 path only works through the version-scoped reservation.
        with self.assertRaisesRegex(ValueError, 'exceeds 128 B'):
            stage.v1_copier.generate(
                sorted((int(e['src_va'], 16), int(e['dst_va'], 16), e['bytes'])
                       for e in doc['chunk_map']))
        # Bootstrap jmp retargeted to the copier (ruling B2).
        self.assertEqual(self.intended[JMP_OFF:JMP_OFF + 6],
                         b'\x4e\xf9' + struct.pack('>I', copier_va))

    def test_every_spec_edit_landed(self):
        # Every edit across the 10 V1.5 specs lands. lfowaves adds no
        # supersessions; the three intentional ones are V1.4's: plockfix
        # reverts sampfix's three defer-tail redirects at the same VAs
        # (last writer wins; the superseded set and order are asserted,
        # not tolerated blindly).
        writers = {}
        superseded = []
        for mod_id in MOD_IDS:
            for edit in self._spec(mod_id)['edits']:
                va = int(edit['va'], 0) if isinstance(edit['va'], str) \
                    else int(edit['va'])
                if va in writers:
                    superseded.append((va, writers[va][0], mod_id))
                writers[va] = (mod_id, bytes.fromhex(edit['new']))
        self.assertEqual({va for va, _, _ in superseded},
                         set(DEFER_TAIL_VAS))
        for va, old, new in superseded:
            self.assertEqual((old, new), ('sampfix', 'plockfix'),
                             f'0x{va:08x} superseded outside the Fix A revert')
        for va, (mod_id, new) in sorted(writers.items()):
            off = va - BASE
            self.assertEqual(self.intended[off:off + len(new)], new,
                             f'{mod_id} edit at 0x{va:08x} did not land '
                             '(or a later edit superseded it wrongly)')

    def test_lfowaves_blob_lands_byte_identical(self):
        # The Approach A contract, image side: the spec's complete 2,740 B
        # blob appears verbatim at its placed src VA, and 0x46780000 -- the
        # runtime VA the upstream blob was assembled for -- rides in the
        # copier's extent table (the dst is a runtime VA, outside the
        # image's range, so the table entry is where it is pinned in the
        # delivered bytes).
        spec = v15_specs.load('lfowaves')
        blob = bytes.fromhex(spec['code']['blob'])
        entry = next(e for e in self.doc['chunk_map'] if e['id'] == 'lfowaves')
        src = int(entry['src_va'], 16)
        off = src - BASE
        self.assertEqual(self.intended[off:off + len(blob)], blob,
                         'the lfowaves blob is not byte-identical at its '
                         'placed src (Approach A broken)')
        copier_va = int(self.doc['copier']['va'], 16)
        table = copier_va - BASE + 0x40   # the copier's extent table
        first = struct.unpack('>III', self.intended[table:table + 12])
        self.assertEqual(first, (src, EXPECTED_CHUNK_DST['lfowaves'],
                                 len(blob)))

    def test_stamp_v15_is_unique_in_the_expanded_image(self):
        self.assertEqual(self.intended[STAMP_OFF:STAMP_OFF + 4], b'V1.5')
        self.assertEqual(self.doc['stamp'],
                         {'va': '0x4037ffa8', 'before': b'R028'.hex(),
                          'after': '56312e35'})
        # Uniqueness: exactly one V1.5 marker in the whole expanded image,
        # at STAMP_VA; no older version markers remain.
        hits = [m.start() for m in re.finditer(re.escape(b'V1.5'),
                                               self.intended)]
        self.assertEqual(hits, [STAMP_OFF])
        for older in (b'V1.0', b'V1.1', b'V1.2', b'V1.3', b'V1.4'):
            self.assertEqual(self.intended.count(older), 0)
        runtime = (self.out/'runtime.bin').read_bytes()
        self.assertEqual(runtime[stage.v1_image.MARKER_OFFSET:
                                 stage.v1_image.MARKER_OFFSET + 4], b'V1.5')

    def test_deterministic_two_v15_builds(self):
        out_b = self.directory/'build-b'
        doc_b = stage.build(PARENT, out_b, v15=True)
        # Determinism signal: main_sha256 + every receipt top-level field
        # (never the receipt file hash), plus the image bytes themselves.
        self.assertEqual(doc_b['main_sha256'], self.doc['main_sha256'])
        self.assertEqual(set(doc_b), set(self.doc))
        for key in self.doc:
            self.assertEqual(doc_b[key], self.doc[key],
                             f'receipt top-level field {key!r} differs')
        self.assertEqual((out_b/'main-os.bin').read_bytes(), self.staged)
        self.assertEqual((out_b/'expanded/main-os.bin').read_bytes(),
                         self.intended)

    def test_refusal_flipped_lfowaves_guard_writes_nothing(self):
        # Fixture: a throwaway specs_v15 copy with one flipped guard byte
        # in lfowaves.json and its SOURCE.json pin re-matched -- so the
        # refusal comes from the guard check, not the pin check. The stage's
        # V1.5 loader is pointed at the fixture and restored.
        fixture = self.directory/'fixture'
        fixture.mkdir()
        shutil.copytree(ROOT/'port/mods/specs_v15', fixture/'specs_v15')
        shutil.copyfile(ROOT/'port/mods/specs_v15.py',
                        fixture/'specs_v15.py')
        spec_path = fixture/'specs_v15'/'lfowaves.json'
        spec = json.loads(spec_path.read_text())
        guard = spec['guards'][0]
        flipped = bytearray(bytes.fromhex(guard['bytes']))
        flipped[0] ^= 0xFF
        guard['bytes'] = flipped.hex()
        spec_path.write_text(json.dumps(spec, indent=2) + '\n')
        source = json.loads((fixture/'specs_v15'/'SOURCE.json').read_text())
        source['files']['lfowaves.json']['sha256'] = \
            hashlib.sha256(spec_path.read_bytes()).hexdigest()
        (fixture/'specs_v15'/'SOURCE.json').write_text(
            json.dumps(source, indent=2) + '\n')

        saved = stage.v15_specs
        stage.v15_specs = _load_module('v15_specs_fixture_v15',
                                       fixture/'specs_v15.py')
        try:
            out = self.directory/'refused'
            with self.assertRaises(ValueError) as ctx:
                stage.build(PARENT, out, v15=True)
            self.assertIn('lfowaves', str(ctx.exception))
            self.assertFalse(out.exists())
        finally:
            stage.v15_specs = saved

    def test_carry_over_invariants(self):
        # V1.5 = V1.4 + lfowaves: the V1.4 nine mods' edits are
        # byte-identical to a same-session V1.4 build's receipt, the
        # p-lock fix's bytes are intact in the V1.5 image, and the V1.4
        # build still places its chunks at copier + 128 -- the version-scoped
        # reservation is provably scoped (review focus #3).
        out14 = self.directory/'build-v14'
        doc14 = stage.build(PARENT, out14, v14=True)
        self.assertEqual(self.doc['mods_applied'][:9], doc14['mods_applied'])
        self.assertEqual(doc14['build'], 'V1.4')

        # The V1.4 placement: copier at the parent image end, chunks on the
        # 128 B chain (test_v14_stage.py::EXPECTED_PLACEMENT's facts).
        parent_image_end = BASE + (PARENT/'expanded/main-os.bin').stat().st_size
        copier14 = int(doc14['placement']['copier'], 16)
        self.assertEqual(copier14, parent_image_end)
        cursor = copier14 + 128
        for entry in doc14['chunk_map']:
            src = int(entry['src_va'], 16)
            self.assertEqual(src, cursor,
                             'the V1.4 build moved off the 128 B chain -- '
                             'the reservation is not provably scoped')
            cursor = (src + entry['bytes'] + 3) & ~3

        # The p-lock fix's bytes in the V1.5 image (the V1.4 lineage).
        for va in DEFER_TAIL_VAS:
            off = va - BASE
            self.assertEqual(self.intended[off:off + 6].hex(), STOCK_TAIL,
                             f'0x{va:08x} did not carry the stock tail '
                             '(the p-lock fix regressed)')
        tramp = bytes.fromhex(TRAMPOLINE[1])
        off = TRAMPOLINE[0] - BASE
        self.assertEqual(self.intended[off:off + len(tramp)], tramp,
                         'the sampfix trampoline was disturbed; the V1.4 '
                         'lineage must leave Fix A intact as dead code')
        off = FIXB_SITE[0] - BASE
        self.assertEqual(self.intended[off:off + 4].hex(), FIXB_SITE[1],
                         'Fix B must be untouched in the V1.5 image')


if __name__ == '__main__':
    unittest.main()