"""build_v15's fail-fast guards + build.py's two-spot V1.5 wiring.

The chain's happy path is proved end-to-end by the gate rebuild (the packaged
syx sha-matches releases/v1.5.json). These tests pin the refusals that must
fire before any subprocess runs -- with temp files only, so they never depend
on this machine's build inputs -- and the wiring itself: build.py accepts
--target V1.5 and dispatches it into port/mods/build_v15.py, while the
default --target is V1.5 as of the owner's hardware confirmation
(2026-12-31; the default switch is its own owner-confirmation commit, the
cdc99e1 pattern).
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


def _build_v15():
    return _load('build_v15', ROOT / 'port' / 'mods' / 'build_v15.py')


class FakeArgs:
    """Everything build_v15.build touches; defaults keep every guard's
    fail-fast order reachable without this machine's build inputs."""

    def __init__(self, tmp, **kw):
        toolchain = tmp / 'paths.json'
        tool = tmp / 'container_tool'
        tool.write_bytes(b'')
        toolchain.write_text(json.dumps({'container_tool': str(tool)}))
        self.target = 'V1.5'
        self.sample_bank = None
        self.dn2 = tmp / 'nonexistent-dn2.syx'
        self.dt2 = tmp / 'nonexistent-dt2.syx'
        self.out = tmp / 'V1.5.syx'
        self.toolchain = toolchain
        self.work = None
        self.mods = None
        for key, value in kw.items():
            setattr(self, key, value)


class Guards(unittest.TestCase):
    def setUp(self):
        import tempfile
        self._tmpdir = tempfile.TemporaryDirectory(prefix='test-v15-build-')
        self.tmp = Path(self._tmpdir.name)
        self.su = _build_v15()

    def tearDown(self):
        self._tmpdir.cleanup()

    def test_sample_bank_refused(self):
        args = FakeArgs(self.tmp, sample_bank=self.tmp / 'bank')
        with self.assertRaises(ValueError) as ctx:
            self.su.build(args)
        self.assertIn('gate configuration', str(ctx.exception))

    def test_missing_container_tool_refused(self):
        bad = self.tmp / 'bad-paths.json'
        bad.write_text(json.dumps({'container_tool': str(self.tmp / 'no-such-tool')}))
        args = FakeArgs(self.tmp, toolchain=bad)
        with self.assertRaises(ValueError) as ctx:
            self.su.build(args)
        self.assertIn('Missing tool dependency container_tool', str(ctx.exception))

    def test_out_inside_repo_refused(self):
        args = FakeArgs(self.tmp, out=ROOT / 'v15-out-probe')
        with self.assertRaises(ValueError) as ctx:
            self.su.build(args)
        self.assertIn('outside the source repository', str(ctx.exception))

    def test_out_exists_refused(self):
        args = FakeArgs(self.tmp)
        args.out.write_bytes(b'pre-existing')
        with self.assertRaises(FileExistsError):
            self.su.build(args)

    def test_work_inside_repo_refused(self):
        args = FakeArgs(self.tmp, work=ROOT / 'v15-work-probe')
        with self.assertRaises(ValueError) as ctx:
            self.su.build(args)
        self.assertIn('outside the source repository', str(ctx.exception))


class Wiring(unittest.TestCase):
    def test_build_py_dispatches_v15(self):
        """build.py's V1.5 spot loads port/mods/build_v15.py and calls its
        build(args) -- proved by the sample-bank refusal surfacing as
        build_v15's own first guard (the dispatch happens before any build
        work; this error can only come from build_v15.build)."""
        saved = list(sys.path)
        try:
            if str(ROOT) not in sys.path:      # build.py imports tools.check_inputs
                sys.path.insert(0, str(ROOT))
            build = _load('build_mod_v15', ROOT / 'build.py')
        finally:
            sys.path[:] = saved
        import tempfile
        with tempfile.TemporaryDirectory(prefix='test-v15-dispatch-') as tmp:
            args = FakeArgs(Path(tmp), sample_bank=Path(tmp) / 'bank')
            with self.assertRaises(ValueError) as ctx:
                build.build(args)
        self.assertIn('gate configuration', str(ctx.exception))

    def test_v15_is_an_accepted_choice(self):
        """argparse accepts --target V1.5 (it then fails on the missing
        required OS-file arguments -- not on 'invalid choice')."""
        completed = subprocess.run(
            [sys.executable, '-B', 'build.py', '--target', 'V1.5'],
            cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(completed.returncode, 2)
        self.assertIn('required', completed.stderr)
        self.assertNotIn('invalid choice', completed.stderr)

    def test_default_moved_to_v16_v15_stays_available(self):
        """V1.6 became the default --target on the owner's hardware
        confirmation (2027-01-01; the cdc99e1 pattern); V1.5 stays
        reproducible behind --target. Pinned at the argparse line so an
        accidental switch or removal fails a test, not a release."""
        text = (ROOT / 'build.py').read_text()
        self.assertIn("default='V1.6'", text)
        self.assertIn("'V1.5', 'V1.6'", text)


if __name__ == '__main__':
    unittest.main()