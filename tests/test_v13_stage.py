"""V1.3 stage contracts -- the V1.2 set + the sysmeter (the dn2-wishes SYSTEM
METER port, CPU+RAM scope, the owner's 2 s VOICE-hold hotkey).

Synthetic class (always runs): argument-refusal paths of
``build(v13=True, ...)``, including the v11/v12/v13 pairwise exclusions.
Real-parent class (skipIf; R028 parent present on this machine -- a silent
skip is a defect): one shared full V1.3 build serves the contract tests --
identity/mod order (eight mods, sysmeter last), chunk map = five extents with
sysmeter at 0x467A0000, copier 5-extent + bootstrap jmp retarget, stamp
uniqueness (b'V1.3'), every spec edit landed, determinism, and the
flipped-guard refusal path. Sysmeter-specific: the meter hooks the parent's
OWN accounting machinery (the R028 parent already carries the dn2-wishes
counters re-anchored to 1.11 -- the spec's guards pin those three sites and
the POLL edit chains through the baseline's redraw wrapper), the MTR1
state contract holds (mtr_state 256 zero bytes in the blob), and the code
blob round-trips under BOTH objdump decoders (the build script's --check).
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


stage = _load_module('v13_stage', ROOT/'port/mods/build_dn2_v1_mods.py')
v1_specs = _load_module('v1_specs_v13stage', ROOT/'port/mods/specs.py')
v11_specs = _load_module('v11_specs_v13stage', ROOT/'port/mods/specs_v11.py')
v13_specs = _load_module('v13_specs_v13stage', ROOT/'port/mods/specs_v13.py')

# Real R028 parent (env-overridable, house style of
# tests/test_v1_stage.py / tests/test_v1_scan.py).
PARENT = Path(os.environ.get('DN2_R028_DIR', '/Users/nikov/IA/build/r028-p2'))

BASE = stage.BASE
STAMP_OFF = stage.v1_image.STAMP_VA - BASE
JMP_OFF = stage.v1_image.BOOTSTRAP_JMP_VA - BASE

# Build order: the V1.2 set (four dnfw mods minus sendloop + three UI mods),
# then the sysmeter -- the owner's Window-13 release (CPU+RAM scope).
MOD_IDS = ['directjump', 'midiarp', 'reloadconfirm', 'lfolength',
           'groupsep', 'uileds', 'sampfix', 'sysmeter']

# The sysmeter's three hook sites and the parent machinery it reads:
POLL_SITE = 0x4002E464
POLL_WRAPPER = '4eb947a53f2c'        # the baseline's redraw-request wrapper jsr
BL_ACCOUNTING_SITES = (0x40000438, 0x40025E3E, 0x40027B82)   # switch / t_in stamp / ISR exit

# Chunk placement (scan.plan, deterministic over this parent): copier at the
# parent image end, chunks packed past it in dst-VA order -- sysmeter's 0x467A
# slot lands between directjump (0x4679) and lfolength (0x467B).
EXPECTED_PLACEMENT = {'copier': '0x403aa3c0',
                      'chunks': {'directjump': '0x403aa440',
                                 'sysmeter': '0x403aa8ec',
                                 'lfolength': '0x403ab4a4',
                                 'midiarp': '0x403ab5a8',
                                 'reloadconfirm': '0x403ab7f8'}}
EXPECTED_CHUNK_DST = {'directjump': 0x46790000, 'sysmeter': 0x467A0000,
                      'lfolength': 0x467B0000, 'midiarp': 0x467D0000,
                      'reloadconfirm': 0x467E0000}


class V13BuildArgumentsSynthetic(unittest.TestCase):
    """build(v13=True, ...) argument discipline -- no parent."""

    def setUp(self):
        tmp = Path(tempfile.mkdtemp(prefix='dn2-v13-stage-'))
        self.addCleanup(shutil.rmtree, tmp, True)
        self.parent = tmp/'parent'
        self.out = tmp/'out'

    def test_v13_without_parent_refuses(self):
        with self.assertRaises(FileNotFoundError):
            stage.build(self.parent, self.out, v13=True)

    def test_v13_with_mods_refuses(self):
        # No partial V1.3 selection: the build is the full mod set or nothing.
        with self.assertRaisesRegex(ValueError, 'mods'):
            stage.build(self.parent, self.out, v13=True, mods='sysmeter')

    def test_v13_with_proof_zone_refuses(self):
        with self.assertRaisesRegex(ValueError, 'proof'):
            stage.build(self.parent, self.out, v13=True, proof_zone=True)

    def test_v12_and_v13_mutually_exclusive(self):
        with self.assertRaisesRegex(ValueError, 'mutually exclusive'):
            stage.build(self.parent, self.out, v12=True, v13=True)

    def test_v11_and_v13_mutually_exclusive(self):
        with self.assertRaisesRegex(ValueError, 'mutually exclusive'):
            stage.build(self.parent, self.out, v11=True, v13=True)


class V13StageRealParent(unittest.TestCase):
    """Full V1.3 build contracts against the real R028 parent.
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
        cls.directory = Path(tempfile.mkdtemp(prefix='dn2-v13-stage-'))
        cls.addClassCleanup(shutil.rmtree, cls.directory, True)
        cls.out = cls.directory/'build'
        cls.doc = stage.build(PARENT, cls.out, v13=True)
        cls.staged = (cls.out/'main-os.bin').read_bytes()
        cls.intended = (cls.out/'expanded/main-os.bin').read_bytes()

    @staticmethod
    def _spec(mod_id):
        if mod_id in v13_specs.SPECS_V13:
            return v13_specs.load(mod_id)
        if mod_id in v11_specs.SPECS_V11:
            return v11_specs.load(mod_id)
        return v1_specs.load(mod_id)

    def test_build_identity_and_mod_order(self):
        doc = self.doc
        self.assertEqual(doc['build'], 'V1.3')
        # The staged image re-expands to the intended projection (the
        # stage's own contract, re-checked independently).
        self.assertEqual(stage.reexpand(self.staged), self.intended)
        self.assertEqual([m['id'] for m in doc['mods_applied']], MOD_IDS)
        for entry in doc['mods_applied']:
            spec = self._spec(entry['id'])
            self.assertEqual(entry['edits'], spec['edits'])
            self.assertEqual(entry['guards'], spec['guards'])

    def test_chunk_map_five_extents_sysmeter_at_467a(self):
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

    def test_stamp_v13_is_unique_in_the_expanded_image(self):
        self.assertEqual(self.intended[STAMP_OFF:STAMP_OFF + 4], b'V1.3')
        self.assertEqual(self.doc['stamp'],
                         {'va': '0x4037ffa8', 'before': b'R028'.hex(),
                          'after': '56312e33'})
        # Uniqueness: exactly one V1.3 marker in the whole expanded image,
        # at STAMP_VA; no older version markers remain.
        hits = [m.start() for m in re.finditer(re.escape(b'V1.3'),
                                               self.intended)]
        self.assertEqual(hits, [STAMP_OFF])
        for older in (b'V1.0', b'V1.1', b'V1.2'):
            self.assertEqual(self.intended.count(older), 0)
        runtime = (self.out/'runtime.bin').read_bytes()
        self.assertEqual(runtime[stage.v1_image.MARKER_OFFSET:
                                 stage.v1_image.MARKER_OFFSET + 4], b'V1.3')

    def test_every_spec_edit_landed_in_the_expanded_image(self):
        # Every edit across the 8 V1.3 specs lands on a distinct VA (the UI
        # specs' machinery is unchanged from V1.1; the sysmeter's three sites
        # are the parent's own jsrs -- see the sysmeter-specific test).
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

    def test_sysmeter_hooks_the_baselines_own_accounting(self):
        # The V1.3 design contract: the R028 parent already carries the
        # dn2-wishes CPU accounting re-anchored to 1.11, so the sysmeter
        # READS its counters instead of re-hooking. Proved here: the three
        # accounting sites are guards (never edits), the POLL edit's stock
        # is the baseline's redraw-wrapper jsr (not stock's bare IS_DIRTY),
        # and every one of those bytes is the parent's own.
        spec = v13_specs.load('sysmeter')
        parent_image = (PARENT/'expanded/main-os.bin').read_bytes()
        edit_vas = {e['va'] for e in spec['edits']}
        guards_by_va = {g['va']: g['bytes'] for g in spec['guards']}
        for va in BL_ACCOUNTING_SITES:
            self.assertIn(va, guards_by_va,
                          f'baseline accounting site 0x{va:08X} not guarded')
            self.assertNotIn(va, edit_vas,
                             f'baseline accounting site 0x{va:08X} re-hooked')
            hx = guards_by_va[va]
            off = va - BASE
            self.assertEqual(parent_image[off:off + len(bytes.fromhex(hx))].hex(),
                             hx, f'0x{va:08X} is not the parent\'s own bytes')
        edits = {e['va']: e for e in spec['edits']}
        self.assertEqual(edits[POLL_SITE]['stock'], POLL_WRAPPER)
        self.assertNotEqual(edits[POLL_SITE]['stock'], '4eb94011d2f4',
                            'the POLL site must chain through the baseline '
                            'wrapper, not re-point at stock IS_DIRTY')
        self.assertTrue(edits[POLL_SITE]['new'].startswith('4eb9'))

    def test_mtr_state_contract(self):
        # The meter's state block: 256 zero bytes at mtr_state in the blob
        # (the copier restores them every boot; the MTR1 magic check in
        # mtr_poll is belt-and-braces -- a nonzero magic at load would
        # skip the reset).
        spec = v13_specs.load('sysmeter')
        blob = bytes.fromhex(spec['code']['blob'])
        off = spec['diag']['mtr_state'] - spec['code']['va']
        self.assertGreaterEqual(off + 256, len(blob),
                                'mtr_state runs past the blob end')
        self.assertEqual(blob[off:off + 256], bytes(256),
                         'mtr_state is not zero in the blob')

    def test_blob_roundtrips_under_both_decoders(self):
        # The build script's --check: rebuild from the C source and compare
        # against the committed spec -- the two-decoder objdump round-trip
        # (the standing lesson) runs inside it and refuses on any mismatch.
        completed = subprocess.run(
            [sys.executable, '-I', str(ROOT/'port/mods/src/sysmeter/build.py'),
             '--check'],
            capture_output=True, text=True)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn('--check: OK', completed.stdout)

    def test_deterministic_two_v13_builds(self):
        out_b = self.directory/'build-b'
        doc_b = stage.build(PARENT, out_b, v13=True)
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

    def test_refusal_flipped_sysmeter_guard_writes_nothing(self):
        # Fixture: a throwaway specs_v13 copy with one flipped guard byte
        # in sysmeter.json and its SOURCE.json pin re-matched -- so the
        # refusal comes from the guard check, not the pin check. The stage's
        # V1.3 loader is pointed at the fixture and restored.
        fixture = self.directory/'fixture'
        fixture.mkdir()
        shutil.copytree(ROOT/'port/mods/specs_v13', fixture/'specs_v13')
        shutil.copyfile(ROOT/'port/mods/specs_v13.py',
                        fixture/'specs_v13.py')
        spec_path = fixture/'specs_v13'/'sysmeter.json'
        spec = json.loads(spec_path.read_text())
        guard = spec['guards'][0]
        flipped = bytearray(bytes.fromhex(guard['bytes']))
        flipped[0] ^= 0xFF
        guard['bytes'] = flipped.hex()
        spec_path.write_text(json.dumps(spec, indent=2) + '\n')
        source = json.loads((fixture/'specs_v13'/'SOURCE.json').read_text())
        source['files']['sysmeter.json']['sha256'] = \
            hashlib.sha256(spec_path.read_bytes()).hexdigest()
        (fixture/'specs_v13'/'SOURCE.json').write_text(
            json.dumps(source, indent=2) + '\n')

        saved = stage.v13_specs
        stage.v13_specs = _load_module('v13_specs_fixture_v13',
                                       fixture/'specs_v13.py')
        try:
            out = self.directory/'refused'
            with self.assertRaises(ValueError) as ctx:
                stage.build(PARENT, out, v13=True)
            self.assertIn('sysmeter', str(ctx.exception))
            self.assertFalse(out.exists())
        finally:
            stage.v13_specs = saved


if __name__ == '__main__':
    unittest.main()