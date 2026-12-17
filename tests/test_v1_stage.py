"""Task 8 — V1.0 mod-layer stage contracts (synthetic + real R028 parent).

The synthetic tests pin the fail-fast CLI/input guards that must refuse
before the parent is ever read. The real-parent tests run the full pipeline
against the r028-p2 parent (skipIf pattern; the parent is present on this
machine, so every assertion here RUNS): five-mod build, sendloop-only build
(ruling A1: no copier, no chunk_map, jmp untouched), `--proof-zone`, both
refusal paths (flipped guard byte, corrupted receipt hash), and determinism.
"""

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import struct
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def _load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


v1_stage = _load_module('v1_stage', ROOT/'port/mods/build_dn2_v1_mods.py')
v1_image = _load_module('v1_image_stage', ROOT/'port/mods/image.py')
v1_copier = _load_module('v1_copier_stage', ROOT/'port/mods/copier.py')
v1_specs = _load_module('v1_specs_stage', ROOT/'port/mods/specs.py')

PARENT = Path(os.environ.get('DN2_R028_DIR', '/Users/nikov/IA/build/r028-p2'))
BASE = v1_image.BASE
CUT = v1_image.CUT
STAMP_OFF = v1_image.STAMP_VA - BASE
JMP_OFF = v1_image.BOOTSTRAP_JMP_VA - BASE
JMP_STOCK = v1_image.BOOTSTRAP_JMP_STOCK
# Ruling-A6-style real-parent pins for the r028-p2 parent (full five-mod
# build appends 128+1196+260+592+1208 = 3384 B past the image end).
FULL_TAIL_BYTES = 721316
SENDLOOP_TAIL_BYTES = 717932
IMAGE_END = 0x403AA3C0  # spike §4 append anchor for the r028-p2 parent
CHUNK_LENS = {'directjump': 1196, 'lfolength': 260, 'midiarp': 592,
              'reloadconfirm': 1208}


def _spec_value(spec, key):
    value = spec[key]
    return int(value, 0) if isinstance(value, str) else int(value)


class V1StageSynthetic(unittest.TestCase):
    """Fail-fast input guards that need no R028 parent, so they always run."""

    def test_out_must_not_already_exist(self):
        directory = Path(tempfile.mkdtemp(prefix='dn2-v1-stage-'))
        self.addCleanup(shutil.rmtree, directory, True)
        out = directory/'out'
        out.mkdir()
        with self.assertRaises(FileExistsError):
            v1_stage.build(directory/'absent-parent', out)

    def test_out_must_be_outside_the_repository(self):
        with self.assertRaises(ValueError):
            v1_stage.build(ROOT/'absent-parent', ROOT/'absent-out')

    def test_out_must_be_outside_the_parent(self):
        directory = Path(tempfile.mkdtemp(prefix='dn2-v1-stage-'))
        self.addCleanup(shutil.rmtree, directory, True)
        parent = directory/'parent'
        with self.assertRaises(ValueError):
            v1_stage.build(parent, parent/'v1')

    def test_select_mods_default_and_fixed_order(self):
        self.assertEqual(
            v1_stage._select_mods(None, False),
            ('sendloop', 'directjump', 'midiarp', 'reloadconfirm', 'lfolength'))
        # CLI order is normalized to the fixed spec order.
        self.assertEqual(v1_stage._select_mods('lfolength, sendloop', False),
                         ('sendloop', 'lfolength'))
        self.assertEqual(v1_stage._select_mods(None, True), ())

    def test_select_mods_refuses_unknown_duplicate_and_proof_conflict(self):
        with self.assertRaises(ValueError):
            v1_stage._select_mods('nope', False)
        with self.assertRaises(ValueError):
            v1_stage._select_mods('sendloop,sendloop', False)
        with self.assertRaises(ValueError):
            v1_stage._select_mods('sendloop', True)
        # An empty selection must not silently build a zero-mod "V1.0".
        with self.assertRaises(ValueError):
            v1_stage._select_mods('', False)
        with self.assertRaises(ValueError):
            v1_stage._select_mods(' , ', False)


class V1StageRealParent(unittest.TestCase):
    """The brief's end-to-end assertions against the real R028 parent."""

    def setUp(self):
        missing = [p for p in (PARENT/'main-os.bin', PARENT/'build-receipt.json',
                               PARENT/'expanded/main-os.bin', PARENT/'ram_map.txt',
                               PARENT/'fn_new_map.txt', PARENT/'bootstrap.S')
                   if not p.is_file()]
        if missing:
            self.skipTest(f'R028 parent absent: {", ".join(str(p) for p in missing)}')
        self.directory = Path(tempfile.mkdtemp(prefix='dn2-v1-stage-'))
        self.addCleanup(shutil.rmtree, self.directory, True)

    def _out(self, name='out'):
        return self.directory/name

    def _receipt(self, out):
        return json.loads((out/'build-receipt.json').read_text())

    def _copy_parent(self, name='parent'):
        parent = self.directory/name
        shutil.copytree(PARENT, parent)
        return parent

    def test_full_five_mod_build(self):
        out = self._out('full')
        doc = v1_stage.build(PARENT, out)
        staged = (out/'main-os.bin').read_bytes()
        intended = (out/'expanded/main-os.bin').read_bytes()

        # Output validates via re-expansion == intended.
        self.assertEqual(v1_stage.reexpand(staged), intended)

        # Bootstrap jmp retargeted to the receipt's copier VA (ruling B2).
        # (The jmp VA is in the compressed tail region, so the retarget is
        # observable in the expanded projection; re-expansion below proves
        # the staged image carries it.)
        copier_va = int(doc['copier']['va'], 16)
        self.assertEqual(intended[JMP_OFF:JMP_OFF + 6],
                         b'\x4e\xf9' + struct.pack('>I', copier_va))

        # Stamp: V1.0 at STAMP_VA, receipt field, runtime marker.
        self.assertEqual(intended[STAMP_OFF:STAMP_OFF + 4], b'V1.0')
        self.assertEqual(doc['stamp'], {'va': '0x4037ffa8',
                                        'before': b'R028'.hex(),
                                        'after': '56312e30'})
        runtime = (out/'runtime.bin').read_bytes()
        self.assertEqual(runtime[v1_image.MARKER_OFFSET:
                                 v1_image.MARKER_OFFSET + 4], b'V1.0')
        self.assertEqual(runtime, v1_image.runtime_slice(intended))

        # Chunk map: the four chunked mods, spec lengths, blobs verbatim at
        # their planned source VAs; copier table maps plan extents as
        # (src, dst, len) in VA-ascending order.
        self.assertEqual({e['id']: e['bytes'] for e in doc['chunk_map']},
                         CHUNK_LENS)
        for entry in doc['chunk_map']:
            spec = v1_specs.load(entry['id'])
            blob = bytes.fromhex(spec['code']['blob'])
            off = int(entry['src_va'], 16) - BASE
            self.assertEqual(intended[off:off + len(blob)], blob)
            self.assertEqual(entry['bytes'], len(blob))
            self.assertEqual(entry['sha256'], hashlib.sha256(blob).hexdigest())
            code_va = spec['code']['va']
            code_va = int(code_va, 0) if isinstance(code_va, str) else code_va
            self.assertEqual(int(entry['dst_va'], 16), code_va)
        chunks_sorted = sorted(doc['chunk_map'],
                               key=lambda e: int(e['src_va'], 16))
        self.assertEqual([e['id'] for e in chunks_sorted],
                         ['directjump', 'lfolength', 'midiarp', 'reloadconfirm'])
        triples = [(int(e['src_va'], 16), int(e['dst_va'], 16), e['bytes'])
                   for e in chunks_sorted]
        expected_copier = v1_copier.generate(triples)
        self.assertEqual(doc['copier']['bytes'], len(expected_copier))
        self.assertEqual(doc['copier']['sha256'], hashlib.sha256(expected_copier).hexdigest())
        self.assertEqual(intended[copier_va - BASE:copier_va - BASE + len(expected_copier)],
                         expected_copier)

        # Placement: append layout anchored at the r028-p2 image end.
        self.assertEqual(int(doc['placement']['copier'], 16), IMAGE_END)
        self.assertEqual(doc['placement']['chunks'],
                         {'directjump': '0x403aa440', 'lfolength': '0x403aa8ec',
                          'midiarp': '0x403aa9f0', 'reloadconfirm': '0x403aac40'})

        # Receipt identity fields.
        self.assertEqual(doc['build'], 'V1.0')
        self.assertEqual(doc['main_sha256'], hashlib.sha256(staged).hexdigest())
        self.assertEqual(doc['bytes'], len(staged))
        self.assertEqual(doc['expanded_main_sha256'],
                         hashlib.sha256(intended).hexdigest())
        self.assertEqual(doc['expanded_main_bytes'], len(intended))
        self.assertEqual(doc['parent_main_sha256'],
                         hashlib.sha256((PARENT/'main-os.bin').read_bytes()).hexdigest())
        self.assertEqual(doc['parent_expanded_main_sha256'],
                         hashlib.sha256((PARENT/'expanded/main-os.bin').read_bytes()).hexdigest())
        self.assertEqual([m['id'] for m in doc['mods_applied']],
                         ['sendloop', 'directjump', 'midiarp', 'reloadconfirm', 'lfolength'])
        for entry in doc['mods_applied']:
            spec = v1_specs.load(entry['id'])
            self.assertEqual(entry['edits'], spec['edits'])
            self.assertEqual(entry['guards'], spec['guards'])
        # frame_recorder identity patch carries the stamp hex.
        identity = [p for p in doc['frame_recorder']['patches']
                    if p['name'] == 'identity']
        self.assertEqual(len(identity), 1)
        self.assertEqual(identity[0]['after'], '56312e30')

        # boot_tail mirrors stage_identity's computed fields; the wrapper's
        # expanded operand is the computed appended tail length (721,316).
        meta = doc['boot_tail']
        blob = staged[CUT - BASE:]
        self.assertEqual((out/'tail.aplib').read_bytes(), blob)
        self.assertEqual(meta['stored_bytes'], len(blob))
        self.assertEqual(meta['stored_sha256'], hashlib.sha256(blob).hexdigest())
        self.assertEqual(meta['expanded_tail_bytes'], FULL_TAIL_BYTES)
        self.assertEqual(meta['tail_sha256'],
                         hashlib.sha256(intended[CUT - BASE:]).hexdigest())
        self.assertEqual(meta['wrapper_bytes'], 80)
        wrapper = v1_image.wrapper_bytes(len(blob), FULL_TAIL_BYTES)
        self.assertEqual(meta['wrapper_sha256'], hashlib.sha256(wrapper).hexdigest())
        self.assertEqual(staged[v1_image.CAVE - BASE:
                                v1_image.CAVE - BASE + len(wrapper)], wrapper)
        # Limits.
        self.assertLessEqual(len(blob), v1_image.RUNTIME_BYTES)
        self.assertLessEqual(v1_image.SCRATCH + len(blob), v1_image.RUNTIME_LIMIT)

        # expanded/ projection receipt follows the stage_identity pattern.
        flat = json.loads((out/'expanded'/'build-receipt.json').read_text())
        self.assertNotIn('boot_tail', flat)
        self.assertEqual(flat['main_sha256'], hashlib.sha256(intended).hexdigest())
        self.assertEqual(flat['bytes'], len(intended))
        self.assertEqual(flat['staged_main_sha256'],
                         hashlib.sha256(staged).hexdigest())
        for name in ('ram_map.txt', 'fn_new_map.txt', 'bootstrap.S'):
            self.assertEqual((out/name).read_bytes(), (PARENT/name).read_bytes())
            self.assertEqual((out/'expanded'/name).read_bytes(), (PARENT/name).read_bytes())
        self.assertEqual(doc, self._receipt(out))

    def test_sendloop_only_build(self):
        out = self._out('sendloop')
        doc = v1_stage.build(PARENT, out, mods='sendloop')
        intended = (out/'expanded/main-os.bin').read_bytes()
        staged = (out/'main-os.bin').read_bytes()

        # Bootstrap jmp untouched (the jmp VA is in the compressed tail
        # region; re-expansion below proves the staged image carries it).
        self.assertEqual(intended[JMP_OFF:JMP_OFF + 6], JMP_STOCK)
        self.assertIsNone(doc['copier'])
        self.assertEqual(doc['chunk_map'], [])
        self.assertIsNone(doc['placement']['copier'])
        self.assertEqual(doc['placement']['chunks'], {})

        # sendloop's 24 B applied at the site; stamp present.
        spec = v1_specs.load('sendloop')
        site = int(spec['site'], 16)
        self.assertEqual(intended[site - BASE:site - BASE + 24],
                         bytes.fromhex(spec['new_hex']))
        self.assertEqual(intended[STAMP_OFF:STAMP_OFF + 4], b'V1.0')
        self.assertEqual(doc['stamp']['after'], '56312e30')

        # No append: the projection keeps the parent's length and tail.
        self.assertEqual(len(intended),
                         (PARENT/'expanded/main-os.bin').stat().st_size)
        self.assertEqual(doc['boot_tail']['expanded_tail_bytes'],
                         SENDLOOP_TAIL_BYTES)
        self.assertEqual(v1_stage.reexpand(staged), intended)
        self.assertEqual([m['id'] for m in doc['mods_applied']], ['sendloop'])

    def test_proof_zone_build(self):
        out = self._out('proof')
        doc = v1_stage.build(PARENT, out, proof_zone=True)
        intended = (out/'expanded/main-os.bin').read_bytes()
        staged = (out/'main-os.bin').read_bytes()

        self.assertEqual(doc['build'], 'V1.0-PROOF')
        self.assertEqual(doc['mods_applied'], [])
        self.assertEqual(intended[STAMP_OFF:STAMP_OFF + 4], b'PRF1')
        self.assertEqual(doc['stamp']['after'], '50524631')
        runtime = (out/'runtime.bin').read_bytes()
        self.assertEqual(runtime[v1_image.MARKER_OFFSET:
                                 v1_image.MARKER_OFFSET + 4], b'PRF1')

        # Fill copier over the zone, reached by the retargeted jmp.
        expected = v1_copier.generate_fill(0x46790000, 0x60000, 0xA5)
        copier_va = int(doc['copier']['va'], 16)
        self.assertEqual(doc['copier']['bytes'], len(expected))
        self.assertEqual(intended[copier_va - BASE:copier_va - BASE + len(expected)],
                         expected)
        self.assertEqual(intended[JMP_OFF:JMP_OFF + 6],
                         b'\x4e\xf9' + struct.pack('>I', copier_va))
        self.assertEqual(v1_stage.reexpand(staged), intended)

        # The zone appears as a single fill extent in chunk_map/placement.
        # Zone 0x46790000..0x467EFFFF inclusive = 0x60000 B (the endpoints
        # bind; the Task 8 brief's "(0x6000 B)" gloss is a one-digit slip
        # against them — see the stage's PROOF_ZONE_BYTES comment).
        self.assertEqual(doc['chunk_map'],
                         [{'id': 'proof-zone', 'src_va': '0x46790000',
                           'dst_va': '0x467effff', 'bytes': 0x60000,
                           'sha256': hashlib.sha256(b'\xa5' * 0x60000).hexdigest()}])
        self.assertEqual(doc['placement']['chunks'], {'proof-zone': '0x46790000'})

        # No spec edits: sendloop site and a directjump edit site keep stock.
        sendloop = v1_specs.load('sendloop')
        directjump = v1_specs.load('directjump')
        site = int(sendloop['site'], 16)
        self.assertEqual(intended[site - BASE:site - BASE + 24],
                         bytes.fromhex(sendloop['stock_hex']))
        edit = directjump['edits'][0]
        edit_va = int(edit['va'], 0) if isinstance(edit['va'], str) else edit['va']
        self.assertEqual(intended[edit_va - BASE:edit_va - BASE + 6],
                         bytes.fromhex(edit['stock']))

    def test_refusal_flipped_directjump_guard(self):
        parent = self._copy_parent()
        spec = v1_specs.load('directjump')
        guard = spec['guards'][0]
        va = int(guard['va'], 0) if isinstance(guard['va'], str) else guard['va']
        off = va - BASE
        projection = parent/'expanded'/'main-os.bin'
        flipped = bytearray(projection.read_bytes())
        flipped[off] ^= 0xFF
        projection.write_bytes(bytes(flipped))
        # Receipt hash updated consistently so projection verification passes;
        # the guard mismatch must then refuse at apply time.
        receipt_path = parent/'build-receipt.json'
        receipt = json.loads(receipt_path.read_text())
        receipt['boot_tail']['expanded_main_sha256'] = \
            hashlib.sha256(bytes(flipped)).hexdigest()
        receipt_path.write_text(json.dumps(receipt))

        out = self._out('refused')
        with self.assertRaises(ValueError) as ctx:
            v1_stage.build(parent, out)
        self.assertIn('directjump', str(ctx.exception))
        self.assertFalse(out.exists())

    def test_refusal_corrupt_parent_receipt(self):
        parent = self._copy_parent()
        receipt_path = parent/'build-receipt.json'
        receipt = json.loads(receipt_path.read_text())
        bad = receipt['main_sha256']
        receipt['main_sha256'] = ('0' if bad[0] != '0' else '1') + bad[1:]
        receipt_path.write_text(json.dumps(receipt))

        out = self._out('refused')
        with self.assertRaises(ValueError) as ctx:
            v1_stage.build(parent, out)
        self.assertIn('main_sha256', str(ctx.exception))
        self.assertFalse(out.exists())

    def test_deterministic_two_runs(self):
        out_a, out_b = self._out('a'), self._out('b')
        v1_stage.build(PARENT, out_a)
        v1_stage.build(PARENT, out_b)
        self.assertEqual((out_a/'main-os.bin').read_bytes(),
                         (out_b/'main-os.bin').read_bytes())
        self.assertEqual((out_a/'expanded/main-os.bin').read_bytes(),
                         (out_b/'expanded/main-os.bin').read_bytes())


if __name__ == '__main__':
    unittest.main()
