"""V1.0 copier generators: objdump readback of the hand-assembled bytes.

The generator output is only trustworthy if a real m68k disassembler reads it
back as intended, so every structural assertion here goes through
`objdump -D -b binary -m m68k:cfv4e --adjust-vma=<va>` (the skill's cfdis.sh
convention; the toolchain's binutils under `.toolchain/paths.json`).
"""
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def _load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


copier = _load_module('v1_copier', ROOT/'port/mods/copier.py')
v11_scan = _load_module('v11_scan', ROOT/'port/mods/scan.py')
# The selected spec sets, so the placement-vector test models what the stage
# actually places (not a directory glob that could see unselected specs).
v1_specs = _load_module('v1_specs_copier', ROOT/'port/mods/specs.py')
v11_specs = _load_module('v11_specs_copier', ROOT/'port/mods/specs_v11.py')

GRAFT = 0x4030B980
# Spike §4 placement: the copier is appended at the new image end, the chunks
# follow it. src = appended source extent, dst = stock chunk RAM VA, len = size.
COPIER_VA = 0x403AA3C0
EXTENTS = [
    (0x403AA440, 0x46790000, 1196),   # directjump
    (0x403AA8EC, 0x467B0000, 260),    # lfolength
    (0x403AA9F0, 0x467D0000, 592),    # midiarp
    (0x403AAC40, 0x467E0000, 1208),   # reloadconfirm
]

# Task 5 (V1.1): the five-extent load — the generator's budget boundary
# (historically the V1.0 four plus a 5th extent; dt2icons was that fifth,
# dropped 2026-12-19). Synthetic set for the generator test: arbitrary VAs,
# lengths positive multiples of 4. The 6-extent refusal side of this budget
# boundary is already pinned by test_rejects_budget_overflow above (the
# plan's item (b); not duplicated — ledger ruling, Task 5).
FIVE = [(0x403AA440 + 0x40*i, 0x46790000 + 0x40*i, 12) for i in range(5)]

# V1.5 (Task 5): the six-extent load -- 64 B code + 6*12 B table = 136 B,
# beyond the historical 128 B reservation, inside the version-scoped 160 B
# V1.5 reservation. Synthetic set mirroring FIVE's shape, with the lfowaves
# chunk's dst 0x46780000 first in dst order and srcs starting at the V1.5
# first-chunk VA (copier + 160).
SIX = [(0x403AA460 + 0x40*i, 0x46780000 + 0x40*i, 12) for i in range(6)]

# V1.6 (Task 3): the seven-extent load -- 64 B code + 7*12 B table = 148 B,
# inside the version-scoped 160 B V1.6 reservation (12 B headroom). SIX's
# shape plus switchfix's dst 0x467F0000 (the chunk slot V1.6 takes).
SEVEN = SIX + [(0x403AA460 + 0x40*6, 0x467F0000, 12)]

# Real R028 staged parent for the placement-vector test (skipIf pattern
# shared with tests/test_v1_scan.py / tests/test_v1_stage.py).
PARENT = Path(os.environ.get('DN2_R028_DIR', '/Users/nikov/IA/build/r028-p2'))


def _find_objdump():
    """m68k objdump: repo toolchain first, then PATH (dnfw's AS_NAMES order)."""
    try:
        prefix = json.loads((ROOT/'.toolchain/paths.json').read_text())['binutils_prefix']
    except (OSError, KeyError, ValueError):
        prefix = None
    if prefix:
        candidate = Path(str(prefix) + 'objdump')
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    for name in ('m68k-linux-gnu-objdump', 'm68k-elf-objdump', 'm68k-none-elf-objdump'):
        found = shutil.which(name)
        if found:
            return found
    return None


OBJDUMP = _find_objdump()


def _disasm(blob, va):
    """Linear disassembly at `va`; returns [(addr, bytes_hex, mnemonic_text)]."""
    if OBJDUMP is None:
        raise AssertionError('no m68k objdump found')
    with tempfile.TemporaryDirectory(prefix='dn2-v1-copier-') as tmp:
        path = Path(tmp)/'blob.bin'
        path.write_bytes(blob)
        proc = subprocess.run(
            [OBJDUMP, '-D', '-b', 'binary', '-m', 'm68k:cfv4e',
             f'--adjust-vma={va:#x}', str(path)],
            capture_output=True, text=True, check=True)
    out = []
    for line in proc.stdout.splitlines():
        m = re.match(r'^\s*([0-9a-f]+):\s+(.*)$', line)
        if m is None:
            continue
        addr = int(m.group(1), 16)
        tokens = m.group(2).split()
        hexes = []
        for token in tokens:                      # objdump prints 2/4-hex-digit byte groups
            if re.fullmatch(r'[0-9a-fA-F]{2}|[0-9a-fA-F]{4}', token):
                hexes.append(token)
            else:
                break
        out.append((addr, ''.join(hexes).lower(), ' '.join(tokens[len(hexes):])))
    if not out:
        raise AssertionError(f'objdump produced no instructions:\n{proc.stdout}')
    return out


def _jmp_target(text):
    """Hex target of a `jmp` line, or None."""
    m = re.match(r'^jmp\s+(?:0x)?([0-9a-f]+)\b', text)
    return int(m.group(1), 16) if m else None


def _packed_table(extents):
    return b''.join(struct.pack('>III', src, dst, length) for src, dst, length in extents)


class V1CopierGenerate(unittest.TestCase):
    """generate(): table-driven copy copier for the four real chunk extents."""

    def test_size_and_alignment_four_real_extents(self):
        blob = copier.generate(EXTENTS)
        self.assertIsInstance(blob, bytes)
        self.assertLessEqual(len(blob), 128)
        self.assertEqual(len(blob) % 4, 0)

    @unittest.skipIf(OBJDUMP is None, 'no m68k objdump found')
    def test_table_is_consecutive_be_longwords_in_order(self):
        blob = copier.generate(EXTENTS)
        packed = _packed_table(EXTENTS)
        self.assertIn(packed, blob)
        tbl = blob.index(packed)
        self.assertEqual(tbl % 4, 0)               # longwords 4-aligned at a 4-aligned VA
        for i, extent in enumerate(EXTENTS):
            self.assertEqual(struct.unpack_from('>III', blob, tbl + 12*i), extent)

    @unittest.skipIf(OBJDUMP is None, 'no m68k objdump found')
    def test_copy_loop_and_last_code_instruction_is_jmp_to_graft(self):
        blob = copier.generate(EXTENTS)
        packed = _packed_table(EXTENTS)
        tbl_off = blob.index(packed)
        ins = _disasm(blob, COPIER_VA)
        # The copy loop instruction (GNU spelling of move.l (%a0)+,(%a1)+).
        self.assertTrue(any(re.match(r'^movel\s+%a0@\+\s*,\s*%a1@\+$', text)
                            for _, _, text in ins),
                        f'no move.l (%a0)+,(%a1)+ in disassembly:\n{ins}')
        # Exactly one jmp to the graft; it is the last code instruction: only
        # nops may sit between it and the table.
        jmps = [(addr, text) for addr, _, text in ins
                if _jmp_target(text) == GRAFT]
        self.assertEqual(len(jmps), 1, f'expected one jmp to {GRAFT:#x}, got {jmps}')
        jmp_addr = jmps[0][0]
        self.assertLess(jmp_addr, COPIER_VA + tbl_off)
        between = blob[jmp_addr - COPIER_VA + 6: tbl_off]
        self.assertTrue(between == b'' or between == (b'\x4e\x71' * (len(between)//2)),
                        f'bytes after the jmp are not nops: {between.hex()}')
        # Review #1a: the table-cursor `lea (d16,PC)` must resolve to the table
        # itself. The byte-pattern checks above would stay green on a wrong
        # displacement while the copier loads %a0 from the wrong address.
        code_ins = [(addr, text) for addr, _, text in ins if addr < COPIER_VA + tbl_off]
        pc_leas = [(addr, text) for addr, text in code_ins if re.match(r'^lea\s+%pc@', text)]
        self.assertEqual(len(pc_leas), 1, f'expected one pc-relative lea, got {pc_leas}')
        m = re.search(r'%pc@\(\s*(?:0x)?([0-9a-fA-F]+)', pc_leas[0][1])
        self.assertIsNotNone(m, f'unparseable lea target: {pc_leas[0][1]}')
        self.assertEqual(int(m.group(1), 16), COPIER_VA + tbl_off,
                         f'lea targets {m.group(1)}, not the table at '
                         f'{COPIER_VA + tbl_off:#x}: {pc_leas[0][1]}')
        # Review #1b: pin the frame restore ahead of the handoff — the mirrored
        # movem restore + frame pop must be the two instructions immediately
        # before the jmp, or a regression could jmp to the graft with a stale
        # frame (broken register contract) and still pass the checks above.
        jmp_idx = next(i for i, (_, _, t) in enumerate(ins) if _jmp_target(t) == GRAFT)
        self.assertGreaterEqual(jmp_idx, 2)
        self.assertRegex(ins[jmp_idx - 2][2], r'^moveml\s+%sp@,%d0-%d1/%a0-%a1$',
                           f'movem restore not immediately before the jmp: {ins[jmp_idx-2][2]}')
        pop = re.match(r'^lea\s+%sp@\((-?\d+)\),%sp$', ins[jmp_idx - 1][2])
        self.assertIsNotNone(pop, f'frame pop not immediately before the jmp: {ins[jmp_idx-1][2]}')
        self.assertEqual(int(pop.group(1)), 20, "generate's frame is 20 bytes (-20(%sp) at entry)")
        # The restore mirrors the entry store: same register list, store form.
        self.assertTrue(any(re.match(r'^moveml\s+%d0-%d1/%a0-%a1,%sp@$', text)
                            for _, text in code_ins),
                        'no matching movem store at frame entry')

    @unittest.skipIf(OBJDUMP is None, 'no m68k objdump found')
    def test_degenerate_empty_extents_still_ends_with_jmp_to_graft(self):
        blob = copier.generate([])
        self.assertLessEqual(len(blob), 128)
        self.assertEqual(len(blob) % 4, 0)
        ins = _disasm(blob, COPIER_VA)
        code = [(addr, text) for addr, _, text in ins if not text.startswith('nop')]
        self.assertTrue(code, 'no instructions disassembled')
        last_addr, last_text = code[-1]
        self.assertEqual(_jmp_target(last_text), GRAFT,
                         f'degenerate copier must end with jmp to graft, got: {code}')
        # No fall-through: nothing but nops after the jmp.
        jmp_idx = next(i for i, (_, _, t) in enumerate(ins) if _jmp_target(t) == GRAFT)
        self.assertTrue(all(t.startswith('nop') for _, _, t in ins[jmp_idx + 1:]),
                        f'non-nop bytes after the final jmp: {ins[jmp_idx + 1:]}')

    def test_rejects_bad_extent_lengths(self):
        for bad in ((0x403AA440, 0x46790000, 1195),      # not a multiple of 4
                    (0x403AA440, 0x46790000, 0),         # zero length would loop forever
                    (0x403AA440, 0x46790000, -4)):
            with self.subTest(extent=bad):
                with self.assertRaises(ValueError):
                    copier.generate([bad])

    def test_six_extents_fit_136_under_a_160_budget(self):
        # V1.5's six-extent load under the version-scoped 160 B reservation:
        # 136 B (64 B code + 6*12 B table), N == 6 encoded, table 4-aligned
        # at 0x40. The positive side of the budget boundary.
        blob = copier.generate(SIX, max_bytes=160)
        self.assertIsInstance(blob, bytes)
        self.assertEqual(len(blob), 136)
        self.assertEqual(len(blob) % 4, 0)
        self.assertEqual(blob[0x0C:0x0E], b'\x22\x3c')
        self.assertEqual(struct.unpack('>I', blob[0x0E:0x12])[0], 6)
        packed = _packed_table(SIX)
        self.assertIn(packed, blob)
        tbl = blob.index(packed)
        self.assertEqual(tbl, 0x40)
        for i, extent in enumerate(SIX):
            self.assertEqual(struct.unpack_from('>III', blob, tbl + 12*i), extent)

    def test_seven_extents_fit_148_under_a_160_budget(self):
        # V1.6's seven-extent load under the version-scoped 160 B
        # reservation: 148 B (64 B code + 7*12 B table), N == 7 encoded,
        # table 4-aligned at 0x40. The positive side of V1.6's budget; the
        # default 128 B still refuses it -- the refusal fires per budget.
        blob = copier.generate(SEVEN, max_bytes=160)
        self.assertIsInstance(blob, bytes)
        self.assertEqual(len(blob), 148)
        self.assertEqual(len(blob) % 4, 0)
        self.assertEqual(blob[0x0C:0x0E], b'\x22\x3c')
        self.assertEqual(struct.unpack('>I', blob[0x0E:0x12])[0], 7)
        packed = _packed_table(SEVEN)
        self.assertIn(packed, blob)
        tbl = blob.index(packed)
        self.assertEqual(tbl, 0x40)
        for i, extent in enumerate(SEVEN):
            self.assertEqual(struct.unpack_from('>III', blob, tbl + 12*i), extent)
        with self.assertRaisesRegex(ValueError, r'exceeds 128 B'):
            copier.generate(SEVEN)

    def test_rejects_budget_overflow(self):
        # 6 extents cannot fit the DEFAULT 128 B reservation (64 B code +
        # 6*12 B table = 136 B); the V1.5-scoped 160 B budget's positive
        # side is test_six_extents_fit_136_under_a_160_budget.
        six = [(0x403AA440 + 12*i, 0x46790000 + 12*i, 4) for i in range(6)]
        with self.assertRaisesRegex(ValueError, r'exceeds 128 B'):
            copier.generate(six)


class V1CopierFill(unittest.TestCase):
    """generate_fill(): zone-proof pattern fill copier."""

    def test_size_and_alignment_zone_proof(self):
        blob = copier.generate_fill(0x46790000, 0x6000, 0xA5)
        self.assertIsInstance(blob, bytes)
        self.assertLessEqual(len(blob), 128)
        self.assertEqual(len(blob) % 4, 0)

    @unittest.skipIf(OBJDUMP is None, 'no m68k objdump found')
    def test_fill_disassembly(self):
        blob = copier.generate_fill(0x46790000, 0x6000, 0xA5)
        ins = _disasm(blob, COPIER_VA)
        texts = [text for _, _, text in ins]
        # Pattern load, word store loop, and the graft handoff.
        self.assertTrue(any(re.match(r'^movel\s+#165,%d0$', t) for t in texts),
                        f'no move.l #0xa5,%d0 in {texts}')
        self.assertTrue(any(re.match(r'^movel\s+%d0,%a1@\+$', t) for t in texts),
                        f'no store loop move.l %d0,(%a1)+ in {texts}')
        self.assertTrue(any(re.match(r'^lea\s+(?:0x)?46790000\b.*,%a1$', t) for t in texts),
                        f'no lea 0x46790000,%a1 in {texts}')
        self.assertTrue(any(re.match(r'^movel\s+#6144,%d1$', t) for t in texts),
                        f'no move.l #0x1800,%d1 in {texts}')   # 0x6000 // 4 words
        # Last non-nop instruction is the jmp to the graft (no fall-through).
        code = [(addr, t) for addr, _, t in ins if not t.startswith('nop')]
        last_addr, last_text = code[-1]
        self.assertEqual(_jmp_target(last_text), GRAFT,
                         f'fill copier must end with jmp to graft, got: {code}')

    @unittest.skipIf(OBJDUMP is None, 'no m68k objdump found')
    def test_zero_length_fill_still_ends_with_jmp_to_graft(self):
        blob = copier.generate_fill(0x46790000, 0, 0xA5)
        self.assertEqual(len(blob) % 4, 0)
        ins = _disasm(blob, COPIER_VA)
        code = [(addr, t) for addr, _, t in ins if not t.startswith('nop')]
        self.assertEqual(_jmp_target(code[-1][1]), GRAFT)

    def test_rejects_bad_fill_arguments(self):
        with self.assertRaises(ValueError):
            copier.generate_fill(0x46790000, 0x6001, 0xA5)   # not word-aligned
        with self.assertRaises(ValueError):
            copier.generate_fill(0x46790000, -4, 0xA5)
        with self.assertRaises(ValueError):
            copier.generate_fill(0x46790000, 0x6000, 0x1FFFFFFFF)


class V11CopierCoverage(unittest.TestCase):
    """generate() at the five-extent budget boundary: the 5th extent keeps
    the copier inside its 128 B reservation — 64 B code block (pad4'd) +
    5*12 B table = 124 B — and encodes N == 5. Introduced for V1.1a's
    five-extent load; the shipped V1.1 set places four extents, but the
    generator's budget tops out at five, so the boundary stays pinned here.
    The 6-extent refusal side at the default budget:
    test_rejects_budget_overflow; the V1.5-scoped 160 B budget's positive
    side (six extents, 136 B): test_six_extents_fit_136_under_a_160_budget."""

    def test_five_extents_fit_exactly_124_and_encode_n_five(self):
        blob = copier.generate(FIVE)
        self.assertIsInstance(blob, bytes)
        self.assertLessEqual(len(blob), copier.MAX_BYTES)
        self.assertEqual(len(blob), 124)          # 64 B code + 5*12 B table
        self.assertEqual(len(blob) % 4, 0)
        # move.l #N,%d1 at code offset 0x0C: 0x223C + BE N.
        self.assertEqual(blob[0x0C:0x0E], b'\x22\x3c')
        self.assertEqual(struct.unpack('>I', blob[0x0E:0x12])[0], 5)
        # Table: 4-aligned right after the 64 B code block; entries ==
        # input extents, in order.
        packed = _packed_table(FIVE)
        self.assertIn(packed, blob)
        tbl = blob.index(packed)
        self.assertEqual(tbl, 0x40)
        for i, extent in enumerate(FIVE):
            self.assertEqual(struct.unpack_from('>III', blob, tbl + 12*i),
                             extent)

    @unittest.skipIf(OBJDUMP is None, 'no m68k objdump found')
    def test_five_extent_n_load_disassembles_as_movell_d1(self):
        # The byte decode above reads 0x223C as move.l #imm,%d1; confirm a
        # real disassembler agrees (this file's standing convention).
        blob = copier.generate(FIVE)
        ins = _disasm(blob, COPIER_VA)
        at0c = [text for addr, _, text in ins if addr == COPIER_VA + 0x0C]
        self.assertEqual(len(at0c), 1, f'no instruction at +0x0C: {ins}')
        self.assertRegex(at0c[0], r'^movel\s+#5,%d1$')


class ReservationTests(unittest.TestCase):
    """Version-scoped reservation (V1.5 Task 4, V1.6 Task 3): the six-extent
    copier needs 136 B and the seven-extent copier 148 B, beyond the
    historical 128 B; the reservation is scoped per build id so V1.0-V1.5
    chunk src_vas -- and every committed gate hash -- stay untouched. The
    overflow refusal still fires per effective budget."""

    def test_reservation_table_and_scoping(self):
        self.assertEqual(copier.MAX_BYTES, 128)
        self.assertEqual(copier.RESERVATIONS, {'V1.5': 160, 'V1.6': 160})
        self.assertEqual(copier.reservation(None), 128)
        self.assertEqual(copier.reservation('V1.0'), 128)
        self.assertEqual(copier.reservation('V1.4'), 128)
        self.assertEqual(copier.reservation('V1.5'), 160)
        self.assertEqual(copier.reservation('V1.6'), 160)

    def test_six_extents_still_refuse_the_default_budget(self):
        # generate() without max_bytes= keeps the 128 B default: the scoped
        # budget is opt-in per call (the stage/emitter pass reservation()).
        with self.assertRaisesRegex(ValueError, r'exceeds 128 B'):
            copier.generate(SIX)


class V11PlacementVectorRealParent(unittest.TestCase):
    """scan.plan() with the full V1.1 need set against the real R028 parent
    (Task 5): the copier reservation first, then the chunks placed
    contiguously in dst-VA-ascending order (the stage's delivery order).
    MUST run (parent present) — a silent skip is a defect."""

    @classmethod
    def setUpClass(cls):
        missing = [p for p in (PARENT/'main-os.bin', PARENT/'build-receipt.json',
                               PARENT/'ram_map.txt', PARENT/'fn_new_map.txt')
                   if not p.is_file()]
        if missing:
            raise unittest.SkipTest(
                f'R028 parent absent: {", ".join(str(p) for p in missing)}')

    @staticmethod
    def _v11_chunks():
        """(mod_id, dst_va, blob_len) per chunked spec across the SELECTED
        V1.1 spec sets — chunkedness is the presence of a `code` block
        (ledger ruling A1); the pure-edit specs (sendloop, groupsep,
        uileds, sampfix) drop out. Sizes come from the specs themselves,
        never hardcoded. Iterates the selected mod set (not a directory
        glob), so an unselected spec is correctly excluded."""
        chunks = []
        selected = list(v1_specs.SPECS) + list(v11_specs.SPECS_V11)
        for mod_id in selected:
            spec = (v11_specs.load(mod_id) if mod_id in v11_specs.SPECS_V11
                    else v1_specs.load(mod_id))
            code = spec.get('code')
            if code is None:
                continue
            va = code['va']
            chunks.append((mod_id,
                           int(va, 0) if isinstance(va, str) else int(va),
                           len(bytes.fromhex(code['blob']))))
        return chunks

    def test_v11_need_set_places_copier_then_chunks_contiguously(self):
        chunks = self._v11_chunks()
        # The V1.1 chunk set: the four vendored V1.0 chunks. groupsep/
        # uileds/sampfix are edit-only (no `code`).
        self.assertEqual({mod for mod, _, _ in chunks},
                         {'directjump', 'lfolength', 'midiarp',
                          'reloadconfirm'})
        # Stage convention (build_dn2_v1_mods.py): chunks sorted by dst VA
        # ascending, copier reservation first.
        chunks.sort(key=lambda chunk: chunk[1])
        dst_vas = [dst for _, dst, _ in chunks]
        self.assertEqual(len(set(dst_vas)), len(dst_vas))  # no dst collisions
        needs = [('copier', copier.MAX_BYTES)] + [(mod, size)
                                                  for mod, _, size in chunks]
        placed = v11_scan.plan(PARENT, needs)
        self.assertEqual(set(placed), {name for name, _ in needs})
        # VA vector: copier at the image-end anchor, chunks contiguous in
        # dst-VA order. Expected VAs are computed from the spec sizes —
        # never hardcoded tail totals.
        self.assertEqual(placed['copier'], (COPIER_VA, copier.MAX_BYTES))
        cursor = COPIER_VA + copier.MAX_BYTES
        for mod, dst_va, size in chunks:
            expected = (cursor, size)
            self.assertEqual(placed[mod], expected,
                             f'{mod} (dst {dst_va:#x}, {size} B) misplaced: '
                             f'got {placed[mod]}, expected {expected}')
            cursor += size


if __name__ == '__main__':
    unittest.main()
