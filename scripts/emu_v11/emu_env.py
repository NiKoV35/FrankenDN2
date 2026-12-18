"""Shared environment for the V1.1 emulator harness scripts (scripts/emu_v11/).

Every script here runs the emulator, so every script re-verifies the same thing
first: that the emulator is the pinned one. The stock control fingerprint
``2da5ab475f89017f`` is the digest of the pinned digikit's ``emu/*.py`` sources
(clone ``.toolchain/src/digikit`` @ 6f812e994 + the skill's local patch -- the
clone every V1.x control was measured under; docs/verification/v1.0-emulator.md
and the plan's Global Constraints). A control measured under a different
``emu/`` is a wrong answer, so a mismatch is fatal, never a warning.

cfkit's own path resolution (``dn2paths``) points at the workspace clone
``$DN2_WORKSPACE/repos/digikit``, whose ``emu/`` sources DIFFER from the pinned
ones (fingerprint ``fcb5be36bb6781c0``). ``import_cfkit`` therefore puts the
pinned clone (both ``digikit/`` and ``digikit/tools/``) on ``sys.path`` and
imports the ``emu`` modules cfkit needs BEFORE cfkit itself is imported, so
cfkit's later ``from emu import ...`` / ``import emucheck`` resolve from the
module cache -- the pinned sources -- no matter what ``dn2paths`` prefers.

Run every script with the pinned digikit's venv (patched Unicorn):

    DIGIKIT=<pinned clone> $DIGIKIT/.venv/bin/python -u scripts/emu_v11/<script>.py ...

Exit-code convention (all four scripts): 0 = the checks passed; 1 = a check
failed (the verdict lines say which); 2 = environment/boot failure (nothing
was proven either way -- fix the harness or the image, not the verdict).
"""

from __future__ import annotations

import hashlib
import os
import pathlib
import struct
import sys
import time

#: The pinned emulator's emu/*.py digest (emu_boot_check.emulator_fingerprint's
#: algorithm: sha256 over sorted emu/*.py names+bytes, first 16 hex chars).
FINGERPRINT = '2da5ab475f89017f'

LED_CACHE = 0x466B7420              # one byte per panel channel: the last colour sent
GROUPSTUB_RUNTIME = 0x47A5E16C      # groupsep stub (image copy 0x40338708, boot-propagated)
UILEDWRAP_RUNTIME = 0x47A5E194      # uileds wrapper (image copy 0x40338730)
DT2ICONS_CHUNK = 0x467A0000         # dt2icons chunk: stub @ +0, T table @ +0x50, D @ +0x68, planes @ +0xD8
PLANE_BYTES = 44                    # one plane slot: 11 rows x 1 word (the descriptors' h=11 / rowWords=1)
STAMP_VA = 0x4037FFA8               # the build stamp ("V1.0"/"V1.1")
IMAGE_BASE = 0x40000400             # every VA in an image file is VA - IMAGE_BASE as file offset

SPARE = 0x46A00000                  # cfkit maps 2 MB of unmapped scratch here (Kit.__init__)
CALL_SP, CALL_RET = 0x46A80000, 0x46A8F000   # cfkit's synthetic-call frame and stop address


def repo_root() -> pathlib.Path:
    """The frankendn2 checkout this script lives in (scripts/emu_v11/ -> repo)."""
    return pathlib.Path(__file__).resolve().parents[2]


def specs_dir() -> pathlib.Path:
    """The V1.1 spec set (sha-pinned; the only firmware-derived data these scripts read)."""
    return repo_root() / 'port' / 'mods' / 'specs_v11'


def digikit_path() -> pathlib.Path:
    """The digikit clone to run on: $DIGIKIT, else this checkout's pinned
    .toolchain clone, else the workspace clone (the fingerprint check is what
    makes the choice safe, not this order)."""
    env = os.environ.get('DIGIKIT')
    if env:
        return pathlib.Path(env).expanduser()
    local = repo_root() / '.toolchain' / 'src' / 'digikit'
    if local.is_dir():
        return local
    ws = pathlib.Path(os.environ.get('DN2_WORKSPACE', '~/IA')).expanduser()
    return ws / 'repos' / 'digikit'


def emulator_fingerprint(emu_dir: pathlib.Path) -> str:
    """emu_boot_check.emulator_fingerprint's algorithm, on any emu/ directory."""
    digest = hashlib.sha256()
    for path in sorted(emu_dir.glob('*.py')):
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()[:16]


def verify_emulator() -> pathlib.Path:
    """-> the pinned digikit's root, after proving its emu/ is the pinned one.
    Exits 2 on any mismatch -- a run on the wrong emulator proves nothing."""
    root = digikit_path()
    emu = root / 'emu'
    if not emu.is_dir():
        sys.exit(f'emu_v11: no digikit emu/ sources at {emu} -- set DIGIKIT to the pinned clone (6f812e994)')
    got = emulator_fingerprint(emu)
    if got != FINGERPRINT:
        sys.exit(f'emu_v11: emulator fingerprint {got} != pinned {FINGERPRINT} '
                 f'({emu}) -- this run would be a control measured under a different emulator; '
                 f'point DIGIKIT at the pinned clone')
    return root


def resolve_syx() -> pathlib.Path:
    """The stock Digitone II OS 1.11 .syx: $DT2_SYX, else $DN2_STOCK, else the workspace default."""
    for var in ('DT2_SYX', 'DN2_STOCK'):
        env = os.environ.get(var)
        if env:
            return pathlib.Path(env).expanduser()
    ws = pathlib.Path(os.environ.get('DN2_WORKSPACE', '~/IA')).expanduser()
    return ws / 'Digitone_II_OS1.11.syx'


def import_cfkit():
    """cfkit, wired to the PINNED digikit (see the module docstring). Call
    verify_emulator() first. Returns the imported cfkit module."""
    root = verify_emulator()
    for p in (str(root), str(root / 'tools')):
        if p not in sys.path:
            sys.path.insert(0, p)
    # Resolve cfkit's emu dependencies from the pinned clone BEFORE cfkit
    # imports them; afterwards its `from emu import ...` hits the module cache.
    import emu.panel            # noqa: F401
    import emu.panelin          # noqa: F401
    import emu.longrun          # noqa: F401
    import emu.snapshot         # noqa: F401
    import emucheck             # noqa: F401
    cfkit_dir = os.environ.get('CFKIT_DIR') or str(
        pathlib.Path.home() / '.claude/skills/digitone-2-modding-skill/scripts')
    if cfkit_dir not in sys.path:
        sys.path.insert(0, cfkit_dir)
    import cfkit
    return cfkit


def sections_dir() -> pathlib.Path:
    """The stock-section extraction dir (boot_gate.py auto-extracts here):
    $DT2_SECTIONS, else the workspace default."""
    env = os.environ.get('DT2_SECTIONS')
    if env:
        return pathlib.Path(env).expanduser()
    ws = pathlib.Path(os.environ.get('DN2_WORKSPACE', '~/IA')).expanduser()
    return ws / 'build' / 'v1.1-controls' / 'sections'


def sections_env() -> None:
    """Wire the cfkit device-profile env before any Kit boot: cfkit's
    fastemu.setup resolves the profile via emu.config.main_image() (DT2_MAIN_IMG,
    else a sections/*MAIN_OS*.bin glob under DT2_SECTIONS) and does NOT accept
    the raw stock .syx. setdefault semantics -- an explicit env wins. Exits 2
    when the stock section is missing: auto-extraction stays boot_gate.py's job,
    so point at its extraction dir (or set DT2_SECTIONS/DT2_MAIN_IMG)."""
    d = sections_dir()
    main = d / 'section_3_MAIN_OS.bin'
    if not main.is_file():
        print(f'emu_v11: no stock MAIN OS section at {main} -- run '
              f'scripts/emu_v11/boot_gate.py once (it auto-extracts the section '
              f'from the stock .syx), or set DT2_SECTIONS/DT2_MAIN_IMG', file=sys.stderr)
        sys.exit(2)
    os.environ.setdefault('DT2_SECTIONS', str(d))
    os.environ.setdefault('DT2_MAIN_IMG', str(main))


def boot_kit(cfkit, image: pathlib.Path, out: pathlib.Path, syx: pathlib.Path | None = None):
    """A Kit booted to the main screen on `image` (the section_3.bin form --
    cfkit boots it from reset once per image and caches the snapshot beside it).
    ~60 s cold, ~1 s from cache."""
    sections_env()
    syx = syx or resolve_syx()
    out.mkdir(parents=True, exist_ok=True)
    print(f'booting {image} ...', flush=True)
    started = time.time()
    k = cfkit.Kit(str(image), str(syx), None, str(out))
    print(f'  main screen reached in {round(time.time() - started, 1)}s', flush=True)
    return k


def stable_frame(k, tries: int = 10, gap: int = 2_000_000):
    """The composed SSD1306 frame as 1024 raw bytes, read until two consecutive
    reads are equal (a capture can land mid-redraw; panel.read's own docstring
    says a torn page-boundary read is possible outside the diff hook)."""
    from emu import panel
    prev = panel.read(k.h.m, k.h.profile.fb_front)
    for _ in range(tries):
        k.h.run(gap)
        cur = panel.read(k.h.m, k.h.profile.fb_front)
        if cur is not None and cur == prev:
            return cur
        prev = cur
    raise SystemExit('emu_v11: could not capture a stable frame (never two equal reads)')


def sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for block in iter(lambda: fh.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def image_stamp(image: pathlib.Path) -> str:
    """The build stamp at STAMP_VA, as text ("" if the image is not readable at
    that offset -- the caller decides whether that is fatal)."""
    data = image.read_bytes()
    off = STAMP_VA - IMAGE_BASE
    if off < 0 or off + 4 > len(data):
        return ''
    return data[off:off + 4].decode('ascii', 'replace')


def be(v: int) -> bytes:
    return struct.pack('>I', v & 0xFFFFFFFF)


def write_run_record(out: pathlib.Path, record: dict) -> pathlib.Path:
    """The run record Task 10's verification doc cites: image identities, the
    checks and their outcomes, the verdict, the exit code."""
    import json
    path = out / 'run-record.json'
    record.setdefault('verdict', 'PASS' if record.get('exit', 0) == 0 else 'FAIL')
    path.write_text(json.dumps(record, indent=1) + '\n')
    return path