"""Repo-side generator for the in-browser release recipes.

Part 1 (this module): reconstruct the reviewed R028 base from the committed
recipe graph (``web/recipe.json``) + the committed R028 delta scripts, gated
byte-exactly against ``releases/r028.json`` -- no native build, no
``r028-p2`` parent; the only toolchain touch is assembling the two R028
helper blobs with the machine-local ``.toolchain/binutils-build`` tree.
Part 2: the V1.0-V1.3 staging targets -- the committed V1.x stage
(``port/mods/build_dn2_v1_mods.py``, read-only) run on the fabricated R028
parent, manifest-gated by ``tests/test_build_recipes.py``. Task 4 adds the
op emission/CLI on top.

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
import importlib.util
import json
import os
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
# that produces the V1.0-V1.3 targets from the fabricated R028 parent. Its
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
            ('V1.3', 'releases/v1.3.json', 'v13'))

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


def reconstruct_r027(decoded: dict) -> dict:
    """Task 1's reconstruct of ``web/recipe.json``, gated on the manifest.

    Returns the reconstructed images (``main_expanded``, ``dsp``); refuses
    unless every identity matches ``releases/r027.json``'s ``outputs``
    (expanded MAIN, DSP and the staged MAIN via the shared tail cutoff).
    """
    recipe = json.loads((ROOT / 'web/recipe.json').read_text())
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