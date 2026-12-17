"""Verify/apply core for the V1.0 spec-driven mod layer.

Consumes the vendored, pin-verified specs from :mod:`port.mods.specs` and
patches the expanded R028 MAIN projection in place (BASE ``0x40000400``;
3,841,984 bytes for the R028 parent). The stage refuses on any
guard/stock mismatch: nothing is written unless the image still matches the
spec it claims to patch, and each edit's stock bytes are re-checked
immediately before its write.
"""

BASE = 0x40000400


def _va(value) -> int:
    """Normalize a spec VA: plain ints or hex strings (``'0x…'`` or bare hex)."""
    return int(value, 0) if isinstance(value, str) else int(value)


def _mismatches(image, entries, hex_key: str, label: str) -> list[str]:
    issues = []
    for entry in entries:
        va = _va(entry['va'])
        expected = bytes.fromhex(entry[hex_key])
        off = va - BASE
        if off < 0 or off + len(expected) > len(image):
            issues.append(f'{label} @ 0x{va:08X}: {len(expected)} bytes '
                          f'lie outside the image')
            continue
        actual = bytes(image[off:off + len(expected)])
        if actual != expected:
            issues.append(f'{label} @ 0x{va:08X}: expected {expected.hex()}, '
                          f'got {actual.hex()}')
    return issues


def verify(image: bytes, spec: dict) -> list[str]:
    """Return one issue string per guard/edit-stock mismatch; empty means clean.

    ``image`` is the expanded MAIN projection indexed from :data:`BASE`.
    """
    return (_mismatches(image, spec['guards'], 'bytes', 'guard')
            + _mismatches(image, spec['edits'], 'stock', 'edit stock'))


def apply(image: bytearray, spec: dict, mod_id: str) -> None:
    """Apply every edit of ``spec`` to ``image`` in place.

    Refuses with :exc:`ValueError` on any guard/stock mismatch: the whole
    spec is verified before the first write, and each edit's stock bytes are
    re-checked immediately before that edit is written.
    """
    issues = verify(image, spec)
    if issues:
        joined = '\n  '.join(issues)
        raise ValueError(f'{mod_id}: refusing to apply; image does not '
                         f'match spec:\n  {joined}')
    for edit in spec['edits']:
        va = _va(edit['va'])
        stock = bytes.fromhex(edit['stock'])
        new = bytes.fromhex(edit['new'])
        if len(new) != len(stock):
            raise ValueError(f'{mod_id}: edit @ 0x{va:08X} changes length '
                             f'({len(stock)} -> {len(new)} bytes); refusing')
        off = va - BASE
        if off < 0 or off + len(stock) > len(image):
            raise ValueError(f'{mod_id}: edit @ 0x{va:08X} lies outside '
                             f'the image; refusing')
        # Re-check immediately before writing: never patch around a difference.
        if bytes(image[off:off + len(stock)]) != stock:
            raise ValueError(f'{mod_id}: edit @ 0x{va:08X} stock bytes '
                             f'changed under apply; refusing to write')
        image[off:off + len(stock)] = new


def chunk_of(spec: dict) -> tuple[int, bytes]:
    """Return the chunk RAM VA and blob from the spec's ``code`` block."""
    code = spec['code']
    return _va(code['va']), bytes.fromhex(code['blob'])
