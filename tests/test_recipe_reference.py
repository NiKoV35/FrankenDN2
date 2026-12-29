"""Reference-reconstruct gate for the browser recipe engine.

Synthetic class: the tools/test_browser_recipe.mjs fixture (4-byte input
``10 20 30 40``, output ``20 30 00 12 34``, copy/fill/scalar image, one
derived layer, one adapter base64 source) plus the recipe engine's refusal
paths -- no firmware required.

Real-file class (skipIf the official OS files are absent): reconstruct the
committed R027 recipe from decoded official sections and pin the decode
semantics (aPLib-vs-raw), the source resolution order and the tail
compression against the committed manifest hashes. One test, three identities.
"""
import base64
import hashlib
import importlib.util
import json
import os
import random
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

_SPEC = importlib.util.spec_from_file_location('recipe_reference',
                                               ROOT / 'tools/recipe_reference.py')
REFERENCE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(REFERENCE)

# Loading the module has already put the vendored dnfw on sys.path (the
# port/mods/image.py pattern); its packer is the tail-codec cross-check --
# web/firmware-codec.js documents aplibpack as the mirror's source.
from dnfw.container.section import compress as _dnfw_compress  # noqa: E402


INPUT = bytes([10, 20, 30, 40])
OUTPUT = bytes([20, 30, 0, 0x12, 0x34])
ADAPTER = bytes([1, 2, 0, 0, 0, 0])  # trailing donor hole is zero-filled


def _identity(data):
    return {'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}


def fixture():
    """The mjs fixture plus one adapter base64 source (holes all zero)."""
    return {
        'schema': 1, 'release': 'R012',
        'sources': {
            'original': dict(kind='firmware', input='dn2', section=3,
                             **_identity(INPUT)),
            'patch': dict(kind='adapter',
                          provenance=[{'source': 'synthetic'}],
                          toolchain_sha256='0' * 64,
                          donor_holes=[{'offset': 2, 'bytes': 4}],
                          base64=base64.b64encode(ADAPTER).decode('ascii'),
                          **_identity(ADAPTER)),
        },
        'images': {
            'main': dict(**_identity(OUTPUT), operations=[
                {'kind': 'copy', 'source': 'original', 'offset': 1, 'bytes': 2},
                {'kind': 'fill', 'value': 0, 'bytes': 1},
                {'kind': 'scalar', 'bytes': 2, 'value': 0x1234, 'endian': 'big',
                 'provenance': {'source': 'synthetic'}},
            ]),
        },
    }


def decoded_fixture():
    return {'dn2': {'sections': {3: INPUT}}}


class ReferenceSyntheticTests(unittest.TestCase):
    def test_reconstructs_fixture(self):
        images = REFERENCE.reconstruct(fixture(), decoded_fixture())
        self.assertEqual(images['main'], OUTPUT)

    def test_reconstructs_derived_layer(self):
        recipe = fixture()
        recipe['sources']['alias'] = dict(
            kind='derived', provenance=[{'source': 'synthetic'}],
            operations=[{'kind': 'copy', 'source': 'original',
                         'offset': 0, 'bytes': 4}],
            **_identity(INPUT))
        recipe['images']['main']['operations'][0] = {
            'kind': 'copy', 'source': 'alias', 'offset': 1, 'bytes': 2}
        images = REFERENCE.reconstruct(recipe, decoded_fixture())
        self.assertEqual(images['main'], OUTPUT)

    def test_refuses_identity_mismatch(self):
        decoded = decoded_fixture()
        flipped = bytearray(INPUT)
        flipped[0] ^= 0xFF
        decoded['dn2']['sections'][3] = bytes(flipped)
        with self.assertRaisesRegex(ValueError, 'identity mismatch'):
            REFERENCE.reconstruct(fixture(), decoded)

    def test_refuses_unexplained_tail(self):
        recipe = fixture()
        recipe['images']['main']['operations'].pop()
        with self.assertRaisesRegex(ValueError, 'unexplained'):
            REFERENCE.reconstruct(recipe, decoded_fixture())

    def test_refuses_bad_scalar(self):
        # bytes=3 overruns the output first (the JS engine refuses it on
        # bounds too); a too-large value is the engine's scalar refusal.
        recipe = fixture()
        recipe['images']['main']['operations'][2]['bytes'] = 3
        with self.assertRaises(ValueError):
            REFERENCE.reconstruct(recipe, decoded_fixture())
        recipe = fixture()
        recipe['images']['main']['operations'][2]['value'] = 65536
        with self.assertRaisesRegex(ValueError, 'Invalid scalar'):
            REFERENCE.reconstruct(recipe, decoded_fixture())

    def test_refuses_unknown_operation_kind(self):
        recipe = fixture()
        recipe['images']['main']['operations'][0] = {
            'kind': 'literal', 'bytes': 2, 'value': '141e'}
        with self.assertRaisesRegex(ValueError, 'Unsupported recipe operation'):
            REFERENCE.reconstruct(recipe, decoded_fixture())


class SyntheticTailCodecTests(unittest.TestCase):
    """Ungated: the tail codec's only committed gate must not need firmware.

    ``_compress_main_tail`` must stay byte-identical to the vendored dnfw
    packer (``web/firmware-codec.js`` documents ``aplibpack`` as its source)
    on inputs that exercise the literal, match, ``offset == last`` reuse and
    long-base (``base > 3`` gamma) branches -- so a future edit to the bit
    layout, the cost model or the hash chain fails here, on any machine.
    """

    CUT = 3124052  # 0x402FAF54 - 0x40000400, the shared tail cutoff

    def _assert_matches_dnfw(self, blob):
        self.assertEqual(REFERENCE._compress_main_tail(blob),
                         _dnfw_compress(3, 0x402FAF54, blob).stored)

    def test_long_zero_run(self):
        # One literal, then offset==last reuse with base > 3 (gamma path),
        # and base <= 3 short matches as the run's cap shrinks at the end.
        self._assert_matches_dnfw(bytes(8192))

    def test_incompressible_random(self):
        # Fixed seed: deterministic literals plus the few short matches.
        self._assert_matches_dnfw(random.Random(20261229).randbytes(32768))

    def test_mixed_pattern(self):
        # Repeated 256-byte pattern (matches), a zero run (reuse), then a
        # pseudo-random tail (literals) and the transitions between them.
        blob = (bytes(range(256)) * 32 + bytes(4096)
                + random.Random(1234567).randbytes(4096))
        self._assert_matches_dnfw(blob)


WORKSPACE = Path(os.environ.get('DN2_WORKSPACE', '/Users/nikov/IA'))
DN2, DT2 = WORKSPACE / 'Digitone_II_OS1.11.syx', WORKSPACE / 'Digitakt_II_OS1.16.syx'
needs_official = unittest.skipUnless(DN2.is_file() and DT2.is_file(),
                                     'official OS files absent')


@needs_official
class ReferenceRealFilesTests(unittest.TestCase):
    """Pins decode semantics, source order and tail compression in one test:
    the committed R027 recipe must reconstruct to the committed manifest."""

    def test_r027_recipe_reconstructs_to_manifest(self):
        decoded = {**REFERENCE.decode_official(DN2, 'dn2'),
                   **REFERENCE.decode_official(DT2, 'dt2')}
        # Either side of the emission commit's git mv (the generator's
        # build_recipes.r027_recipe_path resolves the same way).
        recipe_path = ROOT / 'web/recipes/R027/recipe.json'
        if not recipe_path.is_file():
            recipe_path = ROOT / 'web/recipe.json'
        recipe = json.loads(recipe_path.read_text())
        release = json.loads((ROOT / 'releases/r027.json').read_text())
        images = REFERENCE.reconstruct(recipe, decoded)
        outputs = release['outputs']
        self.assertEqual(hashlib.sha256(images['main_expanded']).hexdigest(),
                         outputs['expanded_main_sha256'])
        self.assertEqual(hashlib.sha256(images['dsp']).hexdigest(),
                         outputs['dsp_sha256'])
        self.assertEqual(hashlib.sha256(
                             REFERENCE.compress_tail(images['main_expanded'],
                                                     3124052)).hexdigest(),
                         outputs['main_sha256'])


if __name__ == '__main__':
    unittest.main()