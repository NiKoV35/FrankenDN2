"""build_v11's fail-fast guards + build.py's two-spot V1.1 wiring.

The chain's happy path is proved end-to-end by the Task 11 gate rebuild
(A5/B11: the packaged syx sha-matches releases/v1.1.json). These tests pin
the refusals that must fire before any subprocess runs -- with temp files
only, so they never depend on this machine's build inputs -- and the wiring
itself: build.py accepts --target V1.1 and dispatches it into
port/mods/build_v11.py.
"""

import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _build_v11():
    return _load('build_v11', ROOT / 'port' / 'mods' / 'build_v11.py')


class FakeArgs:
    """Everything build_v11.build touches; defaults keep every guard's
    fail-fast order reachable without this machine's build inputs."""

    def __init__(self, tmp, **kw):
        donor = tmp / 'donor-section_3_MAIN_OS.bin'
        donor.write_bytes(b'donor stand-in: the wrapper checks presence; '
                          b'the stage checks the hash pin')
        toolchain = tmp / 'paths.json'
        tool = tmp / 'container_tool'
        tool.write_bytes(b'')
        toolchain.write_text(json.dumps({'container_tool': str(tool)}))
        self.target = 'V1.1'
        self.sample_bank = None
        self.dn2 = tmp / 'nonexistent-dn2.syx'
        self.dt2 = tmp / 'nonexistent-dt2.syx'
        self.out = tmp / 'V1.1.syx'
        self.toolchain = toolchain
        self.work = None
        self.donor = donor
        self.mods = None
        for key, value in kw.items():
            setattr(self, key, value)


class Guards(unittest.TestCase):
    def setUp(self):
        import tempfile
        self._tmpdir = tempfile.TemporaryDirectory(prefix='test-v11-build-')
        self.tmp = Path(self._tmpdir.name)
        self.su = _build_v11()

    def tearDown(self):
        self._tmpdir.cleanup()

    def test_default_donor_path_pinned(self):
        self.assertEqual(
            self.su.DEFAULT_DONOR,
            Path('/Users/nikov/IA/build/v1.1-spike/donor-dt2/section_3_MAIN_OS.bin'))

    def test_sample_bank_refused(self):
        args = FakeArgs(self.tmp, sample_bank=self.tmp / 'bank')
        with self.assertRaises(ValueError) as ctx:
            self.su.build(args)
        self.assertIn('gate configuration', str(ctx.exception))

    # NOTE: the wrapper no longer refuses a missing donor. Donor necessity
    # is derived from the selected spec set and owned by the stage (it
    # requires --donor only when a selected mod carries an assets block;
    # the V1.1b set carries none). The wrapper passes --donor only when the
    # file is present -- covered by the stage-level tests, not here.

    def test_missing_container_tool_refused(self):
        bad = self.tmp / 'bad-paths.json'
        bad.write_text(json.dumps({'container_tool': str(self.tmp / 'no-such-tool')}))
        args = FakeArgs(self.tmp, toolchain=bad)
        with self.assertRaises(ValueError) as ctx:
            self.su.build(args)
        self.assertIn('Missing tool dependency container_tool', str(ctx.exception))

    def test_out_inside_repo_refused(self):
        args = FakeArgs(self.tmp, out=ROOT / 'v11-out-probe')
        with self.assertRaises(ValueError) as ctx:
            self.su.build(args)
        self.assertIn('outside the source repository', str(ctx.exception))

    def test_out_exists_refused(self):
        args = FakeArgs(self.tmp)
        args.out.write_bytes(b'pre-existing')
        with self.assertRaises(FileExistsError):
            self.su.build(args)


class Wiring(unittest.TestCase):
    def test_build_py_dispatches_v11(self):
        """build.py's V1.1 spot loads port/mods/build_v11.py and calls its
        build(args) -- proved by the sample-bank refusal surfacing as
        build_v11's own first guard (the dispatch happens before any build
        work; this error can only come from build_v11.build)."""
        saved = list(sys.path)
        try:
            if str(ROOT) not in sys.path:      # build.py imports tools.check_inputs
                sys.path.insert(0, str(ROOT))
            build = _load('build_mod', ROOT / 'build.py')
        finally:
            sys.path[:] = saved
        import tempfile
        with tempfile.TemporaryDirectory(prefix='test-v11-dispatch-') as tmp:
            args = FakeArgs(Path(tmp), sample_bank=Path(tmp) / 'bank')
            with self.assertRaises(ValueError) as ctx:
                build.build(args)
        self.assertIn('gate configuration', str(ctx.exception))

    def test_v11_is_an_accepted_choice(self):
        """argparse accepts --target V1.1 (it then fails on the missing
        required OS-file arguments -- not on 'invalid choice')."""
        completed = subprocess.run(
            [sys.executable, '-B', 'build.py', '--target', 'V1.1'],
            cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(completed.returncode, 2)
        self.assertIn('required', completed.stderr)
        self.assertNotIn('invalid choice', completed.stderr)


if __name__ == '__main__':
    unittest.main()