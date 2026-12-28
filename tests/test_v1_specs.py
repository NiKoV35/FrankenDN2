import ast
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]

spec = importlib.util.spec_from_file_location('v1_specs',
    ROOT/'port/mods/specs.py')
v1_specs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(v1_specs)

SOURCE = json.loads((ROOT/'port/mods/specs/SOURCE.json').read_text())
DNFW_REPO = Path(os.path.expanduser(SOURCE['dnfw_repo']))
DNFW_COMMIT = SOURCE['dnfw_commit']


def git_show(path):
    return subprocess.run(['git', '-C', str(DNFW_REPO), 'show', f'{DNFW_COMMIT}:{path}'],
                          capture_output=True, check=True).stdout


def sendloop_constants(text):
    constants = {}
    for node in ast.parse(text).body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
            if name == 'SITE':
                constants[name] = node.value.value
            elif name in ('STOCK', 'NEW'):
                constants[name] = node.value.args[0].value
    return constants


class V1Specs(unittest.TestCase):
    def test_spec_ids_and_shared_identity(self):
        self.assertEqual(v1_specs.SPECS,
            ('sendloop', 'directjump', 'midiarp', 'reloadconfirm', 'lfolength'))
        loaded = v1_specs.load_all()
        self.assertEqual(sorted(loaded), sorted(v1_specs.SPECS))
        for mod_id, doc in loaded.items():
            with self.subTest(mod_id=mod_id):
                self.assertIsInstance(doc, dict)
                self.assertEqual(doc['os'], 'Digitone II 1.11')
                self.assertEqual(doc['stock_length'], 3192192)

    def test_specs_v12_drops_sendloop(self):
        # V1.2 = V1.1 minus sendloop: the owner's hardware A/B of 2026-12-28
        # pinned sendloop as the meter-lag regression cause; its removal
        # fixed the lag. SPECS keeps sendloop so --target V1.0 stays
        # reproducible.
        self.assertEqual(v1_specs.SPECS_V12,
            ('directjump', 'midiarp', 'reloadconfirm', 'lfolength'))
        self.assertNotIn('sendloop', v1_specs.SPECS_V12)
        for mod_id in v1_specs.SPECS_V12:
            with self.subTest(mod_id=mod_id):
                self.assertIsInstance(v1_specs.load(mod_id), dict)

    def test_sendloop_site_and_pinned_bytes(self):
        doc = v1_specs.load('sendloop')
        self.assertEqual(doc['site'], '0x400CF912')
        self.assertEqual(doc['stock_hex'],
            '42822248e280b0826f0e30bc800152825888315bfffe60ee')
        self.assertEqual(len(bytes.fromhex(doc['new_hex'])), 24)
        self.assertEqual(doc['edits'][0]['va'], '0x400CF912')
        self.assertEqual(doc['edits'][0]['stock'], doc['stock_hex'])
        self.assertEqual(doc['edits'][0]['new'], doc['new_hex'])
        self.assertEqual(doc['guards'][0]['va'], '0x400CF912')
        self.assertEqual(doc['guards'][0]['bytes'], doc['stock_hex'])

    def test_load_rejects_unknown_mod_id(self):
        with self.assertRaises(ValueError):
            v1_specs.load('sendloop_1.12')

    def test_verify_pins_passes_on_clean_tree(self):
        self.assertIsNone(v1_specs.verify_pins())

    def test_flipped_byte_refuses_to_load(self):
        with tempfile.TemporaryDirectory() as directory:
            mods = Path(directory)/'mods'
            shutil.copytree(ROOT/'port/mods', mods)
            spec = importlib.util.spec_from_file_location('v1_specs_copy',
                mods/'specs.py')
            copy = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(copy)
            target = mods/'specs/midiarp.json'
            data = bytearray(target.read_bytes())
            data[len(data)//2] ^= 0xFF
            target.write_bytes(bytes(data))
            with self.assertRaises(ValueError):
                copy.load('midiarp')
            with self.assertRaises(ValueError):
                copy.verify_pins()

    @unittest.skipUnless(DNFW_REPO.is_dir(), 'dnfw checkout absent')
    def test_vendored_files_match_pinned_dnfw(self):
        self.assertEqual(DNFW_COMMIT, '3e0a73f931d70447a13f8d573213a7d2d0f2f012')
        self.assertEqual(sorted(SOURCE['files']),
            sorted(f'{mod}.json' for mod in v1_specs.SPECS))
        for name, entry in SOURCE['files'].items():
            with self.subTest(name=name):
                vendored = (ROOT/'port/mods/specs'/name).read_bytes()
                self.assertEqual(hashlib.sha256(vendored).hexdigest(), entry['sha256'])
                if name == 'sendloop.json':
                    constants = sendloop_constants(git_show(entry['source']).decode())
                    doc = v1_specs.load('sendloop')
                    site = f"0x{constants['SITE']:08X}"
                    self.assertEqual(doc['site'], site)
                    self.assertEqual(doc['stock_hex'], constants['STOCK'])
                    self.assertEqual(doc['new_hex'], constants['NEW'])
                    self.assertEqual(doc['edits'][0]['va'], site)
                    self.assertEqual(doc['edits'][0]['stock'], constants['STOCK'])
                    self.assertEqual(doc['edits'][0]['new'], constants['NEW'])
                    self.assertEqual(doc['guards'][0]['va'], site)
                    self.assertEqual(doc['guards'][0]['bytes'], constants['STOCK'])
                else:
                    self.assertEqual(vendored, git_show(entry['source']))


if __name__ == '__main__':
    unittest.main()
