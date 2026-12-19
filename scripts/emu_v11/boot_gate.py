#!/usr/bin/env python3
"""V1.1 boot gate -- the emulator gate every V1.1 build passes (ruling B6).

Boots the build's EXPANDED projection (``expanded/main-os.bin``) from reset
through dnfw's ``emu_boot_check`` machinery and asks the one question that
matters before a flash: does it boot and draw its UI, without faulting?

Ruling B6 (docs/verification/v1.0-emulator.md §6, proven in V1.0 runs 2-6):
the staged form cannot boot in the pinned harness (fixed RTOS entry
0x400004E8, no boot-tail code path), so the gate image is the build's own
``expanded/main-os.bin`` -- the decompressed content of the tail, the form the
harness can boot. Stock controls are extracted the same way (the raw syx
section composes a frame: cached control row ``frames: 1``).

Coverage note: ``entries=[]`` on purpose. The three V1.1 mod stubs do not run
on a plain boot -- groupsep/icon stubs run when the browse list is built and
drawn, the uileds dark-write flips when the PTN view's LED pass runs. Claiming
them as coverage entries here would record zeros that mean "not driven", not
"broken".
Task 10 drives them for real (led_peek.py, icon_frame.py).

Stock control: measured once, cached at --control-cache (default beside the
image). Never written into dnfw's own out/ (V1.1 keeps everything outside both
repos). The cache is trusted only when the emulator fingerprint AND the stock
section sha AND the instruction limit all still match; otherwise re-measured.
The stock section is auto-extracted from the stock .syx (sha-pinned) into
$DT2_SECTIONS when missing, with a .source-sha256 provenance marker.

Run with the pinned digikit's venv (patched Unicorn):

    DIGIKIT=<pinned clone> $DIGIKIT/.venv/bin/python -u \
        scripts/emu_v11/boot_gate.py --image ~/IA/build/v1.1-stage/expanded/main-os.bin

Exit: 0 booted (frames composed, no fault); 1 the image faulted or composed no
UI; 2 the environment is broken (control faults/has no UI, wrong emulator,
missing stock syx/sections) -- nothing was proven about the image.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import emu_env  # noqa: E402


def ensure_stock_sections(syx: pathlib.Path) -> pathlib.Path:
    """-> the sections dir holding section_3_MAIN_OS.bin, extracting it from
    the stock .syx (via the pinned clone's emu.extract) when missing."""
    d = pathlib.Path(os.environ['DT2_SECTIONS'])
    if (d / 'section_3_MAIN_OS.bin').exists():
        return d
    from emu import extract  # pinned clone: use_digikit() put DIGIKIT on sys.path
    print(f'stock sections missing at {d}; extracting from {syx} ...', flush=True)
    d.mkdir(parents=True, exist_ok=True)
    extract.extract(str(syx), str(d))
    marker = d / '.source-sha256'
    if not marker.exists():
        marker.write_text(emu_env.sha256_file(syx) + '\n')
    return d


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument('--image', type=pathlib.Path, required=True,
                   help="the build's expanded/main-os.bin (ruling B6 gate image)")
    p.add_argument('--limit', type=int, default=450_000_000,
                   help='instruction limit (the gate convention: 450,000,000)')
    p.add_argument('--control-cache', type=pathlib.Path, default=None,
                   help='stock control cache (default: <image dir>/boot-control.json)')
    p.add_argument('--refresh-control', action='store_true',
                   help='re-measure the stock control even if the cache looks valid')
    p.add_argument('--dnfw', type=pathlib.Path, default=None,
                   help='dnfw checkout with scripts/emu_boot_check.py '
                        '(default: $DNFW_ROOT or ~/IA/repos/dnfw)')
    p.add_argument('--out', type=pathlib.Path, default=None,
                   help='run-record dir (default: <image dir>/emu_v11/boot-gate)')
    args = p.parse_args()

    image = args.image.resolve()
    if not image.is_file():
        print(f'FAIL: no image at {image}', file=sys.stderr)
        return 2
    out = (args.out or image.parent / 'emu_v11' / 'boot-gate').resolve()
    out.mkdir(parents=True, exist_ok=True)
    cache = (args.control_cache or image.parent / 'boot-control.json').resolve()

    record = {'script': 'boot_gate.py', 'image': str(image),
              'image_sha256': emu_env.sha256_file(image),
              'image_stamp': emu_env.image_stamp(image), 'limit': args.limit}

    # 1. The pinned emulator, verified before anything is measured on it.
    root = emu_env.verify_emulator()
    print(f'emu_v11: pinned digikit {root} (fingerprint {emu_env.FINGERPRINT} ok)', flush=True)
    syx = emu_env.resolve_syx()
    if not syx.is_file():
        print(f'FAIL: no stock .syx at {syx} -- set DT2_SYX (or DN2_WORKSPACE)', file=sys.stderr)
        return 2
    record['stock_syx_sha256'] = emu_env.sha256_file(syx)

    # 2. dnfw's gate machinery, wired to the pinned clone (emulib.paths reads
    #    the environment at import time, so it must be set first).
    dnfw = (args.dnfw or pathlib.Path(os.environ.get('DNFW_ROOT')
                                       or pathlib.Path.home() / 'IA/repos/dnfw')).resolve()
    if not (dnfw / 'scripts/emu_boot_check.py').is_file():
        print(f'FAIL: no emu_boot_check.py under {dnfw}/scripts -- set DNFW_ROOT', file=sys.stderr)
        return 2
    os.environ.setdefault('DIGIKIT', str(root))
    os.environ.setdefault('DT2_SYX', str(syx))
    os.environ.setdefault('DT2_SECTIONS',
                          str(pathlib.Path.home() / 'IA/build/v1.1-controls/sections'))
    sys.path.insert(0, str(dnfw / 'scripts'))
    import emu_boot_check as ebc  # noqa: E402  (runs paths.use_digikit at import)
    if ebc.emulator_fingerprint() != emu_env.FINGERPRINT:
        print(f'FAIL: emu_boot_check resolved emulator fingerprint '
              f'{ebc.emulator_fingerprint()} != {emu_env.FINGERPRINT}', file=sys.stderr)
        return 2

    ensure_stock_sections(syx)
    stock = pathlib.Path(ebc.stock_path())
    if not stock.is_file():
        print(f'FAIL: stock section missing at {stock}', file=sys.stderr)
        return 2
    stock_sha = emu_env.sha256_file(stock)
    record['stock_section'] = str(stock)
    record['stock_section_sha256'] = stock_sha

    profile = ebc.symbols.resolve(stock.read_bytes())
    frame_at = profile.panel_diff

    # 3. The control: what a real stock boot does on this emulator, so "no UI
    #    yet" is distinguishable from "not far enough yet".
    row = None
    if cache.exists() and not args.refresh_control:
        try:
            row = json.loads(cache.read_text())
        except json.JSONDecodeError:
            row = None
        if row and not (row.get('emulator') == emu_env.FINGERPRINT
                        and row.get('stock_sha256') == stock_sha
                        and row.get('limit') == args.limit):
            print('control cache stale (emulator/stock/limit moved); re-measuring', flush=True)
            row = None
    if row is None:
        print('measuring the stock control (once per emulator+stock+limit) ...', flush=True)
        started = time.time()
        ran, frames, fault, _ = ebc.run(str(stock), args.limit, frame_at)
        row = {'ran': ran, 'frames': frames, 'fault': fault, 'limit': args.limit,
               'seconds': round(time.time() - started, 1),
               'emulator': emu_env.FINGERPRINT, 'stock_sha256': stock_sha}
        cache.write_text(json.dumps(row, indent=1) + '\n')
        print(f'  control: {row["frames"]} frame(s), fault={row["fault"] is not None}, '
              f'{row["seconds"]}s -> cached at {cache}', flush=True)
    if row['fault'] is not None or row['frames'] == 0:
        print(f'FAIL: the stock CONTROL is broken (frames={row["frames"]}, '
              f'fault={row["fault"]}) -- harness/section problem, not an image verdict',
              file=sys.stderr)
        return 2

    # 4. The gate itself.
    print(f'booting {image} (limit {args.limit:,}) ...', flush=True)
    started = time.time()
    ran, frames, fault, _ = ebc.run(str(image), args.limit, frame_at, entries=())
    seconds = round(time.time() - started, 1)
    record.update({'ran': ran, 'frames': frames, 'seconds': seconds,
                   'fault': fault, 'control': row})

    if fault is not None:
        print(f'FAULT: the firmware reporter at 0x4011EA6A ran: {fault}')
        print(f'boot_gate: FAIL (fault) after {ran:,} instructions, {seconds}s')
        record['exit'] = 1
        emu_env.write_run_record(out, record)
        return 1
    if frames == 0:
        print('NO UI: booted without faulting but never composed a frame '
              '(a hang looks like a pass to anything that only watches for a crash)')
        print(f'boot_gate: FAIL (no UI) after {ran:,} instructions, {seconds}s')
        record['exit'] = 1
        emu_env.write_run_record(out, record)
        return 1
    print(f'booted: {frames} frame(s) composed, no fault, {ran:,} instructions, {seconds}s '
          f'(control: {row["frames"]} frame(s), {row["seconds"]}s)')
    print(f'boot_gate: PASS  image sha256 {record["image_sha256"]}')
    record['exit'] = 0
    emu_env.write_run_record(out, record)
    return 0


if __name__ == '__main__':
    sys.exit(main())