#!/usr/bin/env python3
"""Committed site data: the donor map + the release feature panel(s).

Generates ``web/site-data.json`` from committed files only -- ``web/
donors.json`` (the donor map), the ``releases/v1.x.json`` manifests (the
per-build identity guard) and the curated constants below -- so every
claim on the eventual site traces to a committed file (review focus #4:
the sources section must tell the same story as ``THIRD_PARTY.md`` and
the spec's verified donor list, pinned by ``tests/test_site_data.py``).
No firmware, no network, no toolchain; deterministic output (sorted keys
inside entries, fixed top-level order). The dropdown carries V1.4 only
for now (owner decision 2026-12-30 -- ``SELECTABLE``); its panel is the
curated ``PANELS`` entry mirroring the README's "What's in V1.4" table.
R027 is not a builds entry.
"""
import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Build-id mapping (recipe dir == build id; filenames per build_site.py's
# BUILDS, minus the releases/ prefix). R027 stays out: no R0xx in the
# site dropdown.
BUILDS = (('V1.0', 'v1.0.json'), ('V1.1', 'v1.1d.json'),
          ('V1.2', 'v1.2.json'), ('V1.3', 'v1.3.json'),
          ('V1.4', 'v1.4.json'))
# Selectable builds (owner decision 2026-12-30, "replace the V1.3 with
# V1.4 on the website"): V1.4 is the only release in the site dropdown.
# The other V1.x manifests stay committed and their recipes stay staged
# (build_site.py); re-enabling one is adding its id here and giving it a
# PANELS entry.
SELECTABLE = ('V1.4',)
# Labels are the build ids (owner: plain 'V1.1', no manifest-name
# suffix); the map is kept for future exceptions.
LABELS = {}
# Status lines from each manifest's status/validation fields:
# V1.0 -- status 'rc' with validation.hardware_confirmed empty (the
# changes prose: "Hardware confirmation is pending (Task 13 protocol)");
# V1.1/V1.2 -- owner hardware confirmations 2026-12-28 (validation.
# hardware_confirmed: "owner confirmation 2026-12-28", "HARDWARE-
# CONFIRMED 2026-12-28"); V1.3 -- hardware-confirmed 2026-12-29,
# superseded by V1.4; V1.4 -- the current release, hardware-confirmed
# 2026-12-30 (validation.hardware_confirmed + the owner's exact wording).
STATUS = {
    'V1.0': 'rc · hardware confirmation pending',
    'V1.1': 'hardware-confirmed 2026-12-28',
    'V1.2': 'hardware-confirmed 2026-12-28',
    'V1.3': 'hardware-confirmed 2026-12-29 · superseded by V1.4',
    'V1.4': 'current release · hardware-confirmed 2026-12-30',
}
# Feature-panel source tags. A mod row's tag is a web/donors.json name
# (rendered as a linked chip); a base row's tag is a SOURCE_TAGS stage
# label (rendered as a plain chip -- a stage, not a donor).
SOURCE_TAGS = ('R028 base', 'R023–R027 research', 'R028 DSP')
# The curated per-release panels: (name, summary, tag) rows -- the eight
# base capabilities first, then the nine mods the release carries. The
# V1.4 panel mirrors the README's "What's in V1.4" table verbatim minus
# its links (owner request 2026-12-30); tests/test_site_data.py pins the
# row order and the tag resolution.
PANELS = {'V1.4': (
    ('Six sample Machines',
     'The Digitakt II sampler workflow on the DN2: ONESHOT, WERP, STRETCH, '
     'REPITCH, GRID and SLICE — mono and stereo samples, chromatic playing, '
     'p-locks, slice editing and the SLICES trig mode.',
     'R028 base'),
    ('SEM filter',
     'A seventh filter type based on Faust\'s Oberheim state-variable '
     'model: low-pass → notch → high-pass with band-pass at TYPE 127, with '
     'its computed response and LP · NOTCH · HP icons on the FILTER page.',
     'R023–R027 research'),
    ('Recorder',
     'Recording and resampling with source selection, normalization, '
     'trimming, auditioning, saving to +Drive and optional track '
     'assignment.',
     'R028 base'),
    ('42-channel USB audio',
     'Class-compliant USB audio: the main mix, all 16 stereo tracks, three '
     'stereo effect returns and the physical inputs available to the '
     'computer separately.',
     'R028 base'),
    ('Sample storage setup',
     'Initializes the DN2\'s hidden flash capacity as sample storage — '
     'Elektron Transfer reports about 20 GB available on the tested DN2.',
     'R028 base'),
    ('Slice and sample persistence',
     'Slice grids and the preselected sample survive sample-Machine '
     'switches (e.g. ONESHOT → WERP) and cold starts.',
     'R028 base'),
    ('Sample-browser popup fix',
     'The sample browser popup opens on the D-turn after a sample load — '
     'before the fix it stayed dead after every load until a MOD → SYN '
     'page round-trip.',
     'R028 base'),
    ('+12 dB sample gain',
     'Sample Machines play back +12 dB hotter by default (R028\'s DSP '
     'section 7 patch).',
     'R028 DSP'),
    ('sysmeter',
     'The dn2-wishes SYSTEM METER port (CPU + RAM scope): a 2-second hold '
     'on VOICE opens a CPU/RAM overlay — CPU load over the last half '
     'second with a 3 s peak tick, and the main heap\'s used share — NO '
     'closes it, page keys close and go on to stock, PLAY/STOP pass; every '
     'other key and knob item is dropped while it is up; off after every '
     'power-on. Reads the baseline\'s own CPU-accounting counters — no new '
     'hooks on the audio path.',
     'dn2-wishes'),
    ('directjump',
     'A pattern cued in the PTN view starts at the next step, from the '
     'playing pattern\'s position — toggle with UP/DOWN in the PTN view, '
     'saved with settings.',
     'dnfw'),
    ('midiarp',
     'The arpeggiator on MIDI tracks: the ARPEGGIATOR menu opens on MIDI '
     'tracks and an arp-enabled MIDI track\'s notes play through the '
     'arpeggiator, recorded as MIDI.',
     'dnfw'),
    ('reloadconfirm',
     'Opt-in YES/NO confirmation before FUNC + NO reloads the pattern '
     '(SETTINGS > PERSONALIZE > RELOAD CONFIRM; off by default — stock '
     'behavior).',
     'dnfw'),
    ('lfolength',
     'The LFO ONE/HALF fix: those trig modes run one cycle / half a cycle '
     'from the start phase and hold the value they reached — on audio and '
     'MIDI tracks.',
     'dnfw'),
    ('groupsep',
     'A separator line between the DN2 and DT2 machine groups in the '
     'machine list.',
     'frankendn2-original'),
    ('uileds',
     'The [UP]/[DOWN] arrow LEDs light magenta in the PTN pattern view and '
     'in bank selection.',
     'frankendn2-original'),
    ('sampfix',
     'Turn-SAMP context-layer fix: the first D-encoder turn on SAMP opens '
     'the context layer (all RAM samples and banks) on sample-based '
     'Machines — before the fix it only scrolled the sample list.',
     'frankendn2-original'),
    ('plockfix',
     'Parameter-lock display fix: the locked-value display persists while '
     'a trig pad is held — before the fix the screen escaped back to the '
     'default display on every parameter move while locking a trig (all '
     'pages, all machines; introduced in the V1.1 line, fixed by reverting '
     'sampfix\'s Fix A busy-clear).',
     'frankendn2-original'),
)}

REPO_URL = 'https://github.com/NiKoV35/FrankenDN2'
CLAUDE_LINE = 'Built with Claude Code from Anthropic using a local LLM model.'
ELEKTRON_NOTE = ('This project is independent from Elektron company, '
                 'Elektron firmware is never redistributed; you supply '
                 'your own OS files.')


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
        if build_id not in SELECTABLE:
            continue  # committed + staged, just not in the dropdown yet
        manifest = json.loads((root / 'releases' / manifest_name).read_text())
        if manifest.get('build') != build_id:
            raise ValueError(
                f'{manifest_name}: manifest build '
                f'{manifest.get("build")!r} != {build_id!r}')
        panel = PANELS.get(build_id)
        if panel is None:
            raise ValueError(
                f'{build_id}: selectable but has no PANELS entry -- add one '
                '(mirroring the README table) before re-enabling it')
        features = [{'name': name, 'summary': summary, 'donors': [tag]}
                    for name, summary, tag in panel]
        builds.append({'id': build_id,
                       'label': LABELS.get(build_id, build_id),
                       'manifest_name': manifest_name,
                       'status': STATUS[build_id],
                       'features': features})
    return {'schema': 1, 'repo_url': REPO_URL, 'claude_line': CLAUDE_LINE,
            'elektron_note': ELEKTRON_NOTE, 'builds': builds,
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