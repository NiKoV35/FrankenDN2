"""Staging gates for ``tools/build_site.py`` -- review focus #2.

``test_stages_all_releases`` runs the real staging against the repo root and
pins the per-release layout: every release stages its ``recipe.json`` +
``release.json`` byte-identically, the flat site assets stage, the manifests
stay repo-side, and nothing named ``*.syx`` ever reaches the staged tree.
The codec-native artifacts are machine-local gitignored build outputs
(``web/build-codec.sh``, emsdk-pinned); when absent, the test synthesizes
tiny placeholders and removes them afterwards -- ``build()`` itself still
refuses missing assets, so the gate stays strict for CI (where the codec
build step produces them for real).

The refusal tests unit-test ``verify_release`` directly against a synthetic
tmp root (no 47 MB copy): a committed recipe that has drifted from its
manifest -- or a manifest that has moved on from its recipe -- must raise
``ValueError`` rather than stage a mismatched site.
"""
import copy
import hashlib
import importlib.util
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SPEC = importlib.util.spec_from_file_location('build_site', ROOT / 'tools/build_site.py')
BUILD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BUILD)

BUILDS = ('R027', 'V1.0', 'V1.1', 'V1.2', 'V1.3', 'V1.4', 'V1.5', 'V1.6')
# Machine-local, gitignored codec outputs produced by web/build-codec.sh.
CODEC_ARTIFACTS = ('codec-native.mjs', 'codec-native.wasm', 'codec-LICENSE.txt')


def sha(data):
    return hashlib.sha256(data).hexdigest()


class BuildMappingTests(unittest.TestCase):
    def test_build_id_to_manifest_mapping(self):
        # The release/build-id mapping is exact: recipe dir == build id.
        self.assertEqual(BUILD.BUILDS, {
            'R027': 'releases/r027.json',
            'V1.0': 'releases/v1.0.json',
            'V1.1': 'releases/v1.1d.json',
            'V1.2': 'releases/v1.2.json',
            'V1.3': 'releases/v1.3.json',
            'V1.4': 'releases/v1.4.json',
            'V1.5': 'releases/v1.5.json',
            'V1.6': 'releases/v1.6.json',
        })


class StageLayoutTests(unittest.TestCase):
    def test_stages_all_releases(self):
        created = []
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        try:
            for name in CODEC_ARTIFACTS:
                path = ROOT / 'web' / name
                if not path.exists():
                    # Placeholder so the staging layout can be tested without
                    # emsdk; gitignored, and build-codec.sh overwrites it.
                    path.write_bytes(b'placeholder\n')
                    created.append(path)
            output = Path(tmp.name) / 'site'
            BUILD.build(output, root=ROOT)
            for build_id in BUILDS:
                for name in ('recipe.json', 'release.json'):
                    staged = output / 'recipes' / build_id / name
                    committed = ROOT / 'web' / 'recipes' / build_id / name
                    self.assertTrue(staged.is_file(), f'missing {build_id}/{name}')
                    # Byte-identical copies (pins the R027 recipe sha gate and
                    # every per-release release record).
                    self.assertEqual(sha(staged.read_bytes()), sha(committed.read_bytes()),
                                     f'{build_id}/{name} staged content differs')
                # Stage the whole committed recipe dir (incl. placement.json).
                committed_names = sorted(p.name for p in (ROOT / 'web' / 'recipes' / build_id).iterdir())
                staged_names = sorted(p.name for p in (output / 'recipes' / build_id).iterdir())
                self.assertEqual(staged_names, committed_names)
            self.assertTrue((output / 'index.html').is_file())
            # Manifests stay repo-side; the staged tree carries
            # recipes/<R>/release.json only -- no flat release record.
            self.assertFalse((output / 'releases').exists())
            self.assertFalse((output / 'release.json').exists())
            # Firmware gate: no staged file ends in .syx.
            syx = [p for p in output.rglob('*') if p.is_file()
                   and p.name.casefold().endswith('.syx')]
            self.assertEqual(syx, [])
        finally:
            for path in created:
                path.unlink()


class VerifyRefusalTests(unittest.TestCase):
    """Unit-level drift refusal against a synthetic tiny root."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / 'port').mkdir()
        (self.root / 'port' / 'x.py').write_bytes(b'src-x\n')
        (self.root / 'port' / 'y.py').write_bytes(b'src-y\n')
        self.src_x = sha(b'src-x\n')
        self.src_y = sha(b'src-y\n')
        self.main_sha = sha(b'main-out\n')
        self.dsp_sha = sha(b'dsp-out\n')
        self.inputs = {'dn2': {'description': 'Official Digitone II OS 1.11 SysEx',
                               'bytes': 4, 'sha256': sha(b'dn2-fake')}}
        self.recipe = {
            'schema': 1, 'release': 'VTEST', 'inputs': copy.deepcopy(self.inputs),
            'images': {
                'main_expanded': {'bytes': 8, 'sha256': self.main_sha, 'operations': [
                    {'kind': 'copy', 'offset': 0, 'bytes': 8, 'source': 'patch.bin'}]},
                'dsp': {'bytes': 2, 'sha256': self.dsp_sha, 'operations': [
                    # Real schema: op-level provenance is a single dict.
                    {'kind': 'scalar', 'value': 7, 'bytes': 2, 'endian': 'little',
                     'provenance': {'source': 'port/x.py', 'sha256': self.src_x,
                                    'reason': 'test scalar'}}]},
            },
            'sources': {
                'patch.bin': {'kind': 'adapter', 'bytes': 8, 'sha256': sha(b'patch\n'),
                              'provenance': [{'source': 'port/y.py', 'sha256': self.src_y,
                                              'reason': 'test adapter'}]},
            },
            'postprocess': {},
        }
        self.manifest = {'build': 'VTEST', 'inputs': copy.deepcopy(self.inputs),
                         'outputs': {'expanded_main_sha256': self.main_sha,
                                     'dsp_sha256': self.dsp_sha}}
        self.release = {'build': 'VTEST', 'inputs': copy.deepcopy(self.inputs),
                        'outputs': copy.deepcopy(self.manifest['outputs'])}

    def verify(self, recipe=None, release=None, manifest=None):
        BUILD.verify_release('VTEST',
                             recipe if recipe is not None else self.recipe,
                             release if release is not None else self.release,
                             manifest if manifest is not None else self.manifest,
                             self.root)

    def test_synthetic_set_passes(self):
        self.verify()  # positive control: the refusals below are not vacuous

    def test_refuses_tampered_recipe(self):
        cases = {}

        def case(name, mutate, message):
            recipe = copy.deepcopy(self.recipe)
            if mutate is not None:
                mutate(recipe)
            cases[name] = (recipe, message)

        case('image sha drift',
             lambda r: r['images']['main_expanded'].__setitem__('sha256', '0' * 64),
             'identity differs')
        case('inputs drift',
             lambda r: r['inputs']['dn2'].__setitem__('sha256', '0' * 64),
             'inputs differ')
        case('schema drift',
             lambda r: r.__setitem__('schema', 2),
             'schema')
        case('release identity drift',
             lambda r: r.__setitem__('release', 'V1.0'),
             'release identity')
        case('op byte-sum drift',
             lambda r: r['images']['main_expanded']['operations'][0].__setitem__('bytes', 4),
             'incomplete recipe')
        case('unreviewed op kind',
             lambda r: r['images']['main_expanded']['operations'][0].__setitem__('kind', 'xor'),
             'unreviewed recipe operation')
        case('provenance file drift', None, 'provenance changed')
        # Op-level provenance (dict) and source-level provenance (list) both
        # feed the same resolution gate -- refuse on either.
        case('provenance escapes root',
             lambda r: r['images']['dsp']['operations'][0]['provenance'].__setitem__(
                 'source', '../outside.py'),
             'non-public source provenance')
        case('provenance absolute path',
             lambda r: r['sources']['patch.bin']['provenance'][0].__setitem__('source',
                                                                              '/etc/passwd'),
             'non-public source provenance')

        for name, (recipe, message) in cases.items():
            with self.subTest(case=name):
                if name == 'provenance file drift':
                    (self.root / 'port' / 'y.py').write_bytes(b'tampered\n')
                    try:
                        with self.assertRaisesRegex(ValueError, message):
                            self.verify(recipe=recipe)
                    finally:
                        (self.root / 'port' / 'y.py').write_bytes(b'src-y\n')
                else:
                    with self.assertRaisesRegex(ValueError, message):
                        self.verify(recipe=recipe)

    def test_refuses_manifest_mismatch(self):
        # The recipe + release.json agree with each other, but the committed
        # manifest has moved on: staging must refuse, never publish drift.
        manifest = copy.deepcopy(self.manifest)
        manifest['outputs']['expanded_main_sha256'] = 'f' * 64
        with self.assertRaisesRegex(ValueError, 'identity differs'):
            self.verify(manifest=manifest)

        manifest = copy.deepcopy(self.manifest)
        manifest['inputs']['dn2']['bytes'] = 999
        with self.assertRaisesRegex(ValueError, 'inputs differ'):
            self.verify(manifest=manifest)

        # release.json is a stale projection of an older manifest.
        release = copy.deepcopy(self.release)
        release['outputs']['dsp_sha256'] = 'e' * 64
        with self.assertRaisesRegex(ValueError, 'release record differs'):
            self.verify(release=release)

        release = copy.deepcopy(self.release)
        release['build'] = 'R027'
        with self.assertRaisesRegex(ValueError, 'release identity'):
            self.verify(release=release)

        # A malformed manifest (missing projection keys) is refused too.
        manifest = copy.deepcopy(self.manifest)
        del manifest['outputs']
        with self.assertRaisesRegex(ValueError, 'malformed manifest'):
            self.verify(manifest=manifest)


if __name__ == '__main__':
    unittest.main()