"""specs_v13 loader contracts -- the sysmeter spec's pin discipline and
content.

Mirrors tests/test_v11_specs.py's pattern: the V1.3 spec is frankendn2-original
(own SOURCE.json pin), and it lands in one piece (the whole V1.3 release), so
the content tests pin what the build script's tables and the stage's apply
depend on: the three hook sites (the POLL edit chains through the baseline's
redraw wrapper -- the parent's own bytes), the seventeen guards (including
the three baseline accounting sites the meter READS instead of re-hooking),
the chunk slot, and the sha pin.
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


v13 = _load('v13_specs', ROOT/'port/mods/specs_v13.py')


class V13Specs(unittest.TestCase):
    def test_specs_v13_ids(self):
        # V1.3's one new mod: the sysmeter (the dn2-wishes SYSTEM METER port,
        # CPU+RAM scope). The V1.2 set rides along unchanged (specs.SPECS_V12
        # + specs_v11.SPECS_V11).
        self.assertEqual(v13.SPECS_V13, ('sysmeter',))

    def test_load_rejects_unknown_mod_id(self):
        with self.assertRaises(ValueError):
            v13.load('nosuchmod')

    def test_verify_pins_passes(self):
        self.assertIsNone(v13.verify_pins())

    def test_drifted_pin_refuses_load_and_verify(self):
        with tempfile.TemporaryDirectory() as directory:
            mods = Path(directory)/'mods'
            shutil.copytree(ROOT/'port/mods', mods)
            copy = _load('v13_specs_copy', mods/'specs_v13.py')
            (mods/'specs_v13/sysmeter.json').write_text('{}')
            source = json.loads((mods/'specs_v13/SOURCE.json').read_text())
            source['files']['sysmeter.json'] = {'sha256': '0'*64,
                                                'source': 'test fixture'}
            (mods/'specs_v13/SOURCE.json').write_text(json.dumps(source))
            with self.assertRaises(ValueError):
                copy.load('sysmeter')
            with self.assertRaises(ValueError):
                copy.verify_pins()

    def test_missing_pin_refuses_to_load(self):
        with tempfile.TemporaryDirectory() as directory:
            mods = Path(directory)/'mods'
            shutil.copytree(ROOT/'port/mods', mods)
            copy = _load('v13_specs_copy', mods/'specs_v13.py')
            (mods/'specs_v13/sysmeter.json').write_text('{}')
            # SOURCE.json keeps its files map without a sysmeter pin.
            source = json.loads((mods/'specs_v13/SOURCE.json').read_text())
            source['files'] = {}
            (mods/'specs_v13/SOURCE.json').write_text(json.dumps(source))
            with self.assertRaises(ValueError):
                copy.load('sysmeter')


# The sysmeter's three hook sites: (va, the parent's own stock jsr). The POLL
# site's stock is the baseline's redraw-request wrapper (0x47A53F2C) -- the
# parent already hooks it; the meter chains through it, it does not re-point
# it at stock's bare IS_DIRTY (0x4011D2F4).
SITES = (
    (0x4002E464, '4eb947a53f2c'),     # POLL: the baseline's redraw wrapper
    (0x4002E4CA, '4eb94011d32a'),     # SCREEN: stock's screen draw
    (0x4002F17E, '4eb940001928'),     # UI_POP: the UI queue's receive
)
# The baseline's own CPU accounting -- the counters the meter reads:
BL_ACCOUNTING_SITES = (0x40000438, 0x40025E3E, 0x40027B82)
HEAP_CB_WORDS = (0x4029EBAC, 0x4029EBB0)
STOCK_PROLOGUES = (0x4011D32A, 0x40001928, 0x4011D2FE)


class SysmeterSpec(unittest.TestCase):
    def test_sysmeter_spec_identity(self):
        spec = v13.load('sysmeter')
        self.assertIsInstance(spec, dict)
        self.assertEqual(spec['os'], 'Digitone II 1.11')
        # The stage parent's expanded projection (the R028 gate build's
        # reviewed output), not the raw 1.11 section.
        self.assertEqual(spec['stock_length'], 3841984)
        code = spec['code']
        self.assertEqual(int(code['va'], 0) if isinstance(code['va'], str)
                         else code['va'], 0x467A0000)

    def test_sysmeter_sites(self):
        spec = v13.load('sysmeter')
        edits = {e['va']: e for e in spec['edits']}
        self.assertEqual(set(edits), {va for va, _ in SITES})
        labels = spec['labels']
        for va, stock in SITES:
            edit = edits[va]
            self.assertEqual(edit['stock'], stock)
            self.assertEqual(len(bytes.fromhex(edit['stock'])), 6)
            # Every replacement is a 6-byte jsr to one of the three hooks.
            self.assertEqual(len(bytes.fromhex(edit['new'])), 6)
            self.assertTrue(edit['new'].startswith('4eb9'))
            self.assertIn(edit['new'][4:],
                         {f'{a:08x}' for a in labels.values()})
        # The POLL edit chains through the baseline wrapper, never stock's
        # bare IS_DIRTY.
        self.assertEqual(edits[0x4002E464]['stock'], '4eb947a53f2c')

    def test_sysmeter_guards(self):
        spec = v13.load('sysmeter')
        guards = {g['va']: g['bytes'] for g in spec['guards']}
        self.assertEqual(len(guards), 17)
        # The three baseline accounting sites the meter reads (never edits):
        # guard coverage turns a parent without them into a refusal.
        for va in BL_ACCOUNTING_SITES:
            self.assertIn(va, guards)
            self.assertTrue(guards[va].startswith('4eb9'))
        # The heap descriptor's size fields and the stock prologues the
        # meter's sites replace or chain through.
        for va in HEAP_CB_WORDS + STOCK_PROLOGUES:
            self.assertIn(va, guards)

    def test_sysmeter_labels_match_the_chunk(self):
        spec = v13.load('sysmeter')
        labels = spec['labels']
        self.assertEqual(set(labels),
                         {'mtr_poll_hook', 'mtr_screen_hook', 'mtr_pop_hook'})
        for addr in labels.values():
            self.assertGreaterEqual(addr, 0x467A0000)
            self.assertLess(addr, 0x467B0000)
        # The diag symbols live in the same chunk.
        for name, addr in spec['diag'].items():
            self.assertGreaterEqual(addr, 0x467A0000)
            self.assertLess(addr, 0x467B0000, f'{name} outside the slot')

    def test_sysmeter_pin_matches_file(self):
        pins = json.loads((v13.SPECS_V13_DIR/'SOURCE.json').read_text())['files']
        data = (v13.SPECS_V13_DIR/'sysmeter.json').read_bytes()
        self.assertEqual(pins['sysmeter.json']['sha256'],
                         hashlib.sha256(data).hexdigest())


if __name__ == '__main__':
    unittest.main()