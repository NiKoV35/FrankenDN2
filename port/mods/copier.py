"""Mini m68k copiers for the V1.0 chunk delivery: pure byte generation.

Stdlib only, no I/O, no repo dependencies. Two generators:

* `generate(extents, graft)` — table-driven copy copier. A table of
  `(src_va, dst_va, len)` BE longwords, a per-extent copy loop
  (`move.l (%a0)+,(%a1)+`), and a final `jmp <graft>`. The V1.0 stage places
  it at the reservation right past the R028 image end (`0x403AA3C0`, spike
  §4) and retargets the bootstrap's `jmp` (stock `4E F9 40 30 B9 80` at
  `0x403AA3B8`) to it.
* `generate_fill(dst, length, pattern, graft)` — zone-proof copier. Writes
  `pattern` repeated to 32-bit words over `[dst, dst+length)`, then
  `jmp <graft>` (hardware-protocol flash 1: prove the chunk zone free).

REGISTER CONTRACT (mirrors the bootstrap, r028-p2 `bootstrap.S`)
----------------------------------------------------------------
The copier is entered by the bootstrap's retargeted `jmp` — a tail call made
*after* the bootstrap restored `%d0-%d1/%a0-%a1` and `%sp` ("the bootstrap has
already restored its frame"). The graft at `0x4030B980` is a self-relocating
copier chain that was reached by that original jump and works from its own
tables; it must see the same machine state the bootstrap's jump would have
left. So every generator here:

* opens with `lea -n(%sp),%sp` + `movem.l %d0-%d1/%a0-%a1,(%sp)` (the
  bootstrap's exact frame pattern, extended by 4 B in `generate` for the
  table-cursor slot),
* clobbers only `%d0`, `%d1`, `%a0`, `%a1` (plus `%sp` inside the frame),
* closes with the matching `movem.l` restore + `lea n(%sp),%sp` + `jmp <graft>`,
* never touches `%d2-%d7` / `%a2-%a6`, and makes no calls (`jsr`), so no
  stack growth beyond the frame.

At the final `jmp`, the GPRs (`%d0-%d1`, `%a0-%a1`) and `%sp` are
bit-identical to the bootstrap's original `jmp 0x4030b980`. CCR is not:
the last flag-setting instruction before the final `jmp` is
`subq.l #1,%d1` (the closing `movem.l`/`lea` leave flags untouched), so
CCR differs from the stock bootstrap-jmp path — harmless here, because the
graft is a table-driven copier chain that cannot sanely depend on the
incoming CCR; the degenerate `n == 0` path, which contains no
flag-setting instruction, preserves CCR exactly. The frame lives below
the entry `%sp` (20 B max); the bootstrap itself used 16 B at the same
`%sp` on this boot path, the flow is single-threaded here, and the stack
top is `0x48000000`.

ENCODING PROVENANCE
-------------------
Every encoding below was verified with the repo toolchain (`.toolchain/bin/
m68k-linux-gnu-as`/`objdump`, binutils 2.43.1, `-m54455` / `-m m68k:cfv4e`)
and cross-checked against hardware-proven instances in the R028 expanded
image:

* `move.l (%a0)+,(%a1)+` = `22 D8`, `movem.l` store/restore = `48 D7 03 03` /
  `4C D7 03 03`, `lea ±n(%sp),%sp` = `4F EF ...` — byte-identical to the
  bootstrap at `0x403AA390` (r028-p2 `bootstrap.S`).
* PC-relative displacements (branches and `lea (d16,PC)`) are relative to
  **instruction address + 2** — the convention GNU as/objdump emit and read
  back, confirmed by stock code: `0x4013668e: 6600 fffa` targets the
  `moveb` loop head `0x4013668a` (the next-instruction reading would land on
  the `subq`, copying nothing), and `0x402d06b4: 41fa 000e` targets the
  4-aligned counter block `0x402d06c4` its neighbours increment.
* Table-driven copy convention referenced from dnfw @ `3e0a73f`:
  `csrc/runtime/loader.S` (per-extent pointer setup + `move.l (%a0)+,(%a1)+`
  / `subq` / `bne` loop); boot-path cave execution and minimal-clobber
  register discipline from `scripts/build_cave_boot_proof.py`.

Outputs are ≤ the caller's budget (default ``MAX_BYTES`` = 128; the V1.5/V1.6
reservations are 160 -- see ``reservation()``) and padded with nops to a
multiple of 4, so a copier placed at a 4-aligned VA keeps its table
longwords 4-aligned. Placement validation (fits the reservation, extent
ranges) is the stage's job; this module refuses inputs it cannot encode
within the budget.
"""
import struct

GRAFT = 0x4030B980
MAX_BYTES = 128

# Version-scoped reservations: V1.5's six-extent copier needs 136 B (Task 4)
# and V1.6's seven-extent copier needs 148 B (Task 3) -- 64 B code + 12 B
# per extent -- both beyond the historical 128 B. Scoped per build id so
# V1.0-V1.5 chunk src_vas -- and every committed gate hash -- stay untouched
# and provably byte-reproducible; the stage/emitter pass
# ``reservation(build_id)`` as generate()'s max_bytes.
RESERVATIONS = {'V1.5': 160, 'V1.6': 160}


def reservation(build_id=None) -> int:
    """The copier reservation for a build: 160 B for V1.5/V1.6, 128 B
    elsewhere.

    The reservation is version-scoped so old releases keep their exact
    placement (and their committed gate hashes); the budget refusal still
    fires per effective budget inside ``generate``.
    """
    return RESERVATIONS.get(build_id, MAX_BYTES)

_U32_MAX = 0xFFFFFFFF

# Frame: the bootstrap's exact save/restore pair (mask 0x0303 = d0,d1,a0,a1).
_MOVEM_STORE = b'\x48\xd7\x03\x03'      # movem.l %d0-%d1/%a0-%a1,(%sp)
_MOVEM_RESTORE = b'\x4c\xd7\x03\x03'    # movem.l (%sp),%d0-%d1/%a0-%a1

# Per-extent table fields (generate): entry at %a0 is [src][dst][len].
_MOVE_4_A0_A1 = b'\x22\x68\x00\x04'     # movea.l 4(%a0),%a1  ; dst
_MOVE_8_A0_D0 = b'\x20\x28\x00\x08'     # move.l 8(%a0),%d0   ; len (bytes)
_MOVE_A0_A0 = b'\x20\x50'               # movea.l (%a0),%a0   ; src (cursor slot holds next)
_COPY_LOOP = b'\x22\xd8'                # move.l (%a0)+,(%a1)+
_SUBQ4_D0 = b'\x59\x80'                 # subq.l #4,%d0       ; len is a multiple of 4
_CURSOR_SLOT = b'\x2f\x48\x00\x10'      # move.l %a0,16(%sp)  ; stash table cursor in frame
_CURSOR_RELOAD = b'\x20\x6f\x00\x10'    # movea.l 16(%sp),%a0
_NEXT_EXTENT = b'\x41\xe8\x00\x0c'      # lea 12(%a0),%a0     ; advance table cursor
_SUBQ1_D1 = b'\x53\x81'                 # subq.l #1,%d1       ; extents remaining

# Fill loop (generate_fill).
_FILL_STORE = b'\x22\xc0'               # move.l %d0,(%a1)+
_LEA_A1 = b'\x43\xf9'                   # lea <va>,%a1
_MOVE_IMM_D0 = b'\x20\x3c'              # move.l #imm,%d0
_MOVE_IMM_D1 = b'\x22\x3c'              # move.l #imm,%d1
_LEA_PC_A0 = b'\x41\xfa'                # lea <d16>(%pc),%a0


def _u32(value, what):
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= _U32_MAX:
        raise ValueError(f'{what} outside 32-bit unsigned range: {value!r}')
    return struct.pack('>I', value)


def _d16(value, what):
    if not isinstance(value, int) or isinstance(value, bool) or not -0x8000 <= value <= 0x7FFF:
        raise ValueError(f'{what} outside signed 16-bit range: {value!r}')
    return struct.pack('>h', value)


def _lea_sp(n):
    return b'\x4f\xef' + _d16(-n, 'frame size')      # lea -n(%sp),%sp


def _pop_sp(n):
    return b'\x4f\xef' + _d16(n, 'frame size')       # lea  n(%sp),%sp


def _jmp(graft):
    return b'\x4e\xf9' + _u32(graft, 'graft VA')     # jmp <graft>


def _bne_s(target, at):
    """bne.s to `target` from instruction offset `at` (disp = target-(at+2))."""
    disp = target - (at + 2)
    if not -128 <= disp <= 127:
        raise ValueError(f'branch {at:#x} -> {target:#x} out of short range')
    return b'\x66' + struct.pack('>b', disp)


def _pad4(code):
    """Nop-pad to a multiple of 4 (all instructions here are even-length)."""
    pad = (-len(code)) % 4
    if pad % 2:
        raise ValueError('odd code length')
    return code + b'\x4e\x71' * (pad // 2)           # nop


def generate(extents, graft=GRAFT, max_bytes=MAX_BYTES):
    """Table-driven copy copier: `len <= max_bytes` (default 128), 4-aligned.

    Layout (offsets relative to the copier VA; `T` = table offset):

        00: 4F EF FF EC    lea -20(%sp),%sp          ; frame (16 B regs + 4 B cursor)
        04: 48 D7 03 03    movem.l %d0-%d1/%a0-%a1,(%sp)
        08: 41 FA d16      lea T(%pc),%a0            ; d16 = T - 0x0A (table cursor)
        0C: 22 3C nnnnnnnn move.l #N,%d1             ; N = extent count
        -- ext: --
        12: 2F 48 00 10    move.l %a0,16(%sp)        ; stash cursor (a0 becomes src)
        16: 22 68 00 04    movea.l 4(%a0),%a1        ; dst
        1A: 20 28 00 08    move.l 8(%a0),%d0         ; len (bytes)
        1E: 20 50          movea.l (%a0),%a0         ; src
        -- copy: --
        20: 22 D8          move.l (%a0)+,(%a1)+
        22: 59 80          subq.l #4,%d0
        24: 66 FA          bne copy
        26: 20 6F 00 10    movea.l 16(%sp),%a0       ; cursor back
        2A: 41 E8 00 0C    lea 12(%a0),%a0           ; next extent entry
        2E: 53 81          subq.l #1,%d1
        30: 66 E0          bne ext
        32: 4C D7 03 03    movem.l (%sp),%d0-%d1/%a0-%a1
        36: 4F EF 00 14    lea 20(%sp),%sp
        3A: 4E F9 gggggggg jmp <graft>
        T : [src][dst][len] BE longwords per extent (N * 12 B)

    `N == 0` (never used by the stage) emits frame + restore + `jmp <graft>`
    with no table or loop, so it cannot fall through. Lengths must be positive
    multiples of 4 (a zero length would make `subq #4`/`bne` copy forever);
    the budget is refused (`ValueError`) rather than emitted oversized.
    """
    extents = [tuple(e) for e in extents]
    for src, dst, length in extents:
        _u32(src, 'extent src VA')
        _u32(dst, 'extent dst VA')
        if not isinstance(length, int) or isinstance(length, bool) or length <= 0 or length % 4:
            raise ValueError(f'extent length must be a positive multiple of 4: {length!r}')
    _u32(graft, 'graft VA')
    n = len(extents)

    if n == 0:
        code = (_lea_sp(16) + _MOVEM_STORE + _MOVEM_RESTORE + _pop_sp(16) + _jmp(graft))
        out = _pad4(code)
        if len(out) > max_bytes:
            raise ValueError(f'copier exceeds {max_bytes} B')
        return out

    code = bytearray()
    code += _lea_sp(20)                                   # 00: lea -20(%sp),%sp
    code += _MOVEM_STORE                                  # 04: movem.l save
    lea_off = len(code)                                   # 08: lea T(%pc),%a0
    code += _LEA_PC_A0 + b'\x00\x00'                      #     (d16 patched below)
    code += _MOVE_IMM_D1 + _u32(n, 'extent count')        # 0C: move.l #N,%d1
    ext_off = len(code)                                   # -- ext: -- (12)
    code += _CURSOR_SLOT                                  # 12: move.l %a0,16(%sp)
    code += _MOVE_4_A0_A1                                 # 16: movea.l 4(%a0),%a1
    code += _MOVE_8_A0_D0                                 # 1A: move.l 8(%a0),%d0
    code += _MOVE_A0_A0                                   # 1E: movea.l (%a0),%a0
    copy_off = len(code)                                  # -- copy: -- (20)
    code += _COPY_LOOP                                    # 20: move.l (%a0)+,(%a1)+
    code += _SUBQ4_D0                                     # 22: subq.l #4,%d0
    code += _bne_s(copy_off, len(code))                   # 24: bne copy
    code += _CURSOR_RELOAD                                # 26: movea.l 16(%sp),%a0
    code += _NEXT_EXTENT                                  # 2A: lea 12(%a0),%a0
    code += _SUBQ1_D1                                     # 2E: subq.l #1,%d1
    code += _bne_s(ext_off, len(code))                    # 30: bne ext
    code += _MOVEM_RESTORE                                # 32: movem.l restore
    code += _pop_sp(20)                                   # 36: lea 20(%sp),%sp
    code += _jmp(graft)                                   # 3A: jmp <graft>

    tbl_off = len(code) + ((-len(code)) % 4)              # table 4-aligned
    disp = tbl_off - (lea_off + 2)                        # pc-relative base = addr+2
    code[lea_off:lea_off + 4] = _LEA_PC_A0 + _d16(disp, 'table displacement')

    table = b''.join(_u32(src, 'extent src VA') + _u32(dst, 'extent dst VA')
                     + _u32(length, 'extent length') for src, dst, length in extents)
    out = _pad4(bytes(code)) + table
    if len(out) > max_bytes:
        raise ValueError(f'copier with {n} extent(s) exceeds {max_bytes} B ({len(out)} B)')
    return out


def generate_fill(dst, length, pattern, graft=GRAFT):
    """Zone-proof fill copier: `len <= 128`, 4-byte aligned.

    Writes `pattern` repeated to 32-bit words over `[dst, dst+length)`, then
    hands off to the graft. Layout (offsets relative to the copier VA):

        00: 4F EF FF F0    lea -16(%sp),%sp              ; bootstrap's exact frame
        04: 48 D7 03 03    movem.l %d0-%d1/%a0-%a1,(%sp)
        08: 43 F9 dddddddd lea <dst>,%a1
        0E: 20 3C pppppppp move.l #pattern,%d0
        14: 22 3C wwwwwwww move.l #length//4,%d1         ; word count
        -- floop: --
        1A: 22 C0          move.l %d0,(%a1)+
        1C: 53 81          subq.l #1,%d1
        1E: 66 FA          bne floop
        20: 4C D7 03 03    movem.l (%sp),%d0-%d1/%a0-%a1
        24: 4F EF 00 10    lea 16(%sp),%sp
        28: 4E F9 gggggggg jmp <graft>

    `length == 0` (empty range) skips the loop but keeps the frame and the
    final `jmp <graft>`. `length` must be a multiple of 4 (a partial word
    cannot be expressed); `pattern` is stored as one 32-bit word per store.
    """
    _u32(dst, 'fill dst VA')
    if not isinstance(length, int) or isinstance(length, bool) or length < 0 or length % 4:
        raise ValueError(f'fill length must be a non-negative multiple of 4: {length!r}')
    _u32(pattern, 'fill pattern')
    _u32(graft, 'graft VA')
    words = length // 4

    code = bytearray()
    code += _lea_sp(16)                                   # 00: lea -16(%sp),%sp
    code += _MOVEM_STORE                                  # 04: movem.l save
    if words == 0:
        code += _MOVEM_RESTORE                            # 08: movem.l restore
        code += _pop_sp(16)                               # 0C: lea 16(%sp),%sp
        code += _jmp(graft)                               # 10: jmp <graft>
    else:
        code += _LEA_A1 + _u32(dst, 'fill dst VA')        # 08: lea <dst>,%a1
        code += _MOVE_IMM_D0 + _u32(pattern, 'fill pattern')  # 0E: move.l #pattern,%d0
        code += _MOVE_IMM_D1 + _u32(words, 'fill word count')  # 14: move.l #words,%d1
        loop_off = len(code)                              # -- floop: -- (1A)
        code += _FILL_STORE                               # 1A: move.l %d0,(%a1)+
        code += _SUBQ1_D1                                 # 1C: subq.l #1,%d1
        code += _bne_s(loop_off, len(code))               # 1E: bne floop
        code += _MOVEM_RESTORE                            # 20: movem.l restore
        code += _pop_sp(16)                               # 24: lea 16(%sp),%sp
        code += _jmp(graft)                               # 28: jmp <graft>

    out = _pad4(bytes(code))
    if len(out) > MAX_BYTES:
        raise ValueError(f'fill copier exceeds {MAX_BYTES} B ({len(out)} B)')
    return out
