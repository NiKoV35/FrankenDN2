#!/usr/bin/env python3
"""V1.0 mod-layer stage: R028 parent + vendored dnfw specs -> V1.0 image.

Builds FrankenDN2 V1.0 (R028 + sendloop, directjump, midiarp,
reloadconfirm, lfolength) from the R028 stage output as parent, per
``docs/superpowers/specs/2026-12-16-v1-r028-mods-design.md`` §Design:

1. Verify the parent by receipt hashes only — receipt ``main_sha256`` ==
   staged bytes, structural expansion via :func:`image.expand` (boot-tail
   metadata, wrapper, ``R028`` marker, depack), the ``R028`` runtime
   marker, and a cross-check of the staged + expanded hashes against
   ``releases/r028.json`` when the manifest is reachable from the repo
   root. The expanded projection is then verified against the receipt's
   ``expanded_main_sha256`` and consumed as the working image (the
   R-chain stage convention: ``build_revision``'s PatchContext reads the
   ``expanded/`` projection the same way).
2. Apply the selected specs in the fixed order via :func:`apply`
   (refuse-on-mismatch guards and per-edit stock re-checks). Chunked-ness
   is the presence of a ``code`` key (ledger ruling A1): a sendloop-only
   build skips chunk planning and the copier entirely.
3. Stamp the build-id (``V1.0``/``PRF1``) via :func:`image.stamp`.
4. Place the copier + chunk extents ONLY through :func:`scan.plan`
   (ledger rulings B1/B3 append layout past the parent image end; the
   plan extents map to the copier's ``(src, dst, len)`` triples). The
   generator's version-scoped budget refuses (``ValueError``) rather
   than splitting: 128 B for the V1.0--V1.4 five extents, 160 B for
   V1.5's six (:func:`copier.reservation`). Retarget the bootstrap jmp at
   :data:`image.BOOTSTRAP_JMP_VA`, guarded by
   :data:`image.BOOTSTRAP_JMP_STOCK` (ledger ruling B2: refuse on any
   mismatch — never patch around it).
5. Re-compress the tail once (``compress(3, CUT, tail)``), check the
   scratch limits and the depack roundtrip, rebuild the wrapper with the
   COMPUTED appended-tail length via :func:`image.wrapper_bytes`, stage
   front + blob, and verify re-expansion of the staged image equals the
   intended projection.
6. Write the outputs + receipt (``stage_identity`` pattern) outside the
   repo. Any mismatch/refusal raises before anything is written to
   ``--out``; ``--out`` must not already exist.

``--proof-zone`` (Task 13 flash 1) applies no spec edits: a
:func:`copier.generate_fill` copier over ``0x46790000..0x467EFFFF`` with
pattern ``0xA5``, stamp ``PRF1``, receipt ``build='V1.0-PROOF'``,
``mods_applied=[]``, and the zone recorded as a single fill extent.

``--v1.1`` builds V1.1 = the five dnfw mods followed by the ``specs_v11``
UI mods (groupsep, uileds, sampfix), stamp ``V1.1``. ``--mods``/``--proof-zone``
are refused under ``--v1.1``. The ``v11=False`` path is byte-identical to
V1.0.

``--v1.2`` builds V1.2 = the four dnfw mods MINUS sendloop (``specs.SPECS_V12``:
the owner's hardware A/B of 2026-12-28 pinned sendloop as the meter-lag
regression cause; its removal fixed the lag) followed by the same ``specs_v11``
UI mods, stamp ``V1.2``.

``--v1.3`` builds V1.3 = the V1.2 set followed by the ``specs_v13`` sysmeter
(the dn2-wishes SYSTEM METER port, CPU+RAM scope; owner hotkey: a 2 s VOICE
hold opens it, NO closes it), stamp ``V1.3``.

``--v1.4`` builds V1.4 = the V1.3 set followed by ``specs_v14`` plockfix --
the pure revert of sampfix Fix A's three held-trig defer-tail redirects (the
parameter-lock screen-escape fix: Fix A's trampoline cleared the busy byte
that gates the p-lock locked-value display on every parameter move while a
trig was held; owner hardware bisect 2026-12-30: bug introduced in the V1.1
line, V1.0 clean), stamp ``V1.4``. ``--mods``/``--proof-zone`` are refused
under ``--v1.4``; ``--v1.1``/``--v1.2``/``--v1.3``/``--v1.4`` are pairwise
mutually exclusive.

``--v1.5`` builds V1.5 = the V1.4 set followed by ``specs_v15`` lfowaves --
dnfw's LFO-waves mod (seven new LFO waveforms -- STEP, PULS, NOIS, TRAP and
three swappable wavetables -- after RAND, with waveform-derived glyphs;
upstream hardware-passed 2026-09-17; Approach A: the upstream blob placed
byte-identical at its assembled VAs, the six parameter-table fills baked at
conversion), stamp ``V1.5``. The chunk span grows to
``0x46780000..0x467EFFFF`` (six extents). ``--mods``/``--proof-zone`` are
refused under ``--v1.5``; ``--v1.1``--``--v1.5`` are pairwise mutually
exclusive.

``--v1.6`` builds V1.6 = the V1.5 set followed by ``specs_v16`` switchfix --
the sample-to-native machine-switch display fix (one 6-byte jsr retarget of
the setter's change branch at 0x4004CC9A onto a chunk-RAM hook that
snapshots the current page-view entry at the switch and, once the machine
menu has left the list, reloads the new current entry's parameters with the
stock vtable[6] call -- stock's two-press menu flow preserved), stamp
``V1.6``. The chunk span
grows to ``0x46780000..0x467FFFFF`` (seven extents). ``--mods``/``--proof-zone``
are refused under ``--v1.6``; ``--v1.1``--``--v1.6`` are pairwise mutually
exclusive.

Stdlib + the vendored dnfw codec only. Sibling modules (``specs``,
``apply``, ``copier``, ``image``, ``scan``) are imported by bare name
after a ``sys.path`` insertion of this directory, so the stage is
standalone and works from both the repo and the public-bank projection.
"""

import argparse
import copy
import json
import shutil
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_MODS_DIR = Path(__file__).resolve().parent
_DNFW_SRC = ROOT/'port/tools/dnfw/src'
for _path in (_DNFW_SRC, _MODS_DIR):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from dnfw.codec import aplib  # noqa: E402
from dnfw.container.section import compress  # noqa: E402

import apply as v1_apply  # noqa: E402
import copier as v1_copier  # noqa: E402
import image as v1_image  # noqa: E402
import scan as v1_scan  # noqa: E402
import specs as v1_specs  # noqa: E402
import specs_v11 as v11_specs  # noqa: E402
import specs_v13 as v13_specs  # noqa: E402
import specs_v14 as v14_specs  # noqa: E402
import specs_v15 as v15_specs  # noqa: E402
import specs_v16 as v16_specs  # noqa: E402

BASE = v1_image.BASE
CUT = v1_image.CUT
SECTION_HEADER = 8  # compressed-section header (dnfw container/section.py)

# --proof-zone (Task 13 flash 1): the chunk zone filled to prove it free.
# Endpoints 0x46790000..0x467EFFFF are the values repeated across the design
# doc (§Risks), review focus 4, the spike report, and the Task 13 brief, and
# they span 0x60000 B — covering all four chunk RAM VAs (0x46790000,
# 0x467B0000, 0x467D0000, 0x467E0000). The Task 8 brief's "(0x6000 B)"
# gloss is a one-digit arithmetic slip against those endpoints (same class
# as the wrapper "96 vs 80" typo corrected in 0cbfccb); the endpoints bind.
PROOF_ZONE_VA = 0x46790000
PROOF_ZONE_BYTES = 0x60000  # 0x46790000..0x467EFFFF inclusive
PROOF_PATTERN = 0xA5
PROOF_ID = 'proof-zone'

# Receipt VA fields follow the receipt convention: lowercase hex strings.
def _va_hex(va: int) -> str:
    return f'0x{va:08x}'


def _check_out(out: Path, parent: Path) -> None:
    """--out must be new, outside the repo, and outside the read-only parent."""
    if out.exists():
        raise FileExistsError(f'Refusing to overwrite {out}; --out must not exist')
    if out == ROOT or ROOT in out.parents:
        raise ValueError('--out must be outside the source repository')
    if parent in out.parents:
        raise ValueError('--out must be outside the parent directory')


def _select_mods(mods, proof_zone: bool) -> tuple[str, ...]:
    """Normalize --mods to the fixed spec order; refuse bad input.

    ``None`` selects all five (default); a comma-separated string (or
    sequence) selects a subset, always applied in the fixed order
    ``specs.SPECS``. ``--proof-zone`` applies no specs and must not be
    combined with an explicit selection.
    """
    if proof_zone:
        if mods is not None:
            raise ValueError('--proof-zone applies no spec edits; '
                             '--mods must not be combined with it')
        return ()
    if mods is None:
        return v1_specs.SPECS
    tokens = ([t.strip() for t in mods.split(',')] if isinstance(mods, str)
              else list(mods))
    tokens = [t for t in tokens if t]
    if not tokens:
        raise ValueError('--mods selects no mods; name at least one')
    unknown = sorted({t for t in tokens if t not in v1_specs.SPECS})
    if unknown:
        raise ValueError(f'unknown mod(s) in --mods: {", ".join(unknown)}')
    if len(set(tokens)) != len(tokens):
        raise ValueError('duplicate mod in --mods')
    return tuple(name for name in v1_specs.SPECS if name in set(tokens))


def _verify_parent(parent: Path) -> tuple[bytes, dict, bytes]:
    """Verify the R028 parent by receipt hashes; return (staged, receipt, expanded).

    Refuses unless the receipt is an R028 build, the staged ``main-os.bin``
    matches the receipt's ``main_sha256``, structural expansion succeeds
    (boot-tail metadata, wrapper, marker, depack — :func:`image.expand`),
    the runtime carries the ``R028`` marker, and — when
    ``releases/r028.json`` is reachable from the repo root — the staged and
    expanded hashes match the manifest's reviewed outputs.
    """
    receipt = json.loads((parent/'build-receipt.json').read_text())
    if receipt.get('build') != 'R028':
        raise ValueError(f'parent receipt build {receipt.get("build")!r} '
                         f'!= R028; wrong parent')
    staged = (parent/'main-os.bin').read_bytes()
    if v1_image.sha(staged) != receipt['main_sha256']:
        raise ValueError('parent staged main-os.bin does not match its '
                         'receipt main_sha256')
    expanded = v1_image.expand(parent)
    runtime = v1_image.runtime_slice(expanded)
    if runtime[v1_image.MARKER_OFFSET:v1_image.MARKER_OFFSET + 4] != b'R028':
        raise ValueError('R028 runtime marker not found at the runtime '
                         'MARKER offset')
    release = ROOT/'releases'/'r028.json'
    if release.is_file():
        outputs = json.loads(release.read_text())['outputs']
        if outputs['main_sha256'] != v1_image.sha(staged):
            raise ValueError('parent staged hash differs from '
                             'releases/r028.json outputs.main_sha256')
        if outputs['expanded_main_sha256'] != v1_image.sha(expanded):
            raise ValueError('parent expanded hash differs from '
                             'releases/r028.json outputs.expanded_main_sha256')
    return staged, receipt, expanded


def _load_projection(parent: Path, receipt: dict) -> bytes:
    """The expanded projection as the working image, verified by receipt hash."""
    projection = (parent/'expanded'/'main-os.bin').read_bytes()
    expected = receipt['boot_tail']['expanded_main_sha256']
    if v1_image.sha(projection) != expected:
        raise ValueError('parent expanded projection does not match its '
                         'receipt boot_tail.expanded_main_sha256')
    return projection


def reexpand(staged: bytes) -> bytes:
    """front + depacked tail of a staged image (compressed-section format)."""
    blob = staged[CUT - BASE:]
    declared = int.from_bytes(blob[0:4], 'big')
    padding = len(blob) - SECTION_HEADER - declared
    if not 0 <= padding < 4:
        raise ValueError('staged tail header length out of range')
    return (staged[:CUT - BASE]
            + aplib.depack(blob[SECTION_HEADER:SECTION_HEADER + declared]))


def build(parent, out, mods=None, proof_zone=False, v11=False,
          v12=False, v13=False, v14=False, v15=False, v16=False) -> dict:
    """Build the V1.0 (or V1.1, V1.2, V1.3, V1.4, V1.5, or V1.6) image from
    the R028 parent; write to ``out``.

    ``v11=True`` builds V1.1: the five dnfw mods followed by the
    ``specs_v11`` UI mods, stamp ``V1.1``. ``v12=True`` builds V1.2: the four
    dnfw mods minus sendloop (``specs.SPECS_V12`` -- the meter-lag fix, owner
    hardware A/B 2026-12-28) followed by the same ``specs_v11`` UI mods, stamp
    ``V1.2``. ``v13=True`` builds V1.3: the V1.2 set followed by the
    ``specs_v13`` sysmeter (the dn2-wishes SYSTEM METER port, CPU+RAM scope,
    owner hotkey: 2 s VOICE hold opens, NO closes), stamp ``V1.3``.
    ``v14=True`` builds V1.4: the V1.3 set followed by ``specs_v14``
    plockfix (the pure revert of sampfix Fix A's three held-trig defer-tail
    redirects -- the parameter-lock screen-escape fix), stamp ``V1.4``.
    ``v15=True`` builds V1.5: the V1.4 set followed by ``specs_v15``
    lfowaves (dnfw's LFO-waves mod -- seven new LFO waveforms + three
    default wavetables, upstream hardware-passed 2026-09-17, Approach A
    byte-identity), stamp ``V1.5``. ``v16=True`` builds V1.6: the V1.5 set
    followed by ``specs_v16`` switchfix (the sample-to-native machine-switch
    display fix), stamp ``V1.6``. All six refuse ``mods`` (no partial
    selection) and ``proof_zone``; the flags are pairwise mutually
    exclusive. The neither-flag path is byte-identical to the V1.0 stage.

    Returns the written receipt dict. Every guard/refusal raises before
    anything is written to ``out``.
    """
    parent, out = Path(parent).resolve(), Path(out).resolve()
    _check_out(out, parent)
    flags = [name for name, on in (('--v1.1', v11), ('--v1.2', v12),
                                   ('--v1.3', v13), ('--v1.4', v14),
                                   ('--v1.5', v15), ('--v1.6', v16)) if on]
    if len(flags) > 1:
        raise ValueError(f'{flags} are mutually exclusive')
    if v11:
        if mods is not None:
            raise ValueError('--v1.1 applies the full mod set (the five dnfw '
                             'mods + the three UI mods); --mods must not be '
                             'combined with it')
        if proof_zone:
            raise ValueError('--v1.1 and --proof-zone are mutually exclusive')
        selected = v1_specs.SPECS + v11_specs.SPECS_V11
    elif v12:
        if mods is not None:
            raise ValueError('--v1.2 applies the full V1.2 mod set (the four '
                             'dnfw mods minus sendloop + the three UI mods); '
                             '--mods must not be combined with it')
        if proof_zone:
            raise ValueError('--v1.2 and --proof-zone are mutually exclusive')
        selected = v1_specs.SPECS_V12 + v11_specs.SPECS_V11
    elif v13:
        if mods is not None:
            raise ValueError('--v1.3 applies the full V1.3 mod set (the V1.2 '
                             'set + the sysmeter); --mods must not be '
                             'combined with it')
        if proof_zone:
            raise ValueError('--v1.3 and --proof-zone are mutually exclusive')
        selected = (v1_specs.SPECS_V12 + v11_specs.SPECS_V11
                    + v13_specs.SPECS_V13)
    elif v14:
        if mods is not None:
            raise ValueError('--v1.4 applies the full V1.4 mod set (the V1.3 '
                             'set + plockfix, the sampfix Fix A revert); '
                             '--mods must not be combined with it')
        if proof_zone:
            raise ValueError('--v1.4 and --proof-zone are mutually exclusive')
        selected = (v1_specs.SPECS_V12 + v11_specs.SPECS_V11
                    + v13_specs.SPECS_V13 + v14_specs.SPECS_V14)
    elif v15:
        if mods is not None:
            raise ValueError('--v1.5 applies the full V1.5 mod set (the V1.4 '
                             'set + lfowaves, the dnfw LFO-waves mod); '
                             '--mods must not be combined with it')
        if proof_zone:
            raise ValueError('--v1.5 and --proof-zone are mutually exclusive')
        selected = (v1_specs.SPECS_V12 + v11_specs.SPECS_V11
                    + v13_specs.SPECS_V13 + v14_specs.SPECS_V14
                    + v15_specs.SPECS_V15)
    elif v16:
        if mods is not None:
            raise ValueError('--v1.6 applies the full V1.6 mod set (the V1.5 '
                             'set + switchfix, the sample-to-native switch '
                             'display fix); --mods must not be combined '
                             'with it')
        if proof_zone:
            raise ValueError('--v1.6 and --proof-zone are mutually exclusive')
        selected = (v1_specs.SPECS_V12 + v11_specs.SPECS_V11
                    + v13_specs.SPECS_V13 + v14_specs.SPECS_V14
                    + v15_specs.SPECS_V15 + v16_specs.SPECS_V16)
    else:
        selected = _select_mods(mods, proof_zone)

    parent_staged, receipt, expanded = _verify_parent(parent)
    projection = _load_projection(parent, receipt)
    image_buf = bytearray(projection)

    # Apply the selected specs in the fixed order (refuse on any mismatch).
    mods_applied = []
    chunks = []  # (mod_id, chunk RAM VA, blob) for specs carrying `code`
    for mod_id in selected:
        spec = (v16_specs.load(mod_id) if mod_id in v16_specs.SPECS_V16
                else v15_specs.load(mod_id) if mod_id in v15_specs.SPECS_V15
                else v14_specs.load(mod_id) if mod_id in v14_specs.SPECS_V14
                else v13_specs.load(mod_id) if mod_id in v13_specs.SPECS_V13
                else v11_specs.load(mod_id) if mod_id in v11_specs.SPECS_V11
                else v1_specs.load(mod_id))
        v1_apply.apply(image_buf, spec, mod_id)
        mods_applied.append({'id': mod_id, 'edits': spec['edits'],
                             'guards': spec['guards']})
        if 'code' in spec:  # ruling A1: chunked-ness = presence of `code`
            code_va, blob = v1_apply.chunk_of(spec)
            chunks.append((mod_id, code_va, blob))

    stamp_id = (b'PRF1' if proof_zone
                else b'V1.1' if v11 else b'V1.2' if v12
                else b'V1.3' if v13 else b'V1.4' if v14
                else b'V1.5' if v15 else b'V1.6' if v16
                else b'V1.0')
    v1_image.stamp(image_buf, stamp_id)

    # Placement (rulings B1/B3): ONLY scan.plan; append past the parent
    # image end. No chunked mod selected and no proof zone: no copier, no
    # append, jmp untouched (ruling A1).
    append = bool(chunks) or proof_zone
    if append:
        chunks.sort(key=lambda item: item[1])  # chunk order: VA ascending
        # The reservation is version-scoped (copier.reservation): 160 B for
        # V1.5/V1.6 (six/seven extents), 128 B for every other build -- so
        # the V1.0-V1.4 chunk src_vas (and every committed gate hash) are
        # untouched.
        build_key = None if proof_zone else stamp_id.decode()
        reservation = v1_copier.reservation(build_key)
        needs = [('copier', reservation)]
        if not proof_zone:
            needs += [(mod_id, len(blob)) for mod_id, _, blob in chunks]
        placed = v1_scan.plan(parent, needs)
        copier_va = placed['copier'][0]
        if proof_zone:
            copier_code = v1_copier.generate_fill(PROOF_ZONE_VA,
                                                  PROOF_ZONE_BYTES,
                                                  PROOF_PATTERN)
        else:
            # Plan extents map to the generator's (src, dst, len) triples;
            # the version-scoped reservation refuses (ValueError) — never
            # split; V1.5/V1.6 reserve 160 B (six/seven extents; 136/148 B
            # used).
            copier_code = v1_copier.generate(
                [(placed[mod_id][0], code_va, len(blob))
                 for mod_id, code_va, blob in chunks],
                max_bytes=reservation)
        new_end = max(va + size for va, size in placed.values())
        pad = new_end - (BASE + len(image_buf))
        if pad < 0:
            raise ValueError('placement falls below the working image end')
        intended = bytearray(image_buf) + bytearray(pad)
        off = copier_va - BASE
        intended[off:off + len(copier_code)] = copier_code
        for mod_id, _code_va, blob in chunks:
            off = placed[mod_id][0] - BASE
            intended[off:off + len(blob)] = blob
        # Bootstrap jmp retarget (ruling B2): stock bytes must be present.
        off = v1_image.BOOTSTRAP_JMP_VA - BASE
        stock = v1_image.BOOTSTRAP_JMP_STOCK
        if bytes(intended[off:off + len(stock)]) != stock:
            raise ValueError(f'bootstrap jmp stock {stock.hex()} not found '
                             f'at 0x{v1_image.BOOTSTRAP_JMP_VA:08X}; '
                             f'refusing (ruling B2)')
        intended[off:off + len(stock)] = b'\x4e\xf9' + struct.pack('>I', copier_va)
    else:
        placed = None
        copier_va = None
        copier_code = None
        intended = bytearray(image_buf)

    # One re-compression of the tail; limits, roundtrip, wrapper, staging.
    # The wrapper is patched into the working image before it is captured,
    # so the written projection and the staged front agree (the stage_identity
    # pattern) and re-expansion of the staged image equals the projection.
    tail = bytes(intended[CUT - BASE:])
    blob = compress(3, CUT, tail).stored
    if len(blob) > v1_image.RUNTIME_BYTES:
        raise ValueError(f'stored tail {len(blob)} B exceeds the runtime '
                         f'reservation {v1_image.RUNTIME_BYTES} B')
    if v1_image.SCRATCH + len(blob) > v1_image.RUNTIME_LIMIT:
        raise ValueError(f'SCRATCH + stored tail {v1_image.SCRATCH + len(blob):#x} '
                         f'exceeds the runtime limit '
                         f'0x{v1_image.RUNTIME_LIMIT:08X}')
    if aplib.depack(blob[SECTION_HEADER:]) != tail:
        raise ValueError('compressed tail fails its depack roundtrip')
    wrapper = v1_image.wrapper_bytes(len(blob), len(tail))
    if len(wrapper) > v1_image.CAVE_BYTES:
        raise ValueError('entry wrapper exceeds its cave')
    off = v1_image.CAVE - BASE
    intended[off:off + len(wrapper)] = wrapper
    intended_bytes = bytes(intended)
    staged = intended_bytes[:CUT - BASE] + blob
    if reexpand(staged) != intended_bytes:
        raise ValueError('staged image does not re-expand to the intended '
                         'projection')
    runtime = v1_image.runtime_slice(intended_bytes)

    # Receipt (stage_identity pattern): deep-copy the parent receipt, update
    # identity + computed fields.
    doc = copy.deepcopy(receipt)
    build_id = ('V1.0-PROOF' if proof_zone
                else 'V1.1' if v11 else 'V1.2' if v12
                else 'V1.3' if v13 else 'V1.4' if v14
                else 'V1.5' if v15 else 'V1.6' if v16
                else 'V1.0')
    staged_sha = v1_image.sha(staged)
    expanded_sha = v1_image.sha(intended_bytes)
    if proof_zone:
        chunk_map = [{'id': PROOF_ID,
                      'src_va': _va_hex(PROOF_ZONE_VA),
                      # Fill extents describe the zone: src = zone start,
                      # dst = inclusive zone end.
                      'dst_va': _va_hex(PROOF_ZONE_VA + PROOF_ZONE_BYTES - 1),
                      'bytes': PROOF_ZONE_BYTES,
                      'sha256': v1_image.sha(bytes([PROOF_PATTERN]) * PROOF_ZONE_BYTES)}]
    else:
        chunk_map = [{'id': mod_id,
                      'src_va': _va_hex(placed[mod_id][0]),
                      'dst_va': _va_hex(code_va),
                      'bytes': len(chunk_blob),
                      'sha256': v1_image.sha(chunk_blob)}
                     for mod_id, code_va, chunk_blob in chunks]
    doc.update(build=build_id,
               baseline_sha256=v1_image.sha(parent_staged),
               parent_main_sha256=v1_image.sha(parent_staged),
               parent_expanded_main_sha256=v1_image.sha(projection),
               mods_applied=mods_applied,
               chunk_map=chunk_map,
               copier=None if not append else
                       {'va': _va_hex(copier_va), 'bytes': len(copier_code),
                        'sha256': v1_image.sha(copier_code)},
               stamp={'va': _va_hex(v1_image.STAMP_VA),
                      'before': b'R028'.hex(), 'after': stamp_id.hex()},
               placement={'copier': None if not append else _va_hex(copier_va),
                          'chunks': ({PROOF_ID: _va_hex(PROOF_ZONE_VA)} if proof_zone
                                     else {mod_id: _va_hex(placed[mod_id][0])
                                           for mod_id, _, _ in chunks})},
               main_sha256=staged_sha, bytes=len(staged),
               runtime_sha256=v1_image.sha(runtime),
               expanded_main_sha256=expanded_sha,
               expanded_main_bytes=len(intended_bytes))
    meta = doc['boot_tail']
    meta.pop('identity_profile', None)
    meta.update(stored_bytes=len(blob), expanded_tail_bytes=len(tail),
                stored_sha256=v1_image.sha(blob), tail_sha256=v1_image.sha(tail),
                wrapper_bytes=len(wrapper), wrapper_sha256=v1_image.sha(wrapper),
                expanded_main_sha256=expanded_sha,
                expanded_main_bytes=len(intended_bytes))
    doc.pop('main_identity_only', None)
    for patch in doc['frame_recorder']['patches']:
        if patch['name'] == 'identity':
            patch['after'] = stamp_id.hex()

    # Outputs (stage_identity pattern); everything is verified by now.
    out.mkdir(parents=True, exist_ok=False)
    for name, data in (('main-os.bin', staged), ('runtime.bin', runtime),
                       ('tail.aplib', blob)):
        (out/name).write_bytes(data)
    (out/'build-receipt.json').write_text(json.dumps(doc, indent=2) + '\n')
    flat = out/'expanded'
    flat.mkdir()
    flat_doc = copy.deepcopy(doc)
    flat_doc.pop('boot_tail')
    flat_doc.update(main_sha256=expanded_sha, bytes=len(intended_bytes),
                    staged_main_sha256=staged_sha)
    (flat/'main-os.bin').write_bytes(intended_bytes)
    (flat/'runtime.bin').write_bytes(runtime)
    (flat/'build-receipt.json').write_text(json.dumps(flat_doc, indent=2) + '\n')
    for name in ('fn_new_map.txt', 'ram_map.txt', 'bootstrap.S'):
        shutil.copyfile(parent/name, out/name)
        shutil.copyfile(parent/name, flat/name)
    return doc


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--parent', type=Path, required=True,
                        help='R028 stage output directory (read-only parent)')
    parser.add_argument('--out', type=Path, required=True,
                        help='new output directory (must not exist; outside the repo)')
    parser.add_argument('--mods', default=None,
                        help='comma-separated mod ids (default: all five, fixed order)')
    parser.add_argument('--proof-zone', action='store_true',
                        help='zone-proof build: no spec edits, fill copier '
                             'over 0x46790000..0x467EFFFF, stamp PRF1')
    parser.add_argument('--v1.1', dest='v11', action='store_true',
                        help='V1.1 build: the five dnfw mods + the three '
                             'UI mods (specs_v11), stamp V1.1')
    parser.add_argument('--v1.2', dest='v12', action='store_true',
                        help='V1.2 build: the four dnfw mods minus sendloop '
                             '(the meter-lag fix, owner hardware A/B '
                             '2026-12-28) + the three UI mods (specs_v11), '
                             'stamp V1.2')
    parser.add_argument('--v1.3', dest='v13', action='store_true',
                        help='V1.3 build: the V1.2 set + the sysmeter '
                             '(specs_v13, the dn2-wishes SYSTEM METER port, '
                             'CPU+RAM scope), stamp V1.3')
    parser.add_argument('--v1.4', dest='v14', action='store_true',
                        help='V1.4 build: the V1.3 set + plockfix '
                             '(specs_v14, the pure revert of sampfix Fix A\'s '
                             'three held-trig defer-tail redirects -- the '
                             'parameter-lock screen-escape fix, owner '
                             'hardware bisect 2026-12-30), stamp V1.4')
    parser.add_argument('--v1.5', dest='v15', action='store_true',
                        help='V1.5 build: the V1.4 set + lfowaves '
                             "(specs_v15, dnfw's LFO-waves mod -- seven new "
                             'LFO waveforms + three default wavetables, '
                             'upstream hardware-passed 2026-09-17, placed '
                             'byte-identical; six chunk extents over '
                             '0x46780000..0x467EFFFF), stamp V1.5')
    parser.add_argument('--v1.6', dest='v16', action='store_true',
                        help='V1.6 build: the V1.5 set + switchfix '
                             "(specs_v16, the sample-to-native machine-switch "
                             "display fix -- one jsr retarget of the setter's "
                             'change branch + a chunk-RAM hook that snapshots '
                             'the current entry at the switch and reloads the '
                             'new current entry once the menu has left; '
                             'seven chunk extents over '
                             '0x46780000..0x467FFFFF), stamp V1.6')
    args = parser.parse_args(argv)
    build(args.parent, args.out, mods=args.mods, proof_zone=args.proof_zone,
          v11=args.v11, v12=args.v12, v13=args.v13, v14=args.v14,
          v15=args.v15, v16=args.v16)


if __name__ == '__main__':
    main()
