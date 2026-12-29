"""R028 reconstruction gate for ``tools/build_recipes.py``.

Gated class (skipUnless the official OS files and the machine-local m68k
toolchain are present): the generator must rebuild the reviewed R028 base
byte-for-byte from the committed recipe graph + the committed delta
scripts, pinned against ``releases/r028.json`` -- never against anything
derived from a firmware image. The DSP case asserts the generator's result
equals the R027 DSP with exactly ``r028_sample_gain.PATCHES`` applied
(offsets/old/new read from the script, not retyped). The third case gates
``fabricate_r028_parent`` through the stage that will consume it:
``build_dn2_v1_mods._verify_parent``.

``StageTargetsTests`` (Task 3, same gate): the committed V1.x stage run on
the fabricated R028 parent reproduces every ``releases/v1.x.json`` manifest
(expanded + staged + the recipe tail-compression identity), and a tampered
parent projection raises through the stage's own verification path.

Ungated class: ``resolve_inputs`` fails fast on a wrong official file
(sha256 + bytes, message naming the file) using a dummy workspace -- no
firmware required.
"""
import atexit
import importlib.util
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


BUILD = _load('build_recipes', ROOT / 'tools/build_recipes.py')
GAIN = _load('r028_sample_gain',
             ROOT / 'port/sampler-fixes/tree/scripts/r028_sample_gain.py')

WORKSPACE = Path(os.environ.get('DN2_WORKSPACE', '/Users/nikov/IA'))
DN2 = WORKSPACE / 'Digitone_II_OS1.11.syx'
DT2 = WORKSPACE / 'Digitakt_II_OS1.16.syx'
AS_NEW = ROOT / '.toolchain/binutils-build/gas/as-new'
needs_inputs = unittest.skipUnless(
    DN2.is_file() and DT2.is_file() and AS_NEW.is_file(),
    'official OS files or m68k toolchain absent')

_BUNDLE = None


def bundle():
    """Decode + reconstruct + rebuild once per session (the decode is ~8 s
    per official file and every gated case consumes the same bundle)."""
    global _BUNDLE
    if _BUNDLE is None:
        work = Path(tempfile.mkdtemp(prefix='dn2-task2-'))
        atexit.register(shutil.rmtree, work, ignore_errors=True)
        dn2, dt2 = BUILD.resolve_inputs()
        decoded = {**BUILD.REFERENCE.decode_official(dn2, 'dn2'),
                   **BUILD.REFERENCE.decode_official(dt2, 'dt2')}
        r027 = BUILD.reconstruct_r027(decoded)
        parent = BUILD.fabricate_r027_parent(work, r027)
        r028 = BUILD.build_r028(work / 'build', parent)
        _BUNDLE = (r027, parent, r028)
    return _BUNDLE


class InputResolutionTests(unittest.TestCase):
    """Ungated: the builder refuses a wrong official file before anything
    else runs, and names the file in the refusal (review focus 1)."""

    def _workspace_with(self, dn2_bytes, dt2_bytes):
        workspace = Path(tempfile.mkdtemp(prefix='dn2-workspace-'))
        self.addCleanup(shutil.rmtree, workspace, ignore_errors=True)
        (workspace / 'Digitone_II_OS1.11.syx').write_bytes(dn2_bytes)
        (workspace / 'Digitakt_II_OS1.16.syx').write_bytes(dt2_bytes)
        self.addCleanup(os.environ.pop, 'DN2_WORKSPACE', None)
        os.environ['DN2_WORKSPACE'] = str(workspace)
        return workspace

    def test_refuses_wrong_bytes_and_sha256(self):
        release = json.loads((ROOT / 'releases/r027.json').read_text())
        dn2_spec = release['inputs']['dn2']
        # Right name, wrong size.
        self._workspace_with(b'\x00' * 100, b'\x00' * 100)
        with self.assertRaisesRegex(ValueError, 'Digitone_II_OS1.11.syx'):
            BUILD.resolve_inputs()
        # Right size, wrong sha256 (all zeros is not the official image).
        self._workspace_with(b'\x00' * dn2_spec['bytes'], b'\x00' * 100)
        with self.assertRaisesRegex(ValueError, 'Digitone_II_OS1.11.syx'):
            BUILD.resolve_inputs()

    def test_refuses_missing_file(self):
        workspace = Path(tempfile.mkdtemp(prefix='dn2-workspace-'))
        self.addCleanup(shutil.rmtree, workspace, ignore_errors=True)
        self.addCleanup(os.environ.pop, 'DN2_WORKSPACE', None)
        os.environ['DN2_WORKSPACE'] = str(workspace)
        with self.assertRaisesRegex(ValueError, 'Digitone_II_OS1.11.syx'):
            BUILD.resolve_inputs()


@needs_inputs
class BuildR028Tests(unittest.TestCase):
    def test_r028_reconstruction_matches_manifest(self):
        _, _, r028 = bundle()
        outputs = json.loads((ROOT / 'releases/r028.json').read_text())['outputs']
        self.assertEqual(BUILD.sha(r028['expanded']),
                         outputs['expanded_main_sha256'])
        self.assertEqual(BUILD.sha(r028['staged']), outputs['main_sha256'])
        self.assertEqual(BUILD.sha(r028['runtime']), outputs['runtime_sha256'])
        self.assertEqual(BUILD.sha(r028['dsp']), outputs['dsp_sha256'])
        # The recorded provenance matches the R028 receipt semantics: the
        # two helper appends land where the manifest's offline-checked
        # notes pin them (32 B popup helper, 138 B persistence helper
        # padded to 140 B), and the five recorded edits are the two jsr
        # retargets, the build-id flip, the bootstrap jmp retarget and the
        # CAVE wrapper swap.
        self.assertEqual([a['name'] for a in r028['additions']],
                         ['browser_open_reset', 'sampler_machine_persist'])
        self.assertEqual([a['address'] for a in r028['additions']],
                         ['0x47acfd48', '0x47acfd68'])
        self.assertEqual([a['bytes'] for a in r028['additions']], [32, 140])
        self.assertEqual([e['address'] for e in r028['edits']],
                         [hex(BUILD.RESET.PATCH_ADDRESS),
                          hex(BUILD.RESET.SETTER_HOOK), hex(BUILD.MARKER),
                          hex(BUILD.BASE + 0xb2), hex(BUILD.TAIL.CAVE)])

    def test_dsp_scalars_are_the_committed_patches(self):
        r027, _, r028 = bundle()
        expected = bytearray(r027['dsp'])
        for offset, old, new, _note in GAIN.PATCHES:
            word = int.from_bytes(expected[offset:offset + 2], 'little')
            self.assertEqual(word, old)
            expected[offset:offset + 2] = new.to_bytes(2, 'little')
        self.assertEqual(r028['dsp'], bytes(expected))
        self.assertEqual(BUILD.sha(r028['dsp']), GAIN.OUTPUT_SHA)

    def test_fabricated_r028_parent_passes_stage_verification(self):
        _, _, r028 = bundle()
        work = Path(tempfile.mkdtemp(prefix='dn2-task2-parent-'))
        self.addCleanup(shutil.rmtree, work, ignore_errors=True)
        parent = BUILD.fabricate_r028_parent(work, r028)
        stage = _load('v1_stage_task2', ROOT / 'port/mods/build_dn2_v1_mods.py')
        staged, receipt, expanded = stage._verify_parent(parent)
        self.assertEqual(staged, r028['staged'])
        self.assertEqual(expanded, r028['expanded'])
        self.assertEqual(receipt['build'], 'R028')

    def test_fabricated_r028_parent_passes_placement_scan(self):
        """Fix round 1: the fabricated parent must satisfy scan.plan().

        Emptiness equivalence (ruling B3): placement is append-only past
        BASE+len(image), and the image is sha-gated identical to the real
        R028 expanded; exclusion bands only shape the CLEAN set, which
        feeds overlap checks that cannot fire for an append layout. So
        empty copies/maps are provably sufficient for plan() acceptance.
        """
        _, _, r028 = bundle()
        work = Path(tempfile.mkdtemp(prefix='dn2-task2-scan-'))
        self.addCleanup(shutil.rmtree, work, ignore_errors=True)
        parent = BUILD.fabricate_r028_parent(work, r028)
        # scan.py does its own sys.path insertion of its directory.
        scan = _load('scan_task2', ROOT / 'port/mods/scan.py')
        image = scan.v1_image.expand(parent)
        needs = [('copier', 128), ('chunk_a', 4096)]
        placed = scan.plan(parent, needs)
        anchor = (BUILD.BASE + len(image) + 3) & ~3
        self.assertEqual(placed['copier'], (anchor, 128))
        self.assertEqual(placed['chunk_a'], ((anchor + 128 + 3) & ~3, 4096))
        # Extents contiguous and 4-aligned.
        self.assertEqual(placed['copier'][0] % 4, 0)
        self.assertEqual(placed['chunk_a'][0] % 4, 0)
        self.assertEqual(placed['chunk_a'][0], placed['copier'][0] + 128)


@needs_inputs
class StageTargetsTests(unittest.TestCase):
    """Task 3: the committed V1.x stage, run on the fabricated R028 parent,
    reproduces every release manifest byte-for-byte (expanded + staged + the
    recipe tail-compression identity pinned natively), and refuses a tampered
    parent through the stage's own verification path -- never a silent pass.
    """

    def test_v1x_targets_match_manifests(self):
        _, _, r028 = bundle()
        work = Path(tempfile.mkdtemp(prefix='dn2-task3-targets-'))
        self.addCleanup(shutil.rmtree, work, ignore_errors=True)
        parent = BUILD.fabricate_r028_parent(work, r028)
        targets = BUILD.stage_targets(parent, work / 'stage')
        self.assertEqual(sorted(targets), ['V1.0', 'V1.1', 'V1.2', 'V1.3'])
        for build_id, manifest_path, _flag in BUILD.RELEASES:
            manifest = json.loads((ROOT / manifest_path).read_text())
            outputs = manifest['outputs']
            target = targets[build_id]
            self.assertEqual(target['manifest'], manifest)
            self.assertEqual(target['receipt']['build'], build_id)
            self.assertEqual(BUILD.sha(target['expanded']),
                             outputs['expanded_main_sha256'])
            self.assertEqual(BUILD.sha(target['staged']),
                             outputs['main_sha256'])
            # The recipe's tail-compression identity: the staged image is
            # the expanded projection with the tail past the shared cutoff
            # compressed (BUILD.TAIL_CUTOFF == CUT - BASE == 3124052).
            self.assertEqual(
                BUILD.sha(BUILD.REFERENCE.compress_tail(
                    target['expanded'], BUILD.TAIL_CUTOFF)),
                outputs['main_sha256'])

    def test_stage_receives_a_verified_parent(self):
        _, _, r028 = bundle()
        work = Path(tempfile.mkdtemp(prefix='dn2-task3-tamper-'))
        self.addCleanup(shutil.rmtree, work, ignore_errors=True)
        parent = BUILD.fabricate_r028_parent(work, r028)
        tampered = work / 'tampered-parent'
        shutil.copytree(parent, tampered)
        projection = tampered / 'expanded' / 'main-os.bin'
        data = bytearray(projection.read_bytes())
        data[len(data) // 2] ^= 0xFF
        projection.write_bytes(bytes(data))
        out = work / 'stage-out'
        with self.assertRaises(ValueError):
            BUILD.stage_targets(tampered, out)
        # The refusal fires before any staged output is written anywhere.
        self.assertEqual(list(out.rglob('main-os.bin')), [])


if __name__ == '__main__':
    unittest.main()