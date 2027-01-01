#!/usr/bin/env python3
"""Committed site data: the donor map + the release feature panel(s).

Generates ``web/site-data.json`` from committed files only -- ``web/
donors.json`` (the donor map), the ``releases/v1.x.json`` manifests (the
per-build identity guard) and the curated constants below -- so every
claim on the eventual site traces to a committed file (review focus #4:
the sources section must tell the same story as ``THIRD_PARTY.md`` and
the spec's verified donor list, pinned by ``tests/test_site_data.py``).
No firmware, no network, no toolchain; deterministic output (sorted keys
inside entries, fixed top-level order). The dropdown carries ALL SEVEN
releases V1.0-V1.6 (owner directive 2027-01-01: "add all releases ... in
the dropdown list of the website"); the confirmed release V1.6 stays
listed last -- app.js picks the last entry, the site's default, and the
default build target since. Their panels are the curated ``PANELS``
entries: the V1.4/V1.5/V1.6 rows mirror the README's "What's in" table
(owner rule 2026-12-31: the README keeps one current-release "What's in"
section listing everything the release carries -- the older rows live
inside it); the V1.0-V1.3 panels are each release's own manifest truth
(the per-release mods the release's manifest records).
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
          ('V1.4', 'v1.4.json'), ('V1.5', 'v1.5.json'),
          ('V1.6', 'v1.6.json'))
# Selectable builds: ALL SEVEN (owner directive 2027-01-01: "add all
# releases V1.0/V1.1/V1.2/V1.3/V1.4/V1.5/V1.6 in the dropdown list of the
# website"). Order V1.0 -> V1.6: app.js picks the LAST entry as the
# default selection, so V1.6 (hardware-confirmed 2027-01-01) stays the
# site's default -- the same release as the default build target (the
# cdc99e1 switch pattern). Every release carries a PANELS entry below.
SELECTABLE = ('V1.0', 'V1.1', 'V1.2', 'V1.3', 'V1.4', 'V1.5', 'V1.6')
# Labels are the build ids (owner: plain 'V1.1', no manifest-name
# suffix); the map is kept for future exceptions.
LABELS = {}
# Status lines from each manifest's status/validation fields:
# V1.0 -- status 'rc' with validation.hardware_confirmed empty (the
# changes prose: "Hardware confirmation is pending (Task 13 protocol)");
# V1.1/V1.2 -- owner hardware confirmations 2026-12-28 (validation.
# hardware_confirmed: "owner confirmation 2026-12-28", "HARDWARE-
# CONFIRMED 2026-12-28"); V1.3 -- hardware-confirmed 2026-12-29,
# superseded by V1.4; V1.4 -- hardware-confirmed 2026-12-30, superseded
# by V1.5; V1.5 -- hardware-confirmed 2026-12-31 (the owner's exact
# wording: "everything is now ok with lfowaves"), superseded by V1.6;
# V1.6 -- hardware-confirmed 2027-01-01 (the owner's confirmation of the
# 2-click switchfix trial: "hradware confirmed" [sic, verbatim]).
STATUS = {
    'V1.0': 'rc · hardware confirmation pending',
    'V1.1': 'hardware-confirmed 2026-12-28',
    'V1.2': 'hardware-confirmed 2026-12-28',
    'V1.3': 'hardware-confirmed 2026-12-29 · superseded by V1.4',
    'V1.4': 'hardware-confirmed 2026-12-30 · superseded by V1.5',
    'V1.5': 'hardware-confirmed 2026-12-31 · superseded by V1.6',
    'V1.6': 'hardware-confirmed 2027-01-01',
}
# Feature-panel source tags. A mod row's tag is a web/donors.json name
# (rendered as a linked chip); a base row's tag is a SOURCE_TAGS stage
# label (rendered as a plain chip -- a stage, not a donor).
SOURCE_TAGS = ('R028 base', 'R023–R027 research', 'R028 DSP')
# The curated per-release panels: (name, summary, tag) rows. The eight
# base capabilities every V1.x panel carries first, then each release's
# mods as named rows (tests/test_site_data.py pins every panel's row
# order and tag resolution):
#   V1.0 = base + sendloop + the four other dnfw mods;
#   V1.1 = V1.0 + the three specs_v11 UI mods;
#   V1.2 = V1.1 minus sendloop (the meter-lag fix, owner hardware A/B
#          2026-12-28: "record meter is working fine");
#   V1.3 = V1.2 + sysmeter (leading the mods, the V1.4+ panel convention);
#   V1.4+ = the V1.4 panel -- the README's "What's in" rows verbatim minus
#          their links (owner request 2026-12-30; owner rule 2026-12-31:
#          the README keeps one current-release "What's in" section, so
#          V1.4's rows live inside the current table).
_BASE_ROWS = (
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
)
# The mod rows, named by their donors.json id; each release's PANELS entry
# composes them (the definition order below is the V1.4 panel's mod order,
# with sendloop -- V1.0/V1.1-only -- slotted in at its lineage position).
_SYSMETER_ROW = (
    'sysmeter',
    'The dn2-wishes SYSTEM METER port (CPU + RAM scope): a 2-second hold '
    'on VOICE opens a CPU/RAM overlay — CPU load over the last half '
    'second with a 3 s peak tick, and the main heap\'s used share — NO '
    'closes it, page keys close and go on to stock, PLAY/STOP pass; every '
    'other key and knob item is dropped while it is up; off after every '
    'power-on. Reads the baseline\'s own CPU-accounting counters — no new '
    'hooks on the audio path.',
    'dn2-wishes',
)
_DIRECTJUMP_ROW = (
    'directjump',
    'A pattern cued in the PTN view starts at the next step, from the '
    'playing pattern\'s position — toggle with UP/DOWN in the PTN view, '
    'saved with settings.',
    'dnfw',
)
_MIDIARP_ROW = (
    'midiarp',
    'The arpeggiator on MIDI tracks: the ARPEGGIATOR menu opens on MIDI '
    'tracks and an arp-enabled MIDI track\'s notes play through the '
    'arpeggiator, recorded as MIDI.',
    'dnfw',
)
_RELOADCONFIRM_ROW = (
    'reloadconfirm',
    'Opt-in YES/NO confirmation before FUNC + NO reloads the pattern '
    '(SETTINGS > PERSONALIZE > RELOAD CONFIRM; off by default — stock '
    'behavior).',
    'dnfw',
)
_LFOLLENGTH_ROW = (
    'lfolength',
    'The LFO ONE/HALF fix: those trig modes run one cycle / half a cycle '
    'from the start phase and hold the value they reached — on audio and '
    'MIDI tracks.',
    'dnfw',
)
# The sendloop row (the V1.0/V1.1 panels): the first of V1.0's five dnfw
# mods (releases/v1.0.json's per-mod entry; the address omitted as on the
# other panel rows). sendloop left the lineage in V1.2 -- the meter-lag
# fix.
_SENDLOOP_ROW = (
    'sendloop',
    'The DSP frame send\'s copy loop rewritten in place: 4 instructions '
    'per frame word instead of 7 (one 24-byte edit; no copier, no '
    'chunks) — the ColdFire spends about 4 points of a frame less in the '
    'audio interrupt, stopped and playing (dnfw measured on the unit '
    '2026-11-15). No user-visible change.',
    'dnfw',
)
_GROUPSEP_ROW = (
    'groupsep',
    'A separator line between the DN2 and DT2 machine groups in the '
    'machine list.',
    'frankendn2-original',
)
_UILEDS_ROW = (
    'uileds',
    'The [UP]/[DOWN] arrow LEDs light magenta in the PTN pattern view and '
    'in bank selection.',
    'frankendn2-original',
)
_SAMPFIX_ROW = (
    'sampfix',
    'Turn-SAMP context-layer fix: the first D-encoder turn on SAMP opens '
    'the context layer (all RAM samples and banks) on sample-based '
    'Machines — before the fix it only scrolled the sample list.',
    'frankendn2-original',
)
_PLOCKFIX_ROW = (
    'plockfix',
    'Parameter-lock display fix: the locked-value display persists while '
    'a trig pad is held — before the fix the screen escaped back to the '
    'default display on every parameter move while locking a trig (all '
    'pages, all machines; introduced in the V1.1 line, fixed by reverting '
    'sampfix\'s Fix A busy-clear).',
    'frankendn2-original',
)
# The V1.4 panel: the eight base rows then the nine mods, in this order --
# byte-identical to the pre-refactor tuple.
_V14_ROWS = _BASE_ROWS + (_SYSMETER_ROW, _DIRECTJUMP_ROW, _MIDIARP_ROW,
                          _RELOADCONFIRM_ROW, _LFOLLENGTH_ROW, _GROUPSEP_ROW,
                          _UILEDS_ROW, _SAMPFIX_ROW, _PLOCKFIX_ROW)
# The lfowaves row (the V1.5 panel's addition): name/summary mirror the
# README's "What's in" table row, minus links; tag: the dnfw donor.
_LFOWAVES_ROW = (
    'lfowaves',
    'Seven new LFO waveforms after RAND — STEP, PULS, NOIS, TRAP and '
    'three swappable wavetables WTB1–3 (their default content ships '
    'inside the image) — with waveform-derived glyphs on the LFO page '
    'and the renamed SPH controls (STPS / WDTH / TYPE / SLOP / POS; '
    'three POS knobs for the wavetables). Upstream hardware-passed '
    '2026-09-17 (dnfw\'s lfo-waves/lfo-waves2); FrankenDN2 places the '
    'hardware-passed blob byte-identical (Approach A) on the R028 base '
    'via the six-extent copier — the only new surface.',
    'dnfw',
)
# The switchfix row (the V1.6 panel's addition): name/summary mirror the
# README's "What's in V1.6" table row, minus links; tag: our own work
# (frankendn2-original -- third_party: false in donors.json).
_SWITCHFIX_ROW = (
    'switchfix',
    'The sample-to-native switch display fix: after switching from a '
    'sample-based Machine to a native one (e.g. ONESHOT → FM TONE), the '
    'parameter page stays on screen — before the fix it went blank and '
    'returned only after a page round trip (e.g. FILTR → SYN). '
    'Non-sample-to-native switches keep stock behavior exactly.',
    'frankendn2-original',
)
# The per-release panels (owner directive 2027-01-01: all seven releases
# are selectable). V1.0/V1.1/V1.2/V1.3: each release's own manifest truth
# -- releases/v1.0.json enumerates the five dnfw mods with sendloop first;
# V1.1 adds the three specs_v11 UI mods; sendloop left the lineage in V1.2
# (the meter-lag fix, owner hardware A/B 2026-12-28); V1.3 adds sysmeter,
# leading the mods per the V1.4+ convention. V1.4/V1.5/V1.6 unchanged: the
# V1.5 panel is the V1.4 rows verbatim plus the lfowaves row; the V1.6
# panel (owner website pattern 2026-12-31) is the V1.5 rows verbatim plus
# the switchfix row, mirroring the README's "What's in V1.6" table.
PANELS = {
    'V1.0': _BASE_ROWS + (_SENDLOOP_ROW, _DIRECTJUMP_ROW, _MIDIARP_ROW,
                          _RELOADCONFIRM_ROW, _LFOLLENGTH_ROW),
    'V1.1': _BASE_ROWS + (_SENDLOOP_ROW, _DIRECTJUMP_ROW, _MIDIARP_ROW,
                          _RELOADCONFIRM_ROW, _LFOLLENGTH_ROW,
                          _GROUPSEP_ROW, _UILEDS_ROW, _SAMPFIX_ROW),
    'V1.2': _BASE_ROWS + (_DIRECTJUMP_ROW, _MIDIARP_ROW, _RELOADCONFIRM_ROW,
                          _LFOLLENGTH_ROW, _GROUPSEP_ROW, _UILEDS_ROW,
                          _SAMPFIX_ROW),
    'V1.3': _BASE_ROWS + (_SYSMETER_ROW, _DIRECTJUMP_ROW, _MIDIARP_ROW,
                          _RELOADCONFIRM_ROW, _LFOLLENGTH_ROW,
                          _GROUPSEP_ROW, _UILEDS_ROW, _SAMPFIX_ROW),
    'V1.4': _V14_ROWS,
    'V1.5': _V14_ROWS + (_LFOWAVES_ROW,),
    'V1.6': _V14_ROWS + (_LFOWAVES_ROW, _SWITCHFIX_ROW),
}
# The "Added in this release" block (owner website directive 2026-12-30:
# a small block on top of the release features list identifying the newly
# added features of a new release at a glance). Per-build; always emitted
# for every builds entry (empty for older builds -- stable schema).
ADDED = {
    'V1.5': ('lfowaves — seven new LFO waveforms (STEP, PULS, NOIS, TRAP, '
             'WTB1–3) with waveform-derived glyphs and three swappable '
             'wavetables',),
    'V1.6': ('switchfix — parameters stay on screen when switching from a '
             'sample machine to a native one (no page round trip needed)',),
}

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
            continue  # a committed + staged release outside the dropdown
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
                       'features': features,
                       'added': list(ADDED.get(build_id, ()))})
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