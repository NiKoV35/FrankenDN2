import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def _load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


v1_image = _load_module('v1_image', ROOT/'port/mods/image.py')

PARENT = Path(os.environ.get('DN2_R028_DIR', '/Users/nikov/IA/build/r028-p2'))
STAGED = PARENT/'main-os.bin'
EXPANDED = PARENT/'expanded/main-os.bin'
RECEIPT = PARENT/'build-receipt.json'
TAIL = PARENT/'tail.aplib'
BASE = v1_image.BASE
STAMP_OFF = v1_image.STAMP_VA - BASE


class V1ImageSynthetic(unittest.TestCase):
    """Core contracts that need no R028 parent, so they always run."""

    def test_sha_is_sha256_hex(self):
        self.assertEqual(v1_image.sha(b''),
                         'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855')
        self.assertEqual(v1_image.sha(b'abc'), hashlib.sha256(b'abc').hexdigest())

    def test_wrapper_bytes_rejects_unaligned_stored(self):
        with self.assertRaises(ValueError):
            v1_image.wrapper_bytes(152571, 717932)

    def test_wrapper_bytes_rejects_out_of_range_expanded(self):
        with self.assertRaises(ValueError):
            v1_image.wrapper_bytes(152572, 0x800001)

    def _stampable(self, marker=b'R028'):
        image = bytearray(STAMP_OFF + 8)
        image[STAMP_OFF:STAMP_OFF + 4] = marker
        return image

    def test_stamp_replaces_build_id(self):
        image = self._stampable()
        v1_image.stamp(image, b'V1.0')
        self.assertEqual(bytes(image[STAMP_OFF:STAMP_OFF + 4]), b'V1.0')

    def test_stamp_refuses_wrong_before(self):
        image = self._stampable(b'V1.0')  # already stamped: not b'R028'
        with self.assertRaises(AssertionError):
            v1_image.stamp(image, b'V2.0')

    def test_stamp_refuses_wrong_after_length(self):
        image = self._stampable()
        with self.assertRaises(AssertionError):
            v1_image.stamp(image, b'V1')


class V1ImageRealParent(unittest.TestCase):
    """The brief's assertions against the real R028 staged parent."""

    def setUp(self):
        missing = [p for p in (STAGED, EXPANDED, RECEIPT, TAIL) if not p.is_file()]
        if missing:
            self.skipTest(f'R028 parent absent: {", ".join(str(p) for p in missing)}')

    def _receipt(self):
        return json.loads(RECEIPT.read_text())

    def test_expand_matches_expanded_projection(self):
        self.assertEqual(v1_image.expand(PARENT), EXPANDED.read_bytes())

    def test_receipt_tail_metadata_matches_ruling_a6(self):
        """stored = len(tail.aplib) = 152572, expanded = 717932, per ruling A6."""
        meta = self._receipt()['boot_tail']
        stored = len(TAIL.read_bytes())
        self.assertEqual(stored, 152572)
        self.assertEqual(stored, meta['stored_bytes'])
        self.assertEqual(meta['expanded_tail_bytes'], 717932)
        # tail.aplib is the staged image's tail blob.
        self.assertEqual(TAIL.read_bytes(), STAGED.read_bytes()[v1_image.CUT - BASE:])

    def test_wrapper_bytes_matches_staged_cave(self):
        """The rebuild equals the wrapper staged at CAVE-BASE, byte for byte."""
        meta = self._receipt()['boot_tail']
        staged = STAGED.read_bytes()
        stored = len(staged[v1_image.CUT - BASE:])
        wrapper = v1_image.wrapper_bytes(stored, meta['expanded_tail_bytes'])
        self.assertEqual(staged[v1_image.CAVE - BASE:v1_image.CAVE - BASE + len(wrapper)],
                         wrapper)
        self.assertEqual(v1_image.sha(wrapper), meta['wrapper_sha256'])

    def test_stamp_flips_build_id_on_real_image(self):
        image = bytearray(EXPANDED.read_bytes())
        self.assertEqual(bytes(image[STAMP_OFF:STAMP_OFF + 4]), b'R028')
        v1_image.stamp(image, b'V1.0')
        self.assertEqual(bytes(image[STAMP_OFF:STAMP_OFF + 4]), b'V1.0')

    def test_runtime_slice_carries_marker(self):
        runtime = v1_image.runtime_slice(EXPANDED.read_bytes())
        self.assertEqual(len(runtime), v1_image.RUNTIME_BYTES)
        self.assertEqual(runtime[v1_image.MARKER_OFFSET:v1_image.MARKER_OFFSET + 4],
                         b'R028')
        runtime_bin = PARENT/'runtime.bin'
        if runtime_bin.is_file():
            self.assertEqual(runtime, runtime_bin.read_bytes())

    def test_expand_refuses_corrupted_stored_sha(self):
        """A corrupted receipt stored_sha256 refuses expansion (temp copy)."""
        directory = tempfile.mkdtemp(prefix='dn2-v1-image-')
        self.addCleanup(shutil.rmtree, directory, True)
        shutil.copyfile(STAGED, Path(directory)/'main-os.bin')
        receipt = self._receipt()
        bad = receipt['boot_tail']['stored_sha256']
        receipt['boot_tail']['stored_sha256'] = ('0' if bad[0] != '0' else '1') + bad[1:]
        (Path(directory)/'build-receipt.json').write_text(json.dumps(receipt))
        with self.assertRaises(ValueError):
            v1_image.expand(Path(directory))


if __name__ == '__main__':
    unittest.main()
