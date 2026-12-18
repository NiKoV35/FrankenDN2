"""specs_v11 loader contracts: pin discipline before any V1.1 spec lands.

Mirrors tests/test_v1_specs.py's pattern for the vendored dnfw loader, with
one difference: the V1.1 specs are frankendn2-original (own SOURCE.json
pins, no dnfw provenance), and they land one-per-task (Tasks 2-4), so the
tests here are written to stay valid across that rollout: absence-conditional
where a spec has not landed yet, fixture-based for the drift/missing-pin
paths that must hold from the first task.
"""

import hashlib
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


# Final bytes of the groupsep stub edit, verified by objdump -D round-trip
# against the plan's listing (8-bit branches; hand-encoded, see ledger).
GROUPSEP_STOCK = ('202f00040c800000000a62100c8000000004670470014e75'
                  '70024e7570004e75000000000000')
GROUPSEP_NEW = ('202f00040c800000000a62160c8000000004670662087001'
                '4e7570034e7570024e7570004e75')


# Final bytes of the uileds LED wrapper (76 B, 4-aligned, no padding),
# hand-encoded from the proven ptn_leds encodings (directjump blob @0xA4)
# and verified by objdump -D round-trip. Tail is JMP (4EF9), not JSR
# (4EB9); the single branch is 8-bit (673c -> stock_tail). SET_LED returns
# a status in d0, NOT the manager, so the singleton getter is re-called
# before each claim (ledger ruling, Task 3).
UILEDS_WRAPPER = ('206f00044a280021673c4eb94018aabc4878006148780002'
                  '4878000f2f004eb94002c3184fef00104eb94018aabc4878'
                  '006148780002487800102f004eb94002c3184fef00104ef9'
                  '467900a4')


class UiledsSpec(unittest.TestCase):
    def test_uileds_wrapper_shape(self):
        data = bytes.fromhex(UILEDS_WRAPPER)
        self.assertEqual(len(data), 76)
        self.assertEqual(len(data) % 4, 0)

    def test_uileds_spec_content(self):
        spec = v11.load('uileds')
        self.assertEqual(len(spec['edits']), 2)
        edit_pad, edit_slot = spec['edits']
        self.assertEqual(edit_pad['va'], 0x40338730)
        self.assertEqual(edit_pad['stock'], '00' * 76)
        self.assertEqual(edit_pad['new'], UILEDS_WRAPPER)
        self.assertEqual(edit_slot['va'], 0x4020097C)
        self.assertEqual(edit_slot['stock'], '467900a4')
        self.assertEqual(edit_slot['new'], '47a5e194')
        self.assertEqual(len(bytes.fromhex(edit_slot['stock'])),
                         len(bytes.fromhex(edit_slot['new'])))
        guards = {g['va']: g['bytes'] for g in spec['guards']}
        self.assertEqual(guards[0x40338730], '00' * 334)
        self.assertEqual(guards[0x4020097C], '467900a4')

    def test_uileds_pin_matches_file(self):
        pins = json.loads((v11.SPECS_V11_DIR/'SOURCE.json').read_text())['files']
        data = (v11.SPECS_V11_DIR/'uileds.json').read_bytes()
        self.assertEqual(pins['uileds.json']['sha256'],
                         hashlib.sha256(data).hexdigest())


class GroupsepSpec(unittest.TestCase):
    def test_groupsep_spec_content(self):
        spec = v11.load('groupsep')
        self.assertEqual(len(spec['edits']), 1)
        edit = spec['edits'][0]
        self.assertEqual(edit['va'], 0x40338708)
        self.assertEqual(edit['stock'], GROUPSEP_STOCK)
        self.assertEqual(edit['new'], GROUPSEP_NEW)
        self.assertEqual(len(bytes.fromhex(GROUPSEP_STOCK)), 38)
        self.assertEqual(len(bytes.fromhex(GROUPSEP_NEW)), 38)
        guards = {g['va']: g['bytes'] for g in spec['guards']}
        self.assertEqual(guards[0x40338708], GROUPSEP_STOCK)
        self.assertEqual(guards[0x40059274], '4ef947a5e16c')

    def test_groupsep_pin_matches_file(self):
        pins = json.loads((v11.SPECS_V11_DIR/'SOURCE.json').read_text())['files']
        data = (v11.SPECS_V11_DIR/'groupsep.json').read_bytes()
        self.assertEqual(pins['groupsep.json']['sha256'],
                         hashlib.sha256(data).hexdigest())


if __name__ == '__main__':
    unittest.main()