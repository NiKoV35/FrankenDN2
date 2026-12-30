"""Committed site-data gates for ``tools/build_site_data.py`` -- review focus #4.

The sources section must tell the same story as the repo's attribution docs:
every ``third_party: true`` donor's repo string appears in ``THIRD_PARTY.md``
OR in the committed design spec's verified donor list -- the spec is the
committed pin for the lineage/method/toolchain donors the plan assigns no
``THIRD_PARTY.md`` entry to (armio, digiemu, dn2mk2-firmware, binutils).
Everything the generator
emits is pinned here: the exact build-id order, the identity strings, the
per-release status/label mapping, feature donor names resolving in
``web/donors.json``, and deterministic regeneration (``build_site_data(root)``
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

BUILDS = ('V1.0', 'V1.1', 'V1.2', 'V1.3')
LABELS = {'V1.0': 'V1.0', 'V1.1': 'V1.1 — V1.1d',
          'V1.2': 'V1.2', 'V1.3': 'V1.3'}
TOP_LEVEL_KEYS = ('schema', 'repo_url', 'claude_line', 'electron_note',
                  'builds', 'donors')
CLAUDE_LINE = 'Built with Claude Code from Anthropic using a local LLM model.'
REPO_URL = 'https://github.com/NiKoV35/FrankenDN2'
ELECTRON_NOTE = ('Electron firmware is never redistributed; '
                 'you supply your own OS files.')
DONOR_FIELDS = {'name', 'repo', 'url', 'licence', 'what', 'third_party'}


def _donors_json():
    return json.loads((ROOT / 'web' / 'donors.json').read_text())['donors']


def _site_data():
    return json.loads((ROOT / 'web' / 'site-data.json').read_text())


class SiteDataTests(unittest.TestCase):
    def test_build_ids_exact_order(self):
        # No R0xx in the site dropdown; the builds are exactly the four
        # V1.x releases, in order.
        self.assertEqual([b['id'] for b in _site_data()['builds']], list(BUILDS))

    def test_build_labels(self):
        # The label carries the manifest name where it differs (V1.1d).
        labels = {b['id']: b['label'] for b in _site_data()['builds']}
        self.assertEqual(labels, LABELS)

    def test_identity_strings_and_top_level_order(self):
        data = _site_data()
        self.assertEqual(data['schema'], 1)
        self.assertEqual(data['repo_url'], REPO_URL)
        self.assertEqual(data['claude_line'], CLAUDE_LINE)
        self.assertEqual(data['electron_note'], ELECTRON_NOTE)
        self.assertEqual(list(data.keys()), list(TOP_LEVEL_KEYS))

    def test_v13_status_line(self):
        # The brief's exact status string for the current release.
        v13 = next(b for b in _site_data()['builds'] if b['id'] == 'V1.3')
        self.assertEqual(v13['status'],
                         'current release · hardware-confirmed 2026-12-29')

    def test_feature_donor_names_resolve(self):
        # Every feature's donor names resolve in web/donors.json (review
        # focus #4: no dangling donor claims on the page).
        names = {d['name'] for d in _donors_json()}
        for build in _site_data()['builds']:
            self.assertIsInstance(build['base_note'], str)
            self.assertTrue(build['base_note'])
            self.assertTrue(build['features'], f"{build['id']}: no features")
            for feature in build['features']:
                self.assertEqual(set(feature), {'name', 'summary', 'donors'})
                self.assertTrue(feature['donors'])
                for donor in feature['donors']:
                    self.assertIn(donor, names,
                                  f"{build['id']}/{feature['name']}: "
                                  f"donor {donor!r} not in donors.json")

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