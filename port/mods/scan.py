"""Placement scanner for the V1.0 spec-driven mod layer (Task 7).

Rule source: ``docs/verification/v1-cave-spike.md`` (committed; the spike's
scratch scripts are throwaway). This module encodes the spike §6 exclusion
rule set X1..X7 mechanically; X8 (dnfw classify gate) and X9 (semantic
scrutiny with ±256 B context dumps) are judgment gates that cannot be
encoded — they remain manual methodology steps. **CLEAN is necessary, not
sufficient**: the spike proved zero verified-free cave space on the R028
parent (32 reconciled candidates, all rejected), so per ledger ruling B3
:func:`plan` encodes the §4–§5 **append placement layout** (needs placed
contiguously past the parent image end, computed from the parent, never
hardcoded) and the scan is retained only as the conservative cross-check.
No placement here ever consumes cave space.

Deterministic: same parent → same plan. Stdlib only. Sibling modules are
imported by bare name after a ``sys.path`` insertion of this directory
(the Task 8 stage convention; no package ``__init__.py``).
"""

import bisect
import json
import re
import sys
from pathlib import Path

_MODS_DIR = Path(__file__).resolve().parent
if str(_MODS_DIR) not in sys.path:
    sys.path.insert(0, str(_MODS_DIR))

import image as v1_image  # noqa: E402

BASE = v1_image.BASE
GRAFT = v1_image.GRAFT
RUNTIME_SOURCE = v1_image.RUNTIME_SOURCE
RUNTIME_BYTES = v1_image.RUNTIME_BYTES

#: A placement extent: ``(va, length)`` in image VA space (offset from
#: :data:`BASE` added by the scanner).
Extent = tuple[int, int]

# Spike §1/§6: candidate runs are maximal all-zero runs >= 64 B.
MIN_RUN_BYTES = 64
_MIN_RUN_RE = re.compile(rb'\x00{%d,}' % MIN_RUN_BYTES)

# Spike §6 X3 — SDRAM-initializer source band, read by the boot init copy
# 0x4000045C..0x400004B0 (the code-caves.md .data/BSS-initializer trap).
# True extent measured by the spike (the doc's ~0x402E2000 estimate was
# imprecise); the band runs up to the graft. All-zero in the expanded
# projection because boot zero-fills SDRAM from it.
SDRAM_INIT_SOURCE = 0x402FC000
SDRAM_INIT_END = GRAFT  # 0x4030B980

# Spike §6 X4 — wrapper band: the entry wrapper at CAVE 0x4028DA70/136 B
# plus margin.
WRAPPER_BAND = (0x4028DA00, 0x4028DB00)

# Spike §6 X5 — usbprobe band.
USBPROBE_BAND = (0x402CF52C, 0x402CF8AC)

# Spike §6 X6 — fn_new_map guard bands [E, E+0x100) per first-column entry.
FN_MAP_GUARD_BYTES = 0x100


class PlacementError(Exception):
    """A need cannot be placed, or a placement violates a cross-check."""


def free_runs(image: bytes) -> list[Extent]:
    """Maximal all-zero runs >= :data:`MIN_RUN_BYTES`, VA-ordered.

    ``image`` is the expanded MAIN projection indexed from :data:`BASE`;
    a run at image offset ``o`` of length ``n`` is ``(BASE + o, n)``.
    Runs are maximal — a sub-run of an excluded run is not separately
    available (spike §6).
    """
    return [(BASE + m.start(), m.end() - m.start())
            for m in _MIN_RUN_RE.finditer(image)]


def _pointer_hits(image: bytes, intervals: list[Extent]) -> set[Extent]:
    """X7 (spike §6): the intervals a word of ``image`` points into.

    A word counts in either form: (i) a 4-byte-aligned word, or (ii) an
    unaligned-start word whose leading byte is ``0x40``. Both forms are
    found by walking every offset whose leading byte is ``0x40`` — every
    VA in this image space begins with ``0x40``, so any word targeting an
    interval here has that leading byte. Validated behavior: aligned AND
    unaligned-start hits exclude a run from CLEAN (aligned-only would give
    135 runs / 35,353 B; the full rule reproduces the spike's 102 /
    22,695 B). ``intervals`` are expected disjoint (free-run output or
    plan output).
    """
    ordered = sorted(intervals)
    starts = [va for va, _ in ordered]
    hits = set()
    pos = image.find(0x40)
    while pos != -1:
        if pos + 4 <= len(image):
            value = int.from_bytes(image[pos:pos + 4], 'big')
            i = bisect.bisect_right(starts, value) - 1
            if i >= 0 and value < starts[i] + ordered[i][1]:
                hits.add(ordered[i])
        pos = image.find(0x40, pos + 1)
    return hits


def _exclusion_bands(image: bytes, parent: Path) -> list[tuple[int, int]]:
    """X1..X6 exclusion bands from the parent's own artifacts + constants.

    * X1 receipt copy sources — ``[source, source+bytes)`` per
      ``build-receipt.json`` ``copies`` entry (5 ranges on r028-p2), plus
      the defensive companion: in-image first-column addresses of
      ``ram_map.txt`` excluded as 4-byte points. The spike verified
      ram_map.txt holds no in-image addresses (probe P2: all pairs are RAM
      destinations), so that companion excludes nothing on r028-p2; it
      keeps a future parent that does name one conservative.
    * X2 runtime source (ruling A3/B4) — the FULL bootstrap copy range
      ``[RUNTIME_SOURCE, RUNTIME_SOURCE + RUNTIME_BYTES)`` =
      0x4033259C..0x403AA390, superseding the older narrower
      ``..0x403AA310`` figure.
    * X3 SDRAM-initializer source band (see :data:`SDRAM_INIT_SOURCE`).
    * X4 wrapper band, X5 usbprobe band (see constants).
    * X6 fn_new_map guard bands ``[E, E+0x100)`` per first-column entry.
    """
    receipt = json.loads((parent/'build-receipt.json').read_text())
    if 'copies' not in receipt:
        raise ValueError('build-receipt.json has no "copies" table')
    bands = []
    for copy in receipt['copies']:  # X1
        source = int(copy['source'], 16)
        bands.append((source, source + copy['bytes']))
    limit = BASE + len(image)
    for line in (parent/'ram_map.txt').read_text().splitlines():  # X1 companion
        source = int(line.split()[0], 16)
        if BASE <= source < limit:
            bands.append((source, source + 4))
    for line in (parent/'fn_new_map.txt').read_text().splitlines():  # X6
        entry = int(line.split()[0], 16)
        bands.append((entry, entry + FN_MAP_GUARD_BYTES))
    bands.append((RUNTIME_SOURCE, RUNTIME_SOURCE + RUNTIME_BYTES))  # X2
    bands.append((SDRAM_INIT_SOURCE, SDRAM_INIT_END))               # X3
    bands.append(WRAPPER_BAND)                                      # X4
    bands.append(USBPROBE_BAND)                                     # X5
    return bands


def cross_reference(image: bytes, runs: list[Extent],
                    parent: Path) -> list[Extent]:
    """Apply the spike §6 rules X1..X7 to ``runs``; return the CLEAN list.

    Drops any run overlapping an :func:`_exclusion_bands` range (X1..X6)
    or targeted by a word of ``image`` (X7 pointer cross-check). Order is
    preserved. Missing/malformed parent artifacts raise (refuse) rather
    than degrade the scan.

    X8 (dnfw classify) and X9 (semantic scrutiny) are not encoded here —
    they need tooling and judgment, and the spike showed dnfw passes ≠
    free. Per ruling B3 no placement consumes CLEAN space; this function
    is the conservative cross-check :func:`plan` runs on every call.
    """
    bands = _exclusion_bands(image, parent)
    kept = [run for run in runs
            if not any(run[0] < hi and lo < run[0] + run[1]
                       for lo, hi in bands)]
    hits = _pointer_hits(image, kept)
    return [run for run in kept if run not in hits]


def _validate_needs(needs: list[tuple[str, int]]) -> None:
    seen = set()
    for name, size in needs:
        if (not isinstance(size, int) or isinstance(size, bool)
                or size < 1):
            raise ValueError(f'need size must be a positive int: '
                             f'{name!r} -> {size!r}')
        if name in seen:
            raise ValueError(f'duplicate need name {name!r}')
        seen.add(name)


def place(runs: list[Extent],
          needs: list[tuple[str, int]]) -> dict[str, Extent]:
    """First-fit placement of ``needs`` into ``runs`` → name → Extent.

    Needs are placed in the given order; each takes the first available
    run (in list order) with at least the needed bytes, at the run's
    start VA, and any remainder stays available for later needs (classic
    first-fit). Raises :exc:`PlacementError` naming the first unplaceable
    need, and :exc:`ValueError` on a non-positive size or duplicate name.
    ``runs`` is not mutated; repeated calls are deterministic.

    Alignment is not enforced here: the placement the stage uses
    (:func:`plan`, ruling B3) is 4-aligned by construction, and any future
    cave-placement caller aligns its own runs.
    """
    _validate_needs(needs)
    available = list(runs)
    placed = {}
    for name, size in needs:
        for i, (va, length) in enumerate(available):
            if length >= size:
                placed[name] = (va, size)
                if length > size:
                    available[i] = (va + size, length - size)
                else:
                    available.pop(i)
                break
        else:
            if available:
                bva, blen = max(available, key=lambda run: run[1])
                detail = (f'{len(available)} runs remain, largest '
                          f'0x{bva:08X}+{blen}')
            else:
                detail = 'no runs remain'
            raise PlacementError(f'no free run fits need {name!r} '
                                 f'({size} B): {detail}')
    return placed


def _crosscheck_append(image: bytes, placed: dict[str, Extent],
                       runs: list[Extent], clean: list[Extent]) -> None:
    """Ruling B3 conservative cross-checks on an append layout.

    Refuses (:exc:`PlacementError`) if any planned extent overlaps a
    scanned run — free or CLEAN: the append layout never consumes cave
    space (spike §4: "No caves are used") — or if any word of the parent
    image points into the planned region (X7 methodology extended to the
    append range: a stock reference there would make the append unsafe).
    """
    for name, (va, size) in placed.items():
        for label, candidates in (('free', runs), ('clean', clean)):
            for rva, rlength in candidates:
                if va < rva + rlength and rva < va + size:
                    raise PlacementError(
                        f'append extent for {name!r} (0x{va:08X}+{size}) '
                        f'overlaps {label} run 0x{rva:08X}+{rlength}; the '
                        f'append layout must not consume cave space '
                        f'(spike §4)')
    hits = _pointer_hits(image, list(placed.values()))
    if hits:
        detail = ', '.join(f'0x{va:08X}+{length}'
                           for va, length in sorted(hits))
        raise PlacementError(
            f'parent image words point into the planned append region '
            f'({detail}); refusing (spike §6 X7 extended to the append '
            f'range)')


def plan(parent: Path, needs: list[tuple[str, int]]) -> dict[str, Extent]:
    """Deterministic placement plan consumed by the stage (Task 8).

    Ruling B3: the spike proved no verified-free cave placement exists,
    so this encodes the spike §4–§5 **append layout** — needs placed
    contiguously, in the given order, past the parent image end
    ``BASE + len(image)`` (0x403AA3C0 for the r028-p2 parent; new end
    0x403AB0F8 for the V1 need set), every extent 4-byte aligned. Nothing
    is hardcoded from the spike: the layout is computed from the expanded
    parent, so a future parent with a different image end re-anchors
    automatically.

    Pipeline: ``expand`` (refuses on any parent mismatch) → ``free_runs``
    → ``cross_reference`` (X1..X7) → append layout → :func:`_crosscheck_append`
    (no extent overlaps a scanned run; no parent word targets the
    appended region). Same parent → same result.
    """
    _validate_needs(needs)
    image = v1_image.expand(parent)
    runs = free_runs(image)
    clean = cross_reference(image, runs, parent)
    placed = {}
    cursor = BASE + len(image)
    for name, size in needs:
        va = (cursor + 3) & ~3  # 4-byte aligned (spike §4)
        placed[name] = (va, size)
        cursor = va + size
    _crosscheck_append(image, placed, runs, clean)
    return placed
