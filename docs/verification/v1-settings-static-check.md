# V1.0 settings save-path static check

**Verdict: `covered`.** The stock save/restore path is a whole-block copy, not an
enumerated field list: it writes and reads back the full 12,890,388-byte working
state beginning at the settings header `0x405CD85C`, so the two mod bytes
`+0x52` (`0x405CD8AE`, reloadconfirm) and `+0x65` (`0x405CD8C1`, directjump)
persist across power cycles. Per Ruling A4, chunk-mod work proceeds.

Task 4 of 13 (Risk 6 early tripwire), plan `2026-12-16-v1-r028-mods`.
Static analysis only — no hardware, no emulator, no Ghidra. Parent tree
`/Users/nikov/IA/build/r028-p2` treated read-only; scratch in
`.superpowers/sdd/2026-12-16-v1-r028-mods/task4-scratch/` (git-ignored).
Tooling: `m68k-linux-gnu-objdump -D -b binary -m m68k:cfv4e --adjust-vma=0x40000400`
(the decoder the digitone-2-modding-skill `cfdis.sh` prescribes), on the r028-p2
expanded images `main-os.bin` (3,841,984 B, VA `0x40000400`..`0x403AA3C0`) and
`runtime.bin` (490,996 B, VA base `0x47A58000`), against the cached stock DN2 1.11
disassembly `/Users/nikov/IA/extracted/dn2-1.11/section_3.dis`. VA = file offset +
`0x40000400` for `main-os.bin` (byte-verified at four addresses below).

## 1. The settings block

Header at RAM `0x405CD85C`, 256 bytes (`0x405CD85C`..`0x405CD95B`):

| offset | field | evidence |
|---|---|---|
| +0x00 | magic `COKi` (`0x434F4B69`) | commit `0x400bb4ea`: `203c 434f 4b69` → `movel %d0,0x405cd85c` |
| +0x04 | checksum | commit `0x400bb4e4`: `movel %d0,0x405cd860` |
| +0x08 | version (= 6) | commit `0x400bb4d6`: `103c 0006` → `0x405cd864` |
| +0x0C | payload length (= 66) | commit `0x400bb4ce`: `7042` → `0x405cd868` |
| +0x10 | payload pointer (`0x405cd86c`) | default init `0x400bb3c0`: `movel %a0@,0x405cd86c` |
| +0x49 | auto-preview byte (`0x405cd8a5`) | getter anchor `0x400bb8d2`: `4a39 405c d8a5` `tstb 0x405cd8a5` |

The receipt's five anchors (getter `0x400bb8d2`, setter `0x400bb8de`, updater
`0x400bb4f8`, checksum `0x400bb34c`, validator `0x400bb4c0`) are the **per-field
API layer**, all RAM-only: the getter reads `0x405cd8a5`; the setter `0x400bb8de`
pushes the new byte (length 1, dst `0x405cd8a5`) and calls the updater
`0x400bb4f8` (`jsr` at `0x400bb8fc`); the updater byte-copies
(`206f 0008` src / `226f 0004` dst / loop `12d8` `moveb %a0@+,%a1@+`), clears the
magic (`clrl 0x405cd85c` at `0x400bb506`), and tail-calls commit `0x400bb4ce`
(`bras` at `0x400bb518`) which re-signs +0x0C=66, +0x08=6, +0x04=checksum,
+0x00=magic. The updater and commit never touch flash. Block persistence is a
separate mechanism, traced below.

## 2. Save path — whole-block write

Save body `0x400f1e26` (bytes identical stock and r028 — verified
`2f0b 7201 2f0a 2039 4029 5b08 b280 6568` at `0x400f1e26` in both images):

```
400f1e2c: 2039 4029 5b08   movel 0x40295b08,%d0      ; current slot index
400f1e32: b280             cmpl %d0,%d1              ; (d1 = 1)
400f1e34: 6568             bcss 0x400f1e9e           ; busy (>= 2) -> skip
400f1e36: 4879 405c d85c   pea 0x405cd85c            ; source = settings header
400f1e3c: 2f3c 00c4 b114   movel #12890388,%sp@-     ; length = 0xC4B114
400f1e42: 45f9 401f f6f8   lea 0x401ff6f8,%a2        ; slot table [0x40000,0x48000]
400f1e48: 47fa f872        lea %pc@(0x400f16bc),%a3  ; write wrapper
400f1e4c: 2f32 0c00        movel %a2@(0,%d0:l:4),%sp@-
400f1e50: 4e93             jsr %a3@                  ; write 12,890,388 B
```

One contiguous copy of **12,890,388 bytes (0xC4B114)** from `0x405CD85C` —
matching the receipt's `legacy_length: 0xc4b114` — to the card slot not in use
(sector `0x40000` or `0x48000`; table `0x401FF6F8` verified byte-identical in
stock and r028). There is no per-field enumeration anywhere in this path.
Afterwards `0x400f1e62`..`0x400f1e90` reads 512 bytes (`4878 0200` `pea 0x200`)
of the *other* slot into `0x42c66fbc`, zeroes its first byte (`4200` `clrb %d0`;
`13c0 42c6 6fbc` `moveb %d0,0x42c66fbc`), and writes it back — invalidating the
stale slot's `COKi`, exactly as dnfw's hardware-measured description
(`dnfw/docs/for-dnx-devslots.md`, measured on the instrument 2026-10-29).

Trigger: the save body has exactly one entry — `0x400dbc80`: `4ef9 400f 1e26`
`jmp 0x400f1e26` — called only from `0x40108ec4`: `4eb9 400d bc80`
`jsr 0x400dbc80`, itself guarded by `0x40108eb4` `jsr 0x400dbc4c` (result == 1:
`7201` / `b280` / `6600 009e` `bnew`). dnfw's instrument measurement (same doc):
"a menu change alone does not save. The power cycle saved, and the slots changed
places." — the save fires on power cycle.

## 3. Restore path — whole-block read-back

Boot-time restore, called from `0x400cef9e`: `4eb9 400f 2004` `jsr 0x400f2004`
(guarded by bit 6 of `0x40287520`: `7040` / `c0b9 4028 7520` / `6674` `bnes` at
`0x400cef94`..`9c`), followed by migration `0x400cefae`: `jsr 0x400bb532`.

Stock restore body (r028 patches only the 8-byte entry, see §4):

```
400f200c: 4879 405c d85c   pea 0x405cd85c            ; dest = header
400f2012: 4878 0100        pea 0x100                 ; 256-byte header probe
400f2016: 2f3c 0004 0000   movel #262144,%sp@-       ; slot 0 (sector 0x40000)
400f201c: 45fa f64c        lea %pc@(0x400f166a),%a2  ; read wrapper
400f2022: 47f9 400b b4c0   lea 0x400bb4c0,%a3        ; validator
400f2028: 4e93             jsr %a3@
400f2030: 4a80             tstl %d0
400f2032: 6600 00b2        bnew 0x400f20e6           ; valid -> slot 0
...
400f2036: 4879 405c d85c   pea 0x405cd85c            ; (invalid) probe slot 1
400f2040: 2f3c 0004 8000   movel #294912,%sp@-       ; sector 0x48000
400f2050: 674c             beqs 0x400f209e           ; both invalid -> rescue
400f2052: 7401             moveq #1,%d2              ; slot index = 1
...
400f2080: 4879 405c d85c   pea 0x405cd85c            ; FULL READ
400f2086: 2f3c 00c4 b114   movel #12890388,%sp@-     ; 0xC4B114 bytes
400f208c: 41f9 401f f6f8   lea 0x401ff6f8,%a0        ; slot table
400f2092: 2f30 2c00        movel %a0@(0,%d2:l:4),%sp@-
400f2096: 4e94             jsr %a4@
400f209e: 4eba fe1e        jsr %pc@(0x400f1ebe)      ; rescue scan (only caller)
400f20a6: 4eb9 400b b394   jsr 0x400bb394            ; else defaults
400f20e6: 4282             clrl %d2                  ; slot 0 valid -> index 0
400f20e8: 6000 ff6a        braw 0x400f2054           ; -> full read
```

Every path loads the header from a saved slot or defaults it freshly:

- slot 0 valid → `0x400f20e6` (`clrl %d2`) → full read of 12,890,388 B from slot 0;
- slot 0 invalid → probe slot 1 → valid → `d2 = 1` → full read from slot 1;
- both invalid → rescue scan `0x400f1ebe` (table `0x401FF6EC`, sole caller
  `0x400f209e`) → found: full read; not found: default init `0x400bb394`.

The full read is skipped only when `(0x40287520 & 3) != 0` (`7003` /
`c0b9 4028 7520` / `6634` `bnes` at `0x400f2076`..`7e`); in that mode the header
was already loaded by the 256-byte probe (`0x400f200c`..`20` or `0x400f2036`..`48`),
so `+0x52`/`+0x65` come from the slot on every path.

Validator `0x400bb4c0` (`4879 405c d85c` `pea 0x405cd85c`; `jsr 0x400bb484`)
wraps the generic record validator `0x400bb484`: magic compare (`203c 434f 4b69`
/ `b092` / `670c`), length upper bound (`203c 0000 00f0` `movel #240` /
`b0aa 000c` `cmpl %a2@(12),%d0` / `65e8` `bcss` — fail when 240 < record[12],
so 66 passes), checksum compare against record[+4] (`66da` `bnes` fail).
Returns 1 = valid, 0 = invalid; failure sets error flag `0x42431d44`
(`7001` / `movel %d0,0x42431d44` / `4200` `clrb %d0`).

## 4. R028 sample_backup hooks are additive

R028 differs from stock in this region at exactly three sites (byte-compared;
all other bytes in `0x400bb300`..`0x400bb400`, `0x400f166a`..`0x400f20b4` bodies,
`0x400dbc80`, `0x400cef90`, `0x40108e00`, `0x4012c59a`, and both slot tables are
identical). The three sites match the receipt's `patches` exactly (before/after
bytes re-verified in `main-os.bin` and stock `section_3.bin`):

| VA | stock | r028 | hook |
|---|---|---|---|
| `0x400f2004` | `4fef fff0 48d7 1c04` | `4ef9 47a7 5c5c 4e71` `jmp 0x47a75c5c` | sample_backup_restore |
| `0x400f16bc` | `4fef ffec 48d7 043c` | `4ef9 47a7 5e26 4e71` `jmp 0x47a75e26` | sample_backup_write |
| `0x400f172e` | `2f0a 206f 000c` | `4ef9 47a7 5df2` `jmp 0x47a75df2` | sample_backup_chunk |

Each runtime counterpart reproduces the overwritten stock instructions before
continuing stock code (`runtime.bin`, disassembly in scratch `runtime-full.dis`):

- `0x47a75c30`: `4fef fff0` `48d7 1c04` `4ef9 400f 200c` — the exact stock
  restore prologue, then `jmp` into the stock body at `0x400f200c`;
- `0x47a75c40`: `4fef ffec` `48d7 043c` `4ef9 400f 16c4` — the exact stock write
  wrapper prologue, then into the stock body at `0x400f16c4`;
- `0x47a75c50`: `2f0a` `206f 000c` `4ef9 400f 1734` — the exact 6 overwritten
  bytes, then into the stock chunk loop at `0x400f1734`.

The restore hook `0x47a75c5c` builds its own frame (`4fef fff0` / `48d7 1c04`
at `0x47a75c5c`..`60`), runs the stock restore to completion via the trampoline
(`4eb9 47a7 5c30` at `0x47a75c64`), and only then appends the extension: slot
sector from `0x40295b0c` (`2039 4029 5b0c` at `0x47a75ca2`), table
`0x401ff6f8` (`207c 401f f6f8` at `0x47a75cb4`), `addil #25177` (`0680 0000 6259`
at `0x47a75cbe`), read 16,896 B (`2f3c 0000 4200` / `jsr 0x4012c59a` at
`0x47a75cca`..`cd2`), validated against `0x405cd984`/`0x405cd96c`. The write
hook `0x47a75e26` guards on size == 12,890,388 (`0x47a75e3a`), dst == `0x405CD85C`
(`0x47a75e42`), sector in {0x40000, 0x48000} (`0x47a75e4a`/`52`), passes through
to the stock write body (`jsr 0x47a75c40` at `0x47a75e92`), then appends its own
extension write at sector+25177. The extension record (sector+25177 = byte
0xC4B200 of the slot, 16,896 B + 512 B marker) lies **beyond** the stock
12,890,388-byte span; the stock whole-state span — including the entire 256-byte
header — is written and read unmodified by stock code in every case.

## 5. Checksum span excludes the mod bytes (persist but unchecked)

Checksum `0x400bb34c`: base `41f9 405c d864` `lea 0x405cd864,%a0` (+0x08),
loop `5281`/`2418`/`b382`/`d082` with `7412` `moveq #18` / `66f2` `bnes` —
**18 words = +0x08..+0x4F (72 bytes)**. The generic record checksum `0x400bb36a`
derives the same count from the record: `(record[12]+8)/4` (`2428 0004` /
`5082` / `e48a`) = (66+8)/4 = 18. Both mod bytes sit **outside** this span: they
persist with the block but are not integrity-checked — a corrupted `+0x52`/`+0x65`
will not fail validation (validator checks only magic, length ≤ 240, checksum of
+0x08..+0x4F). This matches dnfw's documented design ("saved and restored with
the block, outside its checksum, ignored by stock" — `scripts/build_reload_confirm.py`).

## 6. Nothing clears the mod bytes

- Default init `0x400bb394`: `4878 0052` `pea 0x52` / `4879 405c d85c` /
  `jsr 0x40133ebc` — memsets **0x52 bytes = +0x00..+0x51 only**; its individual
  field defaults end at `13c0 405c d8ad` `moveb %d0,0x405cd8ad` (+0x51,
  `0x400bb458`), then re-signs. `+0x52` and `+0x65` are untouched.
- Migration `0x400bb532` (version dispatch on +0x08): writes only up to
  `0x405cd8ad` (+0x51, `0x400bb5b4`), then re-signs via `0x400bb4ce`. Untouched.
- Raw scan: the 4-byte big-endian patterns `405CD8AE` and `405CD8C1` occur
  **zero times** in `main-os.bin` (3,841,984 B) and `runtime.bin` (490,996 B),
  and zero references to either address appear in the stock 1.11 listing
  (`section_3.dis`, case-insensitive). No instruction names the mod bytes in the
  stock or r028 image; their persistence depends solely on the block copy, and no
  code path zeroes them.

## 7. Span arithmetic

- `0x405CD85C + 0xC4B114 (12,890,388) = 0x41218970` — matches the immediate at
  `0x400f1e3c`/`0x400f2086`, the receipt's `legacy_length`, and dnfw's documented
  RAM range `0x405cd85c..0x41218970`.
- `0x405CD8AE − 0x405CD85C = 0x52`; `0x405CD8C1 − 0x405CD85C = 0x65`. Both are
  within the first 256 bytes of the saved/restored span, hence inside the
  whole-block copy on every save and every restore path (§2, §3, §4).

## Consequence (Ruling A4)

**`covered` → chunk-mod work proceeds.** The two mod bytes ride the whole-block
save/restore copy across power cycles on all paths (normal slot 0/slot 1, skip
mode, rescue, defaults-never-clobber). The hardware power-cycle trials at Flash 3/4
remain the confirmation gate per the design doc — this static check is the early
tripwire, not a replacement for the hardware gate. Option (b) does **not** fire.

## Caveats

1. Static proof of path coverage only: it cannot prove the card write physically
   lands on the medium (that is the hardware trial's job).
2. The mod bytes are outside the checksum span (§5): persisted, not
   integrity-protected. Accepted by design (dnfw docs); no action for V1.0.
3. The save skips when `0x40295b08 >= 2` (`0x400f1e2c`..`34`) — a save-in-progress
   guard; normal power-cycle behavior is unaffected.
4. The sample_backup extension region (sector+25177, byte 0xC4B200 of each slot)
   is frankendn2-side and outside the stock span; verified additive (§4). The V1
   chunk zone `0x46790000`..`0x467EFFFF` is unrelated to this mechanism.

## Reproduction

Scratch disassemblies (git-ignored) live in
`.superpowers/sdd/2026-12-16-v1-r028-mods/task4-scratch/`; regenerate any of them:

```bash
OBJDUMP=/opt/homebrew/bin/m68k-linux-gnu-objdump
M=/Users/nikov/IA/build/r028-p2/expanded/main-os.bin          # READ-ONLY
R=/Users/nikov/IA/build/r028-p2/expanded/runtime.bin          # READ-ONLY
S=/Users/nikov/IA/extracted/dn2-1.11/section_3.bin            # stock 1.11
D=task4-scratch   # this repo's scratch dir

# anchors cluster (checksum/updater/validator/commit/getter/setter/default init)
$OBJDUMP -D -b binary -m m68k:cfv4e --adjust-vma=0x40000400 \
  --start-address=0x400bb300 --stop-address=0x400bb540 $M
# save/restore region
$OBJDUMP -D -b binary -m m68k:cfv4e --adjust-vma=0x40000400 \
  --start-address=0x400f1d00 --stop-address=0x400f2180 $M
# stock counterparts (byte-compare: identical except the three patch sites)
$OBJDUMP -D -b binary -m m68k:cfv4e --adjust-vma=0x40000400 \
  --start-address=0x400f1d00 --stop-address=0x400f2180 $S
# runtime hooks (whole file; backup fns around lines 41455-41700)
$OBJDUMP -D -b binary -m m68k:cfv4e --adjust-vma=0x47a58000 $R

# patch bytes at the three receipt sites (expect 4ef947a75c5c4e71 / 4ef947a75e264e71 / 4ef947a75df2)
python3 -I - <<'EOF'
import pathlib
b = pathlib.Path("/Users/nikov/IA/build/r028-p2/expanded/main-os.bin").read_bytes()
for va in (0x400f2004, 0x400f16bc, 0x400f172e):
    print(hex(va), b[va-0x40000400:va-0x40000400+8].hex(" "))
EOF

# raw scan for references to the mod bytes (expect 0 hits in all files)
python3 -I - <<'EOF'
import pathlib
for n in ("main-os.bin", "runtime.bin"):
    b = pathlib.Path(f"/Users/nikov/IA/build/r028-p2/expanded/{n}").read_bytes()
    for t in (0x405CD8AE, 0x405CD8C1):
        print(n, hex(t), b.count(t.to_bytes(4, "big")))
EOF
grep -ic "405cd8ae\|405cd8c1" /Users/nikov/IA/extracted/dn2-1.11/section_3.dis
```
