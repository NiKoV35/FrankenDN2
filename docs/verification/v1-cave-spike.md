# V1.0 cave-scan spike — go/no-go report

Task 3 of the V1.0 plan (`docs/superpowers/plans/2026-12-16-v1-r028-mods.md`).
Throwaway spike: no product code, no tests. Findings bind Task 7 (exclusion
rule set) and Task 6/8 (placement + wrapper operands).

**Parent:** `/Users/nikov/IA/build/r028-p2/expanded/main-os.bin`
(3,841,984 B, VA `0x40000400..0x403AA3C0`, sha256 `a91fcb8d4e501ebb...`;
staged `main-os.bin` sha256 `5c3ddd559442b87f...` == `r028-p2.syx` section 3
unpacked, verified by dnfw loader). Parent is read-only; untouched.

**Method:** maximal all-zero runs >= 64 B, dnfw `docs/code-caves.md`
methodology + the 0x467 pointer-scan lesson (never trust an aligned scan
alone; context dumps prove every verdict; when in doubt, exclude). Second
opinion: dnfw @ `3e0a73f` (pinned) — real CLI on the syx plus cavelib run
directly on the expanded projection. Full evidence in
`.superpowers/sdd/2026-12-16-v1-r028-mods/spike/` (git-ignored scratch):
`scan.py`, `scrutinize.py`, `dnfw_second_opinion.py`, `output/scan-report.txt`,
`output/scrutiny.txt`, `output/dnfw-cli-front.{txt,json}`,
`output/dnfw-cavelib-expanded.txt`.

## Verdict

**GO — but only via design Risk 2 fallback (c): append.** The cave primary
path is **infeasible on capacity, proven**: of 32 reconciled candidates
(4,559 B raw), **zero** survive semantic scrutiny (0 B verified free) against
a 3,384 B need (copier <= 128 B + 4 chunks = 3,256 B). Fallbacks (a) split-
across-caves and (b) front caves require caves; there are none. Fallback (c)
— append past image end `0x403AA3C0` — is design-approved and mechanically
feasible within stated limits (section 4). This is not an escalation stop:
a feasible placement exists inside the design's own ladder.

Residual risk that rides with the append: appended VAs land in former-BSS
territory whose freedom is *inferred* (dead BSS clear + working R028), not
statically *proven* — emulator + hardware gates are mandatory (section 7).

## 1. Scan pipeline (reconciled numbers)

| Stage | Runs | Bytes |
|---|---|---|
| Maximal all-zero runs >= 64 B (expanded projection) | 249 | 368,867 |
| After exclusion bands X1..X6 | 173 | — |
| After X7 pointer cross-check (final CLEAN) | 102 | 22,695 |
| dnfw cavelib classify passes (both checks) | 66 | 176,161 |
| dnfw CLI front-region passes (29; identical to cavelib in overlap) | 29 | — |
| **Reconciled candidates (CLEAN ∩ dnfw passes)** | **32** | **4,559** |
| Surviving semantic scrutiny (X9) | **0** | **0** |

`scan.py` and dnfw `find_free_runs` agree exactly (249 runs / 368,867 B).
Divergences, all resolved conservatively:

- 5 dnfw front passes fail X7 (`0x4028c4c4`, `0x4028db1d`, `0x4028ea02`,
  `0x402d06c2`, `0x402f6ff6`) — context dumps prove **all five are real
  references** (section 3b). dnfw's `qualified_references` counts only
  instruction forms (`0x41F9` lea, `0x203C` move.l #imm, `0x4879` pea); it
  misses `addql` (opcode `0x52B9`) and data-table words. X7 is a required
  addition, not a formality.
- 29 dnfw passes are tail-region runs inside X1/X2 bands (copy sources /
  runtime source) — not free despite passing.
- 70 front-region CLEAN runs are dnfw stride-FAILs — excluded.
- dnfw passes ≠ free in general: its two checks miss sparse index tables,
  holes in entry tables, computed pointers, and receipt copy sources. The
  32 reconciled runs were the *best* candidates, and all 32 still failed
  scrutiny.

## 2. Step 2 verdicts

**(a) Pre-bootstrap gap `0x403AA310..0x403AA390`: OCCUPIED — not a copier
home.** 105 of 128 bytes nonzero; live runtime code (bounds checks,
`jsr 0x4004c30c`, save/restore `a0@(76)`, tail-call `jmp 0x4004ccba`);
runtime offsets `0x77D74..0x77DF4` → RAM `0x47ACFD74..0x47AD0000`; copied
verbatim at boot. Per ruling A3 the runtime source is the FULL range
`0x4033259C..0x403AA390` (bootstrap copies 122,749 longwords); the gap is
the last 128 B of that copy source. Design Risk 3: untouched.

**(b) Graft / sub-copier source overlap: NONE — zero overlap, large margin.**
Receipt copy sources (build-receipt.json) plus runtime source form one
contiguous block: graft `0x4030B980`+94,096 → `[0x4030B980, 0x40322980)`;
sub-copiers `0x40322910`+6,576 → `[0x40322910, 0x403242C0)`,
`0x403242C0`+47,104 → `[0x403242C0, 0x4032FAC0)`, `0x4032FAC0`+2,560 →
`[0x4032FAC0, 0x403304C0)`, `0x403304C0`+8,412 → `[0x403304C0, 0x4033259C)`;
runtime `[0x4033259C, 0x403AA390)`. Union: `[0x4030B980, 0x403AA390)`. Every
reconciled candidate ends <= `0x402FA9E5` (front region, all <
`0x402FAF54`), i.e. >= 69,531 B below the union start. No candidate overlaps
any boot-read source range.

Note (methodology): `ram_map.txt` contains no in-image addresses (probe P2:
all pairs are RAM destinations), so X1 excludes the receipt `copies` source
ranges — the in-image half of the copy table.

## 3. Candidate table

### 3a. The 32 reconciled candidates — all REJECTED

"Pos." = positive structural evidence; "Doubt" = no proof of deadness →
excluded by the conservative rule (brief: optimistic "free" verdicts kill
flashes). Evidence dumps: `output/scrutiny.txt` (±256 B context, nonzero
run-length map, near-miss refs, stride progressions per candidate).

| VA | Len | Verdict | Evidence |
|---|---|---|---|
| 0x401d06c8 | 71 | REJECT (pos.) | sparse 4-byte index table, entries flank |
| 0x401d09f4 | 119 | REJECT (pos.) | sparse 4-byte index table |
| 0x401e0974 | 167 | REJECT (pos.) | C++ typeinfo/vtable metadata zone |
| 0x401f5c61 | 128 | REJECT (pos.) | lattice d=593 {0x401f57bf, 0x401f5c61, 0x401f5eb2}; curve-table zone |
| 0x401f6813 | 158 | REJECT (pos.) | lattice d=223 {0x401f6576, 0x401f6813, 0x401f68f2} |
| 0x401f7f00 | 118 | REJECT (pos.) | sparse 4-byte entry table |
| 0x4020fd02 | 64 | REJECT (pos.) | ~21 B record array member |
| 0x40237f2c | 128 | REJECT (pos.) | second half of a 128+128 buffer pair |
| 0x4028c3d4 | 128 | REJECT (pos.) | hole in 2-byte entry table + lattice d=1634 {0x4028c3d4, 0x4028ca36, 0x4028d098} |
| 0x4028ca68 | 88 | REJECT (pos.) | hole in 2-byte entry table; entry values continue seamlessly across |
| 0x4028d192 | 138 | REJECT (pos.) | hole in 2-byte entry table |
| 0x4028e952 | 138 | REJECT (pos.) | hole in `03 XX` entry table |
| 0x4028fcb0 | 136 | REJECT (pos.) | lattice d=1736 {0x4028e858, 0x4028fcb0, 0x40290378} |
| 0x40294ea6 | 70 | REJECT (pos.) | font store (0xFF fill blocks, nibble metric rows) |
| 0x40294eed | 94 | REJECT (pos.) | font store |
| 0x4029532f | 64 | REJECT (pos.) | glyph store; pointers BETWEEN records point AT zero regions |
| 0x4029537e | 71 | REJECT (pos.) | glyph store |
| 0x40295698 | 203 | REJECT (pos.) | glyph store (e.g. 0x402953d0 → 0x4029565e) |
| 0x40295a30 | 200 | REJECT (pos.) | glyph store; runtime-source word@0x40350240 → 0x40295b0c near-miss |
| 0x402b0310 | 72 | REJECT (doubt) | inter-record gap in active bitmap store; variable gaps (72 B vs 4 B); linkage unproven |
| 0x402dfce6 | 182 | REJECT (doubt) | between code w/ "IO001" string and mask table referenced by 3 code sites (0x401558ac/e4/9b8 → 0x402dfd9c = run end) |
| 0x402e8b62 | 253 | REJECT (pos.) | lattice d=1024 {0x402e7f62, 0x402e8362, 0x402e8762, 0x402e8b62, 0x402e8f62} |
| 0x402e8f62 | 386 | REJECT (pos.) | same lattice, 5th member |
| 0x402eb1e8 | 254 | REJECT (pos.) | lattice d=1024 {0x402eb1e8, 0x402eb5e8, 0x402eb9e8} |
| 0x402ec3e2 | 252 | REJECT (pos.) | lattice d=1024 {0x402eb7e2, 0x402ebbe2, 0x402ebfe2, 0x402ec3e2, 0x402ec7e2, 0x402ecbe2} |
| 0x402ec61e | 200 | REJECT (doubt) | inter-record gap in graphics store (line asset + triangle asset repeated elsewhere) |
| 0x402ec7e2 | 219 | REJECT (pos.) | same d=1024 lattice, 5th member |
| 0x402eca9e | 72 | REJECT (doubt) | same zone family as 0x402ec61e |
| 0x402ecbe2 | 91 | REJECT (pos.) | same d=1024 lattice, 6th member |
| 0x402f2663 | 69 | REJECT (doubt) | between 1-byte marker (0x10@0x402f2662) and sparse markers (08/02) ahead of a framed shape bitmap |
| 0x402f6f76 | 113 | REJECT (doubt) | directly after live pointer table (3 code refs → 0x402f6f3c) + word@0x402f6f72 → 0x40210b48; magic `ab cd 12 34` after run |
| 0x402fa974 | 113 | REJECT (doubt) | directly after live stride-18 index table (`01 13 25 37 49 5b`, `0a 1c 2e 40 52 64 76 88`, `0d 1f 31 43 55 67 79 8b`), before sparse glyph data |

Maximal-run methodology: runs are maximal; sub-runs of excluded runs are not
separately available (e.g. `[0x402FB7A8, 0x402FC000)` inside the 66,008 B
X3 run `0x402FB7A8..0x4030B980` — also adjacent to a 42-entry pointer table
ending exactly at its start; overrun risk; excluded as one run).

### 3b. The 5 X7-excluded dnfw passes — classified, all REAL references

| VA | Len | X7 hit(s) | Classification |
|---|---|---|---|
| 0x4028c4c4 | 112 | word@0x4028c210 → 0x4028c514 | record-pointer table (0x4028c214/c314/c514) + 0x08-filled rows; real ref |
| 0x4028db1d | 131 | word@0x4028d88c → 0x4028db30 | record-pointer table (0x4028d890/d970/db30) + 0x0C-filled rows; real ref |
| 0x4028ea02 | 170 | word@0x4028e770 → 0x4028ea14 | record-pointer table (0x4028e774/e854/ea14) + 0x10-filled rows; real ref. **The stock-era "hardware-proven 170 B cave" is NOT free in R028** — new evidence + conservative rule overturns the old claim |
| 0x402d06c2 | 802 | words@0x402d0688/0x402d06a0 + 3 unaligned | live code: `addql #1,0x402d06c4/cc/d0/c8`, `movel %d2,0x402d06d4` (zero-init counters), `lea %pc@(0x402d06c4),%a0` + 5-longword copy loop; opcode 0x52B9 uncounted by dnfw; real refs |
| 0x402f6ff6 | 878 | 5 aligned hits | pointer table (0x402f6f44/48/4c → 0x402f722a/0x402f7292/0x402f72fa) + two distant identical code regions (0x4024f684, 0x4026e974) → 0x402f712c; real refs |

## 4. Placement proposal (fallback (c): append)

Need: copier <= 128 B + chunks 3,256 B (directjump 1,196; lfolength 260;
midiarp 592; reloadconfirm 1,208) = **3,384 B**. Append contiguously past
the current image end `0x403AA3C0` (all VAs 4-byte aligned):

| Item | Image VA range | Len | Stock RAM dst (unchanged) |
|---|---|---|---|
| Copier (reserve 128) | `0x403AA3C0..0x403AA440` | 128 | — |
| directjump | `0x403AA440..0x403AA8EC` | 1,196 | 0x46790000 |
| lfolength | `0x403AA8EC..0x403AA9F0` | 260 | 0x467B0000 |
| midiarp | `0x403AA9F0..0x403AAC40` | 592 | 0x467D0000 |
| reloadconfirm | `0x403AAC40..0x403AB0F8` | 1,208 | 0x467E0000 |
| **New image end** | `0x403AB0F8` | +3,384 | — |

Mechanics (all within design-stated limits):

- DEPACK writes the appended bytes at boot (they are part of the expanded
  tail); bootstrap stays at `0x403AA390`; the retargeted `jmp` at
  `0x403AA3B8` becomes `4E F9 40 3A A3 C0` (jmp copier `0x403AA3C0`) —
  6 bytes in place, same length as stock `4E F9 40 30 B9 80`. Verification:
  the stock byte sequence occurs **exactly once** in the parent expanded
  image, at `0x403AA3B8` (dump `403aa3b0: 4c d7 03 03 4f ef 00 10 4e f9 40
  30 b9 80 00 00`); the former (incorrect) VA points two bytes into the
  instruction, at the operand field `40 30 B9 80` — patching there would
  leave the leftover stock opcode `4E F9` and the bootstrap would decode
  `jmp $4EF9403A` (bricked boot). Tasks 6/8 must assert the stock bytes at
  `0x403AA3B8` before writing (plan constant `BOOTSTRAP_JMP_VA`, corrected
  in `c9b1a96`).
- Wrapper expanded operand (offset 54, BE u32) = 721,316 = `0x000B01A4`
  (new expanded tail; limit 0x800000 — fine). Stored operand (offset 22)
  updated by re-compression (Task 6/8). New expanded tail: 717,932 →
  721,316 B.
- Scratch headroom: blob grows only by the compressed delta of 3,384 B of
  mostly-zeros (small); ~338 KB headroom unaffected.
- Copier table handles arbitrary extents → no constraint violated; chunk
  order above is arbitrary (contiguity chosen for simplicity).
- No caves are used: zero verified-free cave space exists (section 3a), and
  spending append bytes on unproven caves would add risk for no benefit.

## 5. Fallback ladder status

- (a) split chunks across multiple caves — **N/A**: no caves exist.
- (b) copier in a front cave — **N/A**: no caves exist.
- (c) append past `0x403AA3C0` — **ADOPTED** (section 4). Design-approved;
  cost = bigger section 3 + the verification burden of section 7.
- Gap `0x403AA310..0x403AA390` — occupied (section 2a); Risk 3 → untouched.

## 6. Validated exclusion rule set for Task 7

Encode exactly these (each with reason + source). This section is the
canonical statement and is self-contained — the scratch spike scripts are
throwaway and may be cleaned; do not rely on them for the rule text:

- **X1** receipt copy sources: for each `build-receipt.json` `copies` entry,
  exclude `[source, source+bytes)`. (5 ranges; `ram_map.txt` has no in-image
  addresses — verified.)
- **X2** runtime source per ruling A3: `[0x4033259C, 0x403AA390)` (receipt
  `runtime_copy`; bootstrap.S 122,749 longwords). The brief's old
  `..0x403AA310` end is superseded.
- **X3** SDRAM-initializer source: `[0x402FC000, 0x4030B980)` — read by boot
  init copy `0x4000045C..0x400004B0` (identical in stock 1.11); the
  `code-caves.md` `.data`/BSS-initializer trap. True extent measured here
  (the doc's ~`0x402E2000` estimate was imprecise); all-zero in the
  expanded projection because boot zero-fills SDRAM from it.
- **X4** wrapper band `[0x4028DA00, 0x4028DB00)` (wrapper `0x4028DA70`/136 B
  + margin).
- **X5** usbprobe `[0x402CF52C, 0x402CF8AC)`.
- **X6** fn_new_map guard bands `[E, E+0x100)` for every first-column entry
  E in `fn_new_map.txt`.
- **X7** pointer cross-check: exclude any run containing a word whose value
  lands inside that same run. A word counts in either form: (i) a
  4-byte-aligned word, or (ii) an unaligned word whose first byte is `0x40`.
  An unaligned-only hit ALSO excludes the run from CLEAN — that is the
  validated pipeline's actual behavior and the only reading that reproduces
  the §1 figures (aligned-only would give 135 runs / 35,353 B; aligned +
  unaligned-only gives 102 / 22,695 B). All 33 unaligned-only runs happen
  to also be dnfw stride-FAILs, so the final verdict is invariant, but the
  rule must be encoded in full for the intermediate numbers to reproduce.
  Binding: mechanical, per the 0x467 lesson. Validated here: the aligned
  form caught 5 real references dnfw missed (section 3b).
- **X8** dnfw classify gate: run must pass dnfw cavelib (`suspect_arrays` +
  `qualified_references`). Necessary, not sufficient.
- **X9** semantic-scrutiny gate: every candidate gets a ±256 B context dump
  and a verdict backed by it. Checks: (i) lattice — run starts in an
  arithmetic progression (>= 3 members, |d| <= 4096) → reject; (ii)
  hole-in-table — entry-table values continue seamlessly across the run →
  reject; (iii) asset-zone — font/glyph/bitmap-store surroundings, or
  pointers between records pointing at zero regions → reject; (iv)
  positive-evidence rule — a run is "free" only if context positively shows
  it is unreferenced and unstructured; doubt → exclude.
- Maximal runs only: a sub-run of an excluded run is not available.

## 7. Residual risks and required gates

1. **Appended-region freedom is inferred, not proven.** `[0x403AA3C0,
   0x403AB0F8)` lies in former-BSS range `[0x402FC000, 0x466B74D0)`. Static
   evidence says unused: the BSS clear is dead (patched at `0x400004B2`;
   zero references to `0x400004BA` — probe P4) and R028 is verified working.
   But no static method can exclude a dynamic claim (heap/stack growth,
   USB/settings buffers). **Gates:** Task 9 emulator boot + mod behavior on
   the re-compressed image; extend the Task 13 hardware zone-proof protocol
   to cover the appended VAs (or a dedicated proof image). Do not flash on
   static evidence alone.
2. **Section 3 grows** by the compressed delta of 3,384 B (mostly zeros →
   small). Within flash budget; confirm at packaging (Task 8).
3. **Chunk-zone proof still required** for RAM dsts `0x46790000..0x467EFFF`
   (unchanged; Task 13).
4. The stock-era claim that `0x4028EA02` (170 B) is a proven cave is
   **retracted** for R028 (section 3b) — do not reuse it in any later task.

## 8. Bottom line

Cave placement: dead. Append placement: feasible, exact VAs above, design-
approved, with the verification burden of section 7. Task 7 encodes X1..X9;
Task 6/8 consume the wrapper operands and layout; Tasks 9/13 carry the
gates. No image was written; parent and dnfw checkout untouched.
