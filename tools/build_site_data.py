#!/usr/bin/env python3
"""Committed site data: the donor map + per-release feature panels.

Generates ``web/site-data.json`` from committed files only -- ``web/
donors.json`` (the donor map) and the ``releases/v1.x.json`` manifests
(the per-release changes/validation prose) -- so every claim on the
eventual site traces to a committed file (review focus #4: the sources
section must tell the same story as ``THIRD_PARTY.md`` and the spec's
verified donor list, pinned by ``tests/test_site_data.py``). No firmware,
no network, no toolchain; deterministic output (sorted keys inside
entries, fixed top-level order). R027 is not a builds entry -- the site
dropdown carries exactly the four V1.x releases.
"""
import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Build-id mapping (recipe dir == build id; filenames per build_site.py's
# BUILDS, minus the releases/ prefix). R027 stays out: no R0xx in the
# site dropdown.
BUILDS = (('V1.0', 'v1.0.json'), ('V1.1', 'v1.1d.json'),
          ('V1.2', 'v1.2.json'), ('V1.3', 'v1.3.json'))
# The label carries the manifest name where it differs (design: the
# "V1.1 — V1.1d" style); every other label is the build id.
LABELS = {'V1.1': 'V1.1 — V1.1d'}
# Status lines from each manifest's status/validation fields:
# V1.0 -- status 'rc' with validation.hardware_confirmed empty (the
# changes prose: "Hardware confirmation is pending (Task 13 protocol)");
# V1.1/V1.2 -- owner hardware confirmations 2026-12-28 (validation.
# hardware_confirmed: "owner confirmation 2026-12-28", "HARDWARE-
# CONFIRMED 2026-12-28"); V1.3 -- the current release, hardware-confirmed
# 2026-12-29 (validation.hardware_confirmed + the brief's exact wording).
STATUS = {
    'V1.0': 'rc · hardware confirmation pending',
    'V1.1': 'hardware-confirmed 2026-12-28',
    'V1.2': 'hardware-confirmed 2026-12-28',
    'V1.3': 'current release · hardware-confirmed 2026-12-29',
}
# Feature donor tags. dnfw's vendored mods per port/mods/specs/SOURCE.json
# (which pins sendloop among them; sendloop left the release lineage in
# V1.2 -- the V1.2 panel carries the removal, per its manifest entry);
# sysmeter per releases/v1.3.json (the dn2-wishes SYSTEM METER port);
# groupsep/uileds/sampfix per port/mods/specs_v11/SOURCE.json (origin
# frankendn2-original -- our own work). A manifest mod id missing from
# this map raises instead of landing untagged: a silent mislabel is the
# drift review focus #4 exists to prevent.
MOD_DONORS = {
    'sendloop': 'dnfw',
    'directjump': 'dnfw',
    'midiarp': 'dnfw',
    'reloadconfirm': 'dnfw',
    'lfolength': 'dnfw',
    'sysmeter': 'dn2-wishes',
    'groupsep': 'frankendn2-original',
    'uileds': 'frankendn2-original',
    'sampfix': 'frankendn2-original',
}
# Base/research lineage noted per build: the R028 stage-output base (the
# manifests' changes prose: "All R028 behaviour is inherited: ...") plus
# the research donors behind it (THIRD_PARTY.md / the design spec's
# verified donor list). The prose entries of a manifest's changes list
# are this note's material, not features.
BASE_NOTE = (
    'Base: the R028 stage output -- six sampler Machines, SEM filter '
    '(R023-R027), Recorder, 42-channel USB audio (untested since R027), '
    'sample-storage setup, slice persistence, sample persistence across '
    'sample-Machine switches, sample-browser popup fix, plus R028\'s '
    'unchanged DSP section 7 (+12 dB sample-Machine gain patch). '
    'Research lineage: SEM kernel from grame-cncm/faustlibraries '
    '(STK-4.3-style) with SpotlightKid/faustfilters as reference; '
    'usbprobe/sysinfo method lineage irpina/digiemu + '
    'De-Pattern/dn2mk2-firmware; audit methods naturarum/dn2-cfw; '
    'SHARC-rules research complex-ping/digitone-2-modding-skill; '
    'tooling m-dwyer/digikit, js216/selache, '
    'mischa85/elektron-firmware-tool, GNU binutils; upstream lineage '
    'armio/dn2-dt2-firmware-research.')

REPO_URL = 'https://github.com/NiKoV35/FrankenDN2'
CLAUDE_LINE = 'Built with Claude Code from Anthropic using a local LLM model.'
ELECTRON_NOTE = ('Electron firmware is never redistributed; '
                 'you supply your own OS files.')


def _sort_nested(value):
    """Sorted keys inside entries; the top level keeps its fixed order."""
    if isinstance(value, dict):
        return {key: _sort_nested(value[key]) for key in sorted(value)}
    if isinstance(value, list):
        return [_sort_nested(item) for item in value]
    return value


def build_site_data(root: Path) -> dict:
    """The site data dict, from the committed files under ``root``."""
    root = Path(root)
    donors = json.loads((root / 'web' / 'donors.json').read_text())['donors']
    builds = []
    for build_id, manifest_name in BUILDS:
        manifest = json.loads((root / 'releases' / manifest_name).read_text())
        if manifest.get('build') != build_id:
            raise ValueError(
                f'{manifest_name}: manifest build '
                f'{manifest.get("build")!r} != {build_id!r}')
        features = []
        for entry in manifest.get('changes', []):
            if not isinstance(entry, dict):
                continue  # prose: base/research lineage -> base_note
            mod_id = entry['id']
            if mod_id not in MOD_DONORS:
                raise ValueError(
                    f'{build_id}: mod {mod_id!r} has no donor tag in '
                    'MOD_DONORS -- tag it or drop it from the panel')
            features.append({'name': mod_id,
                             'summary': entry['summary'],
                             'donors': [MOD_DONORS[mod_id]]})
        builds.append({'id': build_id,
                       'label': LABELS.get(build_id, build_id),
                       'manifest_name': manifest_name,
                       'status': STATUS[build_id],
                       'features': features,
                       'base_note': BASE_NOTE})
    return {'schema': 1, 'repo_url': REPO_URL, 'claude_line': CLAUDE_LINE,
            'electron_note': ELECTRON_NOTE, 'builds': builds,
            'donors': donors}


def write_site_data(data: dict, out: Path) -> None:
    """Write deterministically: sorted keys inside entries, fixed top-level
    order, raw UTF-8 (the committed JSON convention), trailing newline."""
    payload = {key: _sort_nested(value) for key, value in data.items()}
    Path(out).write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + '\n',
        encoding='utf-8')


def main(argv=None) -> None:
    """``python3 tools/build_site_data.py [--out web/site-data.json]``."""
    parser = argparse.ArgumentParser(
        description='Generate the committed site data (donor map + '
                    'per-release feature panels) from committed files.')
    parser.add_argument('--out', type=Path,
                        default=ROOT / 'web' / 'site-data.json',
                        help='output path (default: web/site-data.json)')
    args = parser.parse_args(argv)
    data = build_site_data(ROOT)
    write_site_data(data, args.out)
    print(f'Wrote {args.out}: {len(data["builds"])} builds, '
          f'{len(data["donors"])} donors')


if __name__ == '__main__':
    main()