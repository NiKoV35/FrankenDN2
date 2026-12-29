#!/usr/bin/env python3
"""Build the sysmeter mod: C source in, spec JSON out.

Compiles ``meter.c`` through the vendored ``dnfw.patch.cbuild``
(``m68k-linux-gnu-gcc -mcpu=5475 -Os ...``) linked at the free 64 K chunk slot
``0x467A0000``, verifies the result hard, and writes the stage spec
``port/mods/specs_v13/sysmeter.json`` plus its ``SOURCE.json`` pin.

The stock is the R028 stage parent's expanded projection -- the working image
the stage applies to (sha pinned below). The parent already carries the
dn2-wishes CPU-accounting hooks re-anchored to 1.11 (verified against it,
2026-12-29), so the spec has three sites -- the poll (chained through the
baseline's redraw wrapper), the screen draw and the UI queue's receive -- and
the meter reads the baseline's counters instead of installing its own; the
guards pin the three baseline accounting sites, so a parent without them
refuses.

The checks, in the order they run:

1. the stock section's sha256 matches the pin below, and every site's stock
   bytes and every guard's bytes re-read from it match the table exactly (the
   stage's apply refuses on any mismatch anyway; refusing here means a wrong
   table never becomes a pinned spec);
2. the link has no ``.bss`` (the chunk loader does not zero it -- all state
   lives in ``mtr_state`` in ``.data``, whose zeros the copier restores every
   boot);
3. ``mtr_state``'s 256 bytes are zero in the image;
4. no libgcc helper symbols and no FPU instruction anywhere in the blob;
5. the blob disassembles to the same (byte-length, mnemonic) sequence under
   BOTH objdump decoders -- the repo-pinned ``.toolchain`` 2.43.1 and the PATH
   one (the standing two-decoder lesson) -- with full contiguous coverage of
   the text region, under the ``m68k:cfv4e`` machine model (gcc emits V4e-only
   mov3q/mvzb that a plain m68040 model cannot decode); objdump skips the
   zero-filled ``.data`` with ``...``, and the two decoders must still agree on
   everything they both printed;
6. every edit replaces exactly as long as the stock it replaces (apply's rule).

``--check`` rebuilds and compares against the spec already on disk instead of
writing; the stage tests run that to keep the committed spec honest.

Run: ``python3 -I build.py`` (repo root is found from this file's location).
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
REPO = HERE.parents[3]                    # port/mods/src/sysmeter -> the repo root
sys.path.insert(0, str(REPO / 'port' / 'tools' / 'dnfw' / 'src'))
from dnfw.patch import cbuild  # noqa: E402

BASE = 0x467A0000                         # the free 64 K chunk slot (V1.2 uses 0x4679/0x467B/0x467D/0x467E)
STOCK = Path('/Users/nikov/IA/build/r028-p2/expanded/main-os.bin')   # the stage's parent image
STOCK_BASE = 0x40000400
STOCK_LENGTH = 3841984
STOCK_SHA256 = 'a91fcb8d4e501ebb0897c3d914c9cd2c7aa4fc54785fe5d02026db4f22ea33d8'
SPECS_DIR = REPO / 'port' / 'mods' / 'specs_v13'

# The three hook sites, in stage order: (va, stock hex, hook symbol, what).
# Each stock instruction is a 6-byte jsr; each replacement is a jsr to the
# hook -- the entry mechanism dn2-wishes' own patcher uses (coldfire.py:
# 4eb9+long(sym)). The POLL site's stock jsr is the baseline's redraw-request
# wrapper (0x47A53F2C), which the poll hook chains through; the other two are
# stock calls the parent leaves free.
SITES = (
    (0x4002E464, '4eb947a53f2c', 'mtr_poll_hook',
     "UI redraw test: meter poll, then the baseline's redraw wrapper"),
    (0x4002E4CA, '4eb94011d32a', 'mtr_screen_hook',
     'screen draw: stock draw, then meter box onto the canvas'),
    (0x4002F17E, '4eb940001928', 'mtr_pop_hook',
     'UI queue receive: meter key policy, then stock receive'),
)

# The guards: stock bytes that must be intact around the sites and at every
# address the meter depends on (the stage refuses on any mismatch). Verified
# against the R028 expanded projection, 2026-12-29.
GUARDS = (
    # the baseline's own CPU accounting -- the counters cpu_window reads
    (0x40000438, '4eb9402cf584'),                  # context switch: the switch hook's jsr
    (0x40025E36, '4e56ff1448d73fff'),              # ISR prologue (linkw + movem save)
    (0x40025E3E, '4eb9402cf52c'),                  # ISR-entry stamp: t_in's jsr
    (0x40027B82, '4eb9402cf540'),                  # ISR exit: FRAMES tick + accounting's jsr
    (0x40027BBE, '4cee3fffff144e5e4e73'),          # the ISR's only rte
    (0x400CF0E2, '60fe'),                          # idle spin (bra self): IDLE_PC
    (0x400CF0EA, '4eb94002e8d0'),                  # idle loop's jsr
    # the heap the RAM row walks
    (0x40001608, '2f0a2f02246f000c'),              # LOCK prologue
    (0x4000172A, '2f0a2f02246f000c'),              # UNLOCK prologue
    (0x4011FE6A, '4879445e1e404eb940001608'),      # allocator locks the heap mutex
    (0x4029EBAC, '00000015'),                      # HEAP_CB +0x10: top order (21)
    (0x4029EBB0, '00200000'),                      # HEAP_CB +0x14: heap size, 16 B units
    # the stock calls the spec's sites replace or chain through
    (0x4002E4C6, '2f0b2f0a'),                      # SCREEN pushes
    (0x4002F184, '588f72292440'),                  # UI_POP tail
    (0x4011D32A, '4fefffdc48d73c1c'),              # SCREEN_DRAW prologue (lea + movem)
    (0x40001928, '4feffff448d70c04'),              # UI_POP prologue (lea + movem)
    (0x4011D2FE, '7001206f000411400020'),          # SET_DIRTY prologue
)

HOOKS = tuple(sym for _, _, sym, _ in SITES)
DIAG = ('mtr_state', 'mtr_on', 'eat_lo', 'eat_hi', 'mtr_voice_at', 'mtr_voice_down',
        'mtr_opens', 'mtr_no_offs', 'mtr_page_offs', 'mtr_dropped')

LINKER_SYMBOLS = frozenset({'__image_end', '__bss_start', '__bss_end'})


def refuse(msg: str) -> None:
    print(f'REFUSE: {msg}', file=sys.stderr)
    raise SystemExit(2)


def verify_stock() -> bytes:
    """The stage parent's expanded projection, sha-pinned, with every
    site/guard byte re-checked."""
    if not STOCK.exists():
        refuse(f'stock section not found: {STOCK}')
    data = STOCK.read_bytes()
    if len(data) != STOCK_LENGTH:
        refuse(f'stock section is {len(data)} B, expected {STOCK_LENGTH}')
    sha = hashlib.sha256(data).hexdigest()
    if sha != STOCK_SHA256:
        refuse(f'stock section sha256 {sha} != pinned {STOCK_SHA256}')
    bad = []
    for va, hx in [(v, s) for v, s, _, _ in SITES] + list(GUARDS):
        want = bytes.fromhex(hx)
        off = va - STOCK_BASE
        got = data[off:off + len(want)]
        if got != want:
            bad.append(f'0x{va:08X}: want {hx}, got {got.hex()}')
    if bad:
        refuse('stock bytes do not match the spec table:\n  ' + '\n  '.join(bad))
    return data


def disasm_sequence(objdump: str, blob: bytes, text_size: int) -> tuple[list[tuple[int, str]], int]:
    """Linear-disassemble the blob; -> ([(byte_len, kind)] per line, bytes covered).

    The machine model is ``m68k:cfv4e``: gcc -mcpu=5475 emits V4e-only
    instructions (``mov3q``, ``mvzb`` -- both real on the MCF5445x and both
    implemented by digikit's core) that a plain m68040 model prints as
    ``.short``. Both decoders are compared on (length, kind) only -- operand
    formatting differs between binutils versions, the instruction stream must
    not.

    Coverage: the whole text region must disassemble contiguously (no gaps, no
    skips -- 0x0000 is an illegal m68k instruction and gcc never emits it as
    code). objdump skips runs of zero bytes with ``...`` -- the zero-filled
    ``.data`` after the text is such a run; the two decoders must still agree
    on everything they both printed.
    """
    with tempfile.TemporaryDirectory(prefix='sysmeter_') as tmp:
        f = Path(tmp) / 'blob.bin'
        f.write_bytes(blob)
        r = subprocess.run([objdump, '-D', '-b', 'binary', '-m', 'm68k:cfv4e',
                            f'--adjust-vma={BASE:#x}', str(f)],
                           capture_output=True, text=True, errors='replace')
    if r.returncode:
        refuse(f'{objdump} failed: {r.stderr.strip()[:400]}')
    # Tab-anchored: objdump separates the address, the hex-byte column and the
    # mnemonic with tabs, and neither column contains one -- so a mnemonic made
    # of hex letters ("addal") can never be eaten as address bytes.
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
            refuse(f'{objdump}: disassembly gap at 0x{addr:08X} (expected 0x{expected:08X})')
        out.append((nb, m.group(3).lower()))
        expected += nb
    if expected - BASE < text_size:
        refuse(f'{objdump}: disassembly covers {expected - BASE} B, text alone is '
               f'{text_size} B')
    return out, expected - BASE


def build() -> cbuild.Linked:
    """Compile, link and hard-check; -> the linked chunk."""
    linked = cbuild.build([HERE / 'meter.c'], base=BASE, entries=list(HOOKS))
    if linked.bss != 0:
        refuse(f'the link has {linked.bss} B of .bss -- the chunk loader does not '
               'zero it; move every variable to .data with an initializer')
    extra = [n for n in linked.symbols if n.startswith('__') and n not in LINKER_SYMBOLS]
    if extra:
        refuse(f'unexpected library symbols in the blob (libgcc helper?): {extra}')
    for name in (*HOOKS, *DIAG):
        if name not in linked.symbols:
            refuse(f'symbol {name} missing from the link')
    ms_off = linked.symbols['mtr_state'] - BASE
    if linked.image[ms_off:ms_off + 256] != bytes(256):
        refuse('mtr_state is not 256 zero bytes in the image -- the .data '
               'initializer did not land as the copier expects')
    return linked


def check_blob(linked: cbuild.Linked) -> list[tuple[int, str]]:
    """Two-decoder round-trip + FPU ban; -> the shared instruction sequence."""
    toolchain_objdump = REPO / '.toolchain' / 'bin' / 'm68k-linux-gnu-objdump'
    path_objdump = 'm68k-linux-gnu-objdump'          # whatever PATH gives (homebrew)
    if not toolchain_objdump.exists():
        refuse(f'repo-pinned objdump not found: {toolchain_objdump}')
    if shutil.which(path_objdump) is None:
        refuse(f'no second objdump on PATH ({path_objdump})')
    # The text region: everything below the first non-code symbol in the chunk
    # (the linker script places .text, then .rodata, then .data, so every 'r'/'d'
    # symbol is past the last instruction).
    chunk_end = BASE + len(linked.image) + linked.bss
    data_addrs = [a for n, a in linked.symbols.items()
                  if BASE <= a < chunk_end
                  and linked.kinds.get(n, '') and linked.kinds[n].lower() not in ('t', 'T')]
    if not data_addrs:
        refuse('no data symbols in the chunk -- cannot bound the text region')
    text_size = min(data_addrs) - BASE
    seq_a, cov_a = disasm_sequence(str(toolchain_objdump), linked.image, text_size)
    seq_b, cov_b = disasm_sequence(path_objdump, linked.image, text_size)
    if seq_a != seq_b:
        for i, (a, b) in enumerate(zip(seq_a, seq_b)):
            if a != b:
                refuse(f'the two objdump decoders disagree at instruction {i}: '
                       f'{a} vs {b}')
        refuse(f'decoders disagree on instruction count: {len(seq_a)} vs {len(seq_b)}')
    if cov_a != cov_b:
        refuse(f'decoders disagree on coverage: {cov_a} B vs {cov_b} B')
    fpu = [f'0x{BASE + sum(n for n, _ in seq_a[:i]):08X} {m}'
           for i, (_, m) in enumerate(seq_a) if m.startswith('f')]
    if fpu:
        refuse(f'FPU instructions in the blob (none allowed): {fpu[:8]}')
    return seq_a


def emit_spec(linked: cbuild.Linked) -> dict:
    labels = {h: linked.symbols[h] for h in HOOKS}
    edits = []
    for va, stock, sym, what in SITES:
        new = '4eb9' + f'{linked.symbols[sym]:08x}'
        if len(bytes.fromhex(new)) != len(bytes.fromhex(stock)):
            refuse(f'site 0x{va:08X}: replacement length {len(bytes.fromhex(new))} '
                   f'!= stock {len(bytes.fromhex(stock))}')
        edits.append({'va': va, 'stock': stock, 'new': new, 'what': what})
    return {
        'os': 'Digitone II 1.11',
        'stock_length': STOCK_LENGTH,
        'labels': labels,
        'diag': {n: linked.symbols[n] for n in DIAG},
        'code': {'va': BASE, 'blob': linked.image.hex(), 'labels': labels},
        'edits': edits,
        'guards': [{'va': va, 'bytes': hx} for va, hx in GUARDS],
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--check', action='store_true',
                    help='rebuild and compare against the spec on disk; write nothing')
    args = ap.parse_args()

    verify_stock()
    linked = build()
    seq = check_blob(linked)
    spec = emit_spec(linked)
    blob_sha = hashlib.sha256(linked.image).hexdigest()

    if args.check:
        disk = json.loads((SPECS_DIR / 'sysmeter.json').read_text())
        diffs = []
        if disk['code'] != spec['code']:
            diffs.append('code chunk (va/blob/labels)')
        if disk['edits'] != spec['edits']:
            diffs.append('edits')
        if disk['guards'] != spec['guards']:
            diffs.append('guards')
        if disk['labels'] != spec['labels'] or disk.get('diag') != spec['diag']:
            diffs.append('labels/diag')
        if diffs:
            refuse(f'--check: rebuilt spec differs from disk in: {", ".join(diffs)}')
        print(f'--check: OK -- rebuild is byte-identical to specs_v13/sysmeter.json '
              f'({len(linked.image)} B blob, sha256 {blob_sha[:16]}…)')
        return

    SPECS_DIR.mkdir(exist_ok=True)
    spec_text = json.dumps(spec, indent=2) + '\n'
    (SPECS_DIR / 'sysmeter.json').write_text(spec_text)
    sha = hashlib.sha256(spec_text.encode()).hexdigest()
    source = {
        'origin': 'frankendn2-original',
        'notes': ('V1.3 sysmeter spec, generated by port/mods/src/sysmeter/build.py '
                  'from the C port of dn2-wishes\' SYSTEM METER (CPU+RAM scope); '
                  'every site and guard byte re-verified against the R028 '
                  'expanded projection -- the stage\'s parent -- at generation '
                  'time.'),
        'files': {
            'sysmeter.json': {
                'sha256': sha,
                'source': ('meter.c (port of dn2-wishes csrc/meter, digihealth/'
                           'usbprobe method; the CPU figure reads the R028 '
                           'baseline\'s own accounting counters) compiled by '
                           'dnfw.patch.cbuild (m68k-linux-gnu-gcc -mcpu=5475 '
                           '-Os) at 0x467A0000; blob '
                           f'{len(linked.image)} B, objdump round-trip verified '
                           'with BOTH decoders (.toolchain 2.43.1 + PATH '
                           '2.47.2), no bss, mtr_state 256 B zeroed, no '
                           'FPU/libgcc symbols; sites/guards byte-checked '
                           'against the R028 expanded projection '
                           '(a91fcb8d…)'),
            },
        },
    }
    (SPECS_DIR / 'SOURCE.json').write_text(json.dumps(source, indent=2) + '\n')

    print(f'spec written: {SPECS_DIR / "sysmeter.json"}')
    print(f'  blob: {len(linked.image)} B at 0x{BASE:08X} (sha256 {blob_sha[:16]}…)')
    print(f'  instructions: {len(seq)} (both decoders agree)')
    for h in HOOKS:
        print(f'  {h}: 0x{linked.symbols[h]:08X}')


if __name__ == '__main__':
    main()