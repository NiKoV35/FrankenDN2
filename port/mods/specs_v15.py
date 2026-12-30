"""Loader for the V1.5 lfowaves spec, with sha256 pin verification.

Same pin discipline as ``specs.py`` (the vendored dnfw loader),
``specs_v11.py``, ``specs_v13.py`` and ``specs_v14.py``: every read goes
through a pin check, so a drifted or tampered spec can never reach the
patch stage. The provenance: lfowaves is third-party -- dnfw's "New LFO
waveforms" mod (STEP, PULS, NOIS, TRAP and three swappable wavetables as
LFO waveforms, with glyphs; AGPL-3.0-or-later) -- converted deterministically
from ``src/dnfw/mods/lfowaves_code.json`` @ pinned rev 3e0a73f by
``port/mods/src/lfowaves/convert_lfowaves.py`` (Approach A: the
hardware-passed upstream blob placed byte-identical at its assembled VAs;
the six parameter-table fills baked from the pristine official image; the
getShortName site retargeted to the R028 parent's widened bound with the
blob's replay patched to match). The conversion record -- upstream sha
pins, kept/dropped edits, the S1-S5 results, the S4 state-init finding --
is pinned in ``specs_v15/SOURCE.json``; a spec without a pin refuses to
load.
"""

import hashlib
import json
from pathlib import Path

SPECS_V15_DIR = Path(__file__).resolve().parent/'specs_v15'
SPECS_V15 = ('lfowaves',)


def _pins() -> dict:
    return json.loads((SPECS_V15_DIR/'SOURCE.json').read_text())['files']


def _verified_bytes(name: str) -> bytes:
    pins = _pins()
    if name not in pins:
        raise ValueError(f'{name} has no pin in SOURCE.json')
    data = (SPECS_V15_DIR/name).read_bytes()
    actual = hashlib.sha256(data).hexdigest()
    expected = pins[name]['sha256']
    if actual != expected:
        raise ValueError(f'{name} does not match its SOURCE.json pin: '
                         f'expected {expected}, got {actual}')
    return data


def load(mod_id: str) -> dict:
    """Return the parsed spec for ``mod_id``, refusing any pin mismatch."""
    if mod_id not in SPECS_V15:
        raise ValueError(f'unknown mod: {mod_id}')
    return json.loads(_verified_bytes(f'{mod_id}.json'))


def load_all() -> dict[str, dict]:
    """Return every landed V1.5 mod spec keyed by mod id."""
    return {mod_id: load(mod_id) for mod_id in SPECS_V15}


def verify_pins() -> None:
    """Raise unless every V1.5 spec is pinned and every pin matches its file."""
    pins = _pins()
    missing = set(f'{mod}.json' for mod in SPECS_V15) - set(pins)
    if missing:
        raise ValueError(f'SOURCE.json is missing pins for: {", ".join(sorted(missing))}')
    for name in sorted(pins):
        _verified_bytes(name)