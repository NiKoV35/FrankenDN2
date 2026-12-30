"""V1.4 stage contracts -- the V1.3 set + plockfix, the pure revert of
sampfix Fix A's three held-trig defer-tail redirects (the parameter-lock
screen-escape fix: Fix A's trampoline cleared the busy byte -- the p-lock
locked-value display gate -- on every parameter move while a trig was held;
owner hardware bisect 2026-12-30, bug introduced in the V1.1 line).

Synthetic class (always runs): argument-refusal paths of
``build(v14=True, ...)``, including the v11/v12/v13/v14 pairwise exclusions.
Real-parent class (skipIf; R028 parent present on this machine -- a silent
skip is a defect): one shared full V1.4 build serves the contract tests --
identity/mod order (nine mods, plockfix last), chunk map unchanged from V1.3
(five extents; plockfix is edit-only), copier 5-extent + bootstrap jmp
retarget, stamp uniqueness (b'V1.4'), every spec edit landed (with plockfix
intentionally superseding sampfix at the three tail VAs), the plockfix
landing itself (stock tails in the output, trampoline intact as dead code,
Fix B untouched, stock tails in the R028 parent -- the V1.0-clean lineage),
determinism, and the flipped-guard refusal path.
"""

import hashlib
import importlib.util
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


stage = _load_module('v14_stage', ROOT/'port/mods/build_dn2_v1_mods.py')
v1_specs = _load_module('v1_specs_v14stage', ROOT/'port/mods/specs.py')
v11_specs = _load_module('v11_specs_v14stage', ROOT/'port/mods/specs_v11.py')
v13_specs = _load_module('v13_specs_v14stage', ROOT/'port/mods/specs_v13.py')
v14_specs = _load_module('v14_specs_v14stage', ROOT/'port/mods/specs_v14.py')

# Real R028 parent (env-overridable, house style of
# tests/test_v1_stage.py / tests/test_v1_scan.py).
PARENT = Path(os.environ.get('DN2_R028_DIR', '/Users/nikov/IA/build/r028-p2'))

BASE = stage.BASE
STAMP_OFF = stage.v1_image.STAMP_VA - BASE
JMP_OFF = stage.v1_image.BOOTSTRAP_JMP_VA - BASE

# Build order: the V1.2 set (four dnfw mods minus sendloop + three UI mods),
# the sysmeter, then plockfix -- the owner's Window-14 release (the p-lock
# screen-escape revert).
MOD_IDS = ['directjump', 'midiarp', 'reloadconfirm', 'lfolength',
           'groupsep', 'uileds', 'sampfix', 'sysmeter', 'plockfix']

# The p-lock fix's byte-level contract (decimal VAs as the specs carry them):
# the three held-trig defer tails, stock = jsr clear-slots 0x40055CA6, the
# V1.1+ bug state = jsr the sampfix trampoline 0x4028DAC0.
DEFER_TAIL_VAS = (1074155532, 1074155688, 1074155872)   # 0x4006500C/A8/0x40065160
STOCK_TAIL = '4eb940055ca6'
BUGGY_TAIL = '4eb94028dac0'
TRAMPOLINE = (1076419264, '206f0004422802684ef940055ca6')   # 0x4028DAC0, 14 B
FIXB_SITE = (1074128966, '47abf274')                       # 0x4005E846

# Chunk placement (scan.plan, deterministic over this parent): IDENTICAL to
# V1.3 -- plockfix is edit-only, no code chunk, so the copier and the five
# chunk extents do not move.
EXPECTED_PLACEMENT = {'copier': '0x403aa3c0',
                      'chunks': {'directjump': '0x403aa440',
                                 'sysmeter': '0x403aa8ec',
                                 'lfolength': '0x403ab4a4',
                                 'midiarp': '0x403ab5a8',
                                 'reloadconfirm': '0x403ab7f8'}}
EXPECTED_CHUNK_DST = {'directjump': 0x46790000, 'sysmeter': 0x467A0000,
                      'lfolength': 0x467B0000, 'midiarp': 0x467D0000,
                      'reloadconfirm': 0x467E0000}


class V14BuildArgumentsSynthetic(unittest.TestCase):
    """build(v14=True, ...) argument discipline -- no parent."""

    def setUp(self):
        tmp = Path(tempfile.mkdtemp(prefix='dn2-v14-stage-'))
        self.addCleanup(shutil.rmtree, tmp, True)
        self.parent = tmp/'parent'
        self.out = tmp/'out'

    def test_v14_without_parent_refuses(self):
        with self.assertRaises(FileNotFoundError):
            stage.build(self.parent, self.out, v14=True)

    def test_v14_with_mods_refuses(self):
        # No partial V1.4 selection: the build is the full mod set or nothing.
        with self.assertRaisesRegex(ValueError, 'mods'):
            stage.build(self.parent, self.out, v14=True, mods='plockfix')

    def test_v14_with_proof_zone_refuses(self):
        with self.assertRaisesRegex(ValueError, 'proof'):
            stage.build(self.parent, self.out, v14=True, proof_zone=True)

    def test_v12_and_v14_mutually_exclusive(self):
        with self.assertRaisesRegex(ValueError, 'mutually exclusive'):
            stage.build(self.parent, self.out, v12=True, v14=True)

    def test_v11_and_v14_mutually_exclusive(self):
        with self.assertRaisesRegex(ValueError, 'mutually exclusive'):
            stage.build(self.parent, self.out, v11=True, v14=True)

    def test_v13_and_v14_mutually_exclusive(self):
        with self.assertRaisesRegex(ValueError, 'mutually exclusive'):
            stage.build(self.parent, self.out, v13=True, v14=True)


class V14StageRealParent(unittest.TestCase):
    """Full V1.4 build contracts against the real R028 parent.
    MUST run where the parent exists -- a silent skip is a defect. One
    shared build serves the contract tests; determinism and the refusal
    path get their own builds."""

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
        cls.directory = Path(tempfile.mkdtemp(prefix='dn2-v14-stage-'))
        cls.addClassCleanup(shutil.rmtree, cls.directory, True)
        cls.out = cls.directory/'build'
        cls.doc = stage.build(PARENT, cls.out, v14=True)
        cls.staged = (cls.out/'main-os.bin').read_bytes()
        cls.intended = (cls.out/'expanded/main-os.bin').read_bytes()

    @staticmethod
    def _spec(mod_id):
        if mod_id in v14_specs.SPECS_V14:
            return v14_specs.load(mod_id)
        if mod_id in v13_specs.SPECS_V13:
            return v13_specs.load(mod_id)
        if mod_id in v11_specs.SPECS_V11:
            return v11_specs.load(mod_id)
        return v1_specs.load(mod_id)

    def test_build_identity_and_mod_order(self):
        doc = self.doc
        self.assertEqual(doc['build'], 'V1.4')
        # The staged image re-expands to the intended projection (the
        # stage's own contract, re-checked independently).
        self.assertEqual(stage.reexpand(self.staged), self.intended)
        self.assertEqual([m['id'] for m in doc['mods_applied']], MOD_IDS)
        for entry in doc['mods_applied']:
            spec = self._spec(entry['id'])
            self.assertEqual(entry['edits'], spec['edits'])
            self.assertEqual(entry['guards'], spec['guards'])

    def test_chunk_map_unchanged_from_v13(self):
        # plockfix is edit-only: the chunk map is byte-for-byte V1.3's --
        # five extents, the same placement, the same copier.
        doc = self.doc
        chunk_map = doc['chunk_map']
        self.assertEqual(len(chunk_map), 5)
        self.assertEqual([e['id'] for e in chunk_map],
                         ['directjump', 'sysmeter', 'lfolength',
                          'midiarp', 'reloadconfirm'])
        self.assertEqual(doc['placement'], EXPECTED_PLACEMENT)
        for entry in chunk_map:
            self.assertEqual(int(entry['dst_va'], 16),
                             EXPECTED_CHUNK_DST[entry['id']])

        parent_image_end = BASE + (PARENT/'expanded/main-os.bin').stat().st_size
        self.assertEqual(int(doc['placement']['copier'], 16), parent_image_end)
        copier_va = int(doc['copier']['va'], 16)
        self.assertEqual(copier_va, parent_image_end)

        # Every chunk lands in the expanded image at its planned src VA,
        # verbatim.
        for entry in chunk_map:
            spec = self._spec(entry['id'])
            blob = bytes.fromhex(spec['code']['blob'])
            off = int(entry['src_va'], 16) - BASE
            self.assertEqual(self.intended[off:off + len(blob)], blob,
                             f"{entry['id']} blob not verbatim at its src VA")
            self.assertEqual(entry['bytes'], len(blob))
            self.assertEqual(entry['sha256'],
                             hashlib.sha256(blob).hexdigest())
            code_va = spec['code']['va']
            code_va = int(code_va, 0) if isinstance(code_va, str) else code_va
            self.assertEqual(int(entry['dst_va'], 16), code_va)

        # Copier: the five-extent copier over the plan extents.
        triples = sorted((int(e['src_va'], 16), int(e['dst_va'], 16),
                          e['bytes']) for e in chunk_map)
        expected_copier = stage.v1_copier.generate(triples)
        self.assertEqual(doc['copier']['bytes'], len(expected_copier))
        self.assertEqual(doc['copier']['sha256'],
                         hashlib.sha256(expected_copier).hexdigest())
        self.assertEqual(self.intended[copier_va - BASE:
                                       copier_va - BASE + len(expected_copier)],
                         expected_copier)

        # Bootstrap jmp retargeted to the copier (ruling B2).
        self.assertEqual(self.intended[JMP_OFF:JMP_OFF + 6],
                         b'\x4e\xf9' + struct.pack('>I', copier_va))

    def test_stamp_v14_is_unique_in_the_expanded_image(self):
        self.assertEqual(self.intended[STAMP_OFF:STAMP_OFF + 4], b'V1.4')
        self.assertEqual(self.doc['stamp'],
                         {'va': '0x4037ffa8', 'before': b'R028'.hex(),
                          'after': '56312e34'})
        # Uniqueness: exactly one V1.4 marker in the whole expanded image,
        # at STAMP_VA; no older version markers remain.
        hits = [m.start() for m in re.finditer(re.escape(b'V1.4'),
                                               self.intended)]
        self.assertEqual(hits, [STAMP_OFF])
        for older in (b'V1.0', b'V1.1', b'V1.2', b'V1.3'):
            self.assertEqual(self.intended.count(older), 0)
        runtime = (self.out/'runtime.bin').read_bytes()
        self.assertEqual(runtime[stage.v1_image.MARKER_OFFSET:
                                 stage.v1_image.MARKER_OFFSET + 4], b'V1.4')

    def test_plockfix_landing_the_p_lock_fix(self):
        # The heart of V1.4. Three assertions:
        # (1) Lineage -- the R028 parent (the V1.0 base, sampfix-free)
        #     carries the stock tails: busy is never cleared on the
        #     held-trig path, so the p-lock locked-value display gate
        #     (busy != 0 at draw time) stays open. V1.0 was hardware-clean.
        # (2) The fix -- the V1.4 output carries the stock tails back: the
        #     three defer-tail redirects point at clear-slots again, exactly
        #     as sampfix's spec recorded them as stock.
        # (3) Reversibility -- sampfix Fix A's trampoline is intact dead
        #     code and Fix B's site is untouched: only the three redirects
        #     were reverted.
        parent_image = (PARENT/'expanded/main-os.bin').read_bytes()
        for va in DEFER_TAIL_VAS:
            off = va - BASE
            self.assertEqual(parent_image[off:off + 6].hex(), STOCK_TAIL,
                             f'0x{va:08x} is not stock in the R028 parent '
                             '(the V1.0-clean lineage is broken)')
            self.assertEqual(self.intended[off:off + 6].hex(), STOCK_TAIL,
                             f'0x{va:08x} did not revert to the stock tail '
                             '(the p-lock screen escape is still live)')
        tramp = bytes.fromhex(TRAMPOLINE[1])
        off = TRAMPOLINE[0] - BASE
        self.assertEqual(self.intended[off:off + len(tramp)], tramp,
                         'the sampfix trampoline was disturbed; the revert '
                         'must leave Fix A intact as dead code')
        off = FIXB_SITE[0] - BASE
        self.assertEqual(self.intended[off:off + 4].hex(), FIXB_SITE[1],
                         'Fix B must be untouched; only Fix A is reverted')

    def test_every_spec_edit_landed_in_the_expanded_image(self):
        # Every edit across the 9 V1.4 specs lands, with exactly three
        # intentional supersessions: plockfix reverts sampfix's three
        # defer-tail redirects at the same VAs (last writer wins; the
        # superseded set and order are asserted, not tolerated blindly).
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

    def test_deterministic_two_v14_builds(self):
        out_b = self.directory/'build-b'
        doc_b = stage.build(PARENT, out_b, v14=True)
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

    def test_refusal_flipped_plockfix_guard_writes_nothing(self):
        # Fixture: a throwaway specs_v14 copy with one flipped guard byte
        # in plockfix.json and its SOURCE.json pin re-matched -- so the
        # refusal comes from the guard check, not the pin check. The stage's
        # V1.4 loader is pointed at the fixture and restored.
        fixture = self.directory/'fixture'
        fixture.mkdir()
        shutil.copytree(ROOT/'port/mods/specs_v14', fixture/'specs_v14')
        shutil.copyfile(ROOT/'port/mods/specs_v14.py',
                        fixture/'specs_v14.py')
        spec_path = fixture/'specs_v14'/'plockfix.json'
        spec = json.loads(spec_path.read_text())
        guard = spec['guards'][0]
        flipped = bytearray(bytes.fromhex(guard['bytes']))
        flipped[0] ^= 0xFF
        guard['bytes'] = flipped.hex()
        spec_path.write_text(json.dumps(spec, indent=2) + '\n')
        source = json.loads((fixture/'specs_v14'/'SOURCE.json').read_text())
        source['files']['plockfix.json']['sha256'] = \
            hashlib.sha256(spec_path.read_bytes()).hexdigest()
        (fixture/'specs_v14'/'SOURCE.json').write_text(
            json.dumps(source, indent=2) + '\n')

        saved = stage.v14_specs
        stage.v14_specs = _load_module('v14_specs_fixture_v14',
                                       fixture/'specs_v14.py')
        try:
            out = self.directory/'refused'
            with self.assertRaises(ValueError) as ctx:
                stage.build(PARENT, out, v14=True)
            self.assertIn('plockfix', str(ctx.exception))
            self.assertFalse(out.exists())
        finally:
            stage.v14_specs = saved


if __name__ == '__main__':
    unittest.main()