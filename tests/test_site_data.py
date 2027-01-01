"""Committed site-data gates for ``tools/build_site_data.py`` -- review focus #4.

The sources section must tell the same story as the repo's attribution docs:
every ``third_party: true`` donor's repo string appears in ``THIRD_PARTY.md``
OR in the committed design spec's verified donor list -- the spec is the
committed pin for the lineage/method/toolchain donors the plan assigns no
``THIRD_PARTY.md`` entry to (armio, digiemu, dn2mk2-firmware, binutils).
Everything the generator
emits is pinned here: the exact build-id order (ALL SEVEN releases
V1.0-V1.6 -- the owner directive 2027-01-01 "add all releases ... in the
dropdown list of the website"; the confirmed release V1.6 stays listed
last -- app.js picks the last entry, the site's default), the identity
strings, the per-release status/label mapping, every panel's rows and
their source-tag resolution (donor names in ``web/donors.json`` or
``SOURCE_TAGS`` stage labels), the per-build ``added`` fields (the "Added
in this release" block, same directive), and deterministic regeneration
(``build_site_data(root)`` == the committed ``web/site-data.json``
parsed). Always runs -- committed files only, no firmware, no toolchain.
"""
import importlib.util
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SPEC = importlib.util.spec_from_file_location(
    'build_site_data', ROOT / 'tools/build_site_data.py')
SITE_DATA = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SITE_DATA)

THIRD_PARTY = (ROOT / 'THIRD_PARTY.md').read_text()
DESIGN_SPEC = (ROOT / 'docs/superpowers/specs/'
               '2026-12-29-frankendn2-website-design.md').read_text()

# The selectable releases: ALL SEVEN (owner directive 2027-01-01: "add all
# releases V1.0/V1.1/V1.2/V1.3/V1.4/V1.5/V1.6 in the dropdown list of the
# website"). Order V1.0 -> V1.6: app.js picks the LAST entry as the
# default selection, so V1.6 (hardware-confirmed 2027-01-01) stays the
# site's default -- the same release as the default build target. The
# generator's SELECTABLE tuple is the switch.
BUILDS = ('V1.0', 'V1.1', 'V1.2', 'V1.3', 'V1.4', 'V1.5', 'V1.6')
LABELS = {build_id: build_id for build_id in BUILDS}
# The exact status lines the generator's STATUS dict emits (each traces to
# its manifest's status/validation fields): V1.0 was never individually
# hardware-confirmed (its manifest: status 'rc', hardware_confirmed empty);
# V1.1/V1.2 confirmed 2026-12-28; V1.3 2026-12-29; V1.4 2026-12-30;
# V1.5 2026-12-31 (owner: "everything is now ok with lfowaves"); V1.6
# 2027-01-01 (owner: "hradware confirmed" [sic, verbatim] -- the 2-click
# switchfix trial).
STATUS_LINES = {
    'V1.0': 'rc · hardware confirmation pending',
    'V1.1': 'hardware-confirmed 2026-12-28',
    'V1.2': 'hardware-confirmed 2026-12-28',
    'V1.3': 'hardware-confirmed 2026-12-29 · superseded by V1.4',
    'V1.4': 'hardware-confirmed 2026-12-30 · superseded by V1.5',
    'V1.5': 'hardware-confirmed 2026-12-31 · superseded by V1.6',
    'V1.6': 'hardware-confirmed 2027-01-01',
}
# The base rows every V1.x panel carries: eight base capabilities then the
# mods (the V1.4 rows of the README's current "What's in" table -- owner
# rule 2026-12-31: the README keeps one current-release "What's in"
# section).
V14_BASE_NAMES = ('Six sample Machines', 'SEM filter', 'Recorder',
                  '42-channel USB audio', 'Sample storage setup',
                  'Slice and sample persistence', 'Sample-browser popup fix',
                  '+12 dB sample gain')
V14_MOD_NAMES = ('sysmeter', 'directjump', 'midiarp', 'reloadconfirm',
                 'lfolength', 'groupsep', 'uileds', 'sampfix', 'plockfix')
# The per-release mod sets, in each release's own record's order (the
# per-release truth, donors.json): V1.0 carried the five vendored dnfw
# mods INCLUDING sendloop (releases/v1.0.json enumerates it first); V1.1
# added the three specs_v11 UI mods; sendloop left the lineage in V1.2
# (the meter-lag fix, owner hardware A/B 2026-12-28: "record meter is
# working fine"); V1.3 added sysmeter (leading the mods, the panel-order
# convention of the V1.4+ panels).
V10_MOD_NAMES = ('sendloop', 'directjump', 'midiarp', 'reloadconfirm',
                 'lfolength')
V11_MOD_NAMES = V10_MOD_NAMES + ('groupsep', 'uileds', 'sampfix')
V12_MOD_NAMES = ('directjump', 'midiarp', 'reloadconfirm', 'lfolength',
                 'groupsep', 'uileds', 'sampfix')
V13_MOD_NAMES = ('sysmeter',) + V12_MOD_NAMES
# Every release's expected panel row order.
EXPECTED_PANELS = {
    'V1.0': list(V14_BASE_NAMES) + list(V10_MOD_NAMES),
    'V1.1': list(V14_BASE_NAMES) + list(V11_MOD_NAMES),
    'V1.2': list(V14_BASE_NAMES) + list(V12_MOD_NAMES),
    'V1.3': list(V14_BASE_NAMES) + list(V13_MOD_NAMES),
    'V1.4': list(V14_BASE_NAMES) + list(V14_MOD_NAMES),
    'V1.5': list(V14_BASE_NAMES) + list(V14_MOD_NAMES) + ['lfowaves'],
    'V1.6': list(V14_BASE_NAMES) + list(V14_MOD_NAMES)
            + ['lfowaves', 'switchfix'],
}
# The V1.5 panel = the V1.4 rows verbatim plus the lfowaves row (owner
# website directive 2026-12-30; mirrors the README's "What's in V1.5"
# table -- everything in V1.4 carries over byte-identical).
V15_ADDED = ('lfowaves — seven new LFO waveforms (STEP, PULS, NOIS, TRAP, '
             'WTB1–3) with waveform-derived glyphs and three swappable '
             'wavetables',)
# The V1.6 panel = the V1.5 rows verbatim plus the switchfix row (owner
# website pattern 2026-12-31; mirrors the README's "What's in V1.6" table
# -- everything in V1.5 carries over byte-identical).
V16_ADDED = ('switchfix — parameters stay on screen when switching from a '
             'sample machine to a native one (no page round trip needed)',)
TOP_LEVEL_KEYS = ('schema', 'repo_url', 'claude_line', 'elektron_note',
                  'builds', 'donors')
CLAUDE_LINE = 'Built with Claude Code from Anthropic using a local LLM model.'
REPO_URL = 'https://github.com/NiKoV35/FrankenDN2'
ELEKTRON_NOTE = ('This project is independent from Elektron company, '
                 'Elektron firmware is never redistributed; you supply '
                 'your own OS files.')
DONOR_FIELDS = {'name', 'repo', 'url', 'licence', 'what', 'third_party'}


def _donors_json():
    return json.loads((ROOT / 'web' / 'donors.json').read_text())['donors']


def _site_data():
    return json.loads((ROOT / 'web' / 'site-data.json').read_text())


class SiteDataTests(unittest.TestCase):
    def test_build_ids_exact_order(self):
        # No R0xx in the site dropdown; V1.5 (superseded) and V1.6
        # (current, hardware-confirmed 2027-01-01) are the selectable
        # releases (owner website pattern, settled for V1.6 on
        # 2026-12-31, confirmed 2027-01-01).
        self.assertEqual([b['id'] for b in _site_data()['builds']], list(BUILDS))

    def test_build_labels(self):
        # The label carries the manifest name where it differs.
        labels = {b['id']: b['label'] for b in _site_data()['builds']}
        self.assertEqual(labels, LABELS)

    def test_identity_strings_and_top_level_order(self):
        data = _site_data()
        self.assertEqual(data['schema'], 1)
        self.assertEqual(data['repo_url'], REPO_URL)
        self.assertEqual(data['claude_line'], CLAUDE_LINE)
        self.assertEqual(data['elektron_note'], ELEKTRON_NOTE)
        self.assertEqual(list(data.keys()), list(TOP_LEVEL_KEYS))

    def test_status_lines_all_releases(self):
        # The exact status string for every selectable release (each
        # traces to its manifest's status/validation fields -- the
        # STATUS_LINES comment carries the owner's confirmation wording).
        for entry in _site_data()['builds']:
            self.assertEqual(entry['status'], STATUS_LINES[entry['id']],
                             entry['id'])

    def test_panel_rows_and_tags_all_releases(self):
        # Every release's panel: the expected row order (the per-release
        # truth -- see EXPECTED_PANELS) and the tag-resolution gate
        # (review focus #4: no dangling source claims -- a mod row's tag
        # is a donor name in web/donors.json, a base row's is a SOURCE_TAGS
        # stage label).
        donor_names = {d['name'] for d in _donors_json()}
        for entry in _site_data()['builds']:
            self.assertEqual([f['name'] for f in entry['features']],
                             EXPECTED_PANELS[entry['id']], entry['id'])
            for feature in entry['features']:
                self.assertEqual(set(feature), {'name', 'summary', 'donors'})
                self.assertTrue(feature['summary'], feature['name'])
                self.assertEqual(len(feature['donors']), 1, feature['name'])
                tag = feature['donors'][0]
                pool = (SITE_DATA.SOURCE_TAGS
                        if feature['name'] in V14_BASE_NAMES else donor_names)
                self.assertIn(tag, pool,
                              f"{entry['id']}/{feature['name']}: source tag "
                              f'{tag!r} does not resolve')
        # The switchfix row is our own work (frankendn2-original,
        # third_party: false in donors.json).
        v16 = next(b for b in _site_data()['builds'] if b['id'] == 'V1.6')
        switchfix = next(f for f in v16['features']
                         if f['name'] == 'switchfix')
        self.assertEqual(switchfix['donors'], ['frankendn2-original'])

    def test_added_fields(self):
        # The "Added in this release" block (owner website directive
        # 2026-12-30): every builds entry carries the key -- always emitted,
        # stable schema; V1.5 names lfowaves, V1.6 names switchfix (the
        # owner's pattern: each release's panel identifies its own new
        # features); anything else selectable stays empty.
        data = _site_data()
        for entry in data['builds']:
            self.assertIn('added', entry)
            self.assertIsInstance(entry['added'], list)
        v15 = next(b for b in data['builds'] if b['id'] == 'V1.5')
        self.assertEqual(v15['added'], list(V15_ADDED))
        v16 = next(b for b in data['builds'] if b['id'] == 'V1.6')
        self.assertEqual(v16['added'], list(V16_ADDED))
        for entry in data['builds']:
            if entry['id'] not in ('V1.5', 'V1.6'):
                self.assertEqual(entry['added'], [], entry['id'])

    def test_third_party_donors_traceable(self):
        # Review focus #4: every third-party donor's repo string appears in
        # THIRD_PARTY.md OR the committed spec's verified donor list; the
        # site must not claim a licence the repo's attribution docs don't
        # carry. frankendn2-original is our own work (third_party: false).
        for donor in _donors_json():
            if not donor['third_party']:
                continue
            self.assertTrue(
                donor['repo'] in THIRD_PARTY or donor['repo'] in DESIGN_SPEC,
                f"{donor['name']}: repo {donor['repo']!r} traces to neither "
                'THIRD_PARTY.md nor the design spec')

    def test_dn2_wishes_credited_in_third_party(self):
        # Task 9: the sysmeter donor now carries its own THIRD_PARTY.md
        # bullet -- the repo string the site renders for dn2-wishes must
        # appear in the repo's attribution doc itself, not only the spec
        # (review focus #4: the site and the doc tell one story).
        self.assertIn('w0ts/dn2-wishes', THIRD_PARTY)

    def test_donor_entry_schema(self):
        donors = _donors_json()
        self.assertTrue(donors)
        names = set()
        for donor in donors:
            self.assertEqual(set(donor), DONOR_FIELDS)
            self.assertIsInstance(donor['third_party'], bool)
            for field in ('name', 'repo', 'url', 'licence', 'what'):
                self.assertIsInstance(donor[field], str)
                self.assertTrue(donor[field], f"{donor['name']}: empty {field}")
            self.assertNotIn(donor['name'], names, 'duplicate donor name')
            names.add(donor['name'])

    def test_site_data_donors_match_donors_json(self):
        # site-data.json embeds the donor map verbatim -- one source of truth.
        self.assertEqual(_site_data()['donors'], _donors_json())

    def test_regeneration_deterministic(self):
        # The committed site-data.json is exactly what the generator
        # produces from the committed inputs -- regeneration is a no-op.
        self.assertEqual(SITE_DATA.build_site_data(ROOT), _site_data())


if __name__ == '__main__':
    unittest.main()