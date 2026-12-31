#!/usr/bin/env python3
"""Build the switchfix mod: hand-asmed hook in, spec JSON out.

Assembles ``switchfix.s`` (the V1.6 sample->native machine-switch display
fix hook) with the repo-pinned m68k binutils, links it at the free 64 K
chunk slot ``0x467F0000``, verifies the result hard, retargets the
machine setter's change-path call, and writes the stage spec
``port/mods/specs_v16/switchfix.json`` plus its ``SOURCE.json`` pin.

The stock is the R028 stage parent's expanded projection -- the working
image the stage applies to (sha pinned below). The parent's machine
setter (FUN_4004CC08) enters the R028 sampler_machine_persist graft at
0x4004CC9A (jsr 0x47ACFD68); the spec replaces that jsr's target with
the hook, which on a sample->native switch (old>=5, new<5) marks the
stale current page-list entry removable (entry+0x30 := 1) and runs the
stock prune FUN_4011DA00(0x44670630) -- the page round-trip recovery
replayed at switch time -- then tail-jumps to the graft, which runs the
stock change path (refresh + notify) unchanged. (The design doc's
0x4004CCA6 site is dead code on the parent -- the graft consumes cc9a's
return address and never falls through -- and its bsr encoding is out
of range; Task 1 Ruling 3.)

The checks, in the order they run:

1. the stock section's sha256 matches the pin below, the edit site's
   stock bytes re-read from it match, and the three p-lock-fix defer
   tails match (the parent's stock tail bytes ARE the post-plockfix
   values: plockfix reverts sampfix's redirect back to stock);
2. the five p-lock-fix pins' post-plockfix values are SOURCED, not
   typed: the three tails from plockfix.json's edits' ``new``
   (cross-checked against the parent), the trampoline and the Fix B
   site from plockfix.json's guards, cross-checked against
   sampfix.json's edits' ``new`` -- both specs sha-pinned through their
   SOURCE.json;
3. the link's entry point is the chunk VA, the link has no ``.bss``
   (the chunk loader does not zero it), and the blob is non-empty and
   at most 4096 B;
4. no FPU instruction anywhere in the blob;
5. the blob disassembles to the same (byte-length, mnemonic) sequence
   under BOTH objdump decoders -- the repo-pinned ``.toolchain`` 2.43.1
   and the PATH one (the standing two-decoder lesson) -- with full
   contiguous coverage under the ``m68k:cfv4e`` machine model; the
   first instruction is the hook's first (``cmpil``, the condition
   test -- the plan's ``moveq`` expected the pre-ruling hook shape);
6. the edit replaces exactly as long as the stock it replaces (apply's
   rule).

``--check`` rebuilds and compares against the spec already on disk
instead of writing; the stage tests run that to keep the committed
spec honest.

Run: ``python3 -I build.py`` (repo root is found from this file's
location).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]                    # port/mods/src/switchfix -> the repo root

BASE = 0x467F0000                         # the free 64 K chunk slot switchfix takes
STOCK = Path('/Users/nikov/IA/build/r028-p2/expanded/main-os.bin')   # the stage's parent image
STOCK_BASE = 0x40000400
STOCK_LENGTH = 3841984
STOCK_SHA256 = 'a91fcb8d4e501ebb0897c3d914c9cd2c7aa4fc54785fe5d02026db4f22ea33d8'
SPECS_DIR = REPO / 'port' / 'mods' / 'specs_v16'
BIN = REPO / '.toolchain' / 'bin'
ASM = HERE / 'switchfix.s'
HOOK = 'switchfix_hook'

# The edit site: the machine setter FUN_4004CC08's change path enters the
# R028 sampler_machine_persist graft here (Task 1 Ruling 3 -- the design's
# 0x4004CCA6 site is dead code on the parent). (va, stock hex, what).
SITE = (0x4004CC9A, '4eb947acfd68',
        "switchfix: machine-setter change path (0x4004CC9A) jsr 0x47ACFD68 "
        "(R028 sampler_machine_persist graft) -> jsr switchfix_hook "
        "(0x467F0000) -- on a sample->native switch (old>=5, new<5) mark "
        "the stale current page-list entry removable (entry+0x30:=1) and "
        "run the stock prune FUN_4011DA00(0x44670630), the page round-trip "
        "recovery replayed at switch time, then tail-jmp to the graft, "
        "which runs the stock change path (refresh + notify) unchanged; "
        "every guard mismatch and every other switch direction falls "
        "straight through to the graft")

# The p-lock-fix non-regression pins, in plockfix.json's own order. The
# tails' post-plockfix value equals the parent's stock bytes (plockfix
# reverts sampfix's redirect to stock); the trampoline and the Fix B site
# are post-sampfix values the parent does not carry -- verify_stock
# sources them from the sha-pinned plockfix/sampfix specs, never types
# them (Task 1 Ruling 4).
TAIL_VAS = (0x4006500C, 0x400650A8, 0x40065160)
TRAMPOLINE_VA = 0x4028DAC0
FIXB_VA = 0x4005E846


def refuse(msg: str) -> None:
    print(f'REFUSE: {msg}', file=sys.stderr)
    raise SystemExit(2)


def _pinned_spec(dir_: Path, name: str) -> dict:
    """Load a landed spec through its SOURCE.json sha256 pin."""
    source = dir_ / 'SOURCE.json'
    if not source.exists():
        refuse(f'no SOURCE.json beside {name} in {dir_}')
    pins = json.loads(source.read_text())['files']
    if name not in pins:
        refuse(f'{name} has no pin in {source}')
    data = (dir_ / name).read_bytes()
    actual = hashlib.sha256(data).hexdigest()
    expected = pins[name]['sha256']
    if actual != expected:
        refuse(f'{name} does not match its SOURCE.json pin: '
               f'expected {expected}, got {actual}')
    return json.loads(data)


def verify_stock() -> tuple[bytes, list[dict]]:
    """The stage parent's expanded projection, sha-pinned, with the edit
    site and every p-lock-fix pin byte re-checked; -> (parent image, the
    spec's guard table). The tails' post-plockfix value is cross-checked
    against the parent (plockfix reverts sampfix's redirect to stock);
    the trampoline/Fix B pins are sourced from plockfix.json's guards,
    cross-checked against sampfix.json's edits -- both specs verified
    through their SOURCE.json pins."""
    if not STOCK.exists():
        refuse(f'stock section not found: {STOCK}')
    data = STOCK.read_bytes()
    if len(data) != STOCK_LENGTH:
        refuse(f'stock section is {len(data)} B, expected {STOCK_LENGTH}')
    sha = hashlib.sha256(data).hexdigest()
    if sha != STOCK_SHA256:
        refuse(f'stock section sha256 {sha} != pinned {STOCK_SHA256}')

    def parent(va: int, n: int) -> bytes:
        off = va - STOCK_BASE
        if off < 0 or off + n > len(data):
            refuse(f'0x{va:08X} is outside the parent image')
        return data[off:off + n]

    # The edit site: the parent's live graft jsr (base-drift detection).
    site_va, site_stock, _ = SITE
    want = bytes.fromhex(site_stock)
    got = parent(site_va, len(want))
    if got != want:
        refuse(f'site 0x{site_va:08X}: want {site_stock}, got {got.hex()}')

    plockfix = _pinned_spec(REPO / 'port' / 'mods' / 'specs_v14', 'plockfix.json')
    sampfix = _pinned_spec(REPO / 'port' / 'mods' / 'specs_v11', 'sampfix.json')
    p_guards = {g['va']: g['bytes'] for g in plockfix['guards']}
    p_edits = {e['va']: e for e in plockfix['edits']}
    s_edits = {e['va']: e for e in sampfix['edits']}

    guards = [{'va': site_va, 'bytes': site_stock}]
    # The three defer tails: the parent's stock bytes must equal plockfix's
    # `new` (the revert-to-stock plockfix performs); that value is what we
    # pin, so a drifted tail can never become a pinned spec.
    for va in TAIL_VAS:
        e = p_edits.get(va)
        if e is None:
            refuse(f'plockfix.json has no edit at tail 0x{va:08X}')
        p_stock = parent(va, len(bytes.fromhex(e['new'])))
        if p_stock.hex() != e['new']:
            refuse(f'tail 0x{va:08X}: parent {p_stock.hex()} != '
                   f'plockfix new {e["new"]}')
        guards.append({'va': va, 'bytes': e['new']})
    # The trampoline + the Fix B site: post-sampfix values the parent does
    # not carry (parent: 12x00 / 47a9cb8c). plockfix's guards pin them;
    # sampfix's edits' `new` is the independent second source.
    for va in (TRAMPOLINE_VA, FIXB_VA):
        if va not in p_guards:
            refuse(f'plockfix.json has no guard at 0x{va:08X}')
        if va not in s_edits:
            refuse(f'sampfix.json has no edit at 0x{va:08X}')
        if s_edits[va]['new'] != p_guards[va]:
            refuse(f'0x{va:08X}: plockfix guard {p_guards[va]} != '
                   f'sampfix new {s_edits[va]["new"]}')
        guards.append({'va': va, 'bytes': p_guards[va]})
    return data, guards


def disasm_sequence(objdump: str, blob: bytes) -> tuple[list[tuple[int, str]], int]:
    """Linear-disassemble the blob; -> ([(byte_len, mnemonic)] per line,
    bytes covered).

    The machine model is ``m68k:cfv4e`` (the model both decoders and the
    digikit core agree on for the V4e instructions the hook uses). The
    decoders are compared on (length, mnemonic) only -- operand formatting
    differs between binutils versions, the instruction stream must not.

    Coverage: the whole blob must disassemble contiguously (no gaps, no
    skips -- 0x0000 is an illegal m68k instruction and the hand-asmed
    hook never emits it as code).
    """
    with tempfile.TemporaryDirectory(prefix='switchfix_') as tmp:
        f = Path(tmp) / 'blob.bin'
        f.write_bytes(blob)
        r = subprocess.run([objdump, '-D', '-b', 'binary', '-m', 'm68k:cfv4e',
                            f'--adjust-vma={BASE:#x}', str(f)],
                           capture_output=True, text=True, errors='replace')
    if r.returncode:
        refuse(f'{objdump} failed: {r.stderr.strip()[:400]}')
    # Tab-anchored: objdump separates the address, the hex-byte column and
    # the mnemonic with tabs, and neither column contains one -- so a
    # mnemonic made of hex letters ("cmpil" contains no tab, but e.g.
    # "addal" could be misread) can never be eaten as address bytes.
    line_re = re.compile(r'^([0-9a-f]+):\t([0-9a-f ]+)\t(\S+)')
    out, expected = [], BASE
    for ln in r.stdout.splitlines():
        m = line_re.match(ln)
        if not m:
            continue
        addr = int(m.group(1), 16)
        hexdigits = m.group(2).replace(' ', '')
        if len(hexdigits) % 2:
            refuse(f'{objdump}: odd byte column at 0x{addr:08X}: {ln.strip()}')
        nb = len(hexdigits) // 2
        if addr != expected:
            refuse(f'{objdump}: disassembly gap at 0x{addr:08X} '
                   f'(expected 0x{expected:08X})')
        out.append((nb, m.group(3).lower()))
        expected += nb
    return out, expected - BASE


def assemble() -> bytes:
    """Assemble + link switchfix.s at BASE; -> the .text blob."""
    if not ASM.exists():
        refuse(f'hook source not found: {ASM}')
    with tempfile.TemporaryDirectory(prefix='switchfix_') as tmp:
        t = Path(tmp)
        obj, elf, blobp = t / 'switchfix.o', t / 'switchfix.elf', t / 'switchfix.bin'
        r = subprocess.run([str(BIN / 'm68k-linux-gnu-as'), '-mcpu=5475',
                            str(ASM), '-o', str(obj)],
                           capture_output=True, text=True, errors='replace')
        if r.returncode:
            refuse(f'as failed: {r.stderr.strip()[:400]}')
        r = subprocess.run([str(BIN / 'm68k-linux-gnu-ld'), f'-Ttext={BASE:#x}',
                            '-e', HOOK, '-s', '-o', str(elf), str(obj)],
                           capture_output=True, text=True, errors='replace')
        if r.returncode:
            refuse(f'ld failed (is {HOOK} defined?): {r.stderr.strip()[:400]}')
        # The entry point is the hook's VA (the plan's `nm` route showed no
        # symbols on this link; readelf -h is authoritative).
        r = subprocess.run([str(BIN / 'm68k-linux-gnu-readelf'), '-h', str(elf)],
                           capture_output=True, text=True, errors='replace')
        if r.returncode:
            refuse(f'readelf -h failed: {r.stderr.strip()[:400]}')
        m = re.search(r'Entry point address:\s+(0x[0-9a-f]+)', r.stdout)
        if not m or int(m.group(1), 16) != BASE:
            refuse(f'link entry point is not {BASE:#x}: '
                   f'{m.group(1) if m else "not found"}')
        r = subprocess.run([str(BIN / 'm68k-linux-gnu-readelf'), '-S', str(elf)],
                           capture_output=True, text=True, errors='replace')
        if r.returncode:
            refuse(f'readelf -S failed: {r.stderr.strip()[:400]}')
        for ln in r.stdout.splitlines():
            if '.bss' in ln:
                refuse(f'the link has a .bss section: {ln.strip()} -- the chunk '
                       'loader does not zero it; the hook must stay pure code')
        r = subprocess.run([str(BIN / 'm68k-linux-gnu-objcopy'), '-O', 'binary',
                            '-j', '.text', str(elf), str(blobp)],
                           capture_output=True, text=True, errors='replace')
        if r.returncode:
            refuse(f'objcopy failed: {r.stderr.strip()[:400]}')
        blob = blobp.read_bytes()
    if not blob:
        refuse('the blob is empty')
    if len(blob) > 4096:
        refuse(f'the blob is {len(blob)} B (> 4096 B chunk limit)')
    return blob


def check_blob(blob: bytes) -> list[tuple[int, str]]:
    """Two-decoder round-trip + FPU ban; -> the shared instruction
    sequence."""
    toolchain_objdump = BIN / 'm68k-linux-gnu-objdump'
    path_objdump = 'm68k-linux-gnu-objdump'          # whatever PATH gives
    if not toolchain_objdump.exists():
        refuse(f'repo-pinned objdump not found: {toolchain_objdump}')
    if shutil.which(path_objdump) is None:
        refuse(f'no second objdump on PATH ({path_objdump})')
    seq_a, cov_a = disasm_sequence(str(toolchain_objdump), blob)
    seq_b, cov_b = disasm_sequence(path_objdump, blob)
    if seq_a != seq_b:
        for i, (a, b) in enumerate(zip(seq_a, seq_b)):
            if a != b:
                refuse(f'the two objdump decoders disagree at instruction '
                       f'{i}: {a} vs {b}')
        refuse(f'decoders disagree on instruction count: '
               f'{len(seq_a)} vs {len(seq_b)}')
    if cov_a != cov_b:
        refuse(f'decoders disagree on coverage: {cov_a} B vs {cov_b} B')
    if cov_a != len(blob):
        refuse(f'disassembly covers {cov_a} B, the blob is {len(blob)} B')
    if not seq_a or seq_a[0][1] != 'cmpil':
        refuse(f'the blob does not start at {HOOK}: first instruction '
               f'{seq_a[0][1] if seq_a else "<none>"!r}, expected cmpil '
               '(the condition test)')
    fpu = [f'0x{BASE + sum(n for n, _ in seq_a[:i]):08X} {m}'
           for i, (_, m) in enumerate(seq_a) if m.startswith('f')]
    if fpu:
        refuse(f'FPU instructions in the blob (none allowed): {fpu[:8]}')
    return seq_a


def emit_spec(blob: bytes, guards: list[dict]) -> dict:
    site_va, site_stock, what = SITE
    new = '4eb9' + f'{BASE:08x}'
    if len(bytes.fromhex(new)) != len(bytes.fromhex(site_stock)):
        refuse(f'site 0x{site_va:08X}: replacement length '
               f'{len(bytes.fromhex(new))} != stock '
               f'{len(bytes.fromhex(site_stock))}')
    return {
        'os': 'Digitone II 1.11 (R028-pinned)',
        'stock_length': STOCK_LENGTH,
        'code': {'va': BASE, 'blob': blob.hex(), 'labels': {HOOK: BASE}},
        'edits': [{'va': site_va, 'stock': site_stock, 'new': new,
                   'what': what}],
        'guards': guards,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--check', action='store_true',
                    help='rebuild and compare against the spec on disk; '
                         'write nothing')
    args = ap.parse_args()

    _, guards = verify_stock()
    blob = assemble()
    seq = check_blob(blob)
    spec = emit_spec(blob, guards)
    blob_sha = hashlib.sha256(blob).hexdigest()

    if args.check:
        disk_path = SPECS_DIR / 'switchfix.json'
        if not disk_path.exists():
            refuse(f'--check: no spec on disk to compare against: {disk_path}')
        disk = json.loads(disk_path.read_text())
        diffs = [k for k in ('os', 'stock_length', 'code', 'edits', 'guards')
                 if disk.get(k) != spec[k]]
        if diffs:
            refuse(f'--check: rebuilt spec differs from disk in: '
                   f'{", ".join(diffs)}')
        print(f'--check: OK -- rebuild is byte-identical to '
              f'specs_v16/switchfix.json ({len(blob)} B blob, sha256 '
              f'{blob_sha[:16]}…)')
        return

    SPECS_DIR.mkdir(exist_ok=True)
    spec_text = json.dumps(spec, indent=2) + '\n'
    (SPECS_DIR / 'switchfix.json').write_text(spec_text)
    sha = hashlib.sha256(spec_text.encode()).hexdigest()
    source = {
        'origin': 'frankendn2-original',
        'notes': ('V1.6 switchfix spec, generated by '
                  'port/mods/src/switchfix/build.py from the hand-asmed '
                  'switchfix.s hook (m68k-linux-gnu-as -mcpu=5475, linked '
                  'at 0x467F0000). The sample->native machine-switch '
                  'display fix: the machine setter\'s change path '
                  '(0x4004CC9A, the R028 sampler_machine_persist graft '
                  'jsr -- Task 1 Ruling 3: the design doc\'s 0x4004CCA6 '
                  'site is dead code on the parent and its bsr encoding '
                  'is out of range) is retargeted to the hook, which on a '
                  'sample->native switch (old>=5, new<5) marks the stale '
                  'current page-list entry removable and runs the stock '
                  'prune FUN_4011DA00(0x44670630) -- the page round-trip '
                  'recovery replayed at switch time -- then tail-jumps to '
                  'the graft. Guard bytes are sourced, not typed: site + '
                  'the three defer tails verified against the R028 '
                  'expanded projection (the tails\' post-plockfix value '
                  'equals the parent\'s stock bytes -- plockfix reverts '
                  'sampfix\'s redirect to stock); the trampoline + Fix B '
                  'pins read from plockfix.json\'s guards (sha-pinned in '
                  'specs_v14/SOURCE.json), cross-checked against '
                  'sampfix.json\'s edits (sha-pinned in '
                  'specs_v11/SOURCE.json). Page-list parent anchor '
                  '0x44670630 verified identical on the r028/v14/v15 '
                  'twins (~/IA/build/v16-debug/probe_parent.py, '
                  '2026-12-31); the mark+prune mechanism proven in the '
                  'emulator (probe_fix.py, 2026-12-31).'),
        'files': {
            'switchfix.json': {
                'sha256': sha,
                'blob_sha256': blob_sha,
                'source': ('switchfix.s (hand-asmed m68k, one global '
                           f'{HOOK}) assembled with .toolchain/bin/'
                           'm68k-linux-gnu-as -mcpu=5475, linked '
                           '-Ttext=0x467F0000 -e switchfix_hook; blob '
                           f'{len(blob)} B, dual-decoder round-trip '
                           'verified (.toolchain 2.43.1 + PATH '
                           'm68k-linux-gnu-objdump, m68k:cfv4e, '
                           'contiguous coverage, no FPU, no .bss, entry '
                           '== 0x467F0000); the edit retargets the '
                           'parent\'s live graft jsr (4eb947acfd68) to '
                           'the hook (4eb9467f0000); guards: site + tails '
                           'vs the parent (a91fcb8d…), trampoline/Fix B '
                           'from plockfix.json guards x sampfix.json '
                           'edits (three-way agreement)'),
            },
        },
    }
    (SPECS_DIR / 'SOURCE.json').write_text(json.dumps(source, indent=2) + '\n')

    print(f'spec written: {SPECS_DIR / "switchfix.json"}')
    print(f'  blob: {len(blob)} B at 0x{BASE:08X} (sha256 {blob_sha[:16]}…)')
    print(f'  instructions: {len(seq)} (both decoders agree)')
    e = spec['edits'][0]
    print(f'  edit: 0x{e["va"]:08X} {e["stock"]} -> {e["new"]} '
          f'(jsr {HOOK} @ 0x{BASE:08X})')
    for g in spec['guards']:
        print(f'  guard: 0x{g["va"]:08X} {g["bytes"]}')


if __name__ == '__main__':
    main()