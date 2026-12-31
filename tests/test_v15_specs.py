"""specs_v15 loader contracts -- the lfowaves spec's pin discipline and
content.

Mirrors tests/test_v14_specs.py's pattern: lfowaves is third-party -- dnfw's
"New LFO waveforms" mod (STEP, PULS, NOIS, TRAP and three swappable
wavetables as LFO waveforms, with glyphs; AGPL-3.0-or-later) -- converted
deterministically from ``src/dnfw/mods/lfowaves_code.json`` @ pinned rev
3e0a73f by ``port/mods/src/lfowaves/convert_lfowaves.py`` (Approach A: the
hardware-passed upstream blob placed byte-identical at its assembled VAs;
the six parameter-table fills baked from the pristine official image; the
getShortName site retargeted to the R028 parent's widened bound with the
blob's replay patched to match). These tests pin the conversion's identity
facts, the upstream sha pins (review focus #1: upstream drift must be
visible), the kept/dropped record, the S4 state-init finding, and the
stage's refuse-on-mismatch surface (the guards).

Always runs -- no R028 parent needed: every fact here is carried by the
committed spec + SOURCE.json.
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


v15 = _load('v15_specs', ROOT/'port/mods/specs_v15.py')

SOURCE = json.loads((ROOT/'port/mods/specs_v15/SOURCE.json').read_text())
SPEC = json.loads((ROOT/'port/mods/specs_v15/lfowaves.json').read_text())

BASE = 0x40000400
RUNTIME_VA = 0x46780000
SHORT_NAME = 0x400372DA
SHORT_NAME_DISPLACED = 10

# Upstream facts @ 3e0a73f (the conversion's pins; drift shows up here).
UPSTREAM_REV = '3e0a73f931d70447a13f8d573213a7d2d0f2f012'
UPSTREAM_PINS = {
    'src/dnfw/mods/lfowaves_code.json':
        'c907312ec952db27b169bf262145b8a3644221bed828fcbffc651f9743075415',
    'src/dnfw/mods/lfowaves.py':
        '68fde5360b78ee667ae1fd67db8d5f8fe8f9f449042de5c4012c94c330ddde99',
    'src/dnfw/mods/platform_code.json':
        'b176506115f1e605ef486180e2e62cc879d964ba424cebbff9e1477603dbfdb7',
}

# The six parameter-table fills, verbatim from upstream (offset, from_va);
# upstream apply() semantics: 4*count BYTES per fill (count=7 longwords).
FILL_SITES = (
    (1092, 0x401D3574), (1148, 0x401FD5C0), (1204, 0x4020B2EC),
    (1260, 0x4020B308), (1316, 0x4020B324), (1372, 0x4020B340),
)
FILL_COUNT = 7
FILL_BYTES = 4 * FILL_COUNT          # 28 B per fill

# The getShortName site adaptation (2026-12-31 ruling): official OS and
# upstream stock carry the #321 bound; the R028 parent widened it to #368
# (name table relocated 0x401F7F94 -> 0x47A58000). The conversion pins both
# sides, retargets the site edit's stock/guard, and patches the blob's
# replay (exactly once @ 0x46780A76) to reproduce the parent's bytes.
GETSHORTNAME_OFFICIAL = '202f00080c8000000141'
GETSHORTNAME_PARENT = '202f00080c8000000170'
REPLAY_OFFSET = 0x46780A76 - RUNTIME_VA

# The ranges the upstream edits() filter keeps out (platform-loader owned).
LOADER_RANGES = ((0x4000053E, 8, 'start-up call'),
                 (0x4028DA6E, 138, 'loader cave'),
                 (0x402CF52C, 46, 'copy stub'))


class V15Specs(unittest.TestCase):
    def test_specs_v15_ids(self):
        # V1.5's one new mod: lfowaves, dnfw's seven new LFO waveforms with
        # glyphs and three default wavetables (Approach A placement).
        self.assertEqual(v15.SPECS_V15, ('lfowaves',))

    def test_load_rejects_unknown_mod_id(self):
        with self.assertRaises(ValueError):
            v15.load('nosuchmod')

    def test_verify_pins_passes(self):
        self.assertIsNone(v15.verify_pins())

    def test_drifted_pin_refuses_load_and_verify(self):
        with tempfile.TemporaryDirectory() as directory:
            mods = Path(directory)/'mods'
            shutil.copytree(ROOT/'port/mods', mods)
            copy = _load('v15_specs_copy', mods/'specs_v15.py')
            (mods/'specs_v15/lfowaves.json').write_text('{}')
            source = json.loads((mods/'specs_v15/SOURCE.json').read_text())
            source['files']['lfowaves.json'] = {'sha256': '0'*64,
                                                'source': 'test fixture'}
            (mods/'specs_v15/SOURCE.json').write_text(json.dumps(source))
            with self.assertRaises(ValueError):
                copy.load('lfowaves')
            with self.assertRaises(ValueError):
                copy.verify_pins()

    def test_missing_pin_refuses_to_load(self):
        with tempfile.TemporaryDirectory() as directory:
            mods = Path(directory)/'mods'
            shutil.copytree(ROOT/'port/mods', mods)
            copy = _load('v15_specs_copy', mods/'specs_v15.py')
            (mods/'specs_v15/lfowaves.json').write_text('{}')
            # SOURCE.json keeps its structure but no lfowaves pin.
            source = json.loads((mods/'specs_v15/SOURCE.json').read_text())
            source['files'] = {}
            (mods/'specs_v15/SOURCE.json').write_text(json.dumps(source))
            with self.assertRaises(ValueError):
                copy.load('lfowaves')


class LfowavesSpec(unittest.TestCase):
    def test_lfowaves_spec_identity(self):
        spec = v15.load('lfowaves')
        self.assertIsInstance(spec, dict)
        self.assertEqual(spec['os'], 'Digitone II 1.11')
        self.assertEqual(spec['stock_length'], 3192192)
        self.assertEqual(spec['code']['va'], RUNTIME_VA)
        blob = bytes.fromhex(spec['code']['blob'])
        self.assertEqual(len(blob), 2740)
        # 27 kept upstream edits + 3 relocated-table adaptations (the R028
        # base's live parameter table was relocated at boot; the WAVE count
        # edits must mirror onto the relocated source records).
        self.assertEqual(len(spec['edits']), 30)
        self.assertEqual(spec['code']['labels'],
                         ['STPS', 'WDTH', 'TYPE', 'SLOP', 'POS', 'POS', 'POS'])
        # The state extents (informational; the stage ignores unknown keys).
        self.assertEqual(spec['state']['NOIS'],
                         {'va': '0x46740000', 'bytes': 8192})
        self.assertEqual(spec['state']['TILE'],
                         {'va': '0x46750000', 'bytes': 784})
        # Upstream-only facts stay upstream: the conversion carries labels +
        # fills + code instead of waves/tables/magic/area/runtime VAs.
        for absent in ('waves', 'tables', 'magic', 'area_va', 'runtime_va'):
            self.assertNotIn(absent, spec)
        # The three default wavetables ride inside the blob at 77/301/525
        # (224 B each -- 7 frames x 32 samples), non-trivial bytes.
        for offset in (77, 301, 525):
            table = blob[offset:offset + 224]
            self.assertEqual(len(table), 224)
            self.assertNotEqual(table, bytes(224))

    def test_lfowaves_fills_verbatim(self):
        self.assertEqual(SPEC['fills'],
                         [{'offset': offset, 'from_va': fva, 'count': FILL_COUNT}
                          for offset, fva in FILL_SITES])

    def test_lfowaves_edits_avoid_the_loader_ranges(self):
        # The upstream edits() filter's contract: no kept edit touches the
        # start-up call, the cave or the copy stub (the platform loader's).
        for edit in SPEC['edits']:
            lo = edit['va'] - BASE
            hi = lo + len(bytes.fromhex(edit['new']))
            for va, length, _name in LOADER_RANGES:
                start, end = va - BASE, va - BASE + length
                self.assertFalse(start < hi and lo < end,
                                 f'edit 0x{edit["va"]:08x} overlaps a '
                                 'platform-loader range')

    def test_lfowaves_what_fields(self):
        # 26 edits carry the deterministic template; the getShortName site
        # carries the adaptation note; the 3 relocated-table adaptations
        # (the R028 base's live table) carry their own note.
        site_what = [e['what'] for e in SPEC['edits']
                     if e['va'] == SHORT_NAME]
        others = [e['what'] for e in SPEC['edits'] if e['va'] != SHORT_NAME]
        self.assertEqual(len(site_what), 1)
        self.assertEqual(len(others), 29)
        self.assertIn('retargeted', site_what[0])
        boot_src, stock_base = 0x4033259C, 0x401F7F94
        relocated_vas = {boot_src + (v - stock_base)
                         for v in (0x401F9226, 0x401F947E, 0x401F96D6)}
        templates = [e for e in SPEC['edits']
                     if e['va'] != SHORT_NAME and e['va'] not in relocated_vas]
        relocated = [e for e in SPEC['edits'] if e['va'] in relocated_vas]
        self.assertEqual(len(templates), 26)
        self.assertEqual(len(relocated), 3)
        for edit in templates:
            self.assertTrue(edit['what'].startswith('dnfw lfowaves edit @ 0x'))
            self.assertIn('placed byte-identical (Approach A)', edit['what'])
            self.assertNotIn('retargeted', edit['what'])
        for edit in relocated:
            self.assertIn('relocated-table adaptation', edit['what'])
            self.assertIn('LIVE', edit['what'])
            self.assertIn(f'0x{edit["va"]:08x}', edit['what'])
            self.assertNotIn('retargeted', edit['what'])

    def test_lfowaves_getshortname_site(self):
        site = next(e for e in SPEC['edits'] if e['va'] == SHORT_NAME)
        # Stock/guard retargeted to the R028 parent's widened bytes; the
        # hook itself is upstream's (jsr 0x46780A52 + two nops, 10 B).
        self.assertEqual(site['stock'], GETSHORTNAME_PARENT)
        self.assertEqual(site['new'], '4ef946780a524e714e71')
        self.assertTrue(site['new'].startswith('4ef946780a'))


class LfowavesSource(unittest.TestCase):
    def test_lfowaves_source_record(self):
        self.assertEqual(SOURCE['origin'], 'dnfw')
        self.assertEqual(SOURCE['dnfw_commit'], UPSTREAM_REV)
        pins = {path: rec['sha256']
                for path, rec in SOURCE['upstream_pins'].items()}
        self.assertEqual(pins, UPSTREAM_PINS)
        self.assertTrue(all(rec['head_verified']
                            for rec in SOURCE['upstream_pins'].values()))
        conv = SOURCE['conversion']
        self.assertEqual(conv['edit_split'], {'kept': 27, 'dropped': 6})
        dropped = {rec['va']: rec['caught_by'] for rec in conv['dropped_edits']}
        self.assertEqual(set(dropped), {0x4000053F, 0x402CF52C, 0x402CF530,
                                        0x402CF548, 0x402CF54B, 0x402CF556})
        self.assertEqual(dropped[0x4000053F], 'start-up call')
        for va in (0x402CF52C, 0x402CF530, 0x402CF548, 0x402CF54B, 0x402CF556):
            self.assertEqual(dropped[va], 'copy stub')
        # The S4 state-init finding (review focus #4) is recorded and its
        # conclusion is the one the conversion acted on.
        self.assertTrue(SOURCE['verification']['S4_state_init'])
        self.assertIn('CONTRACT HOLDS', SOURCE['verification']['S4_state_init'])
        # The resolved-blob sha covers the FINAL baked blob (fills + replay
        # patch): the spec's own code blob must hash to it.
        self.assertEqual(conv['resolved_blob_sha256'],
                         hashlib.sha256(bytes.fromhex(SPEC['code']['blob'])).hexdigest())
        self.assertEqual(SPEC['code']['blob'],
                         SPEC['code']['blob'].lower())

    def test_lfowaves_getshortname_adaptation_record(self):
        adaptation = SOURCE['getshortname_adaptation']
        self.assertEqual(adaptation['official_site_hex'], GETSHORTNAME_OFFICIAL)
        self.assertEqual(adaptation['parent_site_hex'], GETSHORTNAME_PARENT)
        self.assertEqual(adaptation['upstream_stock_hex'], GETSHORTNAME_OFFICIAL)
        self.assertEqual(adaptation['blob_replay_va'], '0x46780a76')

    def test_lfowaves_replay_unique(self):
        # Recompute the replay from the spec (the site edit's retargeted
        # stock + jmp back to site+10) and pin it: exactly once, at the
        # upstream replay's offset.
        site = next(e for e in SPEC['edits'] if e['va'] == SHORT_NAME)
        replay = (bytes.fromhex(site['stock'])[:SHORT_NAME_DISPLACED]
                  + bytes.fromhex('4ef9')
                  + (SHORT_NAME + SHORT_NAME_DISPLACED).to_bytes(4, 'big'))
        blob = bytes.fromhex(SPEC['code']['blob'])
        found = blob.find(replay)
        self.assertEqual(found, REPLAY_OFFSET)
        self.assertEqual(blob.find(replay, found + 1), -1)
        # The stock (#321) replay must NOT survive the patch.
        stock_replay = (bytes.fromhex(GETSHORTNAME_OFFICIAL)
                        [:SHORT_NAME_DISPLACED] + bytes.fromhex('4ef9')
                        + (SHORT_NAME + SHORT_NAME_DISPLACED).to_bytes(4, 'big'))
        self.assertEqual(blob.find(stock_replay), -1)

    def test_lfowaves_guards_cover_fill_sites(self):
        guards = {g['va']: g['bytes'] for g in SPEC['guards']}
        self.assertEqual(len(guards), 7)   # 6 fill sites + getShortName
        blob = bytes.fromhex(SPEC['code']['blob'])
        for offset, fva in FILL_SITES:
            # The guard IS the official-OS record baked into the blob's fill
            # range: the stage's refuse-on-mismatch surface and the blob's
            # contents agree by construction.
            self.assertEqual(guards[fva],
                             blob[offset:offset + FILL_BYTES].hex())
            self.assertEqual(len(bytes.fromhex(guards[fva])), FILL_BYTES)
        site_guard = guards[SHORT_NAME]
        site = next(e for e in SPEC['edits'] if e['va'] == SHORT_NAME)
        self.assertEqual(site_guard, site['stock'])
        self.assertEqual(len(bytes.fromhex(site_guard)), SHORT_NAME_DISPLACED)

    def test_lfowaves_relocated_live_table_edits(self):
        # R028 relocated the LIVE parameter table: its bootstrap copies 122749
        # longwords from image 0x4033259c to runtime 0x47a58000, so the
        # stock-VA records (table at 0x401f7fc8, accessor base 0x401F7F94) are
        # dead copies on this base. The WAVE count edits (stock 06 -> 0d = 13
        # shapes) must ALSO land on the relocated source records, or the
        # selector reads the live table's 6 and stops at RAND -- the owner's
        # hardware report of 2026-12-31 (glyphs rendered, list ended at RAND).
        # Mapping verified against r028 bootstrap.S for all three records:
        #   relocated_va = 0x4033259c + (stock_va - 0x401F7F94)
        boot_src, stock_base = 0x4033259C, 0x401F7F94
        by_va = {e['va']: e for e in SPEC['edits']}
        for stock_va in (0x401F9226, 0x401F947E, 0x401F96D6):
            self.assertEqual((by_va[stock_va]['stock'], by_va[stock_va]['new']),
                             ('06', '0d'), hex(stock_va))
            relocated_va = boot_src + (stock_va - stock_base)
            self.assertIn(relocated_va, by_va, hex(relocated_va))
            self.assertEqual((by_va[relocated_va]['stock'],
                              by_va[relocated_va]['new']), ('06', '0d'))


if __name__ == '__main__':
    unittest.main()