"""V1.6 stage contracts -- the V1.5 set + switchfix (the sample-to-native
machine-switch display fix: two 6-byte retargets -- the setter's change
branch at 0x4004CC9A onto the chunk-RAM setter hook (on sample->native it
snapshots the current page-view entry, arms a pending flag and tail-jumps
the R028 graft unchanged) and the UI loop's presentation adapter at
0x4002E4EE onto the frame hook's trampoline (a jmp, not a jsr -- see
test_switchfix_edit_and_blob) (the deferred vtable[6] reload, fired on the
first frame after the snapshot entry has left the list), stamp V1.6).

Synthetic class (always runs): argument-refusal paths of
``build(v16=True, ...)``, including the v11/v12/v13/v14/v15 pairwise
exclusions with v16.

Real-parent class (skipIf; R028 parent present on this machine -- a silent
skip is a defect): one shared full V1.6 build serves the contract tests --
identity/mod order (eleven mods, switchfix last), the seven-extent chunk map
(dst ascending; switchfix's 0x467F0000 sorts last), the version-scoped
reservation's src chain (first chunk at copier + 160; a same-session V1.5
build stays at copier + 160 with six extents -- provably scoped), copier
148 B (N == 7) + bootstrap jmp retarget, stamp uniqueness (b'V1.6'), every
spec edit landed (the three plockfix>sampfix supersessions pinned as in
V1.4/V1.5; switchfix adds none, and the p-lock fix's bytes -- the three
tails, the trampoline, Fix B -- are re-asserted), the switchfix edit + blob
verbatim at its placed src with 0x467F0000 riding in the copier's extent
table, determinism, the flipped-guard refusal path, and the carry-over
invariants (the V1.5 ten mods byte-identical to a same-session V1.5 build;
the V1.4 nine mods too).
"""

import hashlib
import importlib.util
import json
import os
import re
import shutil
import struct
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


stage = _load_module('v16_stage', ROOT/'port/mods/build_dn2_v1_mods.py')
v1_specs = _load_module('v1_specs_v16stage', ROOT/'port/mods/specs.py')
v11_specs = _load_module('v11_specs_v16stage', ROOT/'port/mods/specs_v11.py')
v13_specs = _load_module('v13_specs_v16stage', ROOT/'port/mods/specs_v13.py')
v14_specs = _load_module('v14_specs_v16stage', ROOT/'port/mods/specs_v14.py')
v15_specs = _load_module('v15_specs_v16stage', ROOT/'port/mods/specs_v15.py')
v16_specs = _load_module('v16_specs_v16stage', ROOT/'port/mods/specs_v16.py')

# Real R028 parent (env-overridable, house style of
# tests/test_v1_stage.py / tests/test_v1_scan.py).
PARENT = Path(os.environ.get('DN2_R028_DIR', '/Users/nikov/IA/build/r028-p2'))

BASE = stage.BASE
STAMP_OFF = stage.v1_image.STAMP_VA - BASE
JMP_OFF = stage.v1_image.BOOTSTRAP_JMP_VA - BASE

# Build order: the V1.5 set (ten mods) then switchfix -- specs_v16's one
# mod, last (SPECS_V12 + SPECS_V11 + SPECS_V13 + SPECS_V14 + SPECS_V15
# + SPECS_V16).
MOD_IDS = ['directjump', 'midiarp', 'reloadconfirm', 'lfolength',
           'groupsep', 'uileds', 'sampfix', 'sysmeter', 'plockfix',
           'lfowaves', 'switchfix']

# The seven chunk dst VAs, ascending (the chunk_map order). switchfix's
# 0x467F0000 sorts last -- the hook chunk's runtime VA.
EXPECTED_CHUNK_DST = {'lfowaves': 0x46780000, 'directjump': 0x46790000,
                      'sysmeter': 0x467A0000, 'lfolength': 0x467B0000,
                      'midiarp': 0x467D0000, 'reloadconfirm': 0x467E0000,
                      'switchfix': 0x467F0000}
EXPECTED_CHUNK_ORDER = ['lfowaves', 'directjump', 'sysmeter', 'lfolength',
                        'midiarp', 'reloadconfirm', 'switchfix']

# The V1.6 reservation (plan Global Constraints; Task 3's scoped table:
# 160 B for V1.5/V1.6, 128 B elsewhere -- V1.6's seven extents use 148 B).
RESERVATION_V16 = 160

# The switchfix delivery site (Ruling 3): the setter's change branch at
# 0x4004CC9A -- the parent's 6-byte jsr into the R028 stage's graft -- is
# retargeted onto the chunk-RAM hook. 0x4004CCA6 is dead code on the stage
# target (the graft never falls through to it), so the brief's "bsr at
# cca6" wording is superseded; the contract is the 6-byte jsr here.
SITE_VA = 1074056346                                   # 0x4004CC9A
SITE_NEW = '4eb9467f0000'                              # jsr switchfix_hook
HOOK_VA = 0x467F0000

# The frame site (redirect 2027-01-01): the UI loop's presentation adapter
# FUN_4002E4EE at 0x4002E4EE -- its first two instructions (6 bytes) are
# replaced with a JMP onto the chunk-RAM trampoline, which runs the frame
# hook (the deferred vtable[6] reload) and replays them. A jmp, not a
# jsr: the trampoline reads (0x4,SP) and ends in `jmp FRAME_RET`, so it must
# be entered without pushing a return address. The original
# candidate FUN_401250D0 (0x401250D0) is dead in the UI flow (probe_sites:
# FRAME=0 across every phase; its only xref is a callback-table DATA entry).
FRAME_SITE_VA = 1073931502                             # 0x4002E4EE
FRAME_SITE_STOCK = '206f00042050'

# The p-lock fix's byte-level contract (carried from tests/test_v14_stage.py
# / tests/test_v15_stage.py: V1.6 inherits the V1.4 set, so these bytes must
# survive untouched -- review focus #1).
DEFER_TAIL_VAS = (1074155532, 1074155688, 1074155872)   # 0x4006500C/A8/0x40065160
STOCK_TAIL = '4eb940055ca6'
TRAMPOLINE = (1076419264, '206f0004422802684ef940055ca6')   # 0x4028DAC0, 14 B
FIXB_SITE = (1074128966, '47abf274')                       # 0x4005E846


class V16BuildArgumentsSynthetic(unittest.TestCase):
    """build(v16=True, ...) argument discipline -- no parent."""

    def setUp(self):
        tmp = Path(tempfile.mkdtemp(prefix='dn2-v16-stage-'))
        self.addCleanup(shutil.rmtree, tmp, True)
        self.parent = tmp/'parent'
        self.out = tmp/'out'

    def test_v16_without_parent_refuses(self):
        with self.assertRaises(FileNotFoundError):
            stage.build(self.parent, self.out, v16=True)

    def test_v16_with_mods_refuses(self):
        # No partial V1.6 selection: the build is the full mod set or nothing.
        with self.assertRaisesRegex(ValueError, 'mods'):
            stage.build(self.parent, self.out, v16=True, mods='switchfix')

    def test_v16_with_proof_zone_refuses(self):
        with self.assertRaisesRegex(ValueError, 'proof'):
            stage.build(self.parent, self.out, v16=True, proof_zone=True)

    def test_v11_and_v16_mutually_exclusive(self):
        with self.assertRaisesRegex(ValueError, 'mutually exclusive'):
            stage.build(self.parent, self.out, v11=True, v16=True)

    def test_v12_and_v16_mutually_exclusive(self):
        with self.assertRaisesRegex(ValueError, 'mutually exclusive'):
            stage.build(self.parent, self.out, v12=True, v16=True)

    def test_v13_and_v16_mutually_exclusive(self):
        with self.assertRaisesRegex(ValueError, 'mutually exclusive'):
            stage.build(self.parent, self.out, v13=True, v16=True)

    def test_v14_and_v16_mutually_exclusive(self):
        with self.assertRaisesRegex(ValueError, 'mutually exclusive'):
            stage.build(self.parent, self.out, v14=True, v16=True)

    def test_v15_and_v16_mutually_exclusive(self):
        with self.assertRaisesRegex(ValueError, 'mutually exclusive'):
            stage.build(self.parent, self.out, v15=True, v16=True)


class V16StageRealParent(unittest.TestCase):
    """Full V1.6 build contracts against the real R028 parent.
    MUST run where the parent exists -- a silent skip is a defect. One
    shared build serves the contract tests; determinism, the carry-over
    and the refusal path get their own builds."""

    @classmethod
    def setUpClass(cls):
        missing = [p for p in (PARENT/'main-os.bin', PARENT/'build-receipt.json',
                               PARENT/'ram_map.txt', PARENT/'fn_new_map.txt',
                               PARENT/'expanded/main-os.bin')
                   if not p.is_file()]
        if missing:
            raise unittest.SkipTest(
                'R028 parent absent: '
                f'{", ".join(str(p) for p in missing)}')
        cls.directory = Path(tempfile.mkdtemp(prefix='dn2-v16-stage-'))
        cls.addClassCleanup(shutil.rmtree, cls.directory, True)
        cls.out = cls.directory/'build'
        cls.doc = stage.build(PARENT, cls.out, v16=True)
        cls.staged = (cls.out/'main-os.bin').read_bytes()
        cls.intended = (cls.out/'expanded/main-os.bin').read_bytes()

    @staticmethod
    def _spec(mod_id):
        if mod_id in v16_specs.SPECS_V16:
            return v16_specs.load(mod_id)
        if mod_id in v15_specs.SPECS_V15:
            return v15_specs.load(mod_id)
        if mod_id in v14_specs.SPECS_V14:
            return v14_specs.load(mod_id)
        if mod_id in v13_specs.SPECS_V13:
            return v13_specs.load(mod_id)
        if mod_id in v11_specs.SPECS_V11:
            return v11_specs.load(mod_id)
        return v1_specs.load(mod_id)

    def test_build_identity_and_mod_order(self):
        doc = self.doc
        self.assertEqual(doc['build'], 'V1.6')
        # The staged image re-expands to the intended projection (the
        # stage's own contract, re-checked independently).
        self.assertEqual(stage.reexpand(self.staged), self.intended)
        self.assertEqual([m['id'] for m in doc['mods_applied']], MOD_IDS)
        for entry in doc['mods_applied']:
            spec = self._spec(entry['id'])
            self.assertEqual(entry['edits'], spec['edits'])
            self.assertEqual(entry['guards'], spec['guards'])

    def test_seven_extent_chunk_map_and_placement(self):
        doc = self.doc
        chunk_map = doc['chunk_map']
        self.assertEqual(len(chunk_map), 7)
        # dst ascending: switchfix's 0x467F0000 sorts last.
        self.assertEqual([e['id'] for e in chunk_map], EXPECTED_CHUNK_ORDER)
        for entry in chunk_map:
            self.assertEqual(int(entry['dst_va'], 16),
                             EXPECTED_CHUNK_DST[entry['id']])
        switchfix = chunk_map[-1]
        # Receipt VA fields are lowercase hex (the stage's _va_hex).
        self.assertEqual(switchfix['dst_va'], '0x467f0000')
        spec = v16_specs.load('switchfix')
        blob = bytes.fromhex(spec['code']['blob'])
        self.assertEqual(len(blob), 232)
        self.assertEqual(switchfix['bytes'], len(blob))
        self.assertEqual(switchfix['sha256'], hashlib.sha256(blob).hexdigest())

        # The reservation is version-scoped: V1.6 reserves 160 B (the
        # seven-extent copier uses 148 B); every other build keeps 128.
        self.assertEqual(stage.v1_copier.reservation('V1.6'), RESERVATION_V16)
        self.assertEqual(stage.v1_copier.reservation(None), 128)
        self.assertEqual(stage.v1_copier.reservation('V1.4'), 128)

        # Copier at the parent image end (computed, not hardcoded); the
        # src chain derives from the reservation: the first chunk sits at
        # copier + 160, each later src at the previous src + size (aligned).
        parent_image_end = BASE + (PARENT/'expanded/main-os.bin').stat().st_size
        self.assertEqual(int(doc['placement']['copier'], 16), parent_image_end)
        copier_va = int(doc['copier']['va'], 16)
        self.assertEqual(copier_va, parent_image_end)
        cursor = copier_va + RESERVATION_V16
        for entry in chunk_map:
            src = int(entry['src_va'], 16)
            self.assertEqual(src, cursor,
                             f"{entry['id']} src_va is not on the "
                             'reservation-derived chain')
            cursor = (src + entry['bytes'] + 3) & ~3
            spec = self._spec(entry['id'])
            blob = bytes.fromhex(spec['code']['blob'])
            off = src - BASE
            self.assertEqual(self.intended[off:off + len(blob)], blob,
                             f"{entry['id']} blob not verbatim at its src VA")

        # The copier over the seven placed extents, at the V1.6 budget.
        triples = sorted((int(e['src_va'], 16), int(e['dst_va'], 16),
                          e['bytes']) for e in chunk_map)
        expected_copier = stage.v1_copier.generate(
            triples, max_bytes=RESERVATION_V16)
        self.assertEqual(doc['copier']['bytes'], len(expected_copier))
        self.assertEqual(doc['copier']['sha256'],
                         hashlib.sha256(expected_copier).hexdigest())
        self.assertEqual(self.intended[copier_va - BASE:
                                       copier_va - BASE + len(expected_copier)],
                         expected_copier)

    def test_copier_is_seven_extents_and_retargets_bootstrap(self):
        doc = self.doc
        self.assertEqual(doc['copier']['bytes'], 148)   # 64 B code + 7x12 B
        copier_va = int(doc['copier']['va'], 16)
        off = copier_va - BASE
        # move.l #7,%d1 at copier+0x0C -- the extent count the copier loops.
        self.assertEqual(self.intended[off + 0x0C:off + 0x12],
                         b'\x22\x3c' + struct.pack('>I', 7))
        # The default 128 B budget would refuse the seven-extent copier: the
        # V1.6 path only works through the version-scoped reservation.
        with self.assertRaisesRegex(ValueError, 'exceeds 128 B'):
            stage.v1_copier.generate(
                sorted((int(e['src_va'], 16), int(e['dst_va'], 16), e['bytes'])
                       for e in doc['chunk_map']))
        # Bootstrap jmp retargeted to the copier (ruling B2).
        self.assertEqual(self.intended[JMP_OFF:JMP_OFF + 6],
                         b'\x4e\xf9' + struct.pack('>I', copier_va))

    def test_every_spec_edit_landed(self):
        # Every edit across the 11 V1.6 specs lands. switchfix adds no
        # supersessions; the three intentional ones are V1.4's: plockfix
        # reverts sampfix's three defer-tail redirects at the same VAs
        # (last writer wins; the superseded set and order are asserted,
        # not tolerated blindly). Plus the p-lock fix's byte-level contract
        # (review focus #1): the three tails, the trampoline and Fix B
        # survive untouched in the V1.6 image.
        writers = {}
        superseded = []
        for mod_id in MOD_IDS:
            for edit in self._spec(mod_id)['edits']:
                va = int(edit['va'], 0) if isinstance(edit['va'], str) \
                    else int(edit['va'])
                if va in writers:
                    superseded.append((va, writers[va][0], mod_id))
                writers[va] = (mod_id, bytes.fromhex(edit['new']))
        self.assertEqual({va for va, _, _ in superseded},
                         set(DEFER_TAIL_VAS))
        for va, old, new in superseded:
            self.assertEqual((old, new), ('sampfix', 'plockfix'),
                             f'0x{va:08x} superseded outside the Fix A revert')
        for va, (mod_id, new) in sorted(writers.items()):
            off = va - BASE
            self.assertEqual(self.intended[off:off + len(new)], new,
                             f'{mod_id} edit at 0x{va:08x} did not land '
                             '(or a later edit superseded it wrongly)')
        # Review focus #1 -- the p-lock fix's bytes (the V1.4 lineage).
        for va in DEFER_TAIL_VAS:
            off = va - BASE
            self.assertEqual(self.intended[off:off + 6].hex(), STOCK_TAIL,
                             f'0x{va:08x} did not carry the stock tail '
                             '(the p-lock fix regressed)')
        tramp = bytes.fromhex(TRAMPOLINE[1])
        off = TRAMPOLINE[0] - BASE
        self.assertEqual(self.intended[off:off + len(tramp)], tramp,
                         'the sampfix trampoline was disturbed; the V1.4 '
                         'lineage must leave Fix A intact as dead code')
        off = FIXB_SITE[0] - BASE
        self.assertEqual(self.intended[off:off + 4].hex(), FIXB_SITE[1],
                         'Fix B must be untouched in the V1.6 image')

    def test_switchfix_edit_and_blob(self):
        # Ruling 3/6 (the brief's "bsr at 0x4004CCA6" wording predates the
        # root-cause finding): the delivery is the 6-byte jsr at the LIVE
        # site 0x4004CC9A -- the parent's jsr into the R028 graft, retargeted
        # onto the hook -- and 0x4004CCA6 is dead code on the stage target.
        spec = v16_specs.load('switchfix')
        self.assertEqual(int(spec['edits'][0]['va']), SITE_VA)
        self.assertEqual(spec['edits'][0]['new'], SITE_NEW)
        off = SITE_VA - BASE
        self.assertEqual(self.intended[off:off + 6].hex(), SITE_NEW,
                         'the setter change branch was not retargeted onto '
                         'the switchfix hook')
        # The frame site (redirect 2027-01-01): the presentation adapter's
        # first two instructions -> JMP the trampoline (the linker's
        # placement, from the spec's labels -- never assumed to be BASE).
        # A jmp, not a jsr: the trampoline replays the adapter's
        # (0x4,SP)-reading prologue and ends in `jmp FRAME_RET`, so it must
        # be entered without pushing a return address (a jsr would shift the
        # stack the replay depends on -- the 2027-01-01 boot-hang root
        # cause).
        self.assertEqual(int(spec['edits'][1]['va']), FRAME_SITE_VA)
        self.assertEqual(spec['edits'][1]['stock'], FRAME_SITE_STOCK)
        tramp = spec['code']['labels']['switchfix_trampoline']
        self.assertEqual(spec['edits'][1]['new'], '4ef9%08x' % tramp)
        off = FRAME_SITE_VA - BASE
        self.assertEqual(self.intended[off:off + 6].hex(), '4ef9%08x' % tramp,
                         'the presentation adapter was not retargeted onto '
                         'the switchfix trampoline')
        # The spec's complete blob appears verbatim at its placed src
        # VA, and 0x467F0000 -- the hook's runtime VA -- rides in the
        # copier's extent table (the dst is a runtime VA, outside the
        # image's range, so the table entry is where it is pinned in the
        # delivered bytes).
        blob = bytes.fromhex(spec['code']['blob'])
        # The 2-click variant (owner ruling 2027-01-01): the completion
        # must NOT prune the menu view -- the menu stays in the list
        # (stock's 2-YES flow: YES#1 commits, YES#2 dismisses) and the
        # parameter content reload fires vtable[6] on the new current
        # view once the menu stops being current. So the blob must not
        # carry the prune call (jsr FUN_4011DA00 = 4eb94011da00) and must
        # keep the register-indirect reload call (jsr (%a3) = 4e93).
        self.assertNotIn('4eb94011da00', blob.hex(),
                         'the blob still calls the prune -- the 2-click '
                         'variant must leave the menu view in the list')
        self.assertIn('4e93', blob.hex(),
                         'the blob lost the vtable[6] reload call '
                         '(jsr (%a3)) -- the parameter content would '
                         'never reload')
        entry = next(e for e in self.doc['chunk_map'] if e['id'] == 'switchfix')
        src = int(entry['src_va'], 16)
        off = src - BASE
        self.assertEqual(self.intended[off:off + len(blob)], blob,
                         'the switchfix blob is not byte-identical at its '
                         'placed src')
        copier_va = int(self.doc['copier']['va'], 16)
        table = copier_va - BASE + 0x40   # the copier's extent table
        entries = [struct.unpack('>III', self.intended[table + 12*i:
                                                        table + 12*(i + 1)])
                   for i in range(7)]
        hits = [e for e in entries if e[1] == HOOK_VA]
        self.assertEqual(len(hits), 1,
                         '0x467F0000 does not ride the copier extent table '
                         'exactly once')
        self.assertEqual(hits[0], (src, HOOK_VA, len(blob)))

    def test_stamp_v16_is_unique_in_the_expanded_image(self):
        self.assertEqual(self.intended[STAMP_OFF:STAMP_OFF + 4], b'V1.6')
        self.assertEqual(self.doc['stamp'],
                         {'va': '0x4037ffa8', 'before': b'R028'.hex(),
                          'after': '56312e36'})
        # Uniqueness: exactly one V1.6 marker in the whole expanded image,
        # at STAMP_VA; no older version markers remain.
        hits = [m.start() for m in re.finditer(re.escape(b'V1.6'),
                                               self.intended)]
        self.assertEqual(hits, [STAMP_OFF])
        for older in (b'V1.0', b'V1.1', b'V1.2', b'V1.3', b'V1.4', b'V1.5'):
            self.assertEqual(self.intended.count(older), 0)
        runtime = (self.out/'runtime.bin').read_bytes()
        self.assertEqual(runtime[stage.v1_image.MARKER_OFFSET:
                                 stage.v1_image.MARKER_OFFSET + 4], b'V1.6')

    def test_deterministic_two_v16_builds(self):
        out_b = self.directory/'build-b'
        doc_b = stage.build(PARENT, out_b, v16=True)
        # Determinism signal: main_sha256 + every receipt top-level field
        # (never the receipt file hash), plus the image bytes themselves.
        self.assertEqual(doc_b['main_sha256'], self.doc['main_sha256'])
        self.assertEqual(set(doc_b), set(self.doc))
        for key in self.doc:
            self.assertEqual(doc_b[key], self.doc[key],
                             f'receipt top-level field {key!r} differs')
        self.assertEqual((out_b/'main-os.bin').read_bytes(), self.staged)
        self.assertEqual((out_b/'expanded/main-os.bin').read_bytes(),
                         self.intended)

    def test_refusal_flipped_switchfix_guard_writes_nothing(self):
        # Fixture: a throwaway specs_v16 copy with one flipped guard byte
        # in switchfix.json and its SOURCE.json pin re-matched -- so the
        # refusal comes from the guard check, not the pin check. The stage's
        # V1.6 loader is pointed at the fixture and restored.
        fixture = self.directory/'fixture'
        fixture.mkdir()
        shutil.copytree(ROOT/'port/mods/specs_v16', fixture/'specs_v16')
        shutil.copyfile(ROOT/'port/mods/specs_v16.py',
                        fixture/'specs_v16.py')
        spec_path = fixture/'specs_v16'/'switchfix.json'
        spec = json.loads(spec_path.read_text())
        guard = spec['guards'][0]
        flipped = bytearray(bytes.fromhex(guard['bytes']))
        flipped[0] ^= 0xFF
        guard['bytes'] = flipped.hex()
        spec_path.write_text(json.dumps(spec, indent=2) + '\n')
        source = json.loads((fixture/'specs_v16'/'SOURCE.json').read_text())
        source['files']['switchfix.json']['sha256'] = \
            hashlib.sha256(spec_path.read_bytes()).hexdigest()
        (fixture/'specs_v16'/'SOURCE.json').write_text(
            json.dumps(source, indent=2) + '\n')

        saved = stage.v16_specs
        stage.v16_specs = _load_module('v16_specs_fixture_v16',
                                       fixture/'specs_v16.py')
        try:
            out = self.directory/'refused'
            with self.assertRaises(ValueError) as ctx:
                stage.build(PARENT, out, v16=True)
            self.assertIn('switchfix', str(ctx.exception))
            self.assertFalse(out.exists())
        finally:
            stage.v16_specs = saved

    def test_carry_over_invariants(self):
        # V1.6 = V1.5 + switchfix: the V1.5 ten mods' edits are
        # byte-identical to a same-session V1.5 build's receipt, that build
        # still places its six chunks on the copier + 160 chain (the
        # version-scoped reservation is provably scoped -- review focus
        # #4), and the V1.4 nine mods' edits are byte-identical too.
        out15 = self.directory/'build-v15'
        doc15 = stage.build(PARENT, out15, v15=True)
        self.assertEqual(self.doc['mods_applied'][:10], doc15['mods_applied'])
        self.assertEqual(doc15['build'], 'V1.5')

        # The V1.5 placement: copier at the parent image end, chunks on the
        # 160 B chain, six extents (test_v15_stage.py's facts).
        parent_image_end = BASE + (PARENT/'expanded/main-os.bin').stat().st_size
        copier15 = int(doc15['placement']['copier'], 16)
        self.assertEqual(copier15, parent_image_end)
        self.assertEqual(len(doc15['chunk_map']), 6)
        cursor = copier15 + 160
        for entry in doc15['chunk_map']:
            src = int(entry['src_va'], 16)
            self.assertEqual(src, cursor,
                             'the V1.5 build moved off the 160 B chain -- '
                             'the reservation is not provably scoped')
            cursor = (src + entry['bytes'] + 3) & ~3

        out14 = self.directory/'build-v14'
        doc14 = stage.build(PARENT, out14, v14=True)
        self.assertEqual(self.doc['mods_applied'][:9], doc14['mods_applied'])
        self.assertEqual(doc14['build'], 'V1.4')


if __name__ == '__main__':
    unittest.main()