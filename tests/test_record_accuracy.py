"""Record-accuracy gates for the delivery records.

Round 1 (the V1.5 delivery record, final-review fix pass) -- three
public-surface claims the whole-branch review caught contradicting the
repo's own evidence:

1. the design doc's headline bullet and the README's V1.5 one-liner said
   "byte-identical" to the upstream hardware-passed blob without disclosing
   the record's two documented deltas -- the 168 B sanctioned parameter-table
   fill bakes and the one-byte getShortName replay adaptation (the bound
   immediate at blob offset 0xA7F, retargeted to the R028 parent's widened
   #368); the manifest + protocol carry the detail, the one-liners must not
   overclaim without the footnote;
2. the conversion record claimed the pre-bake fill placeholders were "non-zero
   self-pointers" while SOURCE.json's own ``fills_prebake_hex`` records all
   six ranges as zero (the reviewer checked the pinned upstream blob directly);
   the ruling's conclusion (unconditional bake, no zero-assert) stands, the
   stated basis does not -- the record must match its own evidence;
3. the manifest still carried the superseded "7 x 8 B" fill-size figure; the
   record's semantics are 4*count bytes per fill (28 B at count=7).

Round 2 (the V1.6 final whole-branch review): the stage/loader/test prose
must not describe the SUPERSEDED prune / mark+prune switchfix mechanism as
the shipped one -- the shipped 2-click blob carries no prune and no mark
(pinned by test_v16_stage.py's absence assertion on 4eb94011da00); the
operator-facing --v1.6 --help included (functional test, the help strings
are split across literals); and the vtable-reload design doc -- which
describes the intermediate trial-v2 mechanism -- must carry its
supersession marker.
"""
import json
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'port/mods/specs_v15/SOURCE.json'
CONVERT = ROOT / 'port/mods/src/lfowaves/convert_lfowaves.py'
MANIFEST = ROOT / 'releases/v1.5.json'
README = ROOT / 'README.md'
DESIGN = ROOT / 'docs/superpowers/specs/2026-12-30-v1.5-lfowaves-design.md'


def test_readme_and_design_carry_the_byte_identity_footnote():
    # The latest-release-only README rule: the footnote must ride in the
    # CURRENT "What's in V<latest>" section -- the heading changes every
    # release, so anchor on the last one, not a fixed version.
    readme = README.read_text()
    readme_section = re.split(r"(?m)^## What's in V", readme)[-1]
    # The public one-liner must disclose the getShortName adaptation.
    assert 'getShortName' in readme_section
    # The design's headline byte-identity claim must carry its qualifier
    # within the same bullet (the footnote, not a stray mention elsewhere).
    design = DESIGN.read_text()
    claim = 'byte-identical to the upstream hardware-passed blob'
    pos = design.index(claim)
    assert 'getShortName' in design[pos:pos + 500]


def test_prebake_claim_matches_the_recorded_bytes():
    source = json.loads(SOURCE.read_text())
    pre = source['conversion']['fills_prebake_hex']
    assert len(pre) == 6
    assert all(set(v) == {'0'} for v in pre.values()), pre
    # The conversion record must not contradict its own recorded bytes.
    for site in (source['conversion']['fill_semantics'], CONVERT.read_text()):
        assert 'non-zero' not in site, site[:200]


def test_manifest_fill_size_matches_the_record():
    manifest = json.loads(MANIFEST.read_text())
    text = manifest['changes'][0]
    assert '7 x 8 B' not in text
    assert '28 B' in text


# Round 2 (the V1.6 final whole-branch review): the shipped switchfix is the
# 2-click snapshot-wait-reload variant -- the blob carries no prune and no
# mark (test_v16_stage.py pins the absence of the prune call's encoding).
# The prose in the stage, its loader and the two test files must not describe
# the superseded prune / mark+prune mechanism as the shipped one.
SWITCHFIX_STALE_PROSE = {
    'port/mods/build_dn2_v1_mods.py': [
        'replays the stock page-list prune before the refresh',
    ],
    'port/mods/specs_v16.py': [
        'change path replays the stock page-list prune at switch time',
    ],
    'tests/test_v16_specs.py': [
        "runs the mark+prune AFTER the graft's refresh+notify",
    ],
    'tests/test_v16_stage.py': [
        'the deferred mark+prune completion',
    ],
}

SWITCHFIX_SHIPPED_PROSE = {
    'port/mods/build_dn2_v1_mods.py': 'snapshots the current page-view entry',
    'port/mods/specs_v16.py': 'stock vtable[6] call',
    'tests/test_v16_specs.py': 'vtable[6] reload',
    'tests/test_v16_stage.py': 'the deferred vtable[6] reload',
}

VTABLE_RELOAD_DESIGN = (ROOT / 'docs/superpowers/specs/'
                        '2027-01-01-v1.6-vtable-reload-design.md')


def test_no_prose_describes_the_superseded_prune_mechanism():
    for rel, phrases in SWITCHFIX_STALE_PROSE.items():
        text = ' '.join((ROOT / rel).read_text().split())
        for phrase in phrases:
            assert phrase not in text, (
                f'{rel} still describes the shipped fix as {phrase!r} -- '
                'the 2-click blob carries no prune')


def test_prose_describes_the_two_click_mechanism():
    for rel, phrase in SWITCHFIX_SHIPPED_PROSE.items():
        text = ' '.join((ROOT / rel).read_text().split())
        assert phrase in text, (
            f'{rel} does not describe the 2-click mechanism '
            f'({phrase!r} missing)')


def test_stage_help_describes_the_two_click_mechanism():
    """The --v1.6 --help is the operator-facing surface (the owner runs the
    stage directly); it must not misdescribe the fix. Functional, not
    source-grep: the help strings are split across string literals."""
    completed = subprocess.run(
        [sys.executable, '-B',
         str(ROOT / 'port/mods/build_dn2_v1_mods.py'), '--help'],
        capture_output=True, text=True, cwd=ROOT)
    assert completed.returncode == 0, completed.stderr
    assert 'prune' not in completed.stdout.lower(), completed.stdout
    assert 'snapshot' in completed.stdout.lower()
    assert 'menu has left' in completed.stdout.lower()


def test_vtable_reload_design_carries_its_supersession_marker():
    """That design doc describes the intermediate trial-v2 mechanism (prune
    + direct vtable[6]), superseded by the 2-click variant before the final
    flash; a specs/ reader must not take it for the current mechanism."""
    text = VTABLE_RELOAD_DESIGN.read_text()
    assert 'SUPERSEDED' in text
    assert '46e050a' in text