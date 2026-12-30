"""specs_v14 loader contracts -- the plockfix spec's pin discipline and
content.

Mirrors tests/test_v13_specs.py's pattern: plockfix is frankendn2-original
(own SOURCE.json pin), an edit-only revert spec with no code chunk, and it
pins what the V1.4 fix depends on: the three held-trig defer-tail redirects
reverted to stock (the busy-byte display gate stays open), the sampfix Fix A
trampoline left intact as dead code (fully reversible), and the Fix B sites
left untouched (only Fix A is reverted).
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


v11 = _load('v11_specs_v14specs', ROOT/'port/mods/specs_v11.py')
v14 = _load('v14_specs', ROOT/'port/mods/specs_v14.py')


class V14Specs(unittest.TestCase):
    def test_specs_v14_ids(self):
        # V1.4's one new mod: plockfix, the pure revert of sampfix Fix A's
        # three defer-tail redirects (the parameter-lock screen-escape fix,
        # owner hardware bisect 2026-12-30: bug introduced in the V1.1 line).
        # The V1.3 set rides along unchanged (specs.SPECS_V12 +
        # specs_v11.SPECS_V11 + specs_v13.SPECS_V13).
        self.assertEqual(v14.SPECS_V14, ('plockfix',))

    def test_load_rejects_unknown_mod_id(self):
        with self.assertRaises(ValueError):
            v14.load('nosuchmod')

    def test_verify_pins_passes(self):
        self.assertIsNone(v14.verify_pins())

    def test_drifted_pin_refuses_load_and_verify(self):
        with tempfile.TemporaryDirectory() as directory:
            mods = Path(directory)/'mods'
            shutil.copytree(ROOT/'port/mods', mods)
            copy = _load('v14_specs_copy', mods/'specs_v14.py')
            (mods/'specs_v14/plockfix.json').write_text('{}')
            source = json.loads((mods/'specs_v14/SOURCE.json').read_text())
            source['files']['plockfix.json'] = {'sha256': '0'*64,
                                                'source': 'test fixture'}
            (mods/'specs_v14/SOURCE.json').write_text(json.dumps(source))
            with self.assertRaises(ValueError):
                copy.load('plockfix')
            with self.assertRaises(ValueError):
                copy.verify_pins()

    def test_missing_pin_refuses_to_load(self):
        with tempfile.TemporaryDirectory() as directory:
            mods = Path(directory)/'mods'
            shutil.copytree(ROOT/'port/mods', mods)
            copy = _load('v14_specs_copy', mods/'specs_v14.py')
            (mods/'specs_v14/plockfix.json').write_text('{}')
            # SOURCE.json keeps its files map without a plockfix pin.
            source = json.loads((mods/'specs_v14/SOURCE.json').read_text())
            source['files'] = {}
            (mods/'specs_v14/SOURCE.json').write_text(json.dumps(source))
            with self.assertRaises(ValueError):
                copy.load('plockfix')


# The three held-trig defer-tail redirects sampfix Fix A repointed (decimal
# VAs, as the specs carry them): defer-A 0x4006500C, defer-B 0x400650A8,
# defer-C 0x40065160. Stock (and V1.4) tail: jsr clear-slots 0x40055CA6.
# The V1.1+ (buggy) tail: jsr the sampfix trampoline 0x4028DAC0, whose first
# action is `clrb owner+0x268` -- the busy byte that gates the parameter-lock
# locked-value display. Fix A's trampoline and Fix B's sites stay untouched.
DEFER_TAIL_VAS = (1074155532, 1074155688, 1074155872)
STOCK_TAIL = '4eb940055ca6'        # jsr 0x40055CA6 (clear-slots)
BUGGY_TAIL = '4eb94028dac0'        # jsr 0x4028DAC0 (sampfix trampoline)
TRAMPOLINE = (1076419264, '206f0004422802684ef940055ca6')   # 0x4028DAC0, 14 B
FIXB_SITE = (1074128966, '47abf274')                       # 0x4005E846


class PlockfixSpec(unittest.TestCase):
    def test_plockfix_spec_identity(self):
        spec = v14.load('plockfix')
        self.assertIsInstance(spec, dict)
        self.assertEqual(spec['os'], 'Digitone II 1.11 (R028-pinned)')
        # Edit-only revert: no code chunk, no chunk VA -- the copier and the
        # chunk map stay exactly as V1.3's.
        self.assertNotIn('code', spec)
        self.assertNotIn('labels', spec)
        self.assertNotIn('diag', spec)

    def test_plockfix_edits_revert_the_three_tails(self):
        spec = v14.load('plockfix')
        edits = {e['va']: e for e in spec['edits']}
        self.assertEqual(set(edits), set(DEFER_TAIL_VAS))
        for va in DEFER_TAIL_VAS:
            edit = edits[va]
            # The stock bytes here are the V1.1+ state sampfix left behind:
            # the guard check runs against the post-sampfix image.
            self.assertEqual(edit['stock'], BUGGY_TAIL)
            self.assertEqual(edit['new'], STOCK_TAIL)
            # jsr abs: 6 bytes (4E B9 + 4-byte address).
            self.assertEqual(len(bytes.fromhex(edit['stock'])), 6)
            self.assertEqual(len(bytes.fromhex(edit['new'])), 6)
            self.assertTrue(edit['new'].startswith('4eb9'))

    def test_plockfix_guards(self):
        spec = v14.load('plockfix')
        guards = {g['va']: g['bytes'] for g in spec['guards']}
        # The three edit sites in their post-sampfix state.
        for va in DEFER_TAIL_VAS:
            self.assertEqual(guards[va], BUGGY_TAIL)
        # The sampfix trampoline is intact dead code in a V1.4 image: guarding
        # it proves the revert did not disturb Fix A's cave (reversibility).
        self.assertEqual(guards[TRAMPOLINE[0]], TRAMPOLINE[1])
        # A Fix B site in its post-sampfix state: only Fix A is reverted.
        self.assertEqual(guards[FIXB_SITE[0]], FIXB_SITE[1])
        self.assertEqual(len(guards), 5)

    def test_plockfix_reverts_exactly_sampfix_fix_a(self):
        # The revert pairing, cross-checked against the spec that created the
        # bug: plockfix's edit VAs are exactly sampfix's three defer-tail
        # redirects, and plockfix's stock bytes are sampfix's new bytes.
        sampfix = v11.load('sampfix')
        s_edits = {e['va']: e for e in sampfix['edits']}
        p_edits = {e['va']: e for e in v14.load('plockfix')['edits']}
        tail_vas = {va for va, e in s_edits.items()
                    if e['new'] == BUGGY_TAIL}
        self.assertEqual(tail_vas, set(DEFER_TAIL_VAS))
        self.assertEqual(set(p_edits), tail_vas)
        for va in tail_vas:
            self.assertEqual(p_edits[va]['stock'], s_edits[va]['new'])
            self.assertEqual(p_edits[va]['new'], s_edits[va]['stock'])
        # sampfix's other edits (the trampoline itself, Fix B) are NOT
        # reverted: plockfix must not touch any of them.
        for va, e in s_edits.items():
            if va not in tail_vas:
                self.assertNotIn(va, p_edits)

    def test_plockfix_pin_matches_file(self):
        pins = json.loads((v14.SPECS_V14_DIR/'SOURCE.json').read_text())['files']
        data = (v14.SPECS_V14_DIR/'plockfix.json').read_bytes()
        self.assertEqual(pins['plockfix.json']['sha256'],
                         hashlib.sha256(data).hexdigest())


if __name__ == '__main__':
    unittest.main()