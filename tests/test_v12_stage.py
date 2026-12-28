"""V1.2 stage contracts -- the V1.1 build minus sendloop (the meter-lag fix).

Synthetic class (always runs): argument-refusal paths of
``build(v12=True, ...)``, including the v11/v12 mutual exclusion. Real-parent
class (skipIf; R028 parent present on this machine -- a silent skip is a
defect): one shared full V1.2 build serves the contract tests -- identity/mod
order (seven mods, no sendloop), the sendloop site STOCK in the expanded image
(the fix itself), chunk map + placement identical to V1.1 (sendloop is
edit-only and contributed no chunk), stamp uniqueness (b'V1.2'), every spec
edit landed, determinism, and the flipped-guard refusal path.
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


stage = _load_module('v12_stage', ROOT/'port/mods/build_dn2_v1_mods.py')
v1_specs = _load_module('v1_specs_v12stage', ROOT/'port/mods/specs.py')
v11_specs = _load_module('v11_specs_v12stage', ROOT/'port/mods/specs_v11.py')

# Real R028 parent (env-overridable, house style of
# tests/test_v1_stage.py / tests/test_v1_scan.py).
PARENT = Path(os.environ.get('DN2_R028_DIR', '/Users/nikov/IA/build/r028-p2'))

BASE = stage.BASE
STAMP_OFF = stage.v1_image.STAMP_VA - BASE
JMP_OFF = stage.v1_image.BOOTSTRAP_JMP_VA - BASE
SENDLOOP_SITE = 0x400CF912      # specs/sendloop.json site (24-B in-place edit)

# Build order: the four dnfw mods minus sendloop, then the UI mods. sendloop
# is excluded by specs.SPECS_V12 (owner hardware A/B 2026-12-28: sendloop
# caused the recorder/track meter-lag regression; its removal fixed the lag).
# Placement is identical to V1.1 -- sendloop carried no chunk, so the four
# vendored chunks + copier are planned exactly as before.
MOD_IDS = ['directjump', 'midiarp', 'reloadconfirm', 'lfolength',
           'groupsep', 'uileds', 'sampfix']


class V12BuildArgumentsSynthetic(unittest.TestCase):
    """build(v12=True, ...) argument discipline -- no parent."""

    def setUp(self):
        tmp = Path(tempfile.mkdtemp(prefix='dn2-v12-stage-'))
        self.addCleanup(shutil.rmtree, tmp, True)
        self.parent = tmp/'parent'
        self.out = tmp/'out'

    def test_v12_without_parent_refuses(self):
        with self.assertRaises(FileNotFoundError):
            stage.build(self.parent, self.out, v12=True)

    def test_v12_with_mods_refuses(self):
        # No partial V1.2 selection: the build is the full mod set or nothing.
        with self.assertRaisesRegex(ValueError, 'mods'):
            stage.build(self.parent, self.out, v12=True, mods='directjump')

    def test_v12_with_proof_zone_refuses(self):
        with self.assertRaisesRegex(ValueError, 'proof'):
            stage.build(self.parent, self.out, v12=True, proof_zone=True)

    def test_v11_and_v12_mutually_exclusive(self):
        with self.assertRaisesRegex(ValueError, 'mutually exclusive'):
            stage.build(self.parent, self.out, v11=True, v12=True)


class V12StageRealParent(unittest.TestCase):
    """Full V1.2 build contracts against the real R028 parent.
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
        cls.directory = Path(tempfile.mkdtemp(prefix='dn2-v12-stage-'))
        cls.addClassCleanup(shutil.rmtree, cls.directory, True)
        cls.out = cls.directory/'build'
        cls.doc = stage.build(PARENT, cls.out, v12=True)
        cls.staged = (cls.out/'main-os.bin').read_bytes()
        cls.intended = (cls.out/'expanded/main-os.bin').read_bytes()

    @staticmethod
    def _spec(mod_id):
        return (v11_specs.load(mod_id) if mod_id in v11_specs.SPECS_V11
                else v1_specs.load(mod_id))

    def test_build_identity_and_mod_order(self):
        doc = self.doc
        self.assertEqual(doc['build'], 'V1.2')
        # The staged image re-expands to the intended projection (the
        # stage's own contract, re-checked independently).
        self.assertEqual(stage.reexpand(self.staged), self.intended)
        self.assertEqual([m['id'] for m in doc['mods_applied']], MOD_IDS)
        for entry in doc['mods_applied']:
            spec = self._spec(entry['id'])
            self.assertEqual(entry['edits'], spec['edits'])
            self.assertEqual(entry['guards'], spec['guards'])

    def test_sendloop_absent_and_its_site_is_stock(self):
        # The V1.2 contract itself: sendloop is not applied, and its 24-byte
        # site remains STOCK in the expanded image (the meter-lag fix).
        self.assertNotIn('sendloop',
                         [m['id'] for m in self.doc['mods_applied']])
        spec = v1_specs.load('sendloop')
        off = SENDLOOP_SITE - BASE
        stock = bytes.fromhex(spec['stock_hex'])
        self.assertEqual(len(stock), 24)
        self.assertEqual(self.intended[off:off + len(stock)], stock,
                         'sendloop site is not stock in the V1.2 image')

    def test_chunk_map_placement_identical_to_v11(self):
        doc = self.doc
        chunk_map = doc['chunk_map']
        # The same four vendored chunks as V1.1, same dst VAs, same copier
        # placement -- sendloop carried no chunk, so the plan is unchanged.
        self.assertEqual(len(chunk_map), 4)
        self.assertEqual([e['id'] for e in chunk_map],
                         ['directjump', 'lfolength', 'midiarp',
                          'reloadconfirm'])
        self.assertEqual(doc['placement']['chunks'],
                         {'directjump': '0x403aa440',
                          'lfolength': '0x403aa8ec',
                          'midiarp': '0x403aa9f0',
                          'reloadconfirm': '0x403aac40'})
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

        # Copier: the four-extent copier over the plan extents.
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

    def test_stamp_v12_is_unique_in_the_expanded_image(self):
        self.assertEqual(self.intended[STAMP_OFF:STAMP_OFF + 4], b'V1.2')
        self.assertEqual(self.doc['stamp'],
                         {'va': '0x4037ffa8', 'before': b'R028'.hex(),
                          'after': '56312e32'})
        # Uniqueness: exactly one V1.2 marker in the whole expanded image,
        # at STAMP_VA; no older version markers remain.
        hits = [m.start() for m in re.finditer(re.escape(b'V1.2'),
                                               self.intended)]
        self.assertEqual(hits, [STAMP_OFF])
        self.assertEqual(self.intended.count(b'V1.1'), 0)
        self.assertEqual(self.intended.count(b'V1.0'), 0)
        runtime = (self.out/'runtime.bin').read_bytes()
        self.assertEqual(runtime[stage.v1_image.MARKER_OFFSET:
                                 stage.v1_image.MARKER_OFFSET + 4], b'V1.2')

    def test_every_spec_edit_landed_in_the_expanded_image(self):
        # Every edit across the 7 V1.2 specs lands on a distinct VA (the
        # UI specs' machinery is unchanged from V1.1 -- groupsep, uileds and
        # sampfix carry their own named-site tests in test_v11_stage.py).
        writers = {}
        dupes = []
        for mod_id in MOD_IDS:
            for edit in self._spec(mod_id)['edits']:
                va = int(edit['va'], 0) if isinstance(edit['va'], str) \
                    else int(edit['va'])
                if va in writers:
                    dupes.append(va)
                writers[va] = (mod_id, bytes.fromhex(edit['new']))
        self.assertEqual(dupes, [])
        for va, (mod_id, new) in sorted(writers.items()):
            off = va - BASE
            self.assertEqual(self.intended[off:off + len(new)], new,
                             f'{mod_id} edit at 0x{va:08x} did not land '
                             '(or a later edit superseded it wrongly)')

    def test_deterministic_two_v12_builds(self):
        out_b = self.directory/'build-b'
        doc_b = stage.build(PARENT, out_b, v12=True)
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

    def test_refusal_flipped_groupsep_guard_writes_nothing(self):
        # Fixture: a throwaway specs_v11 copy with one flipped guard byte
        # in groupsep.json and its SOURCE.json pin re-matched -- so the
        # refusal comes from the guard check, not the pin check. The stage's
        # V1.1 loader is pointed at the fixture and restored.
        fixture = self.directory/'fixture'
        fixture.mkdir()
        shutil.copytree(ROOT/'port/mods/specs_v11', fixture/'specs_v11')
        shutil.copyfile(ROOT/'port/mods/specs_v11.py',
                        fixture/'specs_v11.py')
        spec_path = fixture/'specs_v11'/'groupsep.json'
        spec = json.loads(spec_path.read_text())
        guard = spec['guards'][0]
        flipped = bytearray(bytes.fromhex(guard['bytes']))
        flipped[0] ^= 0xFF
        guard['bytes'] = flipped.hex()
        spec_path.write_text(json.dumps(spec, indent=2) + '\n')
        source = json.loads((fixture/'specs_v11'/'SOURCE.json').read_text())
        source['files']['groupsep.json']['sha256'] = \
            hashlib.sha256(spec_path.read_bytes()).hexdigest()
        (fixture/'specs_v11'/'SOURCE.json').write_text(
            json.dumps(source, indent=2) + '\n')

        saved = stage.v11_specs
        stage.v11_specs = _load_module('v11_specs_fixture_v12',
                                       fixture/'specs_v11.py')
        try:
            out = self.directory/'refused'
            with self.assertRaises(ValueError) as ctx:
                stage.build(PARENT, out, v12=True)
            self.assertIn('groupsep', str(ctx.exception))
            self.assertFalse(out.exists())
        finally:
            stage.v11_specs = saved


if __name__ == '__main__':
    unittest.main()