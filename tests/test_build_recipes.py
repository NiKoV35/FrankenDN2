"""R028 reconstruction + V1.x staging + emission gates for ``tools/build_recipes.py``.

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

``RecipeOutputTests`` (Task 4, same gate, slow -- shared pipeline runs in
setUpClass writing to a tmp dir): the emission pipeline's per-release
recipes reconstruct (via ``tools/recipe_reference.py``) to every manifest's
``expanded_main_sha256``/``dsp_sha256``/``main_sha256``; two pipeline runs
are byte-identical (review focus 5, determinism); the generator places
``web/recipes/R027/release.json`` but never ``web/recipes/R027/recipe.json``
(the ``git mv`` in the emission commit places that, carrying the 06e8166
two-field provenance repair), and the relocated R027 recipe is pinned
post-move: new location only, schema/release identity, the manifest
reconstruct gate.

Ungated classes: ``resolve_inputs`` fails fast on a wrong official file
(sha256 + bytes, message naming the file) using a dummy workspace -- no
firmware required; and ``R027ProvenanceWalkTests`` verifies every
provenance entry of the relocated R027 recipe against the working tree
(the exporter's rule -- the drift class the 06e8166 repair fixed).
"""
import atexit
import hashlib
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
_DECODED = None


def decoded_files():
    """The decoded official sections, once per session (~8 s per file; every
    gated class -- reconstruct, staging, emission -- consumes the same pair)."""
    global _DECODED
    if _DECODED is None:
        dn2, dt2 = BUILD.resolve_inputs()
        _DECODED = {**BUILD.REFERENCE.decode_official(dn2, 'dn2'),
                    **BUILD.REFERENCE.decode_official(dt2, 'dt2')}
    return _DECODED


def bundle():
    """Decode + reconstruct + rebuild once per session (the decode is ~8 s
    per official file and every gated case consumes the same bundle)."""
    global _BUNDLE
    if _BUNDLE is None:
        work = Path(tempfile.mkdtemp(prefix='dn2-task2-'))
        atexit.register(shutil.rmtree, work, ignore_errors=True)
        r027 = BUILD.reconstruct_r027(decoded_files())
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


class R027ProvenanceWalkTests(unittest.TestCase):
    """Ungated: every provenance entry of the relocated R027 recipe cites a
    committed repo file whose working-tree bytes match the recorded sha256
    -- the exporter's ``provenance()`` rule (tools/export_browser_recipe.py)
    applied to the whole graph, on any machine.

    This is the drift class the 06e8166 repair fixed: a cited file changed
    after the recipe was exported, silently invalidating its provenance.
    The gated suite catches the same drift (every gated run's ``export()``
    re-verifies all 23k entries against the tree), but this walk runs
    without the official files or the toolchain and pins the relocated
    recipe itself -- the one recipe the generator never re-exports.
    """

    def _check(self, entries, where):
        for entry in entries or []:
            self.assertIsInstance(entry, dict, where)
            self.assertEqual(set(entry), {'source', 'sha256', 'reason'}, where)
            relative = Path(entry['source'])
            self.assertFalse(relative.is_absolute(), where)
            self.assertNotIn('..', relative.parts, where)
            self.assertTrue(entry['reason'].strip(), where)
            path = ROOT / relative
            self.assertTrue(path.is_file(), f'{where}: missing {entry["source"]}')
            self.assertEqual(
                hashlib.sha256(path.read_bytes()).hexdigest(), entry['sha256'],
                f'{where}: stale provenance sha256 for {entry["source"]}')

    def test_r027_recipe_provenance_matches_the_tree(self):
        recipe = json.loads(
            (ROOT / 'web/recipes' / 'R027' / 'recipe.json').read_text())
        checked = 0
        for name, spec in recipe['sources'].items():
            self._check(spec.get('provenance'), f'sources/{name}')
            for op in spec.get('operations') or []:
                if 'provenance' in op:
                    self._check([op['provenance']], f'sources/{name} operation')
            checked += len(spec.get('provenance') or []) + sum(
                1 for op in spec.get('operations') or [] if 'provenance' in op)
        for name, spec in recipe.get('images', {}).items():
            for op in spec.get('operations') or []:
                if 'provenance' in op:
                    self._check([op['provenance']], f'images/{name} operation')
            checked += sum(1 for op in spec.get('operations') or []
                           if 'provenance' in op)
        # Non-vacuous: the graph's provenance is in the tens of thousands.
        self.assertGreater(checked, 20000)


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
        self.assertEqual(sorted(targets), ['V1.0', 'V1.1', 'V1.2', 'V1.3', 'V1.4', 'V1.5', 'V1.6'])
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


@needs_inputs
class RecipeOutputTests(unittest.TestCase):
    """Task 4: the emission pipeline, gated against the committed manifests.

    One shared pipeline run in setUpClass (official files + toolchain; the
    decode is cached session-wide). Note for the exporter's provenance gate:
    ``export()`` resolves ``web/recipes/<build>/placement.json`` against the
    repo root, so these tmp-dir runs read the placement records written by
    the first real run (on disk from Step 4 onward, committed thereafter).
    """

    @classmethod
    def setUpClass(cls):
        cls.work = Path(tempfile.mkdtemp(prefix='dn2-task4-'))
        atexit.register(shutil.rmtree, cls.work, ignore_errors=True)
        cls.decoded = decoded_files()
        cls.out = cls.work / 'out'
        BUILD.write_recipes(cls.out, cls.decoded, cls.work / 'run')

    def _manifest(self, build_id):
        for bid, path, _flag in BUILD.RELEASES:
            if bid == build_id:
                return json.loads((ROOT / path).read_text())
        raise AssertionError(f'unknown build {build_id}')

    def test_emitted_recipes_reconstruct_to_manifests(self):
        for build_id, _path, _flag in BUILD.RELEASES:
            recipe = json.loads(
                (self.out / build_id / 'recipe.json').read_text())
            outputs = self._manifest(build_id)['outputs']
            images = BUILD.REFERENCE.reconstruct(recipe, self.decoded)
            self.assertEqual(BUILD.sha(images['main_expanded']),
                             outputs['expanded_main_sha256'], build_id)
            self.assertEqual(BUILD.sha(images['dsp']),
                             outputs['dsp_sha256'], build_id)
            self.assertEqual(
                BUILD.sha(BUILD.REFERENCE.compress_tail(
                    images['main_expanded'], BUILD.TAIL_CUTOFF)),
                outputs['main_sha256'], build_id)
            # The generator never places the R027 recipe: only its
            # release.json projection is generator-written (the git mv in
            # the emission commit places recipe.json; ruling 1).
            self.assertFalse((self.out / 'R027' / 'recipe.json').exists())

    def test_recipes_are_deterministic(self):
        """Review focus 5: a second pipeline run is byte-identical."""
        out2 = self.work / 'out-2'
        BUILD.write_recipes(out2, self.decoded, self.work / 'run-2')
        rel = ['R027/release.json'] + [f'{b}/{f}' for b, _p, _f in BUILD.RELEASES
                                       for f in ('recipe.json', 'release.json',
                                                 'placement.json')]
        for rel_path in rel:
            self.assertEqual(BUILD.sha((self.out / rel_path).read_bytes()),
                             BUILD.sha((out2 / rel_path).read_bytes()),
                             rel_path)

    def test_r027_relocation_is_content_identical(self):
        """The git-mv placement invariant, post-commit.

        The brief's Step 1 sha-equality assertion (moved blob == pre-move
        blob) was superseded by the 06e8166 staleness repair: the relocated
        recipe carries two repaired provenance sha256 fields (the cited
        ``port/public-bank/build.py`` changed after the recipe was
        exported), so the two blobs differ in exactly those fields. What
        is true post-commit is pinned here: the recipe lives at the new
        location only, its release record is the r027.json projection, it
        carries schema 1 / release R027, and it reconstructs to the
        manifest. The repaired provenance itself is pinned ungated by
        ``R027ProvenanceWalkTests`` and re-verified by every gated
        ``export()`` run.
        """
        manifest = json.loads((ROOT / 'releases/r027.json').read_text())
        release = json.loads(
            (ROOT / 'web/recipes/R027/release.json').read_text())
        self.assertEqual(release,
                         {k: manifest[k] for k in ('build', 'inputs', 'outputs')})
        moved = ROOT / 'web/recipes' / 'R027' / 'recipe.json'
        self.assertTrue(moved.is_file(), 'the relocated R027 recipe is missing')
        self.assertFalse((ROOT / 'web/recipe.json').exists(),
                         'web/recipe.json should be gone after the git mv')
        recipe = json.loads(moved.read_text())
        self.assertEqual(recipe['schema'], 1)
        self.assertEqual(recipe['release'], 'R027')
        outputs = manifest['outputs']
        images = BUILD.REFERENCE.reconstruct(recipe, self.decoded)
        self.assertEqual(BUILD.sha(images['main_expanded']),
                         outputs['expanded_main_sha256'])
        self.assertEqual(BUILD.sha(images['dsp']), outputs['dsp_sha256'])
        self.assertEqual(
            BUILD.sha(BUILD.REFERENCE.compress_tail(
                images['main_expanded'], BUILD.TAIL_CUTOFF)),
            outputs['main_sha256'])


if __name__ == '__main__':
    unittest.main()