"""V1.1 donor-plane injection for the dt2icons chunk (hash-pinned).

The dt2icons spec carries its icon pixel planes as ZERO slots in the chunk
blob; the bytes themselves live in the DT2 donor extraction
(`section_3_MAIN_OS.bin` — scratch only, never in the repo). This module is
the only path from donor file to chunk blob: it verifies the donor file
against the spec's ``assets.donor_sha256`` pin, slices and verifies every
plane against its per-plane sha256 pin, asserts every target slot is zero
(refusing to overwrite injected bytes), and returns the injected blob.
Donor bytes enter the repo only as these sha256 pins.

Layout source of truth: the spec's own ``labels`` (``plane_<name>``
absolute VAs) minus ``code.va``; the slots must form a contiguous run of
:data:`PLANE_BYTES` in ``assets.planes`` order (the spec's slot order).
Stdlib only, no repo dependencies (sibling-module convention).
"""

import hashlib
from pathlib import Path

#: Plane slot size: 11 rows x 1 word (the spec descriptor's h=11 /
#: rowWords=1); the dt2icons blob's zero region is 8 slots x 44 B.
PLANE_BYTES = 44

#: VA base of the donor's section_3_MAIN_OS.bin (same base as the DN2
#: image); donor file offset = donor_va - DONOR_BASE.
DONOR_BASE = 0x40000400


def _slots(spec):
    """[(name, donor_va, sha256, blob_offset)] per plane, in slot order.

    Refuses unless every plane has a ``plane_<name>`` label and the slots
    form a contiguous run of :data:`PLANE_BYTES` starting at the first.
    """
    assets = spec.get('assets') if isinstance(spec, dict) else None
    if not assets or not assets.get('planes'):
        raise ValueError('spec has no assets block with planes')
    code_va = int(spec['code']['va'])
    labels = spec.get('labels') or {}
    slots = []
    base = None
    for i, plane in enumerate(assets['planes']):
        name = plane['name']
        label = f'plane_{name}'
        if label not in labels:
            raise ValueError(f'spec labels are missing {label!r}')
        off = int(labels[label]) - code_va
        if base is None:
            base = off
        elif off != base + PLANE_BYTES * i:
            raise ValueError(f'plane slot for {name!r} at {off:#x} is not '
                             f'contiguous with the run starting at {base:#x} '
                             f'(expected {base + PLANE_BYTES * i:#x})')
        slots.append((name, int(plane['donor_va']), plane['sha256'], off))
    return slots


def _donor_slice(donor_data, donor_va, sha256, name):
    """The pinned 44-B plane slice out of the donor file."""
    start = donor_va - DONOR_BASE
    end = start + PLANE_BYTES
    if start < 0 or end > len(donor_data):
        raise ValueError(f'donor plane {name!r} at '
                         f'[0x{start:08x},0x{end:08x}) lies outside the '
                         f'{len(donor_data)} B donor file')
    data = donor_data[start:end]
    actual = hashlib.sha256(data).hexdigest()
    if actual != sha256:
        raise ValueError(f'donor plane {name!r} at 0x{donor_va:08X} does '
                         f'not match its pin: expected {sha256}, got {actual}')
    return data


def inject(blob, spec, donor_path):
    """Inject the hash-pinned donor planes into a chunk blob's zero slots.

    Returns the injected blob; the input is not mutated. Refuses on: a
    donor file whose sha256 differs from ``assets.donor_sha256``; a plane
    slice whose sha256 differs from its pin; a target slot that is not
    zero; a slot outside the blob; a slot layout the labels do not pin as
    contiguous.
    """
    if not isinstance(spec, dict) or 'assets' not in spec:
        raise ValueError('spec has no assets block')
    donor_data = Path(donor_path).read_bytes()
    donor_sha = hashlib.sha256(donor_data).hexdigest()
    expected = spec['assets']['donor_sha256']
    if donor_sha != expected:
        raise ValueError(f'donor file {donor_path} does not match its pin: '
                         f'expected {expected}, got {donor_sha}')
    out = bytearray(blob)
    for name, donor_va, sha256, off in _slots(spec):
        if off < 0 or off + PLANE_BYTES > len(out):
            raise ValueError(f'plane slot for {name!r} at '
                             f'[0x{off:#x},0x{off + PLANE_BYTES:#x}) lies '
                             f'outside the {len(out)} B blob')
        if out[off:off + PLANE_BYTES] != b'\x00' * PLANE_BYTES:
            raise ValueError(f'plane slot for {name!r} at '
                             f'[0x{off:#x},0x{off + PLANE_BYTES:#x}) is not '
                             'zero; refusing to overwrite injected bytes')
        out[off:off + PLANE_BYTES] = _donor_slice(donor_data, donor_va,
                                                  sha256, name)
    return bytes(out)


def receipt_block(donor_path, spec):
    """The receipt's ``v11_assets`` block: donor identity + per-plane pins.

    ``donor_sha256``/``donor_bytes`` describe the donor file on disk; each
    plane records its name, ``donor_va`` (receipt VA convention: lowercase
    hex string), ``blob_offset`` (a byte offset, int, like the receipt's
    ``bytes`` fields) and its sha256 pin — the table a downstream image
    check slices the final build with.
    """
    if not isinstance(spec, dict) or 'assets' not in spec:
        raise ValueError('V1.1 receipt needs the spec carrying the assets '
                         'block')
    donor_data = Path(donor_path).read_bytes()
    return {'donor_sha256': hashlib.sha256(donor_data).hexdigest(),
            'donor_bytes': len(donor_data),
            'planes': [{'name': name,
                        'donor_va': f'0x{donor_va:08x}',
                        'blob_offset': off,
                        'sha256': sha256}
                       for name, donor_va, sha256, off in _slots(spec)]}