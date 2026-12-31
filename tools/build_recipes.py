"""Repo-side generator for the in-browser release recipes.

Part 1 (this module): reconstruct the reviewed R028 base from the committed
recipe graph (``web/recipe.json``) + the committed R028 delta scripts, gated
byte-exactly against ``releases/r028.json`` -- no native build, no
``r028-p2`` parent; the only toolchain touch is assembling the two R028
helper blobs with the machine-local ``.toolchain/binutils-build`` tree.
Part 2: the V1.0-V1.6 staging targets -- the committed V1.x stage
(``port/mods/build_dn2_v1_mods.py``, read-only) run on the fabricated R028
parent, manifest-gated by ``tests/test_build_recipes.py``. Part 3 (Task 4):
the op emission + CLI -- ``emit_layer`` transforms ``r027.main_expanded``
into each staged target under Step 2's rules (three internal gates: the
r027->R028 mapping, the stage overlay, and an operation replay), and
``write_recipes`` exports each release through the reviewed exporter,
self-verifies it against the manifest through the reference reconstruct,
and writes ``web/recipes/<R>/`` atomically. The R027 ``recipe.json`` is
never written here -- the emission commit places it via ``git mv``.

Everything the reconstruction consumes is committed code, read-only:
``tools/recipe_reference.py`` (the Python mirror of ``web/recipe.js``),
``port/sampler-fixes/tree/scripts/r028_browser_open_reset.py`` (the two
MAIN patches), ``r028_sample_gain.py`` (the DSP patches),
``build_dn2_recovery_tail``/``build_dn2_sampler_fixes_r014`` (tail codec,
wrapper, marker), and ``port/mods/image.py`` (the V1.x-layer constants).
The delta scripts are never edited or imported for behaviour beyond their
committed ``apply``/constants; ``RecordingContext`` mirrors
``build_dn2_audit_fixes_r015.PatchContext``'s address mapping and recording
semantics so the emitted ``edits``/``additions`` carry the same provenance
the real R028 receipt does.

No firmware bytes are written anywhere: the official OS files are read only
through ``resolve_inputs`` (sha256 + bytes gate against
``releases/r027.json``) and ``decode_official`` (in memory); the gated
outputs live in the caller's work directory outside the repo.
"""
import argparse
import base64
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load(name, path):
    """The house importlib file-load pattern (tools/ is not a package)."""
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# The reference reconstruct first: loading it puts the vendored dnfw on
# sys.path, which ``build_dn2_recovery_tail``'s own (nonexistent here)
# v7-source path insertion cannot provide.
REFERENCE = _load('build_recipes_reference', ROOT / 'tools/recipe_reference.py')

# The reviewed exporter every emitted recipe goes through (the same module
# ``recipe_reference`` loads): it verifies every operation against the
# target bytes and every provenance against committed repo files.
EXPORT = _load('build_recipes_export', ROOT / 'tools/export_browser_recipe.py')

# The committed R-chain scripts (never edited): the tail codec/wrapper, the
# marker + helpers, and the two R028 delta modules.
SCRIPTS = ROOT / 'port/sampler-fixes/tree/scripts'
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
TAIL = _load('build_recipes_recovery_tail', SCRIPTS / 'build_dn2_recovery_tail.py')
R014 = _load('build_recipes_sampler_fixes_r014',
             SCRIPTS / 'build_dn2_sampler_fixes_r014.py')
RESET = _load('r028_browser_open_reset', SCRIPTS / 'r028_browser_open_reset.py')
GAIN = _load('r028_sample_gain', SCRIPTS / 'r028_sample_gain.py')
IMAGE = _load('build_recipes_image', ROOT / 'port/mods/image.py')

# The committed V1.x staging code (read-only; never edited): the stage build
# that produces the V1.0-V1.6 targets from the fabricated R028 parent. Its
# bare-name sibling imports (apply/copier/image/scan/specs/...) resolve
# because the module inserts its own directory into sys.path on load.
STAGE = _load('build_recipes_v1_mods',
              ROOT / 'port/mods/build_dn2_v1_mods.py')

# Constants (all committed values; the two modules agree by construction).
BASE = TAIL.BASE                      # 0x40000400 -- MAIN-region layout base
CUT = TAIL.CUT                        # 0x402FAF54 -- staged tail cutoff VA
CAVE = TAIL.CAVE                      # 0x4028DA70 -- entry-wrapper cave VA
SCRATCH = IMAGE.SCRATCH               # 0x47A58000 -- runtime reservation base
RUNTIME_SOURCE = IMAGE.RUNTIME_SOURCE  # 0x4033259C -- runtime source VA
RUNTIME_BYTES = IMAGE.RUNTIME_BYTES    # 490996 -- the R028 runtime extent
RUNTIME_LIMIT = IMAGE.RUNTIME_LIMIT    # 0x47AD0000 -- reservation limit
STAMP_VA = IMAGE.STAMP_VA             # 0x4037FFA8 -- build-id stamp VA
MARKER = R014.MARKER                  # 0x47aa5a0c -- runtime build-id marker
BE = R014.BE                          # big-endian >I packer
need = R014.need                      # the R-chain refusal helper
sha = IMAGE.sha                       # sha256 hex digest
TAIL_CUTOFF = CUT - BASE              # 3124052 -- the shared tail cutoff


def tail_sha(data: bytes) -> str:
    """sha256 hex digest (the R-chain modules' ``tail.sha``)."""
    return TAIL.sha(data)

# The reviewed R027 identities the reconstruction must start from (the same
# pins ``build_dn2_browser_open_reset_r028.PatchContext`` carries; both are
# committed manifest hashes, not firmware bytes).
R027_FLAT = '779d7f396a4eea26cc5cbac84e13c127cae127de76811ed370da7a083877d824'
R027_RUNTIME = 'c2467fab321661dc12d08140f2a34f87e414f08b3c8d919358968fd26e6f3da0'

# The m68k assembly toolchain: the machine-local GNU binutils tree (the same
# layout ``build_dt2_sampler_runtime.assemble()`` expects), gitignored.
BINUTILS = ROOT / '.toolchain' / 'binutils-build'

# Release/build-id mapping (recipe dir = build id); consumed by Tasks 3-4.
RELEASES = (('V1.0', 'releases/v1.0.json', None),
            ('V1.1', 'releases/v1.1d.json', 'v11'),
            ('V1.2', 'releases/v1.2.json', 'v12'),
            ('V1.3', 'releases/v1.3.json', 'v13'),
            ('V1.4', 'releases/v1.4.json', 'v14'),
            ('V1.5', 'releases/v1.5.json', 'v15'),
            ('V1.6', 'releases/v1.6.json', 'v16'))

# The official OS files (never committed), by recipe input name.
OFFICIAL_FILES = {'dn2': 'Digitone_II_OS1.11.syx', 'dt2': 'Digitakt_II_OS1.16.syx'}


def resolve_inputs():
    """The two official OS files, verified before anything else runs.

    Resolves them under ``DN2_WORKSPACE`` (default ``/Users/nikov/IA``) and
    fails fast on a missing file, a wrong byte count or a wrong sha256
    against ``releases/r027.json``'s ``inputs`` -- the refusal names the
    file. Returns ``(dn2_path, dt2_path)``.
    """
    workspace = Path(os.environ.get('DN2_WORKSPACE', '/Users/nikov/IA'))
    release = json.loads((ROOT / 'releases/r027.json').read_text())
    paths = []
    for name in ('dn2', 'dt2'):
        spec = release['inputs'][name]
        path = workspace / OFFICIAL_FILES[name]
        if not path.is_file():
            raise ValueError(f'{path}: official OS file is missing')
        data = path.read_bytes()
        if len(data) != spec['bytes']:
            raise ValueError(f'{path}: expected {spec["bytes"]} bytes, '
                             f'got {len(data)}')
        digest = sha(data)
        if digest != spec['sha256']:
            raise ValueError(f'{path}: sha256 {digest} != expected '
                             f'{spec["sha256"]}')
        paths.append(path)
    return tuple(paths)


def r027_recipe_path() -> Path:
    """The reviewed R027 recipe, either side of the emission commit's
    ``git mv``: ``web/recipes/R027/recipe.json`` once relocated (the
    generator never writes it -- ruling 1), ``web/recipe.json`` before.
    Post-commit regeneration reads the new location; both exist only
    mid-rebase, and the relocation test pins the post-move state (the
    06e8166 two-field provenance repair makes the blobs differ)."""
    moved = ROOT / 'web/recipes' / 'R027' / 'recipe.json'
    original = ROOT / 'web/recipe.json'
    if moved.is_file():
        return moved
    if original.is_file():
        return original
    raise FileNotFoundError('no R027 recipe at web/recipe.json or '
                            'web/recipes/R027/recipe.json')


def reconstruct_r027(decoded: dict) -> dict:
    """Task 1's reconstruct of the reviewed R027 recipe (either location,
    see ``r027_recipe_path``), gated on the manifest.

    Returns the reconstructed images (``main_expanded``, ``dsp``); refuses
    unless every identity matches ``releases/r027.json``'s ``outputs``
    (expanded MAIN, DSP and the staged MAIN via the shared tail cutoff).
    """
    recipe = json.loads(r027_recipe_path().read_text())
    release = json.loads((ROOT / 'releases/r027.json').read_text())
    images = REFERENCE.reconstruct(recipe, decoded)
    outputs = release['outputs']
    need(sha(images['main_expanded']) == outputs['expanded_main_sha256'],
         'R027 expanded MAIN differs from releases/r027.json')
    need(sha(images['dsp']) == outputs['dsp_sha256'],
         'R027 DSP differs from releases/r027.json')
    need(sha(REFERENCE.compress_tail(images['main_expanded'], TAIL_CUTOFF))
         == outputs['main_sha256'],
         'R027 staged MAIN differs from releases/r027.json')
    return images


def assemble_helper(source: str, address: int, work: Path, name: str) -> bytes:
    """Assemble one helper blob via the machine-local binutils tree.

    The exact invocation ``build_dt2_sampler_runtime.assemble()`` uses:
    ``gas/as-new -mcpu=5475`` -> ``ld/ld-new -Ttext=<addr> -e 0`` ->
    ``binutils/objcopy -O binary -j .text``. Returns the raw ``.text``
    bytes (no padding -- the caller pads, as ``PatchContext.append_asm``
    does). Raises ValueError on any tool failure.
    """
    work.mkdir(parents=True, exist_ok=True)
    (work / (name + '.S')).write_text(source)

    def run(cmd):
        result = subprocess.run([str(part) for part in cmd],
                                capture_output=True, text=True)
        if result.returncode:
            raise ValueError(f'{cmd[0]} failed ({result.returncode}): '
                             f'{result.stderr.strip()}')

    run([BINUTILS / 'gas/as-new', '-mcpu=5475', work / (name + '.S'),
         '-o', work / (name + '.o')])
    run([BINUTILS / 'ld/ld-new', f'-Ttext={address:#x}', '-e', '0',
         work / (name + '.o'), '-o', work / (name + '.elf')])
    run([BINUTILS / 'binutils/objcopy', '-O', 'binary', '-j', '.text',
         work / (name + '.elf'), work / (name + '.bin')])
    return (work / (name + '.bin')).read_bytes()


class RecordingContext:
    """The R027 parent + a recording layer, mirroring PatchContext.

    Same two used methods (``replace``/``append_asm``), same runtime-range
    vs file-offset address mapping, same recorded provenance
    (``edits``/``additions``) as ``build_dn2_audit_fixes_r015.PatchContext``
    -- so the generator's output carries the same receipts the real R-chain
    build did. The parent receipt arrives as ``doc`` (the caller reads
    ``parent/expanded/build-receipt.json``); ``main-os.bin`` and
    ``runtime.bin`` are read from ``parent/expanded/``. The pinned R027
    identities are checked on construction -- this is never another parent.
    """
    parent_build = 'R027'
    parent_flat = R027_FLAT
    parent_runtime = R027_RUNTIME

    def __init__(self, parent: Path, work: Path, doc: dict):
        flat = parent / 'expanded'
        self.doc = doc
        raw = (flat / 'main-os.bin').read_bytes()
        runtime = (flat / 'runtime.bin').read_bytes()
        need(tail_sha(raw) == self.doc['main_sha256'] == self.parent_flat,
             'wrong parent MAIN')
        need(tail_sha(runtime) == self.doc['runtime_sha256'] == self.parent_runtime,
             'wrong parent runtime')
        region = self.doc['runtime_copy']
        self.base = int(region['destination'], 16)
        self.source = int(region['source'], 16)
        self.runtime_offset = self.source - TAIL.BASE
        self.original_size = len(runtime)
        start = self.runtime_offset
        end = start + len(runtime)
        need(self.doc['build'] == self.parent_build
             and region['bytes'] == len(runtime)
             and raw[start:end] == runtime
             and int(self.doc['bootstrap'], 16) == TAIL.BASE + end,
             'unexpected parent layout')
        self.image = bytearray(raw[:end])
        self.bootstrap = raw[end:]
        self.edits = []
        self.additions = []
        self.work = work
        work.mkdir(parents=True, exist_ok=True)

    def replace(self, address, expected, replacement):
        size = len(expected)
        if self.base <= address and address + size <= self.base + self.original_size:
            offset = self.runtime_offset + address - self.base
        else:
            need(TAIL.BASE <= address and address + size <= self.source,
                 'patch outside parent')
            offset = address - TAIL.BASE
        need(size and size == len(replacement)
             and self.image[offset:offset + size] == expected,
             f'patch preimage differs at {address:#x}')
        self.image[offset:offset + size] = replacement
        self.edits.append(dict(address=hex(address), offset=offset,
                               before=expected.hex(), after=replacement.hex()))

    def append_asm(self, name, source):
        offset = len(self.image)
        address = self.base + offset - self.runtime_offset
        need(address % 4 == 0, 'unaligned runtime append')
        code = assemble_helper(source, address, self.work, name)
        need(bool(code), f'empty {name} helper')
        code += bytes(-len(code) % 4)
        need(address + len(code) <= int(self.doc['runtime_limit'], 16),
             'runtime reservation exceeded')
        self.image.extend(code)
        self.additions.append(dict(name=name, address=hex(address), offset=offset,
                                   bytes=len(code), sha256=tail_sha(code)))
        return address


def build_r028(work: Path, r027_parent: Path) -> dict:
    """Rebuild the reviewed R028 base from the fabricated R027 parent.

    Mirrors ``build_revision``'s steps that affect the gated outputs:
    the two R028 patches (via the committed delta module's ``apply``), the
    build-id flip, the bootstrap-jmp retarget, the bootstrap count word,
    the tail compression + CAVE wrapper swap, and the three DSP immediates.
    Returns ``expanded``/``staged``/``runtime``/``dsp`` (bytes),
    ``receipt_doc`` (the R028 receipt), ``edits``/``additions`` (the
    recorded provenance for Task 4's emitter) and ``placement`` (the delta
    module's ``apply`` result, for placement.json provenance).
    """
    doc = json.loads((r027_parent / 'expanded' / 'build-receipt.json').read_text())
    ctx = RecordingContext(r027_parent, work / 'asm', doc)

    # Step 1+2: the committed R028 delta -- two helper appends and two jsr
    # retargets (popup gate-2 + Machine-setter persistence hook).
    placement = RESET.apply(ctx)

    # Step 3: build_revision bookkeeping -- the build-id flip, the bootstrap
    # jmp retarget, and the bootstrap's runtime-count word.
    ctx.replace(MARKER, b'R027', b'R028')
    old_boot = int(doc['bootstrap'], 16)
    new_boot = TAIL.BASE + len(ctx.image)
    ctx.replace(TAIL.BASE + 0xb2, b'\x4e\xf9' + BE(old_boot),
                b'\x4e\xf9' + BE(new_boot))
    runtime = bytes(ctx.image[ctx.runtime_offset:])
    old_count, count = BE(ctx.original_size // 4), BE(len(runtime) // 4)
    need(ctx.bootstrap.count(old_count) == 1, 'unexpected parent bootstrap')
    bootstrap = ctx.bootstrap.replace(old_count, count)

    # Step 4: the tail compression and the CAVE wrapper swap (on the
    # expanded projection, as build_revision does, so the expanded image
    # carries the R028 wrapper), then the staged image.
    raw_tail = bytes(ctx.image[TAIL.CUT - TAIL.BASE:]) + bootstrap
    blob = TAIL.compress(3, TAIL.CUT, raw_tail).stored
    need(len(blob) <= len(runtime), 'compressed tail exceeds scratch')
    cave = TAIL.CAVE - TAIL.BASE
    stored_old = int.from_bytes(ctx.image[cave + 22:cave + 26], 'big') * 4
    expanded_old = int.from_bytes(ctx.image[cave + 54:cave + 58], 'big')
    wrapper = TAIL.wrapper_bytes(len(blob), len(raw_tail))
    ctx.replace(TAIL.CAVE, TAIL.wrapper_bytes(stored_old, expanded_old), wrapper)
    expanded = bytes(ctx.image) + bootstrap
    staged = expanded[:TAIL.CUT - TAIL.BASE] + blob

    # Step 5: the DSP -- the committed +12 dB immediates on the R027 DSP,
    # both identities asserted by the script's own pins.
    dsp = bytearray((r027_parent / 'dsp.bin').read_bytes())
    need(tail_sha(bytes(dsp)) == GAIN.PARENT_SHA,
         'wrong parent DSP; expected the R025 right-gate section_7')
    for offset, old, new, note in GAIN.PATCHES:
        word = int.from_bytes(dsp[offset:offset + 2], 'little')
        need(word == old, f'unexpected 0x{word:04x} at 0x{offset:x}; '
                          f'expected 0x{old:04x} ({note})')
        dsp[offset:offset + 2] = new.to_bytes(2, 'little')
    need(tail_sha(bytes(dsp)) == GAIN.OUTPUT_SHA,
         'patched DSP differs from the reviewed R028 identity')

    # Step 6: the R028 receipt (image.expand's reader is the format spec).
    receipt_doc = dict(
        build='R028',
        main_sha256=tail_sha(staged),
        boot_tail=dict(
            stored_bytes=len(blob),
            expanded_tail_bytes=len(raw_tail),
            stored_sha256=tail_sha(blob),
            tail_sha256=tail_sha(raw_tail),
            expanded_main_sha256=tail_sha(expanded),
            expanded_main_bytes=len(expanded),
            wrapper_bytes=len(wrapper),
            wrapper_sha256=tail_sha(wrapper),
        ),
    )
    return dict(expanded=expanded, staged=staged, runtime=runtime,
                dsp=bytes(dsp), receipt_doc=receipt_doc,
                edits=ctx.edits, additions=ctx.additions, placement=placement)


def fabricate_r027_parent(work: Path, r027: dict) -> Path:
    """Write the R027 parent directory ``RecordingContext`` consumes.

    ``expanded/main-os.bin`` (the reconstructed expanded image),
    ``expanded/runtime.bin`` (the runtime slice) and the minimal
    ``expanded/build-receipt.json`` whose fields are exactly what
    ``PatchContext.__init__``'s checks read. The R027 runtime extent is
    derived structurally from the image itself: the bootstrap jmp at
    ``BASE + 0xb2`` targets ``RUNTIME_SOURCE + runtime_len`` (490,824 B --
    the R028 helpers' +172 B are NOT in the R027 extent; the manifest's
    ``runtime_sha256`` pins it, and ``RecordingContext`` re-checks the pin).
    The reconstructed DSP (``dsp.bin``) rides along: ``build_r028``'s step 5
    starts from it and the parent is its only channel.
    """
    expanded = r027['main_expanded']
    runtime_offset = RUNTIME_SOURCE - BASE
    need(expanded[0xb2:0xb4] == b'\x4e\xf9',
         'R027 image lacks the bootstrap jmp at BASE+0xb2')
    old_boot = int.from_bytes(expanded[0xb4:0xb8], 'big')
    runtime_len = old_boot - RUNTIME_SOURCE
    need(0 < runtime_len < len(expanded) - runtime_offset,
         'R027 bootstrap jmp target outside the runtime reservation')
    runtime = expanded[runtime_offset:runtime_offset + runtime_len]
    parent = work / 'r027-parent'
    (parent / 'expanded').mkdir(parents=True, exist_ok=True)
    (parent / 'expanded' / 'main-os.bin').write_bytes(expanded)
    (parent / 'expanded' / 'runtime.bin').write_bytes(runtime)
    (parent / 'dsp.bin').write_bytes(r027['dsp'])
    receipt = dict(
        build='R027',
        main_sha256=tail_sha(expanded),
        runtime_sha256=tail_sha(runtime),
        runtime_copy=dict(destination=hex(SCRATCH), source=hex(RUNTIME_SOURCE),
                          bytes=runtime_len),
        bootstrap=hex(BASE + runtime_offset + runtime_len),
        runtime_limit=hex(RUNTIME_LIMIT),
    )
    (parent / 'expanded' / 'build-receipt.json').write_text(
        json.dumps(receipt, indent=2) + '\n')
    return parent


def fabricate_r028_parent(work: Path, r028: dict) -> Path:
    """Write the R028 parent directory ``build_dn2_v1_mods`` consumes.

    ``_verify_parent`` accepts it on: the staged ``main-os.bin``, the
    ``expanded/`` projection and the R028 receipt (``build``,
    ``main_sha256`` and ``boot_tail`` -- every field computed from the
    reconstruction). The full ``build()`` additionally needs the fields
    below, all fabricated structurally (no firmware-derived bytes):

    * an empty ``copies`` table + empty ``ram_map.txt``/``fn_new_map.txt``
      so ``scan.plan()`` accepts the parent. Ruling B3 equivalence: the
      placement is append-only past ``BASE + len(image)``; the image is
      sha-gated identical to the real R028 expanded; exclusion bands only
      shape the CLEAN set, which feeds overlap checks that cannot fire for
      an append layout. Emptiness is provably sufficient for plan()
      acceptance.
    * ``frame_recorder: {'patches': []}`` -- ``build()``'s receipt update
      iterates ``doc['frame_recorder']['patches']`` and stamps the
      ``identity`` patch's ``after``; an empty list is the firmware-free
      minimal structure (the real parent's frame-recorder provenance hex
      is firmware-derived and must never be committed). No gated byte
      depends on it.
    * a placeholder ``bootstrap.S`` -- ``build()`` copies ``bootstrap.S``
      (with the two map files) from the parent verbatim and never reads it;
      the real R028 build-chain artifact is unavailable in this workspace,
      so a comment-only placeholder stands in (controller ruling, Task 3).
      Inert provenance in the non-committed work dir, gated by nothing.
    """
    parent = work / 'r028-parent'
    (parent / 'expanded').mkdir(parents=True, exist_ok=True)
    (parent / 'main-os.bin').write_bytes(r028['staged'])
    (parent / 'expanded' / 'main-os.bin').write_bytes(r028['expanded'])
    receipt = dict(r028['receipt_doc'])
    receipt['copies'] = []  # empty for scan.plan() equivalence (ruling B3)
    receipt['frame_recorder'] = {'patches': []}  # stage receipt-update reader
    (parent / 'build-receipt.json').write_text(
        json.dumps(receipt, indent=2) + '\n')
    (parent / 'ram_map.txt').write_text('')
    (parent / 'fn_new_map.txt').write_text('')
    (parent / 'bootstrap.S').write_text(
        '# Fabricated placeholder for browser-recipe generation '
        '(tools/build_recipes.py).\n'
        '# The real R028 build-chain bootstrap.S artifact is unavailable in '
        'this workspace;\n'
        '# the committed V1.x stage (port/mods/build_dn2_v1_mods.py) only '
        'copies this\n'
        '# file verbatim from the parent to out/ and out/expanded/ and never '
        'reads or\n'
        '# assembles it. Inert provenance in the non-committed work dir; '
        'nothing here\n'
        '# gates or feeds any output.\n')
    return parent


def stage_targets(r028_parent: Path, work: Path) -> dict[str, dict]:
    """Run the committed V1.x stage on the fabricated R028 parent.

    For each ``(build_id, manifest_path, flag)`` in :data:`RELEASES`: a
    fresh tmp out dir under ``work`` (the stage's ``--out`` is exclusive),
    then ``STAGE.build(parent, out, **({flag: True} if flag else {}))`` --
    V1.0 passes no flag. The stage's own ``_verify_parent`` runs on every
    call: it re-checks the fabricated parent against ``releases/r028.json``
    (the double gate) and refuses on any guard/stock mismatch.

    Returns ``{build_id: {'expanded', 'staged', 'receipt', 'manifest'}}``:
    the staged output bytes (``out/expanded/main-os.bin`` and
    ``out/main-os.bin``), the stage's receipt, and the committed manifest
    the Task 4 emitter gates against. The manifest equality itself is
    pinned by ``tests/test_build_recipes.py::StageTargetsTests`` -- this
    function stages, it does not re-gate.
    """
    work.mkdir(parents=True, exist_ok=True)
    session = Path(tempfile.mkdtemp(prefix='dn2-stage-', dir=work))
    targets = {}
    for build_id, manifest_path, flag in RELEASES:
        out = session / build_id  # fresh + nonexistent, as the stage requires
        receipt = STAGE.build(r028_parent, out, **({flag: True} if flag else {}))
        targets[build_id] = dict(
            expanded=(out / 'expanded' / 'main-os.bin').read_bytes(),
            staged=(out / 'main-os.bin').read_bytes(),
            receipt=receipt,
            manifest=json.loads((ROOT / manifest_path).read_text()))
    return targets


# -- Task 4: operation emission ------------------------------------------------

# The provenance sources (repo-relative committed files whose bytes the
# emitted layer carries; the exporter re-verifies every one of them).
RESET_SCRIPT = 'port/sampler-fixes/tree/scripts/r028_browser_open_reset.py'
TAIL_SCRIPT = 'port/sampler-fixes/tree/scripts/build_dn2_recovery_tail.py'
GAIN_SCRIPT = 'port/sampler-fixes/tree/scripts/r028_sample_gain.py'
IMAGE_PY = 'port/mods/image.py'
STAGE_PY = 'port/mods/build_dn2_v1_mods.py'
COPIER_PY = 'port/mods/copier.py'

# The m68k assembly tools the placement.json records (paths repo-relative;
# the .toolchain tree itself is gitignored -- the record is the provenance).
TOOLCHAIN = (('as', '.toolchain/binutils-build/gas/as-new'),
             ('ld', '.toolchain/binutils-build/ld/ld-new'),
             ('objcopy', '.toolchain/binutils-build/binutils/objcopy'))


def prov(source: str, reason: str) -> dict:
    """A provenance record for a committed repo file (the exporter's shape:
    ``{source, sha256, reason}``, source repo-relative, sha256 of the file)."""
    return {'source': source, 'sha256': sha((ROOT / source).read_bytes()),
            'reason': reason}


def spec_path(mod_id: str) -> str:
    """The repo-relative path of a mod's pin-verified spec JSON."""
    for directory, ids in ((f'{STAGE.v1_specs.SPECS_DIR.relative_to(ROOT)}',
                            STAGE.v1_specs.SPECS),
                           (f'{STAGE.v11_specs.SPECS_V11_DIR.relative_to(ROOT)}',
                            STAGE.v11_specs.SPECS_V11),
                           (f'{STAGE.v13_specs.SPECS_V13_DIR.relative_to(ROOT)}',
                            STAGE.v13_specs.SPECS_V13),
                           (f'{STAGE.v14_specs.SPECS_V14_DIR.relative_to(ROOT)}',
                            STAGE.v14_specs.SPECS_V14),
                           (f'{STAGE.v15_specs.SPECS_V15_DIR.relative_to(ROOT)}',
                            STAGE.v15_specs.SPECS_V15),
                           (f'{STAGE.v16_specs.SPECS_V16_DIR.relative_to(ROOT)}',
                            STAGE.v16_specs.SPECS_V16)):
        if mod_id in ids:
            return f'{directory}/{mod_id}.json'
    raise ValueError(f'unknown mod: {mod_id}')


def load_mod_spec(mod_id: str) -> dict:
    """The pin-verified spec of a mod (the stage's own loader chain:
    v16 -> v15 -> v14 -> v13 -> v11 -> v1; a pin mismatch raises through the
    spec module)."""
    if mod_id in STAGE.v16_specs.SPECS_V16:
        return STAGE.v16_specs.load(mod_id)
    if mod_id in STAGE.v15_specs.SPECS_V15:
        return STAGE.v15_specs.load(mod_id)
    if mod_id in STAGE.v14_specs.SPECS_V14:
        return STAGE.v14_specs.load(mod_id)
    if mod_id in STAGE.v13_specs.SPECS_V13:
        return STAGE.v13_specs.load(mod_id)
    if mod_id in STAGE.v11_specs.SPECS_V11:
        return STAGE.v11_specs.load(mod_id)
    return STAGE.v1_specs.load(mod_id)


def _scalar(value: int, size: int, endian: str, proof: dict) -> dict:
    """One scalar write operation (width 1/2/4, exact byte reproduction)."""
    return {'kind': 'scalar', 'value': value, 'bytes': size, 'endian': endian,
            'provenance': proof}


def _safe_name(name: str) -> str:
    """A filesystem-safe unique stem for a source name (private plan only)."""
    safe = ''.join(c if c.isalnum() or c in '._-' else '_' for c in name)
    return f'{safe[:48]}.{sha(name.encode())[:12]}'


def _write_atomic(path: Path, data: bytes) -> None:
    """Atomic write: same-directory tmp file, then ``os.replace``."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_bytes(data)
    os.replace(tmp, path)


def resolve_all_sources(recipe: dict, decoded: dict) -> dict:
    """Every source of a recipe resolved to bytes, in insertion order.

    Mirrors ``tools/recipe_reference.py``'s ``reconstruct`` source loop --
    the same firmware/adapter/generated/computed/derived resolution, the
    same donor-hole and ``{bytes, sha256}`` verification -- but returns the
    whole source table: the exporter's private plan needs the materialized
    bytes of every R027 graph source, not just the images.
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
                offset = REFERENCE._integer(hole.get('offset'), 'donor offset')
                size = REFERENCE._integer(hole.get('bytes'), 'donor size')
                if (not size or offset + size > len(data)
                        or any(data[offset:offset + size])):
                    raise ValueError('Adapter contains an invalid donor hole')
        elif kind == 'generated' and spec.get('provenance'):
            data = REFERENCE.original_data(spec.get('generator'))
        elif kind == 'computed' and spec.get('provenance'):
            input_spec = spec.get('input') or {}
            parent = recipe['sources'].get(input_spec.get('source'))
            if not parent or parent.get('kind') != 'firmware':
                raise ValueError('Computed input must be an official OS section')
            data = sources.get(input_spec.get('source'))
            offset = REFERENCE._integer(input_spec.get('offset'), 'computed offset')
            size = REFERENCE._integer(input_spec.get('bytes'), 'computed size')
            if data is None or not size or offset + size > len(data):
                raise ValueError('Computed input exceeds source bounds')
            data = REFERENCE.computed_data(spec.get('generator'),
                                           data[offset:offset + size])
        elif kind == 'derived' and spec.get('provenance'):
            data = REFERENCE._reconstruct_operations(spec, sources)
        else:
            raise ValueError(f'Unsupported recipe source: {name}')
        REFERENCE._verify(data, spec, name)
        sources[name] = data
    return sources


def dsp_operations(dsp: bytes, base: bytes, patches) -> list:
    """The DSP image operations: copies of the ``r025.dsp`` layer with the
    three ``r028_sample_gain.PATCHES`` as little-endian 2-byte scalars
    (provenance: that script, per patch). The operations sum to the image
    (the exporter enforces it); the DSP carries no insertion or append."""
    need(len(dsp) == len(base), 'DSP length changed since R027')
    ops, pos = [], 0
    for index, (offset, old, new, note) in enumerate(patches):
        need(int.from_bytes(base[offset:offset + 2], 'little') == old,
             f'unexpected DSP word at 0x{offset:x}')
        if offset > pos:
            ops.append({'kind': 'copy', 'source': 'r025.dsp', 'offset': pos,
                        'bytes': offset - pos})
        ops.append({'kind': 'scalar', 'value': new, 'bytes': 2, 'endian': 'little',
                    'provenance': prov(GAIN_SCRIPT,
                                       f'r028_sample_gain.PATCHES[{index}]: {note}')})
        pos = offset + 2
    if pos < len(dsp):
        ops.append({'kind': 'copy', 'source': 'r025.dsp', 'offset': pos,
                    'bytes': len(dsp) - pos})
    return ops


def emit_layer(delta: dict, stage_result: dict, target: bytes,
               r027_expanded: bytes) -> dict:
    """The V1.x emission layer: ``r027.main_expanded`` -> the staged target.

    Step 2's rules, linearly, every byte explained: unchanged runs copy
    from ``r027.main_expanded`` with the offset mapping past the R028 helper
    insertion (target offsets past the insertion window map to source
    offsets minus the insertion length); recorded edits <= 4 bytes are
    scalars (a 3-byte edit splits 2+1 -- no single valid-width scalar
    exists; the jmp rule generalized); a 6-byte ``4e b9``/``4e f9``
    absolute write is two scalars (the opcode generalizes to the jmp form
    -- same shape, same rule); larger
    recorded edits copy from the release's authored-bytes adapter (the
    edit ``new`` bytes concatenated in placement order); the R028 helper
    blobs, the chunk blobs and the copier are adapter sources whose
    provenance is the authoring script/spec + the release's placement.json
    (``toolchain_sha256`` = sha256 of that placement.json); zero padding
    past the parent image end is a fill. The CAVE wrapper is emitted as its
    unchanged R027 template copied + the two packed length operands as
    scalars (the wrapper encoding is one committed template; only
    ``stored//4`` and ``expanded`` differ between releases).

    Three internal gates run before the operations are returned: (1) the
    r027->R028 mapping (helpers + the bootstrap count word + the recorded
    edits reproduce the R028 expanded image), (2) the R028->target stage
    overlay (spec edits + stamp + bootstrap jmp + wrapper + the appended
    copier/chunks reproduce the target byte-for-byte), and (3) a replay of
    the emitted operations against the target through the reference
    semantics. The exporter then re-verifies every operation against the
    target, and ``write_recipes`` re-verifies the emitted recipe against
    the manifest.

    ``r027_expanded`` is the R027 reconstructed expanded image -- the copy
    source for the unchanged runs (the brief's three-argument signature
    plus this source; the emitter cannot compute the mapping without it).
    Returns ``{'operations', 'adapters', 'placement', 'placement_bytes',
    'layer_provenance'}``.
    """
    receipt = stage_result['receipt']
    manifest = stage_result['manifest']
    build_id = manifest['build']
    need(target == stage_result['expanded'], 'target differs from the staged expanded')
    need(receipt['build'] == build_id, 'receipt/build mismatch')
    ins_off = delta['additions'][0]['offset']
    ins_len = sum(a['bytes'] for a in delta['additions'])
    r028_end = len(delta['expanded'])
    # The R027 runtime start: the delta's own runtime extent sits at the
    # end of the (helper-extended) R028 image, so its parent-side offset is
    # fully determined by the recorded delta -- no VA assumption.
    runtime_offset = ins_off + ins_len - len(delta['runtime'])

    # -- the R028 helper blobs: our own compiled code, sliced from the
    # sha-gated R028 reconstruction (the recorded additions pin them).
    helpers = []
    for addition in delta['additions']:
        blob = delta['expanded'][addition['offset']:addition['offset'] + addition['bytes']]
        need(sha(blob) == addition['sha256'],
             f"helper {addition['name']} differs from its recorded sha256")
        helpers.append((addition, blob))

    # -- the bootstrap runtime-count word: build_r028 step 3's bookkeeping
    # (not among the recorded edits); recomputed from the same committed
    # inputs and found exactly once in the parent bootstrap, as there.
    bootstrap_tail = r027_expanded[ins_off:]
    old_count = BE((ins_off - runtime_offset) // 4)
    need(bootstrap_tail.count(old_count) == 1, 'unexpected parent bootstrap')
    count_off = ins_off + ins_len + bootstrap_tail.index(old_count)
    count_new = BE(len(delta['runtime']) // 4)

    # -- gate 1: r027 + helpers + count word + recorded edits == R028.
    ov = bytearray(r027_expanded)
    ov[ins_off:ins_off] = b''.join(blob for _addition, blob in helpers)
    ov[count_off:count_off + 4] = count_new
    for edit in delta['edits']:
        off, new = edit['offset'], bytes.fromhex(edit['after'])
        need(bytes(ov[off:off + len(new)]) == bytes.fromhex(edit['before']),
             f"R028 edit preimage differs at {edit['address']}")
        ov[off:off + len(new)] = new
    need(bytes(ov) == delta['expanded'], 'R028 mapping gate failed')

    # -- the stage changes, from the receipt.
    stamp = receipt['stamp']
    stamp_off = int(stamp['va'], 16) - BASE
    copier_va = int(receipt['copier']['va'], 16)
    boot_off = IMAGE.BOOTSTRAP_JMP_VA - BASE
    meta = receipt['boot_tail']
    wrapper = IMAGE.wrapper_bytes(meta['stored_bytes'], meta['expanded_tail_bytes'])
    wrapper_off = CAVE - BASE
    r027_wrapper = r027_expanded[wrapper_off:wrapper_off + len(wrapper)]
    need(len(wrapper) == len(r027_wrapper), 'wrapper size changed since R027')
    need(wrapper[:22] == r027_wrapper[:22] and wrapper[26:54] == r027_wrapper[26:54]
         and wrapper[58:] == r027_wrapper[58:],
         'CAVE wrapper template differs from R027 beyond the length operands')

    spec_edits = []  # (off, stock, new, mod_id), in application order
    for mod in receipt['mods_applied']:
        for edit in mod['edits']:
            va = int(edit['va'], 0) if isinstance(edit['va'], str) else edit['va']
            spec_edits.append((va - BASE, bytes.fromhex(edit['stock']),
                               bytes.fromhex(edit['new']), mod['id']))

    # -- the append layout: the copier recomputed from the receipt placement
    # (deterministic, committed code) under the version-scoped reservation
    # (copier.reservation: 160 B for V1.5/V1.6, 128 B for V1.0-V1.4) and the
    # chunk blobs from their specs.
    copier_code = STAGE.v1_copier.generate(
        sorted(((int(cm['src_va'], 16), int(cm['dst_va'], 16), cm['bytes'])
                for cm in receipt['chunk_map']), key=lambda extent: extent[1]),
        max_bytes=STAGE.v1_copier.reservation(build_id))
    need(sha(copier_code) == receipt['copier']['sha256'],
         'recomputed copier differs from the receipt')
    objects = [(int(receipt['copier']['va'], 16) - BASE, copier_code,
                f'{build_id}.copier')]
    for cm in receipt['chunk_map']:
        code_va, blob = STAGE.v1_apply.chunk_of(load_mod_spec(cm['id']))
        need(code_va == int(cm['dst_va'], 16) and len(blob) == cm['bytes']
             and sha(blob) == cm['sha256'],
             f"chunk {cm['id']} differs from the receipt")
        objects.append((int(cm['src_va'], 16) - BASE, blob, f'{build_id}.chunk.{cm["id"]}'))
    objects.sort(key=lambda item: item[0])

    # -- gate 2: the R028 image + the stage changes + the append layout
    # reproduce the release target byte-for-byte.
    ov = bytearray(delta['expanded'])
    for off, stock, new, mod_id in spec_edits:
        need(bytes(ov[off:off + len(stock)]) == stock,
             f'{mod_id}: edit stock mismatch at 0x{off + BASE:x}')
        ov[off:off + len(new)] = new
    need(bytes(ov[stamp_off:stamp_off + 4]) == bytes.fromhex(stamp['before']),
         'stamp preimage mismatch')
    ov[stamp_off:stamp_off + 4] = bytes.fromhex(stamp['after'])
    need(bytes(ov[boot_off:boot_off + 6]) == IMAGE.BOOTSTRAP_JMP_STOCK,
         'bootstrap jmp stock mismatch')
    ov[boot_off:boot_off + 6] = b'\x4e\xf9' + BE(copier_va)
    ov[wrapper_off:wrapper_off + len(wrapper)] = wrapper
    # Pre-extend to the target length before the append writes: an object
    # slice assignment past the current end would insert at the clamped
    # position instead of landing at its placed offset (the stage builds
    # ``intended`` the same way -- parent image + zero pad -- first).
    ov.extend(bytearray(len(target) - len(ov)))
    for off, blob, _name in objects:
        need(off >= r028_end, 'placement falls below the parent image end')
        ov[off:off + len(blob)] = blob
    need(bytes(ov) == target, 'stage overlay gate failed')

    # -- the emission change list: the recorded changes in their final
    # form, with the two subsumed entries removed -- the R028 marker flip
    # (superseded by the stage's stamp at the same offset) and the R028
    # CAVE wrapper swap (superseded by the stage's template + operands).
    reset_proof = prov(RESET_SCRIPT,
                       'R028 delta retarget (browser-open gate-2 / setter hook).')
    tail_proof = prov(TAIL_SCRIPT,
                      'R028 bootstrap bookkeeping (jmp retarget + runtime-count word).')
    items = []
    for edit in delta['edits']:
        off = edit['offset']
        if off == stamp_off or off == wrapper_off:
            continue  # superseded by the stage's stamp / wrapper write
        address = int(edit['address'], 16)
        proof = (reset_proof if address in (RESET.PATCH_ADDRESS, RESET.SETTER_HOOK)
                 else tail_proof)
        items.append({'off': off, 'new': bytes.fromhex(edit['after']), 'proof': proof})
    items.append({'off': count_off, 'new': count_new, 'proof': tail_proof})
    for off, _stock, new, mod_id in spec_edits:
        items.append({'off': off, 'new': new,
                      'proof': prov(spec_path(mod_id),
                                    f'Authored edit bytes from the pin-verified {mod_id} spec.')})
    items.append({'off': stamp_off, 'new': bytes.fromhex(stamp['after']),
                  'proof': prov(IMAGE_PY,
                                f'Build-id stamp (R028 -> {build_id}) written by image.stamp().')})
    items.append({'off': boot_off, 'new': b'\x4e\xf9' + BE(copier_va),
                  'proof': prov(STAGE_PY,
                                'Bootstrap jmp retarget to the placed copier (ruling B2).')})
    items.append({'off': wrapper_off, 'new': wrapper, 'kind': 'wrapper',
                  'proof': prov(STAGE_PY,
                                'Recompressed-tail length operands (stored//4, expanded) packed by the stage.')})
    items.sort(key=lambda item: item['off'])
    # Last-writer-wins dedup: a later item at the same offset supersedes an
    # earlier one, so the final bytes per offset are exactly what gate 2's
    # sequential overlay produced. V1.4 needs this: plockfix rewrites
    # sampfix Fix A's three held-trig defer-tail redirects at the same
    # offsets (the spec edits are applied in order by gate 2; the emission
    # change list carries each offset's final form, provenanced to the
    # last writer).
    final_by_off = {}
    for item in items:
        final_by_off[item['off']] = item
    items = sorted(final_by_off.values(), key=lambda item: item['off'])
    prev_end = 0
    for item in items:
        need(item['off'] >= prev_end, 'emission edits overlap')
        prev_end = item['off'] + len(item['new'])

    # -- the linear walk: every target byte explained, in target order.
    ops, adapters = [], {}
    authored = bytearray()
    authored_proofs = []  # the proofs of the items that fed the adapter

    def emit_copy(source, src_off, size):
        ops.append({'kind': 'copy', 'source': source, 'offset': src_off, 'bytes': size})

    def emit_edit(item, src):
        # ``src``: the ``r027.main_expanded`` offset of the item's target
        # offset (identity in region A, minus the insertion in region C).
        off, new, proof = item['off'], item['new'], item['proof']
        if item.get('kind') == 'wrapper':
            # The unchanged R027 template copied; the two packed length
            # operands (each <= 4 bytes) are scalars.
            emit_copy('r027.main_expanded', src, 22)
            ops.append(_scalar(int.from_bytes(new[22:26], 'big'), 4, 'big', proof))
            emit_copy('r027.main_expanded', src + 26, 28)
            ops.append(_scalar(int.from_bytes(new[54:58], 'big'), 4, 'big', proof))
            emit_copy('r027.main_expanded', src + 58, len(new) - 58)
        elif len(new) == 3:
            # A 3-byte edit (lfowaves' two hook-site writes): no single
            # valid scalar width exists -- split high-word-first, the
            # 6-byte jmp's rule generalized (an edit a single valid-width
            # scalar cannot represent becomes consecutive valid-width
            # scalars; both consumers replay the sequence verbatim).
            ops.append(_scalar(int.from_bytes(new[:2], 'big'), 2, 'big', proof))
            ops.append(_scalar(int.from_bytes(new[2:], 'big'), 1, 'big', proof))
        elif len(new) <= 4:
            ops.append(_scalar(int.from_bytes(new, 'big'), len(new), 'big', proof))
        elif len(new) == 6 and new[:2] in (b'\x4e\xb9', b'\x4e\xf9'):
            ops.append(_scalar(int.from_bytes(new[:2], 'big'), 2, 'big', proof))
            ops.append(_scalar(int.from_bytes(new[2:], 'big'), 4, 'big', proof))
        else:
            emit_copy(f'{build_id}.authored', len(authored), len(new))
            authored.extend(new)
            if proof not in authored_proofs:
                authored_proofs.append(proof)

    # Region A: [0, ins_off) -- the identity-mapped base.
    pos = 0
    for item in items:
        if item['off'] >= ins_off:
            break
        if item['off'] > pos:
            emit_copy('r027.main_expanded', pos, item['off'] - pos)
        emit_edit(item, item['off'])
        pos = item['off'] + len(item['new'])
    if pos < ins_off:
        emit_copy('r027.main_expanded', pos, ins_off - pos)

    # Region B: the R028 helper insertion window -- one adapter each.
    for addition, blob in helpers:
        name = f'{build_id}.helper.{addition["name"]}'
        adapters[name] = blob
        emit_copy(name, 0, len(blob))

    # Region C: [ins_off + ins_len, r028_end) -- the mapped tail
    # (source offsets minus the insertion length).
    pos = ins_off + ins_len
    for item in items:
        if item['off'] < pos:
            continue
        if item['off'] >= r028_end:
            break
        if item['off'] > pos:
            emit_copy('r027.main_expanded', pos - ins_len, item['off'] - pos)
        emit_edit(item, item['off'] - ins_len)
        pos = item['off'] + len(item['new'])
    if pos < r028_end:
        emit_copy('r027.main_expanded', pos - ins_len, r028_end - pos)

    # Region D: [r028_end, len(target)) -- the append: zero fills, the
    # copier and the chunk blobs at their placed offsets.
    pos = r028_end
    for off, blob, name in objects:
        if off > pos:
            need(not any(target[pos:off]), 'append gap is not zero')
            ops.append({'kind': 'fill', 'value': 0, 'bytes': off - pos})
        adapters[name] = blob
        emit_copy(name, 0, len(blob))
        pos = off + len(blob)
    if pos < len(target):
        need(not any(target[pos:]), 'append tail is not zero')
        ops.append({'kind': 'fill', 'value': 0, 'bytes': len(target) - pos})
    need(pos == len(target), 'append region does not reach the target end')

    # -- placement.json: the committed layout record (per the brief's
    # schema), and the provenance/toolchain anchor for the adapters.
    placement = {
        'copier_va': receipt['copier']['va'],
        'extents': [{'id': cm['id'], 'va': cm['src_va'], 'bytes': cm['bytes'],
                     'sha256': cm['sha256']} for cm in receipt['chunk_map']],
        'helpers': [{'name': a['name'], 'address': a['address'], 'offset': a['offset'],
                     'bytes': a['bytes'], 'sha256': a['sha256']}
                    for a in delta['additions']],
        'toolchain': {name: {'path': rel, 'sha256': sha((ROOT / rel).read_bytes())}
                      for name, rel in TOOLCHAIN},
        'assembler_args': {
            'gas': ['-mcpu=5475', '<in.S>', '-o', '<out.o>'],
            'ld': ['-Ttext=<address>', '-e', '0', '<in.o>', '-o', '<out.elf>'],
            'objcopy': ['-O', 'binary', '-j', '.text', '<in.elf>', '<out.bin>'],
        },
    }
    placement_bytes = (json.dumps(placement, indent=2) + '\n').encode()
    placement_sha = sha(placement_bytes)
    placement_rel = f'web/recipes/{build_id}/placement.json'
    placement_proof = {'source': placement_rel, 'sha256': placement_sha,
                       'reason': 'Layout record: placement, toolchain binaries and '
                                 'assembler args for this release.'}

    # -- the adapters, with the provenance rule: the authoring script/spec
    # + the placement.json, toolchain_sha256 = sha256 of that placement.json.
    for name, blob in list(adapters.items()):
        if name.endswith('.authored'):
            continue  # added below with the walk's collected proofs
        if '.chunk.' in name:
            mod_id = name.rsplit('.', 1)[-1]
            proof = prov(spec_path(mod_id),
                         f'{mod_id} chunk blob, extracted by apply.chunk_of() '
                         f'from the pin-verified spec.')
        elif '.helper.' in name:
            proof = reset_proof
        else:
            proof = prov(COPIER_PY,
                         'Copier code generated by copier.generate() from the '
                         'receipt placement.')
        adapters[name] = {'bytes': blob, 'provenance': [proof, placement_proof],
                          'toolchain_sha256': placement_sha, 'donor_holes': []}
    if authored:
        # The authored-bytes adapter: the >4-byte edits' new bytes in
        # placement order; provenance = exactly the files that authored
        # those bytes (collected during the walk, deduplicated).
        adapters[f'{build_id}.authored'] = {
            'bytes': bytes(authored), 'provenance': authored_proofs,
            'toolchain_sha256': placement_sha, 'donor_holes': []}

    # -- the derived layer's provenance: the scripts/specs whose bytes it
    # carries (the R027 base rides along structurally via the copy ops).
    layer_provenance = [
        prov(RESET_SCRIPT, 'R028 delta: helper blobs + the two absolute retargets.'),
        prov(TAIL_SCRIPT, 'R028 bootstrap bookkeeping: jmp retarget + runtime-count word.'),
    ]
    seen = {RESET_SCRIPT, TAIL_SCRIPT}
    for _off, _stock, _new, mod_id in spec_edits:
        path = spec_path(mod_id)
        if path not in seen:
            seen.add(path)
            layer_provenance.append(
                prov(path, f'{mod_id} spec: the edits and chunk blob this layer carries.'))
    for path, reason in ((IMAGE_PY, 'Build-id stamp and wrapper encoding (image.stamp / image.wrapper_bytes).'),
                         (STAGE_PY, 'Stage edits: bootstrap jmp retarget, wrapper operands, copier/chunk placement.'),
                         (COPIER_PY, 'Copier code generated by copier.generate() from the receipt placement.')):
        layer_provenance.append(prov(path, reason))
    layer_provenance.append(placement_proof)

    # -- gate 3: the emitted operations replay to the target.
    sim = {'r027.main_expanded': r027_expanded}
    sim.update({name: (ad['bytes'] if isinstance(ad, dict) else ad)
                for name, ad in adapters.items()})
    replay = REFERENCE._reconstruct_operations(
        {'bytes': len(target), 'operations': ops}, sim)
    need(replay == target, 'emitted operations do not reproduce the target')

    return {'operations': ops, 'adapters': adapters, 'placement': placement,
            'placement_bytes': placement_bytes, 'layer_provenance': layer_provenance}


def write_recipes(out: Path, decoded: dict, work: Path) -> None:
    """The full emission pipeline: reconstruct -> rebuild -> stage -> emit.

    ``out`` receives ``<build>/release.json`` for every release,
    ``<build>/{recipe,placement}.json`` for the seven V1.x builds, and
    ``R027/release.json`` -- never ``R027/recipe.json`` (ruling 1: the
    ``git mv`` in the emission commit places the reviewed R027 recipe;
    the generator only projects its release record). ``decoded`` is the
    in-memory decode of both official OS files (never written out);
    ``work`` holds every intermediate (parents, stage outputs, the private
    plan's materialized sources and target files).

    Every emitted recipe is verified twice before it lands: the exporter
    replays every operation against the target bytes and every provenance
    against committed repo files, then the reference reconstruct
    (``tools/recipe_reference.py``) sha-gates the emitted recipe against
    the release manifest (expanded MAIN, DSP and the staged MAIN via the
    shared tail cutoff). A refusal anywhere aborts the run before the
    offending file is written.
    """
    out, work = Path(out), Path(work)
    work.mkdir(parents=True, exist_ok=True)

    # The chain: R027 reconstructed from the committed graph, the R027
    # parent fabricated for it, the reviewed R028 rebuilt from the delta
    # scripts, the R028 parent fabricated for the stage, and the seven
    # staged V1.x targets (each sha-gated on its manifest by the stage).
    r027 = reconstruct_r027(decoded)
    parent27 = fabricate_r027_parent(work / 'parent-r027', r027)
    delta = build_r028(work / 'asm', parent27)
    parent28 = fabricate_r028_parent(work / 'parent-r028', delta)
    targets = stage_targets(parent28, work / 'stage')

    # The R027 graph: its source specs carry over verbatim (insertion
    # order), resolved once here so the private plan can materialize them.
    recipe27 = json.loads(r027_recipe_path().read_text())
    resolved = resolve_all_sources(recipe27, decoded)
    need(resolved.get('r025.dsp') == r027['dsp'],
         'r025.dsp differs from the reconstructed R027 DSP image')
    private = work / 'private'
    private.mkdir(parents=True, exist_ok=True)
    paths = {}
    for name, data in resolved.items():
        path = private / _safe_name(name)
        path.write_bytes(data)
        paths[name] = path

    # R027: only the release projection (the {build, inputs, outputs}
    # slice of releases/r027.json -- the worker's field set).
    r027_manifest = json.loads((ROOT / 'releases/r027.json').read_text())
    _write_atomic(out / 'R027' / 'release.json',
                 (json.dumps({k: r027_manifest[k] for k in ('build', 'inputs', 'outputs')},
                             indent=2) + '\n').encode())

    for build_id, _manifest_path, _flag in RELEASES:
        result = targets[build_id]
        target = result['expanded']
        layer = emit_layer(delta, result, target, r027['main_expanded'])

        # placement.json lands before the export: the layer's and the
        # adapters' provenance anchors it, and export() resolves every
        # provenance source against the repo root.
        _write_atomic(out / build_id / 'placement.json', layer['placement_bytes'])

        # The private plan: the R027 graph's sources verbatim (+ their
        # materialized paths), the new adapters, and the derived layer
        # last (dependency order: every referenced source appears earlier).
        sources = {name: {**spec, 'path': str(paths[name])}
                   for name, spec in recipe27['sources'].items()}
        for name, adapter in layer['adapters'].items():
            path = private / (_safe_name(name) + '.bin')
            path.write_bytes(adapter['bytes'])
            sources[name] = {'kind': 'adapter', 'sha256': sha(adapter['bytes']),
                             'bytes': len(adapter['bytes']),
                             'provenance': adapter['provenance'],
                             'toolchain_sha256': adapter['toolchain_sha256'],
                             'donor_holes': adapter['donor_holes'],
                             'path': str(path)}
        layer_name = f'{build_id}.main_expanded'
        target_dir = work / 'targets'
        target_dir.mkdir(parents=True, exist_ok=True)
        target_path = target_dir / (_safe_name(layer_name) + '.bin')
        target_path.write_bytes(target)
        sources[layer_name] = {
            'kind': 'derived', 'sha256': sha(target), 'bytes': len(target),
            'provenance': layer['layer_provenance'],
            'operations': layer['operations'], 'path': str(target_path)}

        dsp_path = target_dir / (_safe_name(f'{build_id}.dsp') + '.bin')
        dsp_path.write_bytes(delta['dsp'])
        plan = {
            'release': build_id,
            'inputs': result['manifest']['inputs'],
            'sources': sources,
            'images': {
                # The R027 convention: the image is the derived layer.
                'main_expanded': {
                    'sha256': sha(target), 'bytes': len(target),
                    'operations': [{'kind': 'copy', 'source': layer_name,
                                    'offset': 0, 'bytes': len(target)}],
                    'path': str(target_path)},
                'dsp': {
                    'sha256': sha(delta['dsp']), 'bytes': len(delta['dsp']),
                    'operations': dsp_operations(delta['dsp'], r027['dsp'],
                                                 GAIN.PATCHES),
                    'path': str(dsp_path)},
            },
            'postprocess': {'main_tail': {'cutoff': TAIL_CUTOFF}},
        }
        recipe = EXPORT.export(plan, ROOT)

        # Self-verify: the reference reconstruct sha-gates the emitted
        # recipe against the manifest before a single byte is written.
        outputs = result['manifest']['outputs']
        images = REFERENCE.reconstruct(recipe, decoded)
        need(sha(images['main_expanded']) == outputs['expanded_main_sha256'],
             f'{build_id}: emitted recipe does not reconstruct to the manifest')
        need(sha(images['dsp']) == outputs['dsp_sha256'],
             f'{build_id}: emitted DSP does not reconstruct to the manifest')
        need(sha(REFERENCE.compress_tail(images['main_expanded'], TAIL_CUTOFF))
             == outputs['main_sha256'],
             f'{build_id}: emitted staged MAIN does not reconstruct to the manifest')

        _write_atomic(out / build_id / 'recipe.json',
                     (json.dumps(recipe, separators=(',', ':')) + '\n').encode())
        _write_atomic(out / build_id / 'release.json',
                     (json.dumps({k: result['manifest'][k]
                                  for k in ('build', 'inputs', 'outputs')},
                                 indent=2) + '\n').encode())


def main(argv=None) -> None:
    """``python3 tools/build_recipes.py [--out web/recipes] [--work DIR]``.

    Decodes both official OS files once (in memory; ``-I``-safe -- the
    decode never leaves the process), then runs ``write_recipes``. With
    no ``--work``, a private temp dir is created and consumed (deleted);
    with ``--work``, the caller owns the directory and its intermediates
    survive for inspection.
    """
    parser = argparse.ArgumentParser(
        description='Emit the per-release browser recipes (sha-gated '
                    'against the committed release manifests).')
    parser.add_argument('--out', type=Path, default=ROOT / 'web' / 'recipes',
                        help='recipe output root (default: web/recipes)')
    parser.add_argument('--work', type=Path, default=None,
                        help='intermediate work dir (default: a private '
                             'temp dir, deleted after the run)')
    args = parser.parse_args(argv)
    owned = args.work is None
    work = Path(args.work) if not owned else Path(tempfile.mkdtemp(prefix='dn2-recipes-'))
    try:
        dn2, dt2 = resolve_inputs()
        decoded = {**REFERENCE.decode_official(dn2, 'dn2'),
                   **REFERENCE.decode_official(dt2, 'dt2')}
        write_recipes(args.out, decoded, work)
    finally:
        if owned:
            shutil.rmtree(work, ignore_errors=True)
    print(f'Wrote recipes to {args.out}')


if __name__ == '__main__':
    main()