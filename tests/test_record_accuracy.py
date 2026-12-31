"""Record-accuracy gates for the V1.5 delivery record (final-review fix pass).

Three public-surface claims the whole-branch review caught contradicting the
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
"""
import json
import pathlib
import re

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