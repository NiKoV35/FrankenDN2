"""Image primitives for the V1.0 spec-driven mod layer.

Everything the placement scanner (Task 7) and the stage build (Task 8) need
to touch the R028 staged parent as *bytes*:

* :func:`expand` — verified expansion of the staged parent back to the
  expanded MAIN projection. Reads ``main-os.bin`` + ``build-receipt.json``,
  verifies the staged tail length, the entry wrapper at ``CAVE`` (rebuilt
  with :func:`wrapper_bytes` and compared byte-for-byte), the receipt's
  ``boot_tail`` metadata, and the ``R028`` build-id marker, then depacks the
  tail with the vendored dnfw aPLib codec and returns front + tail. Raises
  :exc:`ValueError` on any mismatch — the stage never patches around a
  difference.
* :func:`wrapper_bytes` — the exact OS 1.11 entry wrapper encoding, copied
  verbatim from ``port/sem-filter/tree/scripts/build_dn2_recovery_tail.py``
  (hex string + two ``>I`` length operands: ``stored//4`` at offset 22,
  ``expanded`` at offset 54). Not re-derived.
* :func:`stamp` — replaces the parent's ``R028`` build-id at ``STAMP_VA``
  with the V1.0 image's own 4-byte id.
* :func:`runtime_slice` — the sampler runtime blob the V1.0 stage shares
  with R028 (``RUNTIME_SOURCE``/``RUNTIME_BYTES``), whose ``MARKER_OFFSET``
  carries the build-id.

The vendored dnfw (``port/tools/dnfw/src``, same source the R-chain uses)
is reached by ``sys.path`` insertion; only ``dnfw.codec.aplib`` is consumed
here — ``dnfw.container.section.compress`` is the Task 8 recompression path.
"""

import hashlib
import json
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_DNFW_SRC = ROOT/'port/tools/dnfw/src'
if str(_DNFW_SRC) not in sys.path:
    sys.path.insert(0, str(_DNFW_SRC))

from dnfw.codec import aplib  # noqa: E402

BASE = 0x40000400
CUT = 0x402FAF54
CAVE = 0x4028DA70
CAVE_BYTES = 136
ENTRY = 0x400004E8
DEPACK = 0x40136540
SCRATCH = 0x47A58000
RUNTIME_LIMIT = 0x47AD0000
RUNTIME_SOURCE = 0x4033259C
RUNTIME_BYTES = 490996
MARKER_OFFSET = 0x4DA0C
STAMP_VA = 0x4037FFA8
BOOTSTRAP_JMP_VA = 0x403AA3B8
BOOTSTRAP_JMP_STOCK = bytes.fromhex('4ef94030b980')
GRAFT = 0x4030B980

# The exact independently assembled wrapper, hex copied verbatim from
# build_dn2_recovery_tail.py wrapper_bytes() (80 bytes; the receipt's
# boot_tail.wrapper_bytes/wrapper_sha256 pin it on the real parent).
_WRAPPER_HEX = (
    '4fefffc448d77fff41f9402faf5443f947a58000203c00000000'
    '22d8538066fa4879402faf54487947a580004eb940136540508f'
    '0c8000000000660e4cd77fff4fef003c4ef9400004e84ac860fc0000')

_MARKER = b'R028'
_SECTION_HEADER = 8
_STORED_ALIGN = 4  # compressed sections are zero-padded to this


def sha(data: bytes) -> str:
    """sha256 hex digest of ``data``."""
    return hashlib.sha256(data).hexdigest()


def wrapper_bytes(stored: int, expanded: int) -> bytes:
    """The exact staged-image entry wrapper for a tail of these lengths.

    Guards and encoding copied verbatim from the reference
    ``wrapper_bytes()``: ``stored//4`` (aPLib word count) at offset 22 and
    ``expanded`` at offset 54, both big-endian ``>I``.
    """
    if stored <= 8 or stored % 4 or not 0 < expanded <= 0x800000:
        raise ValueError('invalid tail lengths')
    code = bytearray.fromhex(_WRAPPER_HEX)
    struct.pack_into('>I', code, 22, stored // 4)
    struct.pack_into('>I', code, 54, expanded)
    return bytes(code)


def expand(parent: Path) -> bytes:
    """Verify and expand the R028 staged parent; return the MAIN projection.

    ``parent`` holds ``main-os.bin`` (staged: front + stored tail blob) and
    ``build-receipt.json``. Refuses with :exc:`ValueError` unless the staged
    tail length, the rebuilt wrapper at ``CAVE``, the receipt's ``boot_tail``
    metadata (``stored_bytes``, ``expanded_tail_bytes``, ``stored_sha256``,
    ``tail_sha256``), the expanded length, and the ``R028`` build-id marker
    all match. The parent is never written to.
    """
    raw = (parent/'main-os.bin').read_bytes()
    receipt = json.loads((parent/'build-receipt.json').read_text())
    meta = receipt['boot_tail']

    front = raw[:CUT - BASE]
    blob = raw[CUT - BASE:]
    stored = len(blob)
    if stored != meta['stored_bytes']:
        raise ValueError(f'staged tail length {stored} != receipt '
                         f'stored_bytes {meta["stored_bytes"]}')
    if sha(blob) != meta['stored_sha256']:
        raise ValueError('staged tail blob does not match its receipt '
                         'stored_sha256')

    wrapper = wrapper_bytes(stored, meta['expanded_tail_bytes'])
    if raw[CAVE - BASE:CAVE - BASE + len(wrapper)] != wrapper:
        raise ValueError('entry wrapper mismatch at CAVE')

    # The stored blob is a compressed section: [u32 stream length][u32 sum]
    # + stream, zero-padded to a 4-byte multiple. The header belongs to the
    # section, not the aPLib stream (see dnfw container/section.py).
    declared = int.from_bytes(blob[0:4], 'big')
    padding = stored - _SECTION_HEADER - declared
    if not 0 <= padding < _STORED_ALIGN:
        raise ValueError('staged tail header length out of range')
    tail = aplib.depack(blob[_SECTION_HEADER:_SECTION_HEADER + declared])

    if len(tail) != meta['expanded_tail_bytes']:
        raise ValueError(f'depacked tail {len(tail)} bytes != receipt '
                         f'expanded_tail_bytes {meta["expanded_tail_bytes"]}')
    if sha(tail) != meta['tail_sha256']:
        raise ValueError('depacked tail does not match its receipt '
                         'tail_sha256')

    expanded = front + tail
    if len(expanded) != meta['expanded_main_bytes']:
        raise ValueError(f'expanded projection {len(expanded)} bytes != '
                         f'receipt expanded_main_bytes '
                         f'{meta["expanded_main_bytes"]}')
    if expanded[STAMP_VA - BASE:STAMP_VA - BASE + len(_MARKER)] != _MARKER:
        raise ValueError('R028 build-id marker not found at STAMP_VA')
    return expanded


def stamp(expanded: bytearray, after: bytes) -> None:
    """Replace the parent's ``R028`` build-id at ``STAMP_VA`` with ``after``.

    Refuses (assertion) unless the image still carries ``R028`` there and
    ``after`` is exactly 4 bytes — a wrong ``before`` means this is not the
    parent projection, or it is already stamped.
    """
    off = STAMP_VA - BASE
    assert bytes(expanded[off:off + 4]) == _MARKER, \
        f'stamp: expected {_MARKER!r} build-id at 0x{STAMP_VA:08X}'
    assert len(after) == 4, f'stamp: replacement must be 4 bytes, got {len(after)}'
    expanded[off:off + 4] = after


def runtime_slice(expanded: bytes) -> bytes:
    """The sampler runtime blob shared with R028 (``RUNTIME_SOURCE``/size)."""
    off = RUNTIME_SOURCE - BASE
    return expanded[off:off + RUNTIME_BYTES]
