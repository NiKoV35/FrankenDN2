#!/usr/bin/env python3
"""Deterministic conversion: upstream dnfw ``lfowaves`` -> FrankenDN2 V1.5 spec.

One-shot, committed, re-runnable converter. It reads the pinned upstream
``lfowaves_code.json`` (via ``git show`` against the pinned rev -- the dnfw
checkout is read-only), verifies the official OS and the R028 parent at every
site the spec touches (S1-S5), bakes the six stock parameter-table fills, and
emits ``specs_v15/lfowaves.json`` + ``specs_v15/SOURCE.json``. Same inputs ->
byte-identical outputs; every mismatch refuses (nothing is ever patched
around).

Approach A (owner-approved design, docs/superpowers/specs/2026-12-30-v1.5-lfowaves-design.md):
the hardware-passed upstream blob is placed byte-identical at its assembled
VAs (runtime 0x46780000; NOIS state 0x46740000/8 KiB; TILE 0x46750000/784 B).
The upstream edits() filter is replicated exactly (27 kept / 6 dropped: the
copy stub and the start-up call belong to the platform loader, not the mod);
the six parameter-table fills are baked from the PRISTINE official section-3
image with upstream apply()'s semantics -- 4*count BYTES per fill (count=7
longwords = 28 B), NOT 56 B; the committed placeholders at the six fill
offsets are zero (fills_prebake_hex records all six); the bake overwrites
unconditionally and asserts nothing about placeholder state (2026-12-30
ruling, recorded in the SDD ledger).

One sanctioned site adaptation (S1 finding, ruled 2026-12-31): the R028
parent is NOT stock section 3 -- it widened getShortName's bound immediate
at 0x400372DA (#321 -> #368, part of its name-table relocation + bound
widening). The upstream blob's replay copies the STOCK sequence; placed
unpatched, the hook would silently revert the widening for ids 322..368 on
the hooked path. The conversion pins both sides, retargets that edit's
stock/guard to the parent's bytes, and patches the blob's replay (exactly
once at 0x46780A76) so the hook reproduces the parent's current
instructions -- see adapt_getshortname()/patch_replay() and SOURCE.json.
Apart from the six fill bakes and that one replay byte, the blob is
byte-identical to upstream.

Usage (python3 -I; extracted-firmware artifacts are untrusted data)::

    python3 -I port/mods/src/lfowaves/convert_lfowaves.py \\
        --dnfw /Users/nikov/IA/repos/dnfw \\
        --dn2 /Users/nikov/IA/Digitone_II_OS1.11.syx \\
        --parent /Users/nikov/IA/build/r028-p2 \\
        --out port/mods/specs_v15
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

# --- Pinned upstream provenance (verified 2026-12-30 against the read-only
# checkout ~/IA/repos/dnfw; every read goes through `git show <rev>:<path>`,
# and HEAD must equal the pinned rev or the conversion refuses) -------------
UPSTREAM_REV = '3e0a73f931d70447a13f8d573213a7d2d0f2f012'
UPSTREAM_REPO_HINT = '~/IA/repos/dnfw'
UPSTREAM_FILES = {
    'code': ('src/dnfw/mods/lfowaves_code.json',
             'c907312ec952db27b169bf262145b8a3644221bed828fcbffc651f9743075415'),
    'mod': ('src/dnfw/mods/lfowaves.py',
            '68fde5360b78ee667ae1fd67db8d5f8fe8f9f449042de5c4012c94c330ddde99'),
    'platform': ('src/dnfw/mods/platform_code.json',
                 'b176506115f1e605ef486180e2e62cc879d964ba424cebbff9e1477603dbfdb7'),
}

# --- Filter constants (replicate upstream _own()/edits() @ the pinned rev;
# cross-checked at runtime against platform_code.json by cross_check_platform)
BASE = 0x40000400
STUB = (0x402CF52C, 46)            # the packaged build's copy stub (lfowaves.py)
CALLS_VA, CALLS_LEN = 0x4000053E, 8    # calls_va 1073743166, len(calls_stock)//2
CAVE_VA, CAVE_LEN = 0x4028DA6E, 138    # cave_va 1076419182, cave_cap 138

# --- Fixed inputs (official OS + expected geometry) -------------------------
OFFICIAL_SYX_SHA = '2af43e65e3d8390b41c9f66222620f8cce027d73ed87db00c80b440f628472e0'
OFFICIAL_SYX_BYTES = 2389280
SECTION3_BYTES = 3192192               # official section 3 (MAIN OS) length
SECTION_ID = 3

RUNTIME_VA = 0x46780000                # 1182269440 -- the blob's assembled VA
NOIS_VA, NOIS_BYTES = 0x46740000, 1024 * 8   # NOIS per-LFO state
TILE_VA, TILE_BYTES = 0x46750000, 7 * 112    # rendered glyph tiles
RAM_WINDOW = (NOIS_VA, 0x4678FFFF)     # the whole area the mod claims in RAM

SHORT_NAME = 0x400372DA                # getShortName hook site (displaced 10 B)
SHORT_NAME_DISPLACED = 10
# The getShortName site adaptation (S1 finding, ruled 2026-12-31): the
# official OS and the upstream spec stock carry the #321 bound; the R028
# parent widened it to #368 (name table relocated 0x401F7F94 -> 0x47A58000,
# same 41->70 pattern as its other bound sites). Both sides are pinned;
# anything else at the site refuses.
GETSHORTNAME_OFFICIAL = '202f00080c8000000141'   # official OS == upstream stock
GETSHORTNAME_PARENT = '202f00080c8000000170'     # verified against r028-p2

EXPECTED_KEPT, EXPECTED_DROPPED = 27, 6    # S5: the upstream edit split
EXPECTED_BLOB_BYTES = 2740                 # the complete blob (5480 hex chars)

# Upstream fill semantics (lfowaves.py apply()): each fill writes
# 4*count BYTES from the PRISTINE section-3 image (content is built before
# any edit is applied) into the blob at `offset`. The bake is unconditional:
# the six fill offsets hold ZERO placeholders in the committed upstream blob
# (SOURCE.json's fills_prebake_hex records all six as zero; 2026-12-30 ruling
# -- the "assert currently zero" step of the original plan is dropped, the
# upstream blob's sha pin being the drift guard; main() records the pre-bake
# bytes).
FILL_BYTES_PER = 4

WHAT_TEMPLATE = ('dnfw lfowaves edit @ 0x{va:08x} ({n} B) -- '
                 'placed byte-identical (Approach A)')
WHAT_SITE = (WHAT_TEMPLATE
             + "; stock/guard retargeted to the R028 parent's bound-widened "
               'bytes (cmpi.l #368 vs stock #321) and the blob\'s replay '
               'patched to match (1 B) -- see SOURCE.json')

# R028 relocated the LIVE parameter table: its bootstrap.S copies 122749
# longwords from image 0x4033259c to runtime 0x47a58000, so the stock-VA
# records (accessor base 0x401F7F94) are dead copies on this base. The three
# WAVE count fields must also land on the relocated source records, or the
# selector reads the live table's 6 and the shape list stops at RAND (owner
# hardware report 2026-12-31). Mapping verified against bootstrap.S for all
# three records: relocated = 0x4033259c + (stock - 0x401F7F94).
R028_BOOT_SRC = 0x4033259C
R028_STOCK_TABLE_BASE = 0x401F7F94
TABLE_RECORD_SITES = (0x401F9226, 0x401F947E, 0x401F96D6)
WHAT_RELOCATED = ('R028 relocated-table adaptation @ 0x{va:08x} -- the LIVE '
                  'parameter-table record (R028 bootstrap copies 0x4033259c '
                  '-> 0x47a58000); mirrors the stock-VA WAVE count edit @ '
                  '0x{stock_va:08x} so the live table widens 6 -> 13 shapes '
                  '(owner hardware report 2026-12-31)')

# --- S4 finding (state-init contract), from disassembling the baked blob ----
# (objdump -D -b binary -m m68k:cfv4e --adjust-vma=0x46780000; recorded here
# as a script constant so SOURCE.json carries the evidence without re-running
# the toolchain)
S4_FINDING = (
    'CONTRACT HOLDS -- no stage-side zero-fill extent needed. Evidence '
    '(objdump of the baked 2,740 B blob at 0x46780000): (1) TILE 0x46750000 '
    '(784 B): the glyph path for wave index >= 7 branches inline into the '
    'tile renderer at 0x4678095A (cmpil #7,%d5 / bccs at 0x4678094E); the '
    'renderer writes each 112 B tile (moveal #0x46750000,%a2 + a 28-iteration '
    'store loop movel %d0,%a2@+/@- through the call table at 0x4678055C) '
    'before the UI can read it -- reads always follow writes. (2) NOIS '
    '0x46740000 (8 KiB): the LFO eval routine at 0x46780640 reads the '
    'per-LFO state words at entry but self-corrects garbage -- bounds checks '
    'against the -32/31 step range, clrl %d3 when out of range, and an '
    'immediate clean write-back (movel %d4,%a2@; movel %d3,%a2@(4)) -- so at '
    'worst one wrong noise sample on first use after power-on. (3) The '
    'renderer explicitly clears the two scratch words 0x46741FF8/0x46741FFC '
    '(the last NOIS slot\'s longwords) on every render.')

RAM_AUDIT_FACTS = (
    'The R028 parent\'s runtime claims sit far above the lfowaves RAM window '
    '0x46740000-0x4678FFFF: build-receipt runtime_limit 0x47AD0000; nearest '
    'runtime claim 0x47A5E304 (WERP patch), pool/pool-lock references at '
    '0x47A62xxx-0x47A63xxx; fn_new_map.txt max 0x47A636AC -- all at or above '
    'the 0x47A58000 SCRATCH/WERP reservation region. Verified 2026-12-30 '
    'against /Users/nikov/IA/build/r028-p2/expanded/build-receipt.json; the '
    'live S2 gate scans ram_map.txt + fn_new_map.txt on every run.')


def _git(repo: Path, *args: str) -> bytes:
    r = subprocess.run(['git', '-C', str(repo), *args], capture_output=True)
    if r.returncode != 0:
        raise ValueError(f'git {" ".join(args)} in {repo} failed: '
                         f'{r.stderr.decode(errors="replace").strip()}')
    return r.stdout


def cross_check_platform(plat: dict) -> None:
    """Refuse unless platform_code.json agrees with the embedded filter constants."""
    expect = {
        'os': 'Digitone II 1.11',
        'stock_length': SECTION3_BYTES,
        'calls_va': CALLS_VA,
        'cave_va': CAVE_VA,
        'cave_cap': CAVE_LEN,
    }
    for key, want in expect.items():
        got = plat.get(key)
        if got != want:
            raise ValueError(f'platform drift: {key} = {got!r}, '
                             f'expected {want!r} (embedded filter constants)')
    if len(plat['calls_stock']) // 2 != CALLS_LEN:
        raise ValueError(f'platform drift: len(calls_stock)//2 = '
                         f'{len(plat["calls_stock"]) // 2}, expected {CALLS_LEN}')


def filter_edits(spec: dict) -> tuple[list[dict], list[dict]]:
    """Replicate upstream _own()/edits() for 1.11 (lfowaves.py @ pinned rev).

    Drop any edit whose ``[va-BASE, va-BASE+len(new)//2)`` overlaps the copy
    stub or a loader extent (start-up call, cave) -- those belong to the
    platform loader, not the mod. S5: the split must be exactly 27 kept /
    6 dropped; the dropped records carry the VA and the range that caught it.
    """
    kept: list[dict] = []
    dropped: list[dict] = []
    ranges = (('start-up call', CALLS_VA, CALLS_LEN),
              ('loader cave', CAVE_VA, CAVE_LEN),
              ('copy stub', STUB[0], STUB[1]))
    for e in spec['edits']:
        lo, hi = e['va'] - BASE, e['va'] - BASE + len(e['new']) // 2
        caught = None
        for name, va, length in ranges:
            start, end = va - BASE, va - BASE + length
            if start < hi and lo < end:
                caught = name
                break
        if caught:
            dropped.append({'va': e['va'], 'caught_by': caught,
                            'new_bytes': len(e['new']) // 2})
        else:
            kept.append(e)
    if (len(kept), len(dropped)) != (EXPECTED_KEPT, EXPECTED_DROPPED):
        raise ValueError(f'S5: upstream edit split drifted: {len(kept)} kept / '
                         f'{len(dropped)} dropped, expected {EXPECTED_KEPT} / '
                         f'{EXPECTED_DROPPED}')
    return kept, dropped


def check_edit_sites(kept: list[dict], parent: bytes) -> None:
    """S1: every kept edit's stock bytes equal the R028 parent's at va-BASE."""
    issues = []
    for e in kept:
        off = e['va'] - BASE
        stock = bytes.fromhex(e['stock'])
        if off < 0 or off + len(stock) > len(parent):
            issues.append(f'0x{e["va"]:08x}: {len(stock)} B lie outside the '
                          f'parent image ({len(parent)} B)')
            continue
        have = bytes(parent[off:off + len(stock)])
        if have != stock:
            issues.append(f'0x{e["va"]:08x}: parent has {have.hex()[:24]}, '
                          f'spec stock is {e["stock"][:24]}')
    if issues:
        raise ValueError('S1 edit-site drift -- the R028 parent no longer '
                         'matches the spec:\n  ' + '\n  '.join(issues))


def check_ram_claims(parent_dir: Path) -> None:
    """S2: the parent's RAM/function maps must not claim the lfowaves window."""
    lo, hi = RAM_WINDOW
    for name in ('ram_map.txt', 'fn_new_map.txt'):
        for line in (parent_dir / name).read_text().splitlines():
            for token in line.split():
                try:
                    va = int(token, 16)
                except ValueError:
                    continue
                if lo <= va <= hi:
                    raise ValueError(f'S2: {name} claims 0x{va:08x} inside the '
                                     f'lfowaves RAM window '
                                     f'0x{lo:08x}-0x{hi:08x}')


def check_bake_sites(fills: list[dict], official: bytes, parent: bytes) -> None:
    """S3: at every fill site the official OS and the R028 parent agree.

    The bake writes official bytes into the blob and the stage later guards
    the parent against those same bytes: if official != parent here, the
    baked blob could never pass the stage guard. Refuse; never patch around.
    (Gated in main() before bake_fills -- which keeps its pure
    blob/fills/official signature.)
    """
    issues = []
    for f in fills:
        n = FILL_BYTES_PER * f['count']
        src = f['from_va'] - BASE
        off_b = official[src:src + n]
        off_p = parent[src:src + n]
        if len(off_b) != n or off_b != off_p:
            issues.append(f'0x{f["from_va"]:08x}: official {off_b.hex()[:32]} '
                          f'!= parent {off_p.hex()[:32]} ({n} B)')
    if issues:
        raise ValueError('S3 fill-site drift -- official OS and R028 parent '
                         'disagree where the fills read from:\n  '
                         + '\n  '.join(issues))


def bake_fills(blob: bytes, fills: list[dict], official: bytes) -> bytes:
    """Write the official parameter-table bytes into the blob's fill ranges.

    Upstream apply() semantics: ``blob[offset : offset + 4*count] =
    official[from_va-BASE : from_va-BASE + 4*count]``, sourced from the
    PRISTINE image. Unconditional overwrite -- the six fill offsets hold zero
    placeholders in the committed upstream blob (fills_prebake_hex, all zero;
    2026-12-30 ruling; no zero-assert -- the upstream sha pin is the drift
    guard). S3 gating happens in main() before this call.
    """
    out = bytearray(blob)
    for f in fills:
        n = FILL_BYTES_PER * f['count']
        src = f['from_va'] - BASE
        off, end = f['offset'], f['offset'] + n
        if end > len(out):
            raise ValueError(f'fill @ blob offset {off}: {n} B exceed the '
                             f'{len(out)} B blob')
        if src < 0 or src + n > len(official):
            raise ValueError(f'fill from_va 0x{f["from_va"]:08x}: {n} B lie '
                             'outside the official section-3 image')
        out[off:end] = official[src:src + n]
    return bytes(out)


def adapt_getshortname(kept: list[dict], official: bytes,
                       parent: bytes) -> dict:
    """S1's one sanctioned adaptation (2026-12-31 ruling).

    The R028 parent widened getShortName's bound immediate (#321 -> #368,
    part of its name-table relocation + bound widening); the upstream blob's
    replay copies the STOCK sequence, so placed unpatched the hook would
    silently revert the widening for ids 322..368 on the hooked path. Pin
    the site on both sides (official and upstream stock must be the #321
    sequence; the parent must be the verified #368 sequence -- anything
    else refuses, never adapts blind), then retarget the kept site edit's
    stock to the parent's bytes so S1 verifies all 27 against the parent.
    The replay itself is patched by patch_replay(). Returns the adaptation
    record for SOURCE.json.
    """
    site = next(e for e in kept if e['va'] == SHORT_NAME)
    off = SHORT_NAME - BASE
    official_site = official[off:off + SHORT_NAME_DISPLACED].hex()
    parent_site = parent[off:off + SHORT_NAME_DISPLACED].hex()
    if site['stock'] != GETSHORTNAME_OFFICIAL or official_site != GETSHORTNAME_OFFICIAL:
        raise ValueError('getShortName: upstream spec stock and official OS '
                         f'disagree ({site["stock"]} vs {official_site}); '
                         'expected both ' + GETSHORTNAME_OFFICIAL)
    if parent_site != GETSHORTNAME_PARENT:
        raise ValueError('getShortName: the parent site is neither stock '
                         f'({GETSHORTNAME_OFFICIAL}) nor the verified '
                         f'bound-widened form ({GETSHORTNAME_PARENT}); got '
                         f'{parent_site} -- refusing, never adapting blind')
    site['stock'] = parent_site
    return {'official_site_hex': official_site, 'parent_site_hex': parent_site,
            'upstream_stock_hex': GETSHORTNAME_OFFICIAL}


def patch_replay(baked: bytes, parent_site_hex: str) -> tuple[bytes, int]:
    """Patch the blob's getShortName replay to reproduce the parent's current
    instructions.

    The upstream replay (the stock 10 B + ``4ef9`` + BE(site+10)) must appear
    exactly once; it is replaced in place by the parent-bytes equivalent
    (same 16 B length -- one byte differs: the widened bound immediate).
    Returns (patched blob, replay VA).
    """
    jmp = (SHORT_NAME + SHORT_NAME_DISPLACED).to_bytes(4, 'big')
    upstream_replay = (bytes.fromhex(GETSHORTNAME_OFFICIAL)[:SHORT_NAME_DISPLACED]
                       + bytes.fromhex('4ef9') + jmp)
    parent_replay = (bytes.fromhex(parent_site_hex)[:SHORT_NAME_DISPLACED]
                     + bytes.fromhex('4ef9') + jmp)
    found = baked.find(upstream_replay)
    if found < 0 or baked.find(upstream_replay, found + 1) >= 0:
        raise ValueError('replay patch: the upstream getShortName replay is '
                         'not found exactly once in the baked blob')
    patched = (baked[:found] + parent_replay
               + baked[found + len(upstream_replay):])
    if patched.find(upstream_replay) >= 0:
        raise ValueError('replay patch: the stock replay survives elsewhere '
                         'in the blob')
    return patched, RUNTIME_VA + found


def check_replay(blob: bytes, spec: dict) -> int:
    """Mirror upstream _displaced_copy(): the getShortName replay sequence
    (the site edit's stock -- retargeted to the parent's bytes -- first 10 B
    + ``4ef9`` + BE(0x400372DA+10)) must appear exactly once in the baked
    blob; return its RAM VA (expected 0x46780A76)."""
    stock = bytes.fromhex(
        next(e['stock'] for e in spec['edits'] if e['va'] == SHORT_NAME))
    replay = (stock[:SHORT_NAME_DISPLACED] + bytes.fromhex('4ef9')
              + (SHORT_NAME + SHORT_NAME_DISPLACED).to_bytes(4, 'big'))
    found = blob.find(replay)
    if found < 0 or blob.find(replay, found + 1) >= 0:
        raise ValueError('replay check: getShortName\'s displaced-instruction '
                         'replay is not found exactly once in the baked blob')
    return RUNTIME_VA + found


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description='Convert the pinned upstream dnfw lfowaves spec into '
                    'specs_v15/lfowaves.json + SOURCE.json (step-0 verified).')
    ap.add_argument('--dnfw', required=True, type=Path,
                    help='dnfw checkout (read-only; must be at the pinned rev)')
    ap.add_argument('--dn2', required=True, type=Path,
                    help='official Digitone II OS 1.11 .syx')
    ap.add_argument('--parent', required=True, type=Path,
                    help='R028 parent build dir (expanded/main-os.bin + maps)')
    ap.add_argument('--out', required=True, type=Path,
                    help='output spec dir (e.g. port/mods/specs_v15)')
    args = ap.parse_args(argv)

    # 1. Upstream: HEAD pin, git-show reads, sha pins.
    head = _git(args.dnfw, 'rev-parse', 'HEAD').decode().strip()
    if head != UPSTREAM_REV:
        raise ValueError(f'dnfw checkout HEAD is {head}, expected the pinned '
                         f'{UPSTREAM_REV}')
    upstream = {}
    for key, (path, pin) in UPSTREAM_FILES.items():
        data = _git(args.dnfw, 'show', f'{UPSTREAM_REV}:{path}')
        actual = hashlib.sha256(data).hexdigest()
        if actual != pin:
            raise ValueError(f'{path}: sha256 {actual} != pinned {pin} '
                             f'({UPSTREAM_REV})')
        upstream[key] = data
    # lfowaves.py is pinned for provenance only (source, not JSON).
    code_spec = json.loads(upstream['code'])
    plat = json.loads(upstream['platform'])
    cross_check_platform(plat)
    if code_spec['os'] != 'Digitone II 1.11' or code_spec['stock_length'] != SECTION3_BYTES:
        raise ValueError('upstream code spec is not for Digitone II 1.11 / '
                         f'{SECTION3_BYTES} B: {code_spec["os"]!r} / '
                         f'{code_spec.get("stock_length")!r}')
    if code_spec['runtime_va'] != RUNTIME_VA:
        raise ValueError(f'upstream runtime_va {code_spec["runtime_va"]} != '
                         f'{RUNTIME_VA}')

    # 2. Official OS: sha, container parse, section 3.
    raw = args.dn2.read_bytes()
    if len(raw) != OFFICIAL_SYX_BYTES:
        raise ValueError(f'official .syx is {len(raw)} B, expected '
                         f'{OFFICIAL_SYX_BYTES}')
    syx_sha = hashlib.sha256(raw).hexdigest()
    if syx_sha != OFFICIAL_SYX_SHA:
        raise ValueError(f'official .syx sha256 {syx_sha} != pinned '
                         f'{OFFICIAL_SYX_SHA}')
    dnfw_src = Path(__file__).resolve().parents[3] / 'tools' / 'dnfw' / 'src'
    if str(dnfw_src) not in sys.path:
        sys.path.insert(0, str(dnfw_src))
    from dnfw.firmware.load import load          # vendored, read-only
    official = load(raw).container.find(SECTION_ID).unpack()
    if len(official) != SECTION3_BYTES:
        raise ValueError(f'section 3 unpacked to {len(official)} B, expected '
                         f'{SECTION3_BYTES}')

    # 3. Parent image.
    parent = (args.parent / 'expanded' / 'main-os.bin').read_bytes()
    parent_sha = hashlib.sha256(parent).hexdigest()

    # 4. S5 + S1: the filtered split; adapt the one site the parent widened,
    #    then every kept edit against the parent.
    kept, dropped = filter_edits(code_spec)
    adaptation = adapt_getshortname(kept, official, parent)
    check_edit_sites(kept, parent)

    # 5. S2: no RAM claim inside the mod's window.
    check_ram_claims(args.parent / 'expanded')

    # 6. S3 gate, then the bake (pre-bake fill bytes recorded for
    #    provenance), then patch the getShortName replay to the parent's
    #    bytes (one byte: the widened bound immediate).
    fills = code_spec['fills']
    check_bake_sites(fills, official, parent)
    blob = bytes.fromhex(code_spec['blob'])
    if len(blob) != EXPECTED_BLOB_BYTES:
        raise ValueError(f'upstream blob is {len(blob)} B, expected '
                         f'{EXPECTED_BLOB_BYTES}')
    prebake = {str(f['offset']): blob[f['offset']:f['offset'] + FILL_BYTES_PER * f['count']].hex()
               for f in fills}
    baked = bake_fills(blob, fills, official)
    baked, replay_offset = patch_replay(baked, adaptation['parent_site_hex'])
    baked_sha = hashlib.sha256(baked).hexdigest()

    # 7. Emit the spec + provenance.
    edits_out = []
    for e in kept:
        template = WHAT_SITE if e['va'] == SHORT_NAME else WHAT_TEMPLATE
        edits_out.append({'va': e['va'], 'stock': e['stock'].lower(),
                          'new': e['new'].lower(),
                          'what': template.format(va=e['va'],
                                                   n=len(e['new']) // 2)})
    # 7b. The relocated-table adaptation: the stock-VA record edits are dead
    #    copies on the R028 base (the live table was relocated at boot); emit
    #    matching edits at the relocated source records, parent-checked.
    for e in kept:
        if e['va'] not in TABLE_RECORD_SITES:
            continue
        rva = R028_BOOT_SRC + (e['va'] - R028_STOCK_TABLE_BASE)
        at = rva - BASE
        if parent[at:at + 1].hex() != e['stock'].lower():
            raise ValueError(f'relocated-table adaptation: parent byte at '
                             f'{rva:#x} is not the stock record byte')
        edits_out.append({'va': rva, 'stock': e['stock'].lower(),
                          'new': e['new'].lower(),
                          'what': WHAT_RELOCATED.format(va=rva,
                                                       stock_va=e['va'])})
    guards = [{'va': f['from_va'],
               'bytes': official[f['from_va'] - BASE:
                                 f['from_va'] - BASE + FILL_BYTES_PER * f['count']].hex()}
              for f in fills]
    sn = next(e for e in kept if e['va'] == SHORT_NAME)
    guards.append({'va': SHORT_NAME, 'bytes': sn['stock'].lower()})
    spec = {
        'os': code_spec['os'],
        'stock_length': code_spec['stock_length'],
        'edits': edits_out,
        'guards': guards,
        'state': {'NOIS': {'va': f'0x{NOIS_VA:08x}', 'bytes': NOIS_BYTES},
                  'TILE': {'va': f'0x{TILE_VA:08x}', 'bytes': TILE_BYTES}},
        'fills': fills,
        'code': {'va': RUNTIME_VA, 'blob': baked.hex(),
                 'labels': code_spec['labels']},
    }
    # The patched replay (parent's bytes) must appear exactly once.
    replay_va = check_replay(baked, spec)
    if replay_va != replay_offset:
        raise ValueError(f'replay VA mismatch: the patch placed it at '
                         f'{replay_offset:#x}, the check found {replay_va:#x}')
    args.out.mkdir(parents=True, exist_ok=True)
    spec_bytes = (json.dumps(spec, indent=2) + '\n').encode()
    (args.out / 'lfowaves.json').write_bytes(spec_bytes)
    spec_sha = hashlib.sha256(spec_bytes).hexdigest()
    source = {
        'origin': 'dnfw',
        'dnfw_commit': UPSTREAM_REV,
        'dnfw_repo': UPSTREAM_REPO_HINT,
        'files': {
            'lfowaves.json': {
                'sha256': spec_sha,
                'source': (f'src/dnfw/mods/lfowaves_code.json @ {UPSTREAM_REV} '
                           'via the deterministic conversion '
                           'port/mods/src/lfowaves/convert_lfowaves.py'),
            },
        },
        'notes': ("V1.5 lfowaves spec: dnfw's seven new LFO waveforms (STEP, "
                  'PULS, NOIS, TRAP, WTB1-3) with waveform-derived glyphs and '
                  'three default wavetables, renamed SPH controls STPS/WDTH/'
                  'TYPE/SLOP/POS. Approach A: the hardware-passed upstream '
                  'blob is placed byte-identical at its assembled VAs. The '
                  'conversion replicates upstream edits() filtering (27 kept '
                  '/ 6 dropped) and bakes the six parameter-table fills from '
                  'the pristine official image (4*count B per fill, '
                  'unconditional overwrite). One further site-adaptive byte: '
                  'the getShortName replay\'s bound immediate, retargeted to '
                  'the R028 parent\'s widened #368 (see '
                  'getshortname_adaptation). `what` fields are the '
                  "conversion's addition (upstream carries none); guards "
                  'cover the six fill sites (28 B each) + the getShortName '
                  'site.'),
        'upstream_pins': {path: {'sha256': pin, 'head_verified': head == UPSTREAM_REV}
                          for path, pin in UPSTREAM_FILES.values()},
        'conversion': {
            'script': 'port/mods/src/lfowaves/convert_lfowaves.py',
            'official_os_sha256': syx_sha,
            'parent_expanded_sha256': parent_sha,
            'resolved_blob_sha256': baked_sha,
            'replay_va': f'0x{replay_va:08x}',
            'edit_split': {'kept': len(kept), 'dropped': len(dropped)},
            'dropped_edits': dropped,
            'fill_semantics': ('4*count bytes per fill (28 B, count=7 '
                               'longwords) from the pristine section-3 image '
                               '(upstream apply()); unconditional overwrite -- '
                               'the six fill offsets hold zero placeholders in '
                               'the committed upstream blob (fills_prebake_hex, '
                               'all zero; 2026-12-30 ruling; no zero-assert -- '
                               'the upstream sha pin is the drift guard)'),
            'fills_prebake_hex': prebake,
        },
        'getshortname_adaptation': {
            **adaptation,
            'blob_replay_va': f'0x{replay_offset:08x}',
            'reason': ("the R028 parent (not stock section 3) widened "
                       "getShortName's bound immediate #321 -> #368 as part "
                       "of its name-table relocation (0x401F7F94 -> "
                       "0x47A58000; the same 41->70 pattern appears at "
                       "0x400174DB/0x400365D5). The upstream blob's replay "
                       "copies the stock #321 sequence: placed unpatched, "
                       "the hook would silently revert the widening for ids "
                       "322..368 on the hooked path (names -> default). The "
                       "conversion retargets the site edit's stock/guard to "
                       "the parent's bytes and patches the replay in place "
                       "(1 B, same length) so the hook reproduces the "
                       "parent's current instructions -- upstream's own "
                       "docstring sanctions editing the replayed copy for "
                       "bound-widening mods; same site-adaptive category as "
                       "the fill bakes (design §2). The hook dispatch "
                       "{81,91,101,327} -> label path is bound-agnostic; "
                       "the blob's only absolute stock reference is the "
                       "replay jmp 0x400372E4 (valid on the parent)."),
        },
        'relocated_table_adaptation': {
            'reason': ("R028 relocated the LIVE parameter table: its "
                       "bootstrap.S copies 122749 longwords from image "
                       "0x4033259c to runtime 0x47a58000, so the stock-VA "
                       "records (accessor base 0x401F7F94) are dead copies "
                       "on this base. The three WAVE count fields (stock "
                       "06 -> 0d = 13 shapes; records at "
                       "0x401f9226/0x401f947e/0x401f96d6) must also land on "
                       "the relocated source records, or the selector reads "
                       "the live table's 6 and the shape list stops at RAND "
                       "-- the owner's hardware report of 2026-12-31 (glyphs "
                       "rendered, list ended at RAND; the blob's glyph "
                       "renderer was proven live by probe and by the "
                       "owner's shot). Mapping verified against bootstrap.S "
                       "for all three records: relocated = 0x4033259c + "
                       "(stock - 0x401F7F94); the parent byte at each "
                       "relocated site is checked before the edit is emitted. "
                       "Upstream's paramtable.moved guard would have refused "
                       "this parent outright; the S3 fill-site gate cannot "
                       "see a moved table (the dead stock-VA copies match "
                       "byte-for-byte)."),
            'boot_source_va': f'0x{R028_BOOT_SRC:08x}',
            'stock_table_base': f'0x{R028_STOCK_TABLE_BASE:08x}',
            'record_sites': [f'0x{v:08x}' for v in TABLE_RECORD_SITES],
        },
        'verification': {
            'S1_edit_sites': (f'clean -- {len(kept) - 1}/{len(kept) - 1} stock edits\' bytes == '
                              'R028 parent; the getShortName site pinned on both '
                              'sides and retargeted (getshortname_adaptation)'),
            'S2_ram_claims': ('clean -- no ram_map.txt/fn_new_map.txt claim '
                              f'inside 0x{RAM_WINDOW[0]:08x}-0x{RAM_WINDOW[1]:08x}'),
            'S3_fill_sites': ('clean -- official == parent at all '
                              f'{len(fills)} fill sites '
                              f'({FILL_BYTES_PER}*count B each)'),
            'S4_state_init': S4_FINDING,
            'S5_split': (f'clean -- {len(kept)} kept / {len(dropped)} dropped '
                         '(1 start-up call + 5 copy stub; the cave range '
                         'caught none)'),
            'replay': (f'getShortName replay appears exactly once at '
                       f'0x{replay_va:08x}'),
            'ram_audit_facts': RAM_AUDIT_FACTS,
        },
    }
    (args.out / 'SOURCE.json').write_bytes(
        (json.dumps(source, indent=2) + '\n').encode())

    # 9. Report.
    print(f'upstream: HEAD {head[:12]} == pinned rev; 3/3 sha pins clean')
    print(f'official OS: sha256 {syx_sha[:16]}...; section 3 = {len(official):,} B')
    print(f'parent: expanded/main-os.bin {len(parent):,} B, sha256 {parent_sha[:16]}...')
    print(f'S5/S1: {len(kept)} kept / {len(dropped)} dropped; '
          f'{len(kept) - 1} stock edits == parent')
    for d in dropped:
        print(f'  dropped 0x{d["va"]:08x} ({d["new_bytes"]} B) by {d["caught_by"]}')
    print(f'getShortName site: official {adaptation["official_site_hex"]} / '
          f'parent {adaptation["parent_site_hex"]} -> retargeted; replay '
          f'patched @ 0x{replay_offset:08x}')
    print(f'S2: RAM window 0x{RAM_WINDOW[0]:08x}-0x{RAM_WINDOW[1]:08x} unclaimed')
    print(f'S3: {len(fills)} fill sites official == parent')
    print(f'blob: {len(baked):,} B baked, sha256 {baked_sha}')
    print(f'replay: exactly once at 0x{replay_va:08x}')
    print(f'wrote {args.out / "lfowaves.json"} ({len(spec_bytes):,} B, sha256 {spec_sha[:16]}...)')
    print(f'wrote {args.out / "SOURCE.json"}')
    return 0


if __name__ == '__main__':
    sys.exit(main())