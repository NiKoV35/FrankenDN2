"""Loader for the V1.3 sysmeter spec, with sha256 pin verification.

Same pin discipline as ``specs.py`` (the vendored dnfw loader) and
``specs_v11.py``: every read goes through a pin check, so a drifted or
tampered spec can never reach the patch stage. The provenance: sysmeter is a C
port of dn2-wishes' SYSTEM METER (CPU+RAM scope), compiled by
``port/mods/src/sysmeter/build.py`` through the vendored cbuild and emitted as
a spec -- pinned in ``specs_v13/SOURCE.json`` the moment it lands; a spec
without a pin refuses to load.
"""

import hashlib
import json
from pathlib import Path

SPECS_V13_DIR = Path(__file__).resolve().parent/'specs_v13'
SPECS_V13 = ('sysmeter',)


def _pins() -> dict:
    return json.loads((SPECS_V13_DIR/'SOURCE.json').read_text())['files']


def _verified_bytes(name: str) -> bytes:
    pins = _pins()
    if name not in pins:
        raise ValueError(f'{name} has no pin in SOURCE.json')
    data = (SPECS_V13_DIR/name).read_bytes()
    actual = hashlib.sha256(data).hexdigest()
    expected = pins[name]['sha256']
    if actual != expected:
        raise ValueError(f'{name} does not match its SOURCE.json pin: '
                         f'expected {expected}, got {actual}')
    return data


def load(mod_id: str) -> dict:
    """Return the parsed spec for ``mod_id``, refusing any pin mismatch."""
    if mod_id not in SPECS_V13:
        raise ValueError(f'unknown mod: {mod_id}')
    return json.loads(_verified_bytes(f'{mod_id}.json'))


def load_all() -> dict[str, dict]:
    """Return every landed V1.3 mod spec keyed by mod id."""
    return {mod_id: load(mod_id) for mod_id in SPECS_V13}


def verify_pins() -> None:
    """Raise unless every V1.3 spec is pinned and every pin matches its file."""
    pins = _pins()
    missing = set(f'{mod}.json' for mod in SPECS_V13) - set(pins)
    if missing:
        raise ValueError(f'SOURCE.json is missing pins for: {", ".join(sorted(missing))}')
    for name in sorted(pins):
        _verified_bytes(name)