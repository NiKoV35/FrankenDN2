"""Loader for the V1.1 UI-mod specs, with sha256 pin verification.

Same pin discipline as ``specs.py`` (the vendored dnfw loader): every read goes
through a pin check, so a drifted or tampered spec can never reach the patch
stage. The difference is provenance: the V1.1 specs are frankendn2-original
(derived from the spike reports, not vendored from dnfw), pinned in their own
``specs_v11/SOURCE.json``.
"""

import hashlib
import json
from pathlib import Path

SPECS_V11_DIR = Path(__file__).resolve().parent/'specs_v11'
SPECS_V11 = ('groupsep', 'uileds', 'dt2icons')


def _pins() -> dict:
    return json.loads((SPECS_V11_DIR/'SOURCE.json').read_text())['files']


def _verified_bytes(name: str) -> bytes:
    pins = _pins()
    if name not in pins:
        raise ValueError(f'{name} has no pin in SOURCE.json')
    data = (SPECS_V11_DIR/name).read_bytes()
    actual = hashlib.sha256(data).hexdigest()
    expected = pins[name]['sha256']
    if actual != expected:
        raise ValueError(f'{name} does not match its SOURCE.json pin: '
                         f'expected {expected}, got {actual}')
    return data


def load(mod_id: str) -> dict:
    """Return the parsed spec for ``mod_id``, refusing any pin mismatch."""
    if mod_id not in SPECS_V11:
        raise ValueError(f'unknown mod: {mod_id}')
    return json.loads(_verified_bytes(f'{mod_id}.json'))


def load_all() -> dict[str, dict]:
    """Return every landed V1.1 mod spec keyed by mod id."""
    return {mod_id: load(mod_id) for mod_id in SPECS_V11}


def verify_pins() -> None:
    """Raise unless every V1.1 spec is pinned and every pin matches its file."""
    pins = _pins()
    missing = set(f'{mod}.json' for mod in SPECS_V11) - set(pins)
    if missing:
        raise ValueError(f'SOURCE.json is missing pins for: {", ".join(sorted(missing))}')
    for name in sorted(pins):
        _verified_bytes(name)