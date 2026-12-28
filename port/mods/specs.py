"""Loader for the vendored dnfw mod specs, with sha256 pin verification.

The JSON files under ``specs/`` are vendored from the pinned dnfw checkout recorded
in ``specs/SOURCE.json``. Every read goes through a pin check: a vendored file whose
bytes do not match its recorded sha256 refuses to load, so a drifted or tampered
spec can never reach the patch stage.
"""

import hashlib
import json
from pathlib import Path

SPECS_DIR = Path(__file__).resolve().parent/'specs'
SPECS = ('sendloop', 'directjump', 'midiarp', 'reloadconfirm', 'lfolength')
# The V1.2 selection drops sendloop: the owner's hardware A/B of 2026-12-28
# (bisect image V1.1-nosendloop.syx, sha 9f4ad46b...) pinned sendloop as the
# cause of the recorder/track meter-lag regression that appeared with V1.0;
# removing it fixed the lag ("record meter is working fine"). SPECS keeps
# sendloop so the historical --target V1.0 stays reproducible.
SPECS_V12 = ('directjump', 'midiarp', 'reloadconfirm', 'lfolength')


def _pins() -> dict:
    return json.loads((SPECS_DIR/'SOURCE.json').read_text())['files']


def _verified_bytes(name: str) -> bytes:
    pins = _pins()
    if name not in pins:
        raise ValueError(f'{name} has no pin in SOURCE.json')
    data = (SPECS_DIR/name).read_bytes()
    actual = hashlib.sha256(data).hexdigest()
    expected = pins[name]['sha256']
    if actual != expected:
        raise ValueError(f'{name} does not match its SOURCE.json pin: '
                         f'expected {expected}, got {actual}')
    return data


def load(mod_id: str) -> dict:
    """Return the parsed spec for ``mod_id``, refusing any pin mismatch."""
    if mod_id not in SPECS:
        raise ValueError(f'unknown mod: {mod_id}')
    return json.loads(_verified_bytes(f'{mod_id}.json'))


def load_all() -> dict[str, dict]:
    """Return every mod spec keyed by mod id."""
    return {mod_id: load(mod_id) for mod_id in SPECS}


def verify_pins() -> None:
    """Raise unless every vendored spec is pinned and every pin matches its file."""
    pins = _pins()
    missing = set(f'{mod}.json' for mod in SPECS) - set(pins)
    if missing:
        raise ValueError(f'SOURCE.json is missing pins for: {", ".join(sorted(missing))}')
    for name in sorted(pins):
        _verified_bytes(name)
