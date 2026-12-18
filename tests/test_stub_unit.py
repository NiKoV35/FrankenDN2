"""stub_unit's dt2icons descriptor pairing, pinned against the spec's own blob.

Task 10 found the committed check mispaired descriptors: it walked the four
descriptor offsets positionally (DESC_OFFS[i] <-> id 5+i), ignoring the
owner-ruled sharing -- Werp+Stretch (ids 6/7) and Grid+Slice (ids 9/10) share
one descriptor each, so the runtime T table is [oneshot, werp, werp, repitch,
grid, grid]: six entries, four distinct, exactly as the spec's blob pins it.
The corrected check walks T per machine id. These tests run it on the spec's
own code.blob (the build's ground truth), no emulator needed, and prove it has
teeth: a corrupted shared entry must be rejected.
"""

import importlib.util
import json
import struct
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_stub_unit():
    sys.path.insert(0, str(ROOT / 'scripts' / 'emu_v11'))  # stub_unit imports emu_env
    spec = importlib.util.spec_from_file_location(
        'stub_unit', ROOT / 'scripts' / 'emu_v11' / 'stub_unit.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class DescriptorPairing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.su = _load_stub_unit()
        cls.spec = json.loads(
            (ROOT / 'port' / 'mods' / 'specs_v11' / 'dt2icons.json').read_text())
        cls.blob = bytes.fromhex(cls.spec['code']['blob'])
        cls.labels = {n: int(v, 0) if isinstance(v, str) else int(v)
                      for n, v in cls.spec['labels'].items() if n.startswith('plane_')}

    def test_t_table_is_the_shared_six(self):
        t, _, _ = self.su.dt2_descriptor_pairing(self.blob, self.labels)
        self.assertEqual(t, tuple(self.su.CHUNK + off
                                  for off in (0x68, 0x84, 0x84, 0xA0, 0xBC, 0xBC)))

    def test_spec_blob_pairs_every_id(self):
        _, desc_ok, pair_ok = self.su.dt2_descriptor_pairing(self.blob, self.labels)
        self.assertTrue(desc_ok)
        self.assertTrue(pair_ok)

    def test_broken_sharing_is_caught(self):
        # id 7 (werp's twin) pointed at repitch's descriptor instead of werp's:
        # the per-id walk must reject it -- the old positional check could not
        # see this at all.
        bad = bytearray(self.blob)
        bad[0x58:0x5C] = struct.pack('>I', self.su.CHUNK + 0xA0)   # T[2] -> desc_repitch
        _, _, pair_ok = self.su.dt2_descriptor_pairing(bytes(bad), self.labels)
        self.assertFalse(pair_ok)


if __name__ == '__main__':
    unittest.main()