"""Task 6 — V1.1 stage parameterization + donor injection (synthetic).

These tests always run (no R028 parent, no real donor): they pin the
argument-refusal paths of ``build(v11=True, ...)`` and the hash-pin /
zero-slot discipline of ``v11_assets.inject`` against throwaway donor files
and dt2icons-shaped spec dicts. The real-parent/real-donor end-to-end build
contracts land in Task 7.
"""

import hashlib
import importlib.util
import shutil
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

    def test_v11_without_donor_refuses(self):
        with self.assertRaisesRegex(ValueError, 'donor'):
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
        with self.assertRaisesRegex(ValueError, 'does not match its pin'):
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


if __name__ == '__main__':
    unittest.main()