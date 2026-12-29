"""Python reference reconstruct of the browser recipe engine.

A mirror of ``web/recipe.js`` (``applyRecipe``/``verify``/``reconstruct``)
and of ``compressMainTail`` in ``web/firmware-codec.js``: the same source
resolution in insertion order, the same refusals, the same error strings.
This module is the test gate for every recipe the repo emits -- a recipe
ships only when it reconstructs to the committed manifest hashes through
these semantics (the R027 gate lives in ``tests/test_recipe_reference.py``).

The browser engine stays the source of truth for behaviour. The vendored
dnfw is used only to decode the official OS inputs -- the same aPLib-vs-raw
discovery the browser's unpacker performs -- and ``dnfw.container.section.
compress`` is the cross-check for the tail codec, never the implementation.
No firmware bytes are written out: ``decode_official`` returns the sections
in memory for reconstruction only.
"""
import base64
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# The house importlib file-load pattern (tools/ is not a package): the same
# reviewed exporter the published browser recipe is generated through, so
# sha/original_data/computed_data are shared, not copied.
_SPEC = importlib.util.spec_from_file_location(
    'recipe_reference_export', ROOT / 'tools' / 'export_browser_recipe.py')
_EXPORT = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_EXPORT)

sha = _EXPORT.sha
original_data = _EXPORT.original_data
computed_data = _EXPORT.computed_data

# Vendored dnfw, the port/mods/image.py sys.path pattern.
_DNFW_SRC = ROOT / 'port' / 'tools' / 'dnfw' / 'src'
if str(_DNFW_SRC) not in sys.path:
    sys.path.insert(0, str(_DNFW_SRC))

from dnfw.firmware.load import load as _load_firmware  # noqa: E402
from dnfw.firmware.verify import verify as _verify_firmware  # noqa: E402


def decode_official(path: Path, name: str) -> dict:
    """Decode one official OS file into browser-engine ``decoded`` form.

    Returns ``{name: {'sections': {3: bytes, 7: bytes}}}``. A section's
    payload is ``Section.unpack()`` when the section is an aPLib stream and
    the raw payload otherwise -- the same discovery the browser's C
    unpacker makes. Raises ValueError on any parse or checksum failure:
    dnfw's own end-to-end verify report must be clean.
    """
    firmware = _load_firmware(Path(path).read_bytes())
    report = _verify_firmware(firmware)
    if not report.ok:
        failed = ', '.join(check.name for check in report.checks if not check.ok)
        raise ValueError(f'{name}: official OS failed integrity checks: {failed}')
    sections = {}
    for section_id in (3, 7):
        section = firmware.container.find(section_id)
        if section is None:
            raise ValueError(f'{name}: official OS lacks section {section_id}')
        payload = section.unpack()
        sections[section_id] = payload if payload is not None else section.raw_payload
    return {name: {'sections': sections}}


def _integer(value, label):
    """The JS ``integer()`` guard: a non-negative safe integer or refusal."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f'Invalid {label}')
    return value


def _verify(data, spec, label):
    """The JS ``verify()``: declared length and sha256, or identity mismatch."""
    if (not isinstance(data, bytes) or len(data) != spec['bytes']
            or sha(data) != spec['sha256']):
        raise ValueError(f'{label}: identity mismatch')


def _reconstruct_operations(spec, sources):
    """The JS ``reconstruct()``: copy/fill/scalar writes, linear and checked.

    Every byte of the output must be explained: zero-size or overrunning
    operations, unknown kinds and unexplained tails are all refusals.
    """
    output = bytearray(_integer(spec.get('bytes'), 'image size'))
    position = 0
    for op in spec['operations']:
        kind = op.get('kind')
        size = _integer(op.get('bytes'), 'operation size')
        if not size or position + size > len(output):
            raise ValueError('Recipe exceeds output bounds')
        if kind == 'copy':
            source = sources.get(op.get('source'))
            offset = _integer(op.get('offset'), 'copy offset')
            if source is None or offset + size > len(source):
                raise ValueError('Recipe copy exceeds source bounds')
            output[position:position + size] = source[offset:offset + size]
        elif kind == 'fill':
            if op.get('value') != 0:
                raise ValueError('Unsupported fill')
        elif kind == 'scalar':
            value = _integer(op.get('value'), 'scalar')
            endian = op.get('endian')
            proof = op.get('provenance')
            if (size not in (1, 2, 4) or endian not in ('big', 'little')
                    or not (isinstance(proof, dict) and proof.get('source'))
                    or value >= 1 << (size * 8)):
                raise ValueError('Invalid scalar write')
            output[position:position + size] = value.to_bytes(size, endian)
        else:
            raise ValueError(f'Unsupported recipe operation: {kind}')
        position += size
    if position != len(output):
        raise ValueError('Recipe leaves unexplained output bytes')
    return bytes(output)


def reconstruct(recipe: dict, decoded: dict | None = None) -> dict[str, bytes]:
    """Mirror of ``applyRecipe`` (web/recipe.js).

    Resolves ``recipe['sources']`` in insertion order -- firmware sections
    from ``decoded``, adapter base64 with donor-hole checks, generated and
    computed artifacts through the reviewed exporter's generators, derived
    sources by recursive reconstruction -- verifies every source against
    its declared ``{bytes, sha256}``, then reconstructs each image.
    Returns ``{image name: bytes}``. Raises ValueError on any refusal.
    """
    sources = {}
    for name, spec in recipe['sources'].items():
        kind = spec['kind']
        if kind == 'firmware':
            inputs = (decoded or {}).get(spec.get('input')) or {}
            data = (inputs.get('sections') or {}).get(spec.get('section'))
        elif kind == 'adapter' and spec.get('provenance') and spec.get('toolchain_sha256'):
            data = base64.b64decode(spec['base64'])
            for hole in spec.get('donor_holes') or []:
                offset = _integer(hole.get('offset'), 'donor offset')
                size = _integer(hole.get('bytes'), 'donor size')
                if not size or offset + size > len(data) or any(data[offset:offset + size]):
                    raise ValueError('Adapter contains an invalid donor hole')
        elif kind == 'generated' and spec.get('provenance'):
            data = original_data(spec.get('generator'))
        elif kind == 'computed' and spec.get('provenance'):
            input_spec = spec.get('input') or {}
            parent = recipe['sources'].get(input_spec.get('source'))
            if not parent or parent.get('kind') != 'firmware':
                raise ValueError('Computed input must be an official OS section')
            data = sources.get(input_spec.get('source'))
            offset = _integer(input_spec.get('offset'), 'computed offset')
            size = _integer(input_spec.get('bytes'), 'computed size')
            if data is None or not size or offset + size > len(data):
                raise ValueError('Computed input exceeds source bounds')
            data = computed_data(spec.get('generator'), data[offset:offset + size])
        elif kind == 'derived' and spec.get('provenance'):
            data = _reconstruct_operations(spec, sources)
        else:
            raise ValueError(f'Unsupported recipe source: {name}')
        _verify(data, spec, name)
        sources[name] = data
    images = {}
    for name, spec in recipe['images'].items():
        output = _reconstruct_operations(spec, sources)
        _verify(output, spec, name)
        images[name] = output
    return images


def _clz32(value: int) -> int:
    """``Math.clz32`` for 32-bit unsigned values."""
    return 32 - value.bit_length()


def _gamma_cost(value: int) -> int:
    """The JS ``gammaCost``: ``2 * (31 - clz32(value))``."""
    return 2 * (31 - _clz32(value))


def _compress_main_tail(data: bytes) -> bytes:
    """Exact mirror of ``compressMainTail`` (web/firmware-codec.js).

    The greedy/lazy aPLib packer the worker uses for the staged MAIN tail:
    same cost model, same hash-chain walk, same lazy lookahead, same bit
    layout. The match scan compares in 32-byte slices first (the
    ``aplibpack._run`` trick) so long runs stay at C speed; the predicate --
    and therefore every decision -- is the JS byte loop's. Cross-check:
    ``dnfw.container.section.compress(3, 0x402FAF54, data).stored``.
    """
    FAR, BIAS, MAX_MATCH = 3328, 767, 2048
    WINDOW = (1 << 20) - 4096
    size = len(data)
    output = bytearray(size * 2 + 64)
    head = [-1] * 65536
    previous = [-1] * size
    used = 8
    tag_position = -1
    tag_bits = 0

    def bit(value):
        nonlocal used, tag_position, tag_bits
        if tag_bits == 0:
            tag_position = used
            used += 1
            tag_bits = 8
        if value:
            output[tag_position] |= 1 << (tag_bits - 1)
        tag_bits -= 1

    def gamma(value):
        for k in range(30 - _clz32(value), -1, -1):
            bit((value >> k) & 1)
            bit(k == 0)

    def run(start, other, cap):
        """Common-prefix length of data[start:] and data[other:], capped."""
        n = 0
        while (n + 32 <= cap
               and data[start + n:start + n + 32] == data[other + n:other + n + 32]):
            n += 32
        while n < cap and data[start + n] == data[other + n]:
            n += 1
        return n

    def match_cost(offset, length, last):
        base = length - 1 - (1 if offset > FAR else 0)
        return (1
                + (2 if offset == last else _gamma_cost((offset + BIAS) >> 8) + 8)
                + (2 if base <= 3 else 2 + _gamma_cost(base - 2)))

    def best(position, cap, last):
        best_offset = best_length = best_cost = 0

        def consider(offset):
            nonlocal best_offset, best_length, best_cost
            length = run(position - offset, position, cap)
            if length < (3 if offset > FAR else 2):
                return
            cost = match_cost(offset, length, last)
            if length > best_length or (length == best_length and cost < best_cost):
                best_offset, best_length, best_cost = offset, length, cost

        if 0 < last <= min(position, WINDOW):
            consider(last)
        if position + 2 <= size:
            candidate = head[(data[position] << 8) | data[position + 1]]
            depth = 32
            while candidate >= 0 and depth:
                if position - candidate > WINDOW:
                    break
                consider(position - candidate)
                if best_length >= cap:
                    break
                candidate = previous[candidate]
                depth -= 1
        return best_offset, best_length, best_cost

    position, last = 0, 1
    while position < size:
        offset, length, cost = best(position, min(size - position, MAX_MATCH), last)
        if length and position + 1 < size:
            _, alt_length, alt_cost = best(position + 1,
                                           min(size - position - 1, MAX_MATCH), last)
            if alt_length and (9 + alt_cost) * length < cost * (1 + alt_length):
                length = 0
        if length:
            bit(0)
            if offset == last:
                gamma(2)
            else:
                raw = offset + BIAS
                gamma(raw >> 8)
                output[used] = raw & 255
                used += 1
                last = offset
            base = length - 1 - (1 if offset > FAR else 0)
            if base <= 3:
                bit(base >> 1)
                bit(base & 1)
            else:
                bit(0)
                bit(0)
                gamma(base - 2)
            step = length
        else:
            bit(1)
            output[used] = data[position]
            used += 1
            step = 1
        limit = min(position + step, size - 1)
        for k in range(position, limit):
            key = (data[k] << 8) | data[k + 1]
            previous[k] = head[key]
            head[key] = k
        position += step

    bit(0)
    gamma(0x1000002)
    output[used] = 255
    used += 1
    total = used - 8
    checksum = 0
    for k in range(8, used):
        checksum = (checksum + output[k]) & 0xFFFFFFFF
    output[0:4] = total.to_bytes(4, 'big')
    output[4:8] = checksum.to_bytes(4, 'big')
    return bytes(output[:(used + 3) & ~3])


def compress_tail(expanded: bytes, cutoff: int) -> bytes:
    """The staged MAIN image: ``expanded[:cutoff]`` plus the aPLib tail blob.

    Mirrors the worker's postprocess (``web/build-worker.js``):
    ``compressMainTail`` runs on ``expanded[cutoff:]`` and the front is
    prepended verbatim, which reproduces the staged ``main_sha256``
    natively. The blob equals ``dnfw.container.section.compress(3,
    0x402FAF54, tail).stored`` byte for byte.
    """
    if not 0 < cutoff < len(expanded):
        raise ValueError('Invalid MAIN tail cutoff')
    return expanded[:cutoff] + _compress_main_tail(expanded[cutoff:])