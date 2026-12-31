"""Committed site-data gates for ``tools/build_site_data.py`` -- review focus #4.

The sources section must tell the same story as the repo's attribution docs:
every ``third_party: true`` donor's repo string appears in ``THIRD_PARTY.md``
OR in the committed design spec's verified donor list -- the spec is the
committed pin for the lineage/method/toolchain donors the plan assigns no
``THIRD_PARTY.md`` entry to (armio, digiemu, dn2mk2-firmware, binutils).
Everything the generator
emits is pinned here: the exact build-id order (V1.4 and V1.5 -- owner
website directive 2026-12-30), the identity strings, the per-release
status/label mapping, the V1.4 and V1.5 panel rows and their source-tag
resolution (donor names in ``web/donors.json`` or ``SOURCE_TAGS`` stage
labels), the per-build ``added`` fields (the "Added in this release" block,
same directive), and deterministic regeneration (``build_site_data(root)``
== the committed ``web/site-data.json`` parsed). Always runs -- committed
files only, no firmware, no toolchain.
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

# The selectable releases (owner decision 2026-12-30, "replace the V1.3
# with V1.4 on the website", extended the same day by the owner's website
# directive: "add the V1.5 in dropdown list"); the generator's SELECTABLE
# tuple is the switch.
BUILDS = ('V1.4', 'V1.5')
LABELS = {'V1.4': 'V1.4', 'V1.5': 'V1.5'}
# The V1.4 panel rows: eight base capabilities then the nine mods
# (the V1.4 rows of the README's "What's in V1.5" table -- owner rule
# 2026-12-31: the README keeps one current-release "What's in" section).
V14_BASE_NAMES = ('Six sample Machines', 'SEM filter', 'Recorder',
                  '42-channel USB audio', 'Sample storage setup',
                  'Slice and sample persistence', 'Sample-browser popup fix',
                  '+12 dB sample gain')
V14_MOD_NAMES = ('sysmeter', 'directjump', 'midiarp', 'reloadconfirm',
                 'lfolength', 'groupsep', 'uileds', 'sampfix', 'plockfix')
# The V1.5 panel = the V1.4 rows verbatim plus the lfowaves row (owner
# website directive 2026-12-30; mirrors the README's "What's in V1.5"
# table -- everything in V1.4 carries over byte-identical).
V15_ADDED = ('lfowaves — seven new LFO waveforms (STEP, PULS, NOIS, TRAP, '
             'WTB1–3) with waveform-derived glyphs and three swappable '
             'wavetables',)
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
        # No R0xx in the site dropdown; V1.4 (current) and V1.5 (rc) are
        # the selectable releases (owner website directive 2026-12-30).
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

    def test_v14_status_line(self):
        # The exact status string for the superseded predecessor.
        v14 = next(b for b in _site_data()['builds'] if b['id'] == 'V1.4')
        self.assertEqual(v14['status'],
                         'hardware-confirmed 2026-12-30 · superseded by V1.5')

    def test_v14_panel_rows_and_tags(self):
        # The V1.4 panel mirrors the V1.4 rows of the README's
        # "What's in V1.5" table (owner rule 2026-12-31: the README keeps
        # one current-release "What's in" section): the eight base
        # capabilities then the nine mods, in order. Base rows
        # carry a SOURCE_TAGS stage label (a plain chip); mod rows carry a
        # donors.json name (a linked chip). Review focus #4: no dangling
        # source claims on the page.
        donor_names = {d['name'] for d in _donors_json()}
        v14 = next(b for b in _site_data()['builds'] if b['id'] == 'V1.4')
        self.assertEqual([f['name'] for f in v14['features']],
                         list(V14_BASE_NAMES) + list(V14_MOD_NAMES))
        for feature in v14['features']:
            self.assertEqual(set(feature), {'name', 'summary', 'donors'})
            self.assertTrue(feature['summary'], feature['name'])
            self.assertEqual(len(feature['donors']), 1, feature['name'])
            tag = feature['donors'][0]
            pool = (SITE_DATA.SOURCE_TAGS
                    if feature['name'] in V14_BASE_NAMES else donor_names)
            self.assertIn(tag, pool,
                          f"{feature['name']}: source tag {tag!r} "
                          'does not resolve')

    def test_v15_status_line(self):
        # The exact status string for the current release (owner
        # hardware-confirmed V1.5 on 2026-12-31: "everything is now ok
        # with lfowaves").
        v15 = next(b for b in _site_data()['builds'] if b['id'] == 'V1.5')
        self.assertEqual(v15['status'],
                         'current release · hardware-confirmed 2026-12-31')

    def test_v15_panel_rows_and_tags(self):
        # The V1.5 panel mirrors the README's "What's in V1.5" table: the
        # V1.4 rows verbatim (eight base capabilities then the nine mods)
        # plus the lfowaves row, tagged dnfw. Same tag-resolution gate as
        # the V1.4 panel (review focus #4: no dangling source claims).
        donor_names = {d['name'] for d in _donors_json()}
        v15 = next(b for b in _site_data()['builds'] if b['id'] == 'V1.5')
        self.assertEqual([f['name'] for f in v15['features']],
                         list(V14_BASE_NAMES) + list(V14_MOD_NAMES) + ['lfowaves'])
        for feature in v15['features']:
            self.assertEqual(set(feature), {'name', 'summary', 'donors'})
            self.assertTrue(feature['summary'], feature['name'])
            self.assertEqual(len(feature['donors']), 1, feature['name'])
            tag = feature['donors'][0]
            pool = (SITE_DATA.SOURCE_TAGS
                    if feature['name'] in V14_BASE_NAMES else donor_names)
            self.assertIn(tag, pool,
                          f"{feature['name']}: source tag {tag!r} "
                          'does not resolve')

    def test_added_fields(self):
        # The "Added in this release" block (owner website directive
        # 2026-12-30): every builds entry carries the key -- always emitted,
        # stable schema, empty for the older builds; V1.5 names lfowaves.
        data = _site_data()
        for entry in data['builds']:
            self.assertIn('added', entry)
            self.assertIsInstance(entry['added'], list)
        v15 = next(b for b in data['builds'] if b['id'] == 'V1.5')
        self.assertEqual(v15['added'], list(V15_ADDED))
        for entry in data['builds']:
            if entry['id'] != 'V1.5':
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