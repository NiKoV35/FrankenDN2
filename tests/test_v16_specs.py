"""specs_v16 loader contracts -- the switchfix spec's pin discipline and
content.

Mirrors tests/test_v14_specs.py's pattern: switchfix is frankendn2-original
(own hook, own SOURCE.json pin), a two-edit + code-chunk spec, and it pins
what the V1.6 fix depends on: the machine setter's change-path call site
(the R028 sampler_machine_persist graft's jsr -- Task 1 Ruling 3: the
design's 0x4004CCA6 site is dead code on the parent and its bsr encoding
is out of range), the UI loop's presentation adapter entry (0x4002E4EE --
the deferred-completion frame site, redirect 2027-01-01: the original
candidate FUN_401250D0 is never called in the UI flow, probe_sites
FRAME=0), and the five p-lock-fix pins in their post-plockfix state (the
owner's hard non-regression constraint, Review Focus #1).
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


v16 = _load('v16_specs', ROOT/'port/mods/specs_v16.py')


class V16Specs(unittest.TestCase):
    def test_specs_v16_ids(self):
        # V1.6's one new mod: switchfix, the sample->native machine-switch
        # display fix (owner-reported 2026-12-31). The V1.5 set rides along
        # unchanged (specs.SPECS_V12 + specs_v11.SPECS_V11 +
        # specs_v13.SPECS_V13 + specs_v14.SPECS_V14 + specs_v15.SPECS_V15).
        self.assertEqual(v16.SPECS_V16, ('switchfix',))

    def test_load_rejects_unknown_mod_id(self):
        with self.assertRaises(ValueError):
            v16.load('nosuchmod')

    def test_verify_pins_passes(self):
        self.assertIsNone(v16.verify_pins())

    def test_drifted_pin_refuses_load_and_verify(self):
        with tempfile.TemporaryDirectory() as directory:
            mods = Path(directory)/'mods'
            shutil.copytree(ROOT/'port/mods', mods)
            copy = _load('v16_specs_copy', mods/'specs_v16.py')
            (mods/'specs_v16/switchfix.json').write_text('{}')
            source = json.loads((mods/'specs_v16/SOURCE.json').read_text())
            source['files']['switchfix.json'] = {'sha256': '0'*64,
                                                'source': 'test fixture'}
            (mods/'specs_v16/SOURCE.json').write_text(json.dumps(source))
            with self.assertRaises(ValueError):
                copy.load('switchfix')
            with self.assertRaises(ValueError):
                copy.verify_pins()

    def test_missing_pin_refuses_to_load(self):
        with tempfile.TemporaryDirectory() as directory:
            mods = Path(directory)/'mods'
            shutil.copytree(ROOT/'port/mods', mods)
            copy = _load('v16_specs_copy', mods/'specs_v16.py')
            (mods/'specs_v16/switchfix.json').write_text('{}')
            # SOURCE.json keeps its files map without a switchfix pin.
            source = json.loads((mods/'specs_v16/SOURCE.json').read_text())
            source['files'] = {}
            (mods/'specs_v16/SOURCE.json').write_text(json.dumps(source))
            with self.assertRaises(ValueError):
                copy.load('switchfix')


# The edit site: 0x4004CC9A -- the machine setter FUN_4004CC08's change
# path, entering the R028 sampler_machine_persist graft (jsr 0x47ACFD68) on
# the parent. Task 1 Ruling 3: the design's 0x4004CCA6 site is dead code
# there (the graft consumes cc9a's return address and never falls through),
# so the retarget rides the LIVE site -- a 6-byte absolute jsr, the
# sampfix/plockfix entry mechanism (the plan's 4-byte bsr is superseded).
SITE_VA = 0x4004CC9A
SITE_STOCK = '4eb947acfd68'          # jsr 0x47ACFD68 (the graft)
SITE_NEW = '4eb9467f0000'            # jsr switchfix_hook (0x467F0000)
HOOK_VA = 0x467F0000

# The frame site: 0x4002E4EE -- the UI loop's presentation adapter
# FUN_4002E4EE (dereferences its argument, tail-branches to the presenter
# FUN_4002E322; fires every UI frame). The deferred reload runs here:
# the trampoline's frame hook checks the pending flag and -- when set by
# an s2n switch -- waits until the snapshot entry has left the list, then
# fires the stock vtable[6] reload on the new current entry.
# Site redirect 2027-01-01: the original candidate FUN_401250D0
# (0x401250D0) is never called in the UI flow (probe_sites: FRAME=0
# across every phase; its only xref is a callback-table DATA entry).
FRAME_SITE_VA = 0x4002E4EE
FRAME_SITE_STOCK = '206f00042050'    # movea.l (0x4,SP),A0 + movea.l (A0),A0

# The p-lock-fix non-regression pins (Review Focus #1), in their
# post-plockfix state -- the same values plockfix.json itself guards/edits.
# The tails' pinned value is the stock/reverted tail, NOT the buggy sampfix
# redirect: V1.6 must ship the p-lock fix intact.
TAIL_VAS = (0x4006500C, 0x400650A8, 0x40065160)
STOCK_TAIL = '4eb940055ca6'          # jsr 0x40055CA6 (clear-slots), stock
BUGGY_TAIL = '4eb94028dac0'          # jsr the sampfix trampoline (V1.1-V1.3)
TRAMPOLINE = (0x4028DAC0, '206f0004422802684ef940055ca6')   # dead code, intact
FIXB_SITE = (0x4005E846, '47abf274')                        # sampfix Fix B


class SwitchfixSpec(unittest.TestCase):
    def test_switchfix_spec_identity(self):
        spec = v16.load('switchfix')
        self.assertIsInstance(spec, dict)
        self.assertEqual(spec['os'], 'Digitone II 1.11 (R028-pinned)')
        self.assertEqual(spec['stock_length'], 3841984)
        self.assertEqual(len(spec['edits']), 2)
        edit = spec['edits'][0]
        self.assertEqual(edit['va'], SITE_VA)
        self.assertEqual(edit['stock'], SITE_STOCK)
        self.assertEqual(edit['new'], SITE_NEW)
        frame = spec['edits'][1]
        self.assertEqual(frame['va'], FRAME_SITE_VA)
        self.assertEqual(frame['stock'], FRAME_SITE_STOCK)
        # The setter edit is a 6-byte absolute jsr (4E B9 + 4-byte address),
        # the sampfix pattern. The frame edit is a 6-byte absolute JMP
        # (4E F9 + 4-byte address): the trampoline replays the adapter's
        # (0x4,SP)-reading prologue and ends in `jmp FRAME_RET`, so it must
        # be entered WITHOUT pushing a return address -- a jsr would shift
        # the stack by 4 and the replay would read its own return address as
        # args0 (the 2027-01-01 boot-hang root cause).
        self.assertEqual(len(bytes.fromhex(edit['new'])), 6)
        self.assertTrue(edit['new'].startswith('4eb9'))
        self.assertEqual(len(bytes.fromhex(frame['new'])), 6)
        self.assertTrue(frame['new'].startswith('4ef9'))
        code = spec['code']
        self.assertEqual(code['va'], HOOK_VA)
        hx = code['blob']
        self.assertTrue(hx)
        self.assertEqual(len(hx) % 2, 0)
        self.assertTrue(bytes.fromhex(hx))
        self.assertEqual(code['labels']['switchfix_hook'], HOOK_VA)

    def test_switchfix_jsr_lands_on_hook(self):
        # The retarget and the blob agree: the setter edit's absolute jsr
        # target is exactly the hook's VA (Task 1 Ruling 3 -- a 6-byte jsr
        # carries the full address; the plan's bsr decode is superseded),
        # and the frame edit's target is the trampoline label, inside the
        # blob (the linker's placement -- never assumed to be BASE).
        spec = v16.load('switchfix')
        new = spec['edits'][0]['new']
        target = int(new[4:], 16)
        self.assertEqual(target, HOOK_VA)
        self.assertEqual(target, spec['code']['va'])
        self.assertEqual(spec['code']['labels']['switchfix_hook'], target)
        tramp = int(spec['edits'][1]['new'][4:], 16)
        self.assertEqual(tramp, spec['code']['labels']['switchfix_trampoline'])
        blob = bytes.fromhex(spec['code']['blob'])
        self.assertGreaterEqual(tramp, spec['code']['va'])
        self.assertLess(tramp, spec['code']['va'] + len(blob))

    def test_switchfix_guards(self):
        # The explicit non-regression surface (Review Focus #1): both sites
        # + the five p-lock-fix pins in their post-plockfix state, exactly.
        spec = v16.load('switchfix')
        guards = {g['va']: g['bytes'] for g in spec['guards']}
        self.assertEqual(len(guards), 7)
        self.assertEqual(guards[SITE_VA], SITE_STOCK)
        self.assertEqual(guards[FRAME_SITE_VA], FRAME_SITE_STOCK)
        for va in TAIL_VAS:
            self.assertEqual(guards[va], STOCK_TAIL)
            self.assertNotEqual(guards[va], BUGGY_TAIL)
        self.assertEqual(guards[TRAMPOLINE[0]], TRAMPOLINE[1])
        self.assertEqual(guards[FIXB_SITE[0]], FIXB_SITE[1])

    def test_switchfix_source_record(self):
        # SOURCE.json: origin, the spec sha pin, the blob sha pin, and the
        # anchor-verification record in the notes.
        d = v16.SPECS_V16_DIR
        source = json.loads((d/'SOURCE.json').read_text())
        self.assertEqual(source['origin'], 'frankendn2-original')
        spec_bytes = (d/'switchfix.json').read_bytes()
        self.assertEqual(source['files']['switchfix.json']['sha256'],
                         hashlib.sha256(spec_bytes).hexdigest())
        spec = json.loads(spec_bytes)
        blob = bytes.fromhex(spec['code']['blob'])
        self.assertEqual(source['files']['switchfix.json']['blob_sha256'],
                         hashlib.sha256(blob).hexdigest())
        notes = source['notes']
        self.assertIn('0x44670630', notes)       # the parent anchor
        self.assertIn('probe_parent.py', notes)  # its verification record
        self.assertIn('0x4002E4EE', notes)       # the frame site (redirect)


if __name__ == '__main__':
    unittest.main()