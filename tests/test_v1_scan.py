"""Task 7 — placement scanner contracts (synthetic + real R028 parent).

Synthetic tests pin `free_runs`/`cross_reference`/`place` on small planted
images; the real-parent tests reproduce the validated spike pipeline
(`docs/verification/v1-cave-spike.md` §1: 249 runs / 368,867 B → 173 after
X1..X6 → 102 / 22,695 B after X7) and the §4 append placement table that
`plan()` encodes per ledger ruling B3.
"""

import importlib.util
import json
import os
from pathlib import Path
import shutil
import struct
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def _load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


v1_scan = _load_module('v1_scan', ROOT/'port/mods/scan.py')
v1_image = _load_module('v1_image', ROOT/'port/mods/image.py')

PARENT = Path(os.environ.get('DN2_R028_DIR', '/Users/nikov/IA/build/r028-p2'))
BASE = v1_scan.BASE

# The brief's real-parent need list (spike §4 need: copier <= 128 B + chunks).
NEEDS = [('copier', 128), ('directjump', 1196), ('lfolength', 260),
         ('midiarp', 592), ('reloadconfirm', 1208)]

# Spike §4 append table for the r028-p2 parent (image end 0x403AA3C0).
SPIKE_TABLE = {
    'copier': (0x403AA3C0, 128),
    'directjump': (0x403AA440, 1196),
    'lfolength': (0x403AA8EC, 260),
    'midiarp': (0x403AA9F0, 592),
    'reloadconfirm': (0x403AAC40, 1208),
}


def _planted_image(size, runs=(), words=()):
    """A 0xFF-filled image with zero runs at `runs` (offset, length) and
    big-endian words `words` (offset, value) planted on top."""
    image = bytearray(b'\xff' * size)
    for off, length in runs:
        image[off:off + length] = b'\x00' * length
    for off, value in words:
        struct.pack_into('>I', image, off, value)
    return bytes(image)


class V1ScanSynthetic(unittest.TestCase):
    """Contracts that need no R028 parent, so they always run."""

    def _fake_parent(self, copies=(), fn_entries=(), ram_srcs=()):
        directory = Path(tempfile.mkdtemp(prefix='dn2-v1-scan-'))
        self.addCleanup(shutil.rmtree, directory, True)
        (directory/'build-receipt.json').write_text(json.dumps(
            {'copies': list(copies)}))
        (directory/'ram_map.txt').write_text(''.join(
            f'0x{src:08x} 0x46800000\n' for src in ram_srcs))
        (directory/'fn_new_map.txt').write_text(''.join(
            f'0x{entry:08x} 0x46800b62\n' for entry in fn_entries))
        return directory

    def test_free_runs_finds_exactly_the_planted_runs(self):
        # 100 B and an exact-64 B run are found; 32 B and 16 B runs are not.
        image = _planted_image(0x400, runs=[
            (0x010, 100), (0x100, 32), (0x200, 64), (0x3F0, 16)])
        runs = v1_scan.free_runs(image)
        self.assertEqual(runs, [(BASE + 0x010, 100), (BASE + 0x200, 64)])

    def test_free_runs_includes_a_run_at_the_image_start(self):
        image = _planted_image(0x100, runs=[(0x000, 64)])
        self.assertEqual(v1_scan.free_runs(image), [(BASE, 64)])

    def test_cross_reference_drops_run_overlapping_copy_source(self):
        # X1: receipt `copies` source range [0x...310, +64) hits the run
        # at 0x300 but not the one at 0x100.
        image = _planted_image(0x1000, runs=[(0x100, 100), (0x300, 100)])
        parent = self._fake_parent(copies=[{
            'source': f'0x{BASE + 0x310:08x}', 'destination': '0x46800000',
            'bytes': 64}])
        runs = v1_scan.free_runs(image)
        self.assertEqual(len(runs), 2)
        clean = v1_scan.cross_reference(image, runs, parent)
        self.assertEqual(clean, [(BASE + 0x100, 100)])

    def test_cross_reference_drops_run_overlapping_fn_guard_band(self):
        # X6: [E, E+0x100) for the fn_new_map entry E = 0x...2F0 hits the
        # run at 0x300 but not the one at 0x100.
        image = _planted_image(0x1000, runs=[(0x100, 100), (0x300, 100)])
        parent = self._fake_parent(fn_entries=[BASE + 0x2F0])
        clean = v1_scan.cross_reference(image, v1_scan.free_runs(image), parent)
        self.assertEqual(clean, [(BASE + 0x100, 100)])

    def test_cross_reference_drops_run_overlapping_ram_map_source(self):
        # Defensive X1 companion: an in-image ram_map source excludes.
        image = _planted_image(0x1000, runs=[(0x100, 100), (0x300, 100)])
        parent = self._fake_parent(ram_srcs=[BASE + 0x310])
        clean = v1_scan.cross_reference(image, v1_scan.free_runs(image), parent)
        self.assertEqual(clean, [(BASE + 0x100, 100)])

    def test_cross_reference_drops_run_with_aligned_pointer_hit(self):
        # X7(i): an aligned word elsewhere in the image whose value lands
        # inside the run excludes the run (spike §3b: word@0x4028c210 →
        # run@0x4028c4c4).
        image = _planted_image(
            0x1000, runs=[(0x100, 100)],
            words=[(0x800, BASE + 0x120)])  # inside [0x100, 0x164)
        runs = v1_scan.free_runs(image)
        self.assertEqual(runs, [(BASE + 0x100, 100)])
        parent = self._fake_parent()
        self.assertEqual(v1_scan.cross_reference(image, runs, parent), [])

    def test_cross_reference_drops_run_with_unaligned_0x40_pointer_hit(self):
        # X7(ii): an unaligned-start word whose leading byte is 0x40 and
        # whose value lands inside the run excludes it too (spike §6 X7 —
        # aligned AND unaligned-start hits exclude from CLEAN).
        image = bytearray(b'\xff' * 0x1000)
        image[0x100:0x164] = b'\x00' * 100
        image[0x801:0x805] = struct.pack('>I', BASE + 0x120)  # unaligned
        parent = self._fake_parent()
        clean = v1_scan.cross_reference(image, v1_scan.free_runs(bytes(image)),
                                        parent)
        self.assertEqual(clean, [])

    def test_cross_reference_keeps_runs_no_pointer_lands_inside(self):
        # Controls: an aligned word and an unaligned 0x40-leading word that
        # point OUTSIDE every run must not exclude anything.
        image = _planted_image(
            0x1000, runs=[(0x100, 100), (0x300, 100)],
            words=[(0x800, BASE + 0x200)])  # in-image, outside both runs
        image = bytearray(image)
        image[0x811:0x815] = struct.pack('>I', BASE + 0x900)  # unaligned 0x40 lead
        parent = self._fake_parent()
        clean = v1_scan.cross_reference(
            bytes(image), v1_scan.free_runs(bytes(image)), parent)
        self.assertEqual(clean, [(BASE + 0x100, 100), (BASE + 0x300, 100)])

    def test_place_is_first_fit_in_need_order(self):
        runs = [(0x40010000, 200), (0x40020000, 64)]
        placed = v1_scan.place(runs, [('a', 128), ('b', 64)])
        # 'a' takes the first fitting run; 'b' takes the first-fit remainder
        # of the same run (classic first-fit), not the second run.
        self.assertEqual(placed, {'a': (0x40010000, 128),
                                  'b': (0x40010080, 64)})

    def test_place_raises_and_names_the_unplaceable_need(self):
        with self.assertRaises(v1_scan.PlacementError) as caught:
            v1_scan.place([(0x40010000, 64)], [('copier', 128)])
        self.assertIn('copier', str(caught.exception))
        with self.assertRaises(v1_scan.PlacementError) as caught:
            v1_scan.place([(0x40010000, 200), (0x40020000, 64)],
                          [('a', 128), ('b', 300)])
        self.assertIn('b', str(caught.exception))

    def test_place_is_deterministic_and_does_not_mutate_runs(self):
        runs = [(0x40010000, 200), (0x40020000, 64)]
        frozen = list(runs)
        needs = [('a', 128), ('b', 64)]
        first = v1_scan.place(runs, needs)
        second = v1_scan.place(runs, needs)
        self.assertEqual(first, second)
        self.assertEqual(runs, frozen)

    def test_place_rejects_bad_needs(self):
        runs = [(0x40010000, 200)]
        with self.assertRaises(ValueError):
            v1_scan.place(runs, [('a', 0)])
        with self.assertRaises(ValueError):
            v1_scan.place(runs, [('a', -4)])
        with self.assertRaises(ValueError):
            v1_scan.place(runs, [('a', 64), ('a', 32)])  # duplicate name

    def test_crosscheck_append_refuses_extent_overlapping_a_run(self):
        # Ruling B3 cross-check: the append layout never consumes cave
        # space — an extent overlapping a scanned run refuses.
        image = _planted_image(0x200, runs=[(0x100, 100)])
        placed = {'x': (BASE + 0x120, 64)}  # inside the free run
        with self.assertRaises(v1_scan.PlacementError):
            v1_scan._crosscheck_append(image, placed,
                                       v1_scan.free_runs(image), [])

    def test_crosscheck_append_refuses_pointer_targeted_extent(self):
        # Ruling B3 cross-check: no stock word may target the append region.
        image = _planted_image(0x200, words=[(0x010, BASE + 0x210)])
        placed = {'x': (BASE + 0x200, 64)}  # just past the end; word targets it
        with self.assertRaises(v1_scan.PlacementError):
            v1_scan._crosscheck_append(image, placed, [], [])


class V1ScanRealParent(unittest.TestCase):
    """The brief's assertions against the real R028 staged parent.

    These reproduce the spike's validated pipeline numbers and §4 append
    table; they MUST run (parent present) — a silent skip is a defect.
    """

    @classmethod
    def setUpClass(cls):
        missing = [p for p in (PARENT/'main-os.bin', PARENT/'build-receipt.json',
                               PARENT/'ram_map.txt', PARENT/'fn_new_map.txt')
                   if not p.is_file()]
        if missing:
            raise unittest.SkipTest(
                f'R028 parent absent: {", ".join(str(p) for p in missing)}')
        cls.image = v1_image.expand(PARENT)
        cls.runs = v1_scan.free_runs(cls.image)
        cls.clean = v1_scan.cross_reference(cls.image, cls.runs, PARENT)

    def test_parent_is_the_spike_parent(self):
        self.assertEqual(len(self.image), 3_841_984)
        self.assertEqual(BASE + len(self.image), 0x403AA3C0)

    def test_free_runs_reproduces_spike_counts(self):
        # Spike §1 row 1: 249 maximal all-zero runs >= 64 B, 368,867 B.
        self.assertEqual(len(self.runs), 249)
        self.assertEqual(sum(length for _, length in self.runs), 368_867)
        for va, length in self.runs:
            self.assertGreaterEqual(length, 64)
            self.assertEqual(self.image[va - BASE:va - BASE + length],
                             b'\x00' * length)

    def test_cross_reference_reproduces_spike_clean_counts(self):
        # Spike §1: 173 runs after X1..X6, then 102 / 22,695 B after X7.
        self.assertEqual(len(self.clean), 102)
        self.assertEqual(sum(length for _, length in self.clean), 22_695)
        self.assertTrue(all(run in self.runs for run in self.clean))

    def test_cross_reference_drops_the_retracted_cave(self):
        # Spike §3b/§7.4: the stock-era "hardware-proven 170 B cave" at
        # 0x4028EA02 is NOT free in R028 (X7 real references).
        band = (0x4028EA02, 0x4028EA02 + 170)
        self.assertIn((0x4028EA02, 170), self.runs)
        for va, length in self.clean:
            self.assertFalse(va < band[1] and band[0] < va + length,
                             f'CLEAN run 0x{va:08X}+{length} overlaps the '
                             f'retracted cave')

    def test_cross_reference_drops_the_sdram_initializer_run(self):
        # Spike §3a/§6 X3: the 66,008 B run 0x402FB7A8..0x4030B980 is the
        # SDRAM-initializer source band — excluded, maximal-run style.
        self.assertIn((0x402FB7A8, 66_008), self.runs)
        self.assertNotIn((0x402FB7A8, 66_008), self.clean)

    def test_no_clean_run_overlaps_any_exclusion_band(self):
        receipt = json.loads((PARENT/'build-receipt.json').read_text())
        bands = [(v1_image.RUNTIME_SOURCE,
                  v1_image.RUNTIME_SOURCE + v1_image.RUNTIME_BYTES),  # X2/A3
                 (0x4028DA00, 0x4028DB00),   # X4 wrapper band
                 (0x402CF52C, 0x402CF8AC),   # X5 usbprobe
                 (0x402FC000, v1_image.GRAFT)]  # X3 SDRAM initializer
        bands += [(int(c['source'], 16),
                   int(c['source'], 16) + c['bytes']) for c in receipt['copies']]
        bands += [(int(line.split()[0], 16),
                   int(line.split()[0], 16) + 0x100)
                  for line in (PARENT/'fn_new_map.txt').read_text().splitlines()]
        for va, length in self.clean:
            for lo, hi in bands:
                self.assertFalse(va < hi and lo < va + length,
                                 f'CLEAN run 0x{va:08X}+{length} overlaps '
                                 f'band 0x{lo:08X}..0x{hi:08X}')

    def test_plan_returns_the_spike_append_table(self):
        placed = v1_scan.plan(PARENT, NEEDS)
        self.assertEqual(placed, SPIKE_TABLE)
        # Disjoint, contiguous, 4-aligned, past the image end; new end
        # 0x403AB0F8 (spike §4).
        cursor = 0x403AA3C0
        for name, (va, length) in placed.items():
            self.assertEqual(va, cursor)
            self.assertEqual(va % 4, 0)
            cursor = va + length
        self.assertEqual(cursor, 0x403AB0F8)

    def test_plan_is_deterministic(self):
        self.assertEqual(v1_scan.plan(PARENT, NEEDS),
                         v1_scan.plan(PARENT, NEEDS))

    def test_plan_extents_disjoint_from_scanned_runs(self):
        placed = v1_scan.plan(PARENT, NEEDS)
        for va, length in self.runs:
            for name, (pva, plen) in placed.items():
                self.assertFalse(pva < va + length and va < pva + plen,
                                 f'{name} extent 0x{pva:08X}+{plen} overlaps '
                                 f'free run 0x{va:08X}+{length}')


if __name__ == '__main__':
    unittest.main()
