#!/usr/bin/env python3
"""Build the switchfix mod: hand-asmed hook in, spec JSON out.

Assembles ``switchfix.s`` (the V1.6 sample->native machine-switch display
fix hook) with the repo-pinned m68k binutils, links it at the free 64 K
chunk slot ``0x467F0000``, verifies the result hard, retargets the two
edit sites, and writes the stage spec ``port/mods/specs_v16/switchfix.json``
plus its ``SOURCE.json`` pin.

The stock is the R028 stage parent's expanded projection -- the working
image the stage applies to (sha pinned below). Two edit sites, both
detours into the chunk at 0x467F0000 -- site 1 a jsr to the setter hook
(BASE), site 2 a jmp to the frame hook's trampoline:

1. the machine setter (FUN_4004CC08) enters the R028
   sampler_machine_persist graft at 0x4004CC9A (jsr 0x47ACFD68); the
   spec replaces that jsr's target with the setter hook, which on a
   sample->native switch (old>=5, new<5) sets a pending flag (one word
   in the chunk's .data, zero at boot, copier-restored) and tail-jumps
   to the graft, which runs the stock change path (refresh + notify)
   unchanged. (The design doc's 0x4004CCA6 site is dead code on the
   parent -- the graft consumes cc9a's return address and never falls
   through -- and its bsr encoding is out of range; Task 1 Ruling 3.)
2. the UI loop's presentation adapter FUN_4002E4EE at 0x4002E4EE -- a
   thunk that dereferences its argument and tail-branches to the
   presenter FUN_4002E322; the spec replaces its first two instructions
   (movea.l (0x4,SP),A0 + movea.l (A0),A0 -- 6 bytes, exactly a jmp's
   width) with a jmp to the hook's trampoline, which replays both and
   jumps into the adapter at 0x4002E4F4. (A jmp, not a jsr: the
   trampoline reads (0x4,SP) and ends in `jmp FRAME_RET`, so it must be
   entered without pushing a return address -- a jsr would shift the
   stack the replay depends on, the 2027-01-01 boot-hang root cause.)
   The trampoline runs the frame
   hook first: every UI frame, if the pending flag is set, the hook
   checks whether the page-view list's current entry is still the one
   snapshotted at the switch (the machine-menu view while the menu flow
   is up). While it is, the hook waits -- the list is untouched and
   stock keeps drawing the menu. Once the menu has left (stock's YES#2
   dismiss path or any navigation that moves current), the hook clears
   the flag (belt-and-braces guard) and calls vtable[6](entry, parent,
   head) on the NEW current entry -- the view-initialise/reload call
   the stock MUT/add completion fires -- so the parameter page's buffer
   is re-read before the frame draws. (Site redirect 2027-01-01: the
   original candidate FUN_401250D0 at 0x401250D0 is never called in the
   UI flow -- probe_sites counts FRAME=0 across every phase; its only
   xref is a callback-table DATA entry -- while the adapter fires every
   frame.)

This is the 2-CLICK variant (owner ruling 2027-01-01), the third
mechanism: trial v1 (572ff60, prune-only) fixed the list but left the
content needing a round trip (the stock completion is MUTATION-driven
and the early prune stole its trigger -- root cause pinned by
~/IA/build/v16-debug/probe_trace_completion.py / probe_trace_draw.py /
probe_objid.py / probe_trigger.py); trial v2 (4440545, prune + direct
vtable[6]) fixed the content on hardware but collapsed stock's 2-YES
flow to 1 click by pruning the menu view away. The owner ruled: keep
stock's 2-click flow (YES#1 commits, the menu stays; YES#2 dismisses)
AND load the parameter content -- so the reload now WAITS for the menu
to leave the current slot instead of pruning it. The fire context is
trial v2's proven one (adapter frame context, list lock not held,
current = the parameter view, direct vtable[6]); the vtable[6] chain's
5x list-lock re-entrancy hangs the UI task IN THE EMULATOR but not on
hardware (trial v2's owner retest: no freeze) -- this variant is
hardware-verified, the emulator gates boot + UI-alive + hook-fire only.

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
5. the blob's TEXT disassembles to the same (byte-length, mnemonic)
   sequence under BOTH objdump decoders -- the repo-pinned
   ``.toolchain`` 2.43.1 and the PATH one (the standing two-decoder
   lesson) -- with full contiguous coverage under the ``m68k:cfv4e``
   machine model; the first instruction is the hook's first
   (``cmpil``, the condition test); the trailing ``.data`` words (the
   pending flag + the menu-entry snapshot) are verified zero-filled in
   the image (the copier-restored zeros they must boot at);
6. each edit replaces exactly as long as the stock it replaces (apply's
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
TRAMPOLINE = 'switchfix_trampoline'

# Contiguous linker script (the cbuild pattern): .text then .data from BASE,
# so the blob is one contiguous image the copier delivers (the .data word --
# the pending flag -- is zero at boot, restored by the copier every boot).
LINKER_SCRIPT = f"""\
SECTIONS
{{
  . = {BASE:#010x};
  .text : {{ KEEP(*(.text.entry)) *(.text .text.*) }}
  .data : ALIGN(4) {{ *(.data .data.*) }}
  . = ALIGN(4);
  __image_end = .;
  .end_text : {{ *(.end_text) }}
  /DISCARD/ : {{ *(.comment) *(.note*) *(.eh_frame*) *(.gnu*) }}
}}
"""

# The edit sites (va, stock hex, target symbol, what-template):
#   1. the machine setter FUN_4004CC08's change path (0x4004CC9A) enters the
#      R028 sampler_machine_persist graft -- retargeted to the setter hook,
#      which on s2n arms the pending flag and tail-jumps to the graft;
#   2. the UI loop's presentation adapter FUN_4002E4EE (0x4002E4EE, a thunk
#      that dereferences its argument and tail-branches to the presenter
#      FUN_4002E322) -- retargeted to the frame hook's trampoline, which
#      every UI frame checks the flag: while the list's current entry is
#      still the one snapshotted at the switch (the machine menu, while
#      the menu flow is up) the hook waits -- the list is untouched and
#      stock's 2-click flow is preserved; once the menu has left, the
#      hook reloads the new current entry with vtable[6](entry, parent,
#      head). The original candidate FUN_401250D0 (0x401250D0) is
#      dead in the UI flow (probe_sites: FRAME=0 across every phase; its
#      only xref is a callback-table DATA entry) -- redirect 2027-01-01.
# The detour target is the LINKED address of the site's target symbol,
# never a typed constant: the setter site -> switchfix_hook (BASE by
# construction), the frame site -> switchfix_trampoline (wherever the
# linker places it). The 5th field is the detour opcode: site 1 is a jsr
# (4eb9 -- the setter hook tail-jumps the graft, consuming the call), site
# 2 is a JMP (4ef9 -- the trampoline replays the adapter's (0x4,SP)-reading
# prologue and ends in `jmp FRAME_RET`, so it must be entered without
# pushing a return address; a jsr would shift the stack the replay depends
# on -- the 2027-01-01 boot-hang root cause).
SITES = [
    (0x4004CC9A, '4eb947acfd68', HOOK,
     "switchfix: machine-setter change path (0x4004CC9A) jsr 0x47ACFD68 "
     "(R028 sampler_machine_persist graft) -> jsr switchfix_hook "
     "({target:#010x}) -- on a sample->native switch (old>=5, new<5) set "
     "the pending flag and tail-jmp to the graft, which runs the stock "
     "change path (refresh + notify) unchanged; every guard mismatch and "
     "every other switch direction falls straight through to the graft",
     '4eb9'),
    (0x4002E4EE, '206f00042050', TRAMPOLINE,
     "switchfix: UI-loop presentation adapter FUN_4002E4EE entry "
     "(0x4002E4EE, movea.l (0x4,SP),A0 + movea.l (A0),A0; the thunk "
     "tail-branches to the presenter FUN_4002E322) -> jmp "
     "switchfix_trampoline ({target:#010x}) -- every UI frame, if the "
     "pending flag is set (an s2n switch armed it), check whether the "
     "page-view list's current entry is still the one snapshotted at "
     "the switch (the machine-menu view while the menu flow is up): "
     "while it is, wait -- the list is untouched and stock's 2-YES "
     "flow is preserved (YES#1 commits, YES#2 dismisses); once the "
     "menu has left, clear the flag and reload the new current entry "
     "with vtable[6](entry, parent, head) -- the view-initialise/"
     "reload call the stock MUT/add completion fires -- so the "
     "parameter page's buffer is re-read before the frame draws; the "
     "trampoline replays the two displaced instructions and jumps into "
     "the adapter (a jmp, not a jsr -- see the SITES note above)",
     '4ef9'),
]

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

    # The edit sites: the parent's live graft jsr + the presentation
    # adapter's first two instructions (base-drift detection).
    for site_va, site_stock, *_rest in SITES:
        want = bytes.fromhex(site_stock)
        got = parent(site_va, len(want))
        if got != want:
            refuse(f'site 0x{site_va:08X}: want {site_stock}, got {got.hex()}')

    plockfix = _pinned_spec(REPO / 'port' / 'mods' / 'specs_v14', 'plockfix.json')
    sampfix = _pinned_spec(REPO / 'port' / 'mods' / 'specs_v11', 'sampfix.json')
    p_guards = {g['va']: g['bytes'] for g in plockfix['guards']}
    p_edits = {e['va']: e for e in plockfix['edits']}
    s_edits = {e['va']: e for e in sampfix['edits']}

    guards = [{'va': va, 'bytes': stock} for va, stock, *_rest in SITES]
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


def disasm_sequence(objdump: str, blob: bytes,
                    text_size: int) -> tuple[list[tuple[int, str]], int]:
    """Linear-disassemble the blob's TEXT; -> ([(byte_len, mnemonic)] per
    line, bytes covered).

    The machine model is ``m68k:cfv4e`` (the model both decoders and the
    digikit core agree on for the V4e instructions the hook uses). The
    decoders are compared on (length, mnemonic) only -- operand formatting
    differs between binutils versions, the instruction stream must not.

    Coverage: the TEXT (the first ``text_size`` bytes) must disassemble
    contiguously (no gaps, no skips -- 0x0000 is an illegal m68k
    instruction and the hand-asmed hook never emits it as code). The
    zero-filled ``.data`` after the text is a run of zeros objdump skips
    with ``...``; it is verified zero separately, not disassembled.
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
    if expected - BASE < text_size:
        refuse(f'{objdump}: disassembly covers {expected - BASE} B, text alone '
               f'is {text_size} B')
    return out, expected - BASE


def assemble() -> tuple[bytes, int, dict]:
    """Assemble + link switchfix.s at BASE; -> (contiguous image blob,
    text_size, link symbols) -- the .data pending-flag word is zero-filled
    and the copier restores it every boot.

    Link is the cbuild-proven path (gcc, not plain ld): the m68k binutils
    ld invoked directly produces an ELF whose symbol table nm cannot read
    (verified 2027-01-01: `nm` and `readelf -s` both empty), while gcc's
    -Wl,--undefined= entries keep the symbols readable. Same flags cbuild
    uses (port/tools/dnfw/src/dnfw/patch/cbuild.py)."""
    if not ASM.exists():
        refuse(f'hook source not found: {ASM}')
    gcc = shutil.which('m68k-linux-gnu-gcc')
    if gcc is None:
        refuse('m68k-linux-gnu-gcc not found on PATH (the cbuild link path)')
    with tempfile.TemporaryDirectory(prefix='switchfix_') as tmp:
        t = Path(tmp)
        obj, elf, ldscript = t / 'switchfix.o', t / 'switchfix.elf', t / 'sw.lds'
        ldscript.write_text(LINKER_SCRIPT)
        r = subprocess.run([str(BIN / 'm68k-linux-gnu-as'), '-mcpu=5475',
                            str(ASM), '-o', str(obj)],
                           capture_output=True, text=True, errors='replace')
        if r.returncode:
            refuse(f'as failed: {r.stderr.strip()[:400]}')
        r = subprocess.run([gcc, '-mcpu=5475', '-nostdlib', '-static',
                            '-Wl,--no-warn-rwx-segments', '-Wl,--gc-sections',
                            f'-Wl,--undefined={HOOK}',
                            f'-Wl,--undefined={TRAMPOLINE}',
                            '-T', str(ldscript), str(obj), '-lgcc',
                            '-o', str(elf)],
                           capture_output=True, text=True, errors='replace')
        if r.returncode:
            refuse(f'gcc link failed (is {HOOK} defined?): '
                   f'{r.stderr.strip()[:400]}')
        # The entry point is the hook's VA (readelf -h is authoritative).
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
                       'loader does not zero it; state must live in .data '
                       'with an initializer (the copier restores it)')
        # The contiguous image: from BASE to __image_end (the linker places
        # .text then .data contiguously). objcopy the whole loadable range.
        r = subprocess.run([str(BIN / 'm68k-linux-gnu-nm'), '--defined-only',
                            str(elf)],
                           capture_output=True, text=True, errors='replace')
        if r.returncode:
            refuse(f'nm failed: {r.stderr.strip()[:400]}')
        # The link's symbols: __image_end bounds the blob; the hook symbols
        # give each edit site its jsr target (the setter site -> the hook at
        # BASE; the frame site -> the trampoline, wherever the linker placed
        # it -- never assumed to be BASE).
        symbols = {}
        for ln in r.stdout.splitlines():
            parts = ln.split()
            if len(parts) == 3:
                symbols[parts[2]] = int(parts[0], 16)
        img_end = symbols.get('__image_end')
        if img_end is None:
            refuse('__image_end not found in the link')
        for sym in (HOOK, TRAMPOLINE, 'switchfix_frame_hook'):
            if sym not in symbols:
                refuse(f'{sym} not found in the link (the blob lost a '
                       'global?)')
        blob_len = img_end - BASE
        if blob_len <= 0 or blob_len > 4096:
            refuse(f'image is {blob_len} B (must be 1..4096)')
        # Extract the contiguous image (the cbuild pattern: objcopy -O binary
        # -R .bss; the m68k objcopy does not support --start-address). The
        # linker places .text then .data contiguously from BASE, so the binary
        # output is the whole loadable image; pad to __image_end if objcopy
        # left a short run.
        r = subprocess.run([str(BIN / 'm68k-linux-gnu-objcopy'), '-O', 'binary',
                            '-R', '.bss', str(elf), str(t / 'raw.bin')],
                           capture_output=True, text=True, errors='replace')
        if r.returncode:
            refuse(f'objcopy failed: {r.stderr.strip()[:400]}')
        blob = (t / 'raw.bin').read_bytes()
        if len(blob) > blob_len:
            refuse(f'extracted image is {len(blob)} B, past __image_end '
                   f'({blob_len} B)')
        blob += bytes(blob_len - len(blob))   # pad to __image_end
        # The text size: the .text section's OWN size from readelf -S --
        # never data_va - BASE: ALIGN(4) may pad the gap between .text and
        # .data (the 2-click variant's text is 222 B, padded to 224), and
        # the disassembly-coverage check must see the code's true extent.
        # The pad bytes are zero and ride along with the .data-zero check.
        r = subprocess.run([str(BIN / 'm68k-linux-gnu-readelf'), '-S', str(elf)],
                           capture_output=True, text=True, errors='replace')
        if r.returncode:
            refuse(f'readelf -S failed: {r.stderr.strip()[:400]}')
        text_size = None
        data_va = None
        for ln in r.stdout.splitlines():
            parts = ln.split()
            # readelf -S line: "[  1] .text PROGBITS <addr> <off> <size> ..."
            # -- "[  1]" splits into two tokens ('[' and '1]'), so the name
            # is parts[2], the Addr column parts[4] and the Size column
            # parts[6]. Match the bare section name in its own token
            # (never .text.*/.data.*).
            if len(parts) >= 7 and parts[1].endswith(']'):
                if parts[2] == '.text':
                    text_size = int(parts[6], 16)   # the Size column
                elif parts[2] == '.data':
                    data_va = int(parts[4], 16)     # the Addr column
        if text_size is None:
            refuse('.text section not found in the link')
        if data_va is None:
            refuse('.data section not found in the link')
        if text_size <= 0 or text_size > data_va - BASE:
            refuse(f'text_size {text_size} out of range (blob {len(blob)} B, '
                   f'.data at +{data_va - BASE:#x})')
    if not blob:
        refuse('the blob is empty')
    if len(blob) > 4096:
        refuse(f'the blob is {len(blob)} B (> 4096 B chunk limit)')
    return blob, text_size, symbols


def check_blob(blob: bytes, text_size: int) -> list[tuple[int, str]]:
    """Two-decoder round-trip + zero-data + FPU ban; -> the shared
    instruction sequence."""
    toolchain_objdump = BIN / 'm68k-linux-gnu-objdump'
    path_objdump = 'm68k-linux-gnu-objdump'          # whatever PATH gives
    if not toolchain_objdump.exists():
        refuse(f'repo-pinned objdump not found: {toolchain_objdump}')
    if shutil.which(path_objdump) is None:
        refuse(f'no second objdump on PATH ({path_objdump})')
    seq_a, cov_a = disasm_sequence(str(toolchain_objdump), blob, text_size)
    seq_b, cov_b = disasm_sequence(path_objdump, blob, text_size)
    if seq_a != seq_b:
        for i, (a, b) in enumerate(zip(seq_a, seq_b)):
            if a != b:
                refuse(f'the two objdump decoders disagree at instruction '
                       f'{i}: {a} vs {b}')
        refuse(f'decoders disagree on instruction count: '
               f'{len(seq_a)} vs {len(seq_b)}')
    if cov_a != cov_b:
        refuse(f'decoders disagree on coverage: {cov_a} B vs {cov_b} B')
    if not seq_a or seq_a[0][1] != 'cmpil':
        refuse(f'the blob does not start at {HOOK}: first instruction '
               f'{seq_a[0][1] if seq_a else "<none>"!r}, expected cmpil '
               '(the condition test)')
    # The bytes past the text (the ALIGN pad + the .data words -- the
    # pending flag and the menu snapshot) must be zero in the image --
    # the copier restores them every boot.
    data = blob[text_size:]
    if data != bytes(len(data)):
        refuse(f'the .data region is not zero in the image: {data.hex()} -- '
               'the pending-flag/snapshot initializer did not land as the '
               'copier expects')
    fpu = [f'0x{BASE + sum(n for n, _ in seq_a[:i]):08X} {m}'
           for i, (_, m) in enumerate(seq_a) if m.startswith('f')]
    if fpu:
        refuse(f'FPU instructions in the blob (none allowed): {fpu[:8]}')
    return seq_a


def emit_spec(blob: bytes, guards: list[dict], symbols: dict) -> dict:
    edits = []
    for site_va, site_stock, target_sym, what_tmpl, opcode in SITES:
        if target_sym not in symbols:
            refuse(f'site 0x{site_va:08X}: link has no symbol '
                   f'{target_sym!r} -- cannot compute the detour target')
        target = symbols[target_sym]
        if not (BASE <= target < BASE + len(blob)):
            refuse(f'site 0x{site_va:08X}: target {target:#x} is outside '
                   f'the blob [{BASE:#x}, {BASE + len(blob):#x})')
        new = opcode + f'{target:08x}'
        if len(bytes.fromhex(new)) != len(bytes.fromhex(site_stock)):
            refuse(f'site 0x{site_va:08X}: replacement length '
                   f'{len(bytes.fromhex(new))} != stock '
                   f'{len(bytes.fromhex(site_stock))}')
        edits.append({'va': site_va, 'stock': site_stock, 'new': new,
                      'what': what_tmpl.format(target=target)})
    labels = {HOOK: BASE, TRAMPOLINE: symbols[TRAMPOLINE],
              'switchfix_frame_hook': symbols['switchfix_frame_hook']}
    return {
        'os': 'Digitone II 1.11 (R028-pinned)',
        'stock_length': STOCK_LENGTH,
        'code': {'va': BASE, 'blob': blob.hex(), 'labels': labels},
        'edits': edits,
        'guards': guards,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--check', action='store_true',
                    help='rebuild and compare against the spec on disk; '
                         'write nothing')
    args = ap.parse_args()

    _, guards = verify_stock()
    blob, text_size, symbols = assemble()
    seq = check_blob(blob, text_size)
    spec = emit_spec(blob, guards, symbols)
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
              f'specs_v16/switchfix.json ({len(blob)} B blob '
              f'({text_size} B text + {len(blob) - text_size} B data), '
              f'sha256 {blob_sha[:16]}…)')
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
                  'display fix, 2-CLICK variant (owner ruling '
                  '2027-01-01, third mechanism): trial v1 (572ff60, '
                  'prune-only) fixed the list but the content still '
                  'needed a round trip (the stock completion is '
                  'mutation-driven; the early prune stole its trigger -- '
                  'root cause pinned by the probe_trace_completion/'
                  'probe_trace_draw/probe_objid/probe_trigger probes); '
                  'trial v2 (4440545, prune + direct vtable[6]) fixed '
                  'the content on hardware but collapsed stock\'s 2-YES '
                  'flow to 1 click by pruning the menu view away -- so '
                  'this variant keeps the menu in the list (stock\'s '
                  'flow: YES#1 commits, YES#2 dismisses) and WAITS for '
                  'the menu to leave before reloading. Two edit '
                  'sites: (1) the machine setter\'s change path '
                  '(0x4004CC9A, the R028 sampler_machine_persist graft '
                  'jsr -- Task 1 Ruling 3: the design doc\'s 0x4004CCA6 '
                  'site is dead code on the parent) is retargeted to the '
                  'setter hook, which on s2n (old>=5, new<5) snapshots '
                  'the current entry (the machine-menu view while the '
                  'menu flow is up) into switchfix_menu, sets the '
                  'pending flag (two .data words, zero at boot, '
                  'copier-restored) and tail-jumps to the graft '
                  'UNCHANGED; (2) the UI-loop presentation adapter '
                  'FUN_4002E4EE (0x4002E4EE, dereferences its argument '
                  'and tail-branches to the presenter FUN_4002E322) is '
                  'retargeted to the hook\'s trampoline, which every UI '
                  'frame checks the flag and -- when set -- waits while '
                  'the list\'s current entry is still the snapshotted '
                  'one, then (once the menu has left, stock\'s YES#2 '
                  'dismiss path or any navigation) clears the flag '
                  '(belt-and-braces guard) and reloads the new current '
                  'entry with vtable[6](entry, parent, head), the '
                  'view-initialise/reload call the stock MUT/add '
                  'completion fires. The fire context is trial v2\'s '
                  'hardware-proven one (adapter frame context, list '
                  'lock not held, current = the parameter view, direct '
                  'vtable[6]); the vtable[6] chain\'s 5x list-lock '
                  're-entrancy hangs the UI task in the emulator but '
                  'not on hardware (trial v2 owner retest 2027-01-01: '
                  'no freeze) -- this variant is hardware-verified, the '
                  'emulator gates boot + UI-alive + hook-fire only. '
                  'Site redirect 2027-01-01: the '
                  'original candidate FUN_401250D0 (0x401250D0) is '
                  'never called in the UI flow (probe_sites: FRAME=0 '
                  'across every phase; its only xref is a callback-table '
                  'DATA entry). Guard bytes are '
                  'sourced, not typed: both sites + the three defer tails '
                  'verified against the R028 expanded projection (the '
                  'tails\' post-plockfix value equals the parent\'s '
                  'stock bytes); the trampoline + Fix B pins read from '
                  'plockfix.json\'s guards (sha-pinned in '
                  'specs_v14/SOURCE.json), cross-checked against '
                  'sampfix.json\'s edits (sha-pinned in '
                  'specs_v11/SOURCE.json). Page-list parent anchor '
                  '0x44670630 verified identical on the r028/v14/v15 '
                  'twins (probe_parent.py, 2026-12-31); the list '
                  'structure + walk body proven in the emulator '
                  '(probe_fix.py, 2026-12-31).'),
        'files': {
            'switchfix.json': {
                'sha256': sha,
                'blob_sha256': blob_sha,
                'source': ('switchfix.s (hand-asmed m68k; globals '
                           f'{HOOK} + {TRAMPOLINE}, .data '
                           'pending flag + menu-entry snapshot) '
                           'assembled with '
                           '.toolchain/bin/m68k-linux-gnu-as -mcpu=5475, '
                           'linked with an explicit contiguous linker '
                           'script (.text then .data from 0x467F0000) '
                           f'-e {HOOK}; blob {len(blob)} B '
                           f'({text_size} B text + '
                           f'{len(blob) - text_size} B zero .data), '
                           'dual-decoder round-trip verified '
                           '(.toolchain 2.43.1 + PATH '
                           'm68k-linux-gnu-objdump, m68k:cfv4e, '
                           'contiguous text coverage, no FPU, no .bss, '
                           'entry == 0x467F0000, .data word verified '
                           'zero); the edits retarget the parent\'s '
                           'live graft jsr (4eb947acfd68) to the setter '
                           'hook (4eb9467f0000) and the presentation '
                           'adapter\'s first two instructions '
                           '(206f00042050) to the trampoline; '
                           'guards: both sites + tails vs the parent '
                           '(a91fcb8d…), trampoline/Fix B from '
                           'plockfix.json guards x sampfix.json edits '
                           '(three-way agreement)'),
            },
        },
    }
    (SPECS_DIR / 'SOURCE.json').write_text(json.dumps(source, indent=2) + '\n')

    print(f'spec written: {SPECS_DIR / "switchfix.json"}')
    print(f'  blob: {len(blob)} B at 0x{BASE:08X} '
          f'({text_size} B text + {len(blob) - text_size} B zero .data '
          f'(sha256 {blob_sha[:16]}…))')
    print(f'  instructions: {len(seq)} (both decoders agree)')
    for e in spec['edits']:
        op = {'4eb9': 'jsr', '4ef9': 'jmp'}.get(e['new'][:4], e['new'][:4])
        print(f'  edit: 0x{e["va"]:08X} {e["stock"]} -> {e["new"]} '
              f'({op} 0x{int(e["new"][4:], 16):08X})')
    for g in spec['guards']:
        print(f'  guard: 0x{g["va"]:08X} {g["bytes"]}')


if __name__ == '__main__':
    main()