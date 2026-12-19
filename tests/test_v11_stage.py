"""Task 6/7 — V1.1 stage parameterization + real-parent build contracts.

Synthetic class (always runs): argument-refusal paths of
``build(v11=True, ...)`` and the hash-pin / zero-slot discipline of
``v11_assets.inject`` against throwaway donor files and dt2icons-shaped
spec dicts (the injection module stays for any future assets-bearing mod;
the V1.1b set itself is donor-free). Real-parent class (skipIf; R028
parent present on this machine — a silent skip is a defect): one shared
full V1.1 build serves the contract tests — identity/mod order, chunk map
+ placement in the final image, stamp uniqueness, every spec edit landed,
determinism, and the flipped-guard refusal path. The V1.1b build is
donor-free (no selected mod carries an ``assets`` block).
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


stage = _load_module('v11_stage', ROOT/'port/mods/build_dn2_v1_mods.py')
v11_assets = _load_module('v11_assets', ROOT/'port/mods/v11_assets.py')
v1_specs = _load_module('v1_specs_v11stage', ROOT/'port/mods/specs.py')
v11_specs = _load_module('v11_specs_v11stage', ROOT/'port/mods/specs_v11.py')

# Real R028 parent (env-overridable, house style of
# tests/test_v1_stage.py / tests/test_v1_scan.py). The V1.1b build is
# donor-free -- no selected mod carries an `assets` block -- so the
# real-parent contract build runs without a donor; the donor-injection
# unit discipline below uses throwaway synthetic donors instead.
PARENT = Path(os.environ.get('DN2_R028_DIR', '/Users/nikov/IA/build/r028-p2'))

BASE = stage.BASE
STAMP_OFF = stage.v1_image.STAMP_VA - BASE
JMP_OFF = stage.v1_image.BOOTSTRAP_JMP_VA - BASE

# Build order: the five dnfw mods, then the UI mods. V1.1b set: dt2icons
# dropped by owner, sampfix (busy-clear Fix A) added. sampfix is edit-only
# (no `code` block), so it adds no chunk -- the chunk map is the four
# vendored chunks, as in V1.0.
MOD_IDS = ['sendloop', 'directjump', 'midiarp', 'reloadconfirm', 'lfolength',
           'groupsep', 'uileds', 'sampfix']

# dt2icons-shaped synthetic geometry (mirrors the real spec's layout):
# 8 plane slots of 44 B at blob offset 0xD8; donor slices spaced 64 B apart
# (the stride difference proves the offset math, not just the copy).
PLANE_NAMES = ('oneshot_pattern', 'oneshot_mask', 'werp_pattern', 'werp_mask',
               'repitch_pattern', 'repitch_mask', 'grid_pattern', 'grid_mask')
CODE_VA = 0x467A0000
SLOTS_OFF = 0xD8
PLANE_BYTES = 44
DONOR_BASE = v11_assets.DONOR_BASE
SLICE_STRIDE = 64
DONOR_HEAD = 0x100
FILLER = b'\xc3'          # never matches a slice fill byte (0xa0..0xa7)


def _synthetic_donor(path):
    """A throwaway donor file: 8 distinct 44 B slices at DONOR_BASE+0x100."""
    data = bytearray(FILLER * 0x600)
    for i in range(len(PLANE_NAMES)):
        at = DONOR_HEAD + i * SLICE_STRIDE
        data[at:at + PLANE_BYTES] = bytes([0xa0 + i]) * PLANE_BYTES
        assert FILLER[0] not in data[at:at + PLANE_BYTES]
    path.write_bytes(bytes(data))
    return bytes(data)


def _synthetic_spec(donor_data):
    """A dt2icons-shaped spec dict whose pins match `donor_data`, plus the
    matching zero-slot chunk blob."""
    planes = []
    for i, name in enumerate(PLANE_NAMES):
        donor_va = DONOR_BASE + DONOR_HEAD + i * SLICE_STRIDE
        start = donor_va - DONOR_BASE
        planes.append({'name': name, 'donor_va': donor_va,
                       'sha256': hashlib.sha256(
                           donor_data[start:start + PLANE_BYTES]).hexdigest()})
    # Head carries a pattern; the slot region must be ZERO (inject's
    # refusal discipline) — mirroring the real dt2icons spec blob.
    blob = bytearray(b'\x5a' * SLOTS_OFF
                     + b'\x00' * (len(PLANE_NAMES) * PLANE_BYTES))
    return ({'code': {'va': CODE_VA, 'blob': blob.hex()},
             'labels': {f'plane_{name}': CODE_VA + SLOTS_OFF
                        + i * PLANE_BYTES
                        for i, name in enumerate(PLANE_NAMES)},
             'assets': {'donor_sha256': hashlib.sha256(donor_data).hexdigest(),
                        'planes': planes}},
            bytes(blob))


class V11BuildArgumentsSynthetic(unittest.TestCase):
    """build(v11=True, ...) argument discipline — no parent, no donor file."""

    def setUp(self):
        tmp = Path(tempfile.mkdtemp(prefix='dn2-v11-stage-'))
        self.addCleanup(shutil.rmtree, tmp, True)
        self.parent = tmp/'parent'
        self.out = tmp/'out'
        self.donor = tmp/'donor.bin'

    def test_v11_without_donor_not_refused_on_donor(self):
        # V1.1b: the donor is required ONLY when a selected mod carries an
        # `assets` block; the current set (sampfix) carries none, so v11
        # without a donor is NOT refused on donor grounds. With no parent
        # here, the build proceeds past the donor check and fails on the
        # absent parent instead -- a donor refusal would surface as a
        # ValueError mentioning 'donor' before that.
        with self.assertRaises(FileNotFoundError):
            stage.build(self.parent, self.out, v11=True)

    def test_v11_with_mods_refuses(self):
        # No partial V1.1 selection: the build is the full mod set or nothing.
        with self.assertRaisesRegex(ValueError, 'mods'):
            stage.build(self.parent, self.out, v11=True,
                        mods='sendloop', donor=self.donor)

    def test_v11_with_proof_zone_refuses(self):
        with self.assertRaisesRegex(ValueError, 'proof'):
            stage.build(self.parent, self.out, v11=True,
                        proof_zone=True, donor=self.donor)

    def test_donor_without_v11_refuses(self):
        # Symmetry: a stray --donor must not be silently ignored — that
        # would build a V1.0 while the caller believes icons were injected.
        with self.assertRaisesRegex(ValueError, 'v1\\.1'):
            stage.build(self.parent, self.out, donor=self.donor)


class V11AssetsInjectSynthetic(unittest.TestCase):
    """v11_assets.inject / receipt_block: hash pins + zero-slot discipline
    against a throwaway donor (the real donor is scratch-only)."""

    def setUp(self):
        tmp = Path(tempfile.mkdtemp(prefix='dn2-v11-inject-'))
        self.addCleanup(shutil.rmtree, tmp, True)
        self.donor_path = tmp/'donor.bin'
        self.donor_data = _synthetic_donor(self.donor_path)
        self.spec, self.blob = _synthetic_spec(self.donor_data)

    def test_happy_path_lands_planes_at_pinned_offsets(self):
        before = self.blob
        expected = bytearray(before)
        for i in range(len(PLANE_NAMES)):
            off = SLOTS_OFF + i * PLANE_BYTES
            start = DONOR_HEAD + i * SLICE_STRIDE
            expected[off:off + PLANE_BYTES] = \
                self.donor_data[start:start + PLANE_BYTES]
        out = v11_assets.inject(before, self.spec, self.donor_path)
        self.assertEqual(len(out), len(before))
        self.assertEqual(out, bytes(expected))
        # Bytes land at the pinned offsets, slot by slot.
        for i in range(len(PLANE_NAMES)):
            off = SLOTS_OFF + i * PLANE_BYTES
            self.assertEqual(out[off:off + PLANE_BYTES],
                             bytes([0xa0 + i]) * PLANE_BYTES)
        # The head is untouched and the input blob is not mutated.
        self.assertEqual(out[:SLOTS_OFF], before[:SLOTS_OFF])
        self.assertEqual(before, b'\x5a' * SLOTS_OFF
                         + b'\x00' * (len(PLANE_NAMES) * PLANE_BYTES))

    def test_flipped_plane_sha_refuses(self):
        self.spec['assets']['planes'][3]['sha256'] = 'f' * 64
        with self.assertRaisesRegex(ValueError, 'does not match its pin'):
            v11_assets.inject(self.blob, self.spec, self.donor_path)

    def test_flipped_donor_sha_refuses(self):
        self.spec['assets']['donor_sha256'] = 'e' * 64
        with self.assertRaisesRegex(ValueError, 'not match its pin'):
            v11_assets.inject(self.blob, self.spec, self.donor_path)

    def test_nonzero_slot_refuses(self):
        blob = bytearray(self.blob)
        off = SLOTS_OFF + 3 * PLANE_BYTES
        blob[off:off + PLANE_BYTES] = b'\x11' * PLANE_BYTES
        with self.assertRaisesRegex(ValueError, 'not zero'):
            v11_assets.inject(bytes(blob), self.spec, self.donor_path)

    def test_receipt_block_records_pins_and_offsets(self):
        block = v11_assets.receipt_block(self.donor_path, self.spec)
        self.assertEqual(block['donor_sha256'],
                         hashlib.sha256(self.donor_data).hexdigest())
        self.assertEqual(block['donor_bytes'], len(self.donor_data))
        self.assertEqual([p['name'] for p in block['planes']],
                         list(PLANE_NAMES))
        for i, plane in enumerate(block['planes']):
            donor_va = DONOR_BASE + DONOR_HEAD + i * SLICE_STRIDE
            self.assertEqual(plane['donor_va'], f'0x{donor_va:08x}')
            self.assertEqual(plane['blob_offset'], SLOTS_OFF + i * PLANE_BYTES)
            self.assertEqual(plane['sha256'],
                             self.spec['assets']['planes'][i]['sha256'])


class V11StageRealParent(unittest.TestCase):
    """Task 7 — full V1.1 build contracts against the real R028 parent.
    MUST run where the parent exists — a silent skip is a defect. The
    V1.1b build is donor-free (no selected mod carries an ``assets``
    block), so no donor is passed. One shared build serves the contract
    tests; determinism and the refusal path get their own builds."""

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
        cls.directory = Path(tempfile.mkdtemp(prefix='dn2-v11-stage-'))
        cls.addClassCleanup(shutil.rmtree, cls.directory, True)
        cls.out = cls.directory/'build'
        cls.doc = stage.build(PARENT, cls.out, v11=True)
        cls.staged = (cls.out/'main-os.bin').read_bytes()
        cls.intended = (cls.out/'expanded/main-os.bin').read_bytes()

    @staticmethod
    def _spec(mod_id):
        return (v11_specs.load(mod_id) if mod_id in v11_specs.SPECS_V11
                else v1_specs.load(mod_id))

    def test_build_identity_and_mod_order(self):
        doc = self.doc
        self.assertEqual(doc['build'], 'V1.1')
        # The staged image re-expands to the intended projection (the
        # stage's own contract, re-checked independently).
        self.assertEqual(stage.reexpand(self.staged), self.intended)
        self.assertEqual([m['id'] for m in doc['mods_applied']], MOD_IDS)
        for entry in doc['mods_applied']:
            spec = self._spec(entry['id'])
            self.assertEqual(entry['edits'], spec['edits'])
            self.assertEqual(entry['guards'], spec['guards'])
        # V1.1b is donor-free: no selected mod carries an `assets` block,
        # so the receipt has no `v11_assets` block (the donor asset set is
        # recorded only when one exists).
        self.assertNotIn('v11_assets', doc)

    def test_chunk_map_placement(self):
        doc = self.doc
        chunk_map = doc['chunk_map']
        # V1.1b: dt2icons dropped -> the four vendored chunks only (the
        # V1.0 chunk set), dst-VA ascending.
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
        # verbatim -- V1.1b carries no assets block, so there is no donor
        # injection to re-check here (the injection discipline lives in
        # V11AssetsInjectSynthetic against synthetic donors).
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

    def test_stamp_v11_is_unique_in_the_expanded_image(self):
        self.assertEqual(self.intended[STAMP_OFF:STAMP_OFF + 4], b'V1.1')
        self.assertEqual(self.doc['stamp'],
                         {'va': '0x4037ffa8', 'before': b'R028'.hex(),
                          'after': '56312e31'})
        # Uniqueness: exactly one V1.1 marker in the whole expanded image,
        # at STAMP_VA; zero V1.0 markers.
        hits = [m.start() for m in re.finditer(re.escape(b'V1.1'),
                                               self.intended)]
        self.assertEqual(hits, [STAMP_OFF])
        self.assertEqual(self.intended.count(b'V1.0'), 0)
        runtime = (self.out/'runtime.bin').read_bytes()
        self.assertEqual(runtime[stage.v1_image.MARKER_OFFSET:
                                 stage.v1_image.MARKER_OFFSET + 4], b'V1.1')

    def test_every_spec_edit_landed_in_the_expanded_image(self):
        # Every edit across the 8 V1.1b specs lands on a distinct VA. With
        # the DS0059 root-cause fix (2026-12-19) uileds no longer retargets
        # directjump's slot word at 0x4020097C -- the old last-writer-wins
        # collision (Review Focus 4) is gone. sampfix (Fix A) adds the
        # busy-clear trampoline + the three defer-tail repoints.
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
        # The named sites, documented (all inside the loop above):
        # groupstub 38 B @0x40338708, uileds dark-write flips @0x400FA630
        # and @0x400FA646, sampfix trampoline @0x4028DAC0 + defer-tail
        # repoints @0x4006500C/0x400650A8/0x40065160.
        self.assertEqual(self._spec('groupsep')['edits'][0]['va'], 0x40338708)
        self.assertEqual(len(bytes.fromhex(
            self._spec('groupsep')['edits'][0]['new'])), 38)
        uileds = self._spec('uileds')['edits']
        self.assertEqual({int(e['va'], 0) if isinstance(e['va'], str)
                          else e['va'] for e in uileds},
                         {0x400FA630, 0x400FA646})
        for e in uileds:
            self.assertEqual(e['stock'], '4878007148780001')
            self.assertEqual(e['new'], '4878006148780002')
        sampfix = {int(e['va'], 0) if isinstance(e['va'], str) else e['va']
                   for e in self._spec('sampfix')['edits']}
        self.assertEqual(sampfix, {0x4028DAC0, 0x4006500C, 0x400650A8,
                                   0x40065160})
        for e in self._spec('sampfix')['edits']:
            va = int(e['va'], 0) if isinstance(e['va'], str) else e['va']
            if va == 0x4028DAC0:
                self.assertEqual(e['new'], '206f0004422802684ef940055ca6')
            else:
                self.assertEqual(e['new'], '4eb94028dac0')
        # dt2icons dropped: the icon-hook site is STOCK in the image (no
        # V1.1b spec edits it -- the bound-check trio is untouched).
        self.assertEqual(self.intended[0x400592B8 - BASE:
                                       0x400592B8 - BASE + 6],
                         bytes.fromhex('7204b280657e'))

    def test_deterministic_two_v11_builds(self):
        out_b = self.directory/'build-b'
        doc_b = stage.build(PARENT, out_b, v11=True)
        # Determinism signal: main_sha256 + every receipt top-level field
        # (the brief's check — never the receipt file hash), plus the
        # image bytes themselves.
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
        # in groupsep.json and its SOURCE.json pin re-matched — so the
        # refusal comes from the guard check, not the pin check. The
        # stage's V1.1 loader is pointed at the fixture and restored.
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
        stage.v11_specs = _load_module('v11_specs_fixture',
                                       fixture/'specs_v11.py')
        try:
            out = self.directory/'refused'
            with self.assertRaises(ValueError) as ctx:
                stage.build(PARENT, out, v11=True)
            self.assertIn('groupsep', str(ctx.exception))
            self.assertFalse(out.exists())
        finally:
            stage.v11_specs = saved


if __name__ == '__main__':
    unittest.main()