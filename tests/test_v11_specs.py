"""specs_v11 loader contracts: pin discipline before any V1.1 spec lands.

Mirrors tests/test_v1_specs.py's pattern for the vendored dnfw loader, with
one difference: the V1.1 specs are frankendn2-original (own SOURCE.json
pins, no dnfw provenance), and they land one-per-task (Tasks 2-4), so the
tests here are written to stay valid across that rollout: absence-conditional
where a spec has not landed yet, fixture-based for the drift/missing-pin
paths that must hold from the first task.
"""

import importlib.util
import json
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


v11 = _load('v11_specs', ROOT/'port/mods/specs_v11.py')


def _spec_path(mod_id):
    return v11.SPECS_V11_DIR/f'{mod_id}.json'


class V11Specs(unittest.TestCase):
    def test_specs_v11_ids(self):
        self.assertEqual(v11.SPECS_V11, ('groupsep', 'uileds', 'dt2icons'))

    def test_load_rejects_unknown_mod_id(self):
        with self.assertRaises(ValueError):
            v11.load('nosuchmod')

    def test_unlanded_spec_refuses_to_load(self):
        # Task-1 state: nothing pinned yet, so load() must refuse. Once a
        # spec lands (Tasks 2-4) its content tests take over and this skips.
        for mod_id in v11.SPECS_V11:
            if _spec_path(mod_id).exists():
                continue
            with self.assertRaises(ValueError):
                v11.load(mod_id)

    def test_drifted_pin_refuses_load_and_verify(self):
        # Self-contained fixture: a groupsep.json with a wrong pin in a
        # throwaway copy of the tree. Proves the drift path from Task 1,
        # before the real spec exists.
        with tempfile.TemporaryDirectory() as directory:
            mods = Path(directory)/'mods'
            shutil.copytree(ROOT/'port/mods', mods)
            copy = _load('v11_specs_copy', mods/'specs_v11.py')
            (mods/'specs_v11/groupsep.json').write_text('{}')
            source = json.loads((mods/'specs_v11/SOURCE.json').read_text())
            source['files']['groupsep.json'] = {'sha256': '0'*64,
                                                'source': 'test fixture'}
            (mods/'specs_v11/SOURCE.json').write_text(json.dumps(source))
            with self.assertRaises(ValueError):
                copy.load('groupsep')
            with self.assertRaises(ValueError):
                copy.verify_pins()

    def test_missing_pin_refuses_to_load(self):
        with tempfile.TemporaryDirectory() as directory:
            mods = Path(directory)/'mods'
            shutil.copytree(ROOT/'port/mods', mods)
            copy = _load('v11_specs_copy', mods/'specs_v11.py')
            (mods/'specs_v11/groupsep.json').write_text('{}')
            # SOURCE.json keeps its empty files map: no pin for groupsep.
            with self.assertRaises(ValueError):
                copy.load('groupsep')

    def test_verify_pins_passes_when_all_three_landed(self):
        missing = [mod_id for mod_id in v11.SPECS_V11
                   if not _spec_path(mod_id).exists()]
        if missing:
            self.skipTest(f'specs not yet landed: {missing}')
        self.assertIsNone(v11.verify_pins())


if __name__ == '__main__':
    unittest.main()