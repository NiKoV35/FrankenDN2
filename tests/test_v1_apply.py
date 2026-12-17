import importlib.util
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


v1_specs = _load_module('v1_specs', ROOT/'port/mods/specs.py')
v1_apply = _load_module('v1_apply', ROOT/'port/mods/apply.py')

PARENT = Path(os.environ.get('DN2_R028_DIR', '/Users/nikov/IA/build/r028-p2'))
EXPANDED = PARENT/'expanded/main-os.bin'
BASE = v1_apply.BASE


def _spec_va(value):
    return int(str(value), 0)


def _non_edit_guard(spec):
    """First guard whose region is not covered by any edit's stock bytes."""
    for guard in spec['guards']:
        gva = _spec_va(guard['va'])
        covered = any(_spec_va(edit['va']) <= gva < _spec_va(edit['va'])
                      + len(bytes.fromhex(edit['stock'])) for edit in spec['edits'])
        if not covered:
            return guard
    raise AssertionError('spec has no guard outside its edits')


class V1ApplySynthetic(unittest.TestCase):
    """Refusal/apply behavior on a small hand-built image and spec.

    These run without the R028 parent so the core contract is always
    exercised, even on machines where the parent build is absent.
    """

    def setUp(self):
        # 1024 bytes of deterministic content; offsets 0..1023 map to VAs
        # BASE..BASE+1023 of the expanded projection.
        self.image = bytearray(bytes(range(256))*4)
        self.spec = {
            'edits': [{'va': BASE + 16, 'stock': '10111213',
                       'new': 'ffeeddcc', 'what': 'synthetic edit'}],
            'guards': [{'va': BASE + 40, 'bytes': '28292a2b'}],
            'code': {'va': 0x46790000, 'blob': 'aabbccdd'},
        }

    def test_verify_clean(self):
        self.assertEqual(v1_apply.verify(self.image, self.spec), [])

    def test_string_vas_normalize_like_ints(self):
        spec = {
            'edits': [{'va': f'0x{BASE + 16:08X}', 'stock': '10111213',
                       'new': 'ffeeddcc', 'what': 'string-va edit'}],
            'guards': [{'va': f'{BASE + 40:#x}', 'bytes': '28292a2b'}],
        }
        self.assertEqual(v1_apply.verify(self.image, spec), [])

    def test_apply_writes_new_bytes(self):
        v1_apply.apply(self.image, self.spec, 'synthetic')
        self.assertEqual(bytes(self.image[16:20]), bytes.fromhex('ffeeddcc'))

    def test_flipped_guard_byte_is_reported(self):
        guard = self.spec['guards'][0]
        off = _spec_va(guard['va']) - BASE
        self.image[off] ^= 0xFF
        issues = v1_apply.verify(self.image, self.spec)
        self.assertTrue(issues)
        self.assertTrue(any(f'0x{off + BASE:08X}' in issue for issue in issues))

    def test_flipped_guard_byte_refuses_apply(self):
        guard = self.spec['guards'][0]
        self.image[_spec_va(guard['va']) - BASE] ^= 0xFF
        with self.assertRaises(ValueError):
            v1_apply.apply(self.image, self.spec, 'synthetic')

    def test_flipped_edit_stock_byte_is_reported_and_refused(self):
        edit = self.spec['edits'][0]
        off = _spec_va(edit['va']) - BASE
        self.image[off] ^= 0xFF
        issues = v1_apply.verify(self.image, self.spec)
        self.assertTrue(issues)
        self.assertTrue(any(f'0x{off + BASE:08X}' in issue for issue in issues))
        with self.assertRaises(ValueError):
            v1_apply.apply(self.image, self.spec, 'synthetic')

    def test_length_changing_edit_is_refused(self):
        spec = {
            'edits': [{'va': BASE + 16, 'stock': '10111213',
                       'new': 'ffeeddccaa', 'what': 'length-changing edit'}],
            'guards': [],
        }
        with self.assertRaises(ValueError):
            v1_apply.apply(self.image, spec, 'synthetic')

    def test_chunk_of(self):
        self.assertEqual(v1_apply.chunk_of(self.spec), (0x46790000, b'\xaa\xbb\xcc\xdd'))


class V1ApplyRealParent(unittest.TestCase):
    """The brief's assertions against the real R028 expanded parent."""

    def setUp(self):
        if not EXPANDED.is_file():
            self.skipTest(f'R028 parent image absent: {EXPANDED}')

    def _image_copy(self):
        """A writable copy of the parent image in a temp dir.

        Flip tests mutate only this copy; the parent tree is never written.
        """
        directory = tempfile.mkdtemp(prefix='dn2-v1-apply-')
        self.addCleanup(shutil.rmtree, directory, True)
        target = Path(directory)/'main-os.bin'
        shutil.copyfile(EXPANDED, target)
        return bytearray(target.read_bytes())

    def test_verify_clean_for_all_specs(self):
        image = self._image_copy()
        for mod_id in v1_specs.SPECS:
            with self.subTest(mod_id=mod_id):
                self.assertEqual(v1_apply.verify(image, v1_specs.load(mod_id)), [])

    def test_apply_writes_every_edit(self):
        spec = v1_specs.load('directjump')
        image = self._image_copy()
        v1_apply.apply(image, spec, 'directjump')
        for edit in spec['edits']:
            with self.subTest(va=edit['va']):
                va = _spec_va(edit['va'])
                new = bytes.fromhex(edit['new'])
                off = va - BASE
                self.assertEqual(bytes(image[off:off + len(new)]), new)

    def test_flipped_guard_byte_is_reported(self):
        spec = v1_specs.load('directjump')
        image = self._image_copy()
        guard = _non_edit_guard(spec)
        va = _spec_va(guard['va'])
        image[va - BASE] ^= 0xFF
        issues = v1_apply.verify(image, spec)
        self.assertTrue(issues)
        self.assertTrue(any(f'0x{va:08X}' in issue for issue in issues))

    def test_flipped_guard_byte_refuses_apply(self):
        spec = v1_specs.load('directjump')
        image = self._image_copy()
        guard = _non_edit_guard(spec)
        image[_spec_va(guard['va']) - BASE] ^= 0xFF
        with self.assertRaises(ValueError):
            v1_apply.apply(image, spec, 'directjump')

    def test_flipped_edit_stock_byte_is_reported_and_refused(self):
        spec = v1_specs.load('directjump')
        image = self._image_copy()
        edit = next(e for e in spec['edits'] if _spec_va(e['va']) == 0x400D9E10)
        off = 0x400D9E10 - BASE
        image[off] ^= 0xFF
        issues = v1_apply.verify(image, spec)
        self.assertTrue(issues)
        self.assertTrue(any(f'0x{off + BASE:08X}' in issue for issue in issues))
        with self.assertRaises(ValueError):
            v1_apply.apply(image, spec, 'directjump')

    def test_chunk_of_directjump(self):
        spec = v1_specs.load('directjump')
        chunk = v1_apply.chunk_of(spec)
        self.assertEqual(chunk, (0x46790000, bytes.fromhex(spec['code']['blob'])))
        self.assertEqual(len(chunk[1]), 1196)

    def test_chunk_of_every_code_spec(self):
        for mod_id in v1_specs.SPECS:
            spec = v1_specs.load(mod_id)
            if 'code' not in spec:
                continue
            with self.subTest(mod_id=mod_id):
                va, blob = v1_apply.chunk_of(spec)
                self.assertEqual(va, _spec_va(spec['code']['va']))
                self.assertEqual(blob, bytes.fromhex(spec['code']['blob']))


if __name__ == '__main__':
    unittest.main()
