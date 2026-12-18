"""emu_env's cfkit sections-env wiring (Task 9 finding, Task 10 fix at source).

cfkit's fastemu.setup resolves the device profile via emu.config.main_image()
(DT2_MAIN_IMG, else a sections/*MAIN_OS*.bin glob under DT2_SECTIONS) and does
NOT accept the raw stock .syx -- the first live boot_kit run died
NotFound('No MAIN OS image in sections/'). boot_kit must wire the same
setdefault the live runs worked around via invocation env, and boot_gate.py
stays the only place that auto-extracts the section.
"""

import importlib.util
import os
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_emu_env():
    spec = importlib.util.spec_from_file_location('emu_env', ROOT / 'scripts' / 'emu_v11' / 'emu_env.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class SectionsEnv(unittest.TestCase):
    ENV_KEYS = ('DT2_SECTIONS', 'DT2_MAIN_IMG', 'DN2_WORKSPACE')

    def setUp(self):
        self.emu_env = _load_emu_env()
        self._saved = {k: os.environ.get(k) for k in self.ENV_KEYS}

    def tearDown(self):
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def _workspace(self, with_section=True):
        ws = Path(tempfile.mkdtemp())
        os.environ['DN2_WORKSPACE'] = str(ws)
        sections = ws / 'build' / 'v1.1-controls' / 'sections'
        if with_section:
            sections.mkdir(parents=True)
            (sections / 'section_3_MAIN_OS.bin').write_bytes(b'\x00' * 16)
        return ws, sections

    def test_defaults_to_workspace_extraction(self):
        os.environ.pop('DT2_SECTIONS', None)
        os.environ.pop('DT2_MAIN_IMG', None)
        _ws, sections = self._workspace()
        self.emu_env.sections_env()
        self.assertEqual(os.environ['DT2_SECTIONS'], str(sections))
        self.assertEqual(os.environ['DT2_MAIN_IMG'], str(sections / 'section_3_MAIN_OS.bin'))

    def test_explicit_env_wins(self):
        custom = Path(tempfile.mkdtemp()) / 'custom'
        custom.mkdir()
        (custom / 'section_3_MAIN_OS.bin').write_bytes(b'\x00' * 16)
        os.environ['DT2_SECTIONS'] = str(custom)
        os.environ.pop('DT2_MAIN_IMG', None)
        self._workspace()
        self.emu_env.sections_env()
        self.assertEqual(os.environ['DT2_SECTIONS'], str(custom))
        self.assertEqual(os.environ['DT2_MAIN_IMG'], str(custom / 'section_3_MAIN_OS.bin'))

    def test_missing_section_exits_2_with_guidance(self):
        os.environ.pop('DT2_SECTIONS', None)
        os.environ.pop('DT2_MAIN_IMG', None)
        self._workspace(with_section=False)          # no sections dir at all
        with self.assertRaises(SystemExit) as ctx:
            self.emu_env.sections_env()
        self.assertEqual(ctx.exception.code, 2)
        self.assertNotIn('DT2_MAIN_IMG', os.environ)   # nothing half-wired on failure


class BootKitWiresSectionsEnv(unittest.TestCase):
    def test_boot_kit_sets_sections_env_before_constructing_kit(self):
        emu_env = _load_emu_env()
        saved = {k: os.environ.get(k) for k in SectionsEnv.ENV_KEYS}
        ws, sections = SectionsEnv._workspace(self)
        os.environ.pop('DT2_SECTIONS', None)
        os.environ.pop('DT2_MAIN_IMG', None)
        seen = {}

        class FakeKit:
            def __init__(self, image, syx, symbols, out):
                seen['dt2_main_img_at_construction'] = os.environ.get('DT2_MAIN_IMG')
                seen['dt2_sections_at_construction'] = os.environ.get('DT2_SECTIONS')

        class FakeCfkit:
            Kit = FakeKit

        image = ws / 'main-os.bin'
        image.write_bytes(b'\x00' * 16)
        try:
            emu_env.boot_kit(FakeCfkit, image, ws / 'out')
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        self.assertEqual(seen['dt2_sections_at_construction'], str(sections))
        self.assertEqual(seen['dt2_main_img_at_construction'], str(sections / 'section_3_MAIN_OS.bin'))


if __name__ == '__main__':
    unittest.main()