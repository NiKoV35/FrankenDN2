"""Loader for the V1.4 plockfix spec, with sha256 pin verification.

Same pin discipline as ``specs.py`` (the vendored dnfw loader),
``specs_v11.py`` and ``specs_v13.py``: every read goes through a pin check,
so a drifted or tampered spec can never reach the patch stage. The
provenance: plockfix is frankendn2-original -- the pure revert of sampfix
Fix A's three held-trig defer-tail redirects (the parameter-lock
screen-escape fix; root cause traced in Ghidra on the V1.3 staged section,
owner hardware bisect 2026-12-30: bug introduced in the V1.1 line, V1.0
clean) -- pinned in ``specs_v14/SOURCE.json`` the moment it lands; a spec
without a pin refuses to load.
"""

import hashlib
import json
from pathlib import Path

SPECS_V14_DIR = Path(__file__).resolve().parent/'specs_v14'
SPECS_V14 = ('plockfix',)


def _pins() -> dict:
    return json.loads((SPECS_V14_DIR/'SOURCE.json').read_text())['files']


def _verified_bytes(name: str) -> bytes:
    pins = _pins()
    if name not in pins:
        raise ValueError(f'{name} has no pin in SOURCE.json')
    data = (SPECS_V14_DIR/name).read_bytes()
    actual = hashlib.sha256(data).hexdigest()
    expected = pins[name]['sha256']
    if actual != expected:
        raise ValueError(f'{name} does not match its SOURCE.json pin: '
                         f'expected {expected}, got {actual}')
    return data


def load(mod_id: str) -> dict:
    """Return the parsed spec for ``mod_id``, refusing any pin mismatch."""
    if mod_id not in SPECS_V14:
        raise ValueError(f'unknown mod: {mod_id}')
    return json.loads(_verified_bytes(f'{mod_id}.json'))


def load_all() -> dict[str, dict]:
    """Return every landed V1.4 mod spec keyed by mod id."""
    return {mod_id: load(mod_id) for mod_id in SPECS_V14}


def verify_pins() -> None:
    """Raise unless every V1.4 spec is pinned and every pin matches its file."""
    pins = _pins()
    missing = set(f'{mod}.json' for mod in SPECS_V14) - set(pins)
    if missing:
        raise ValueError(f'SOURCE.json is missing pins for: {", ".join(sorted(missing))}')
    for name in sorted(pins):
        _verified_bytes(name)