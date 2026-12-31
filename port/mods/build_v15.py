#!/usr/bin/env python3
"""Thin V1.5 wrapper: the validated R028 build -> the V1.5 stage -> V1.5.syx.

Chains the gate-configured R028 build (``build.py --target R028``: official
inputs only, no sample bank) into the V1.5 mod-layer stage
(``port/mods/build_dn2_v1_mods.py --v1.5``: the V1.4 nine mods -- the four
vendored dnfw mods minus sendloop, the three specs_v11 UI mods, the
specs_v13 sysmeter and the specs_v14 plockfix revert -- followed by
``specs_v15`` lfowaves, dnfw's LFO-waves mod: seven new LFO waveforms --
STEP, PULS, NOIS, TRAP and three swappable wavetables -- after RAND, with
waveform-derived glyphs; upstream hardware-passed 2026-09-17; Approach A:
the upstream blob placed byte-identical at its assembled VAs), packages
section 3 (the staged V1.5 MAIN) + section 7 (R028's DSP ``ae315fc0...`` --
unchanged, no DSP-side work in V1.5) with the container tool, verifies every
output against ``releases/v1.5.json``, and copies the syx to ``--out``.

Every guard stays where it is: the R028 build verifies its own outputs
against ``releases/r028.json``, the stage verifies its parent and every spec
pin refuse-on-mismatch, and this wrapper re-verifies the packaged artifacts
against the committed manifest. A refusal anywhere is a signal, never an
obstacle -- this wrapper never relaxes, monkeypatches, or bypasses any guard,
and never touches the R0xx stage scripts or ``port/public-bank/build.py``
(the only ``build.py`` change is the two-spot ``--target V1.5`` delegation
that loads this module).

V1.5 IS the default --target as of the owner's hardware confirmation
(2026-12-31; the default switch is its own owner-confirmation commit, the
cdc99e1 pattern).

Invoked from ``build.py --target V1.5``; ``build(args)`` returns the path
of the copied syx. Stdlib only.
"""

import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]


def _sha256(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def build(args):
    """Run the full V1.5 chain for ``args``; copy and return the syx path."""
    from tools.check_inputs import inputs, verify

    if args.sample_bank is not None:
        raise ValueError('--target V1.5 uses the gate configuration: '
                         'official inputs only, no --sample-bank')

    # Cheap guards first, input verification last: nothing expensive runs
    # until every refusal below has passed (same fail-fast ordering as the
    # V1.0/V1.1/V1.2/V1.3/V1.4 wrappers).
    paths = json.loads(args.toolchain.read_text())
    if not Path(paths['container_tool']).exists():
        raise ValueError('Missing tool dependency container_tool; '
                         'rerun port/tools/bootstrap.py')

    out = args.out.resolve()
    if out == ROOT or ROOT in out.parents:
        raise ValueError('--out must be outside the source repository')
    if out.exists():
        raise FileExistsError(f'Refusing to overwrite {out}')
    if args.work:
        work = args.work.resolve()
        if work == ROOT or ROOT in work.parents:
            raise ValueError('--work must be outside the source repository')
        work.mkdir(parents=True, exist_ok=False)
    else:
        work = Path(tempfile.mkdtemp(prefix='dn2-v1.5-'))
    print(f'Private build directory: {work}', flush=True)

    # Official inputs, resolved and verified as tools/check_inputs does for
    # the R028 gate run (fails fast before any long build).
    private = inputs(args.dn2, args.dt2, None, target='R028')

    r028_work = work/'r028-base'
    r028_syx = work/'r028-base.syx'

    def run(label, command, log):
        print(label, flush=True)
        with log.open('w') as stream:
            completed = subprocess.run([sys.executable, '-B', *command],
                                       cwd=ROOT, stdout=stream,
                                       stderr=subprocess.STDOUT)
        if completed.returncode:
            raise RuntimeError(f'{label} failed; inspect {log}')

    # (1) The validated R028 build, gate configuration (official inputs, no
    # sample bank). Its own guards verify every output against
    # releases/r028.json before it returns.
    run('01-R028 rebuilding',
        [str(ROOT/'build.py'), '--target', 'R028',
         '--dn2', str(private['dn2']), '--dt2', str(private['dt2']),
         '--work', str(r028_work), '--out', str(r028_syx),
         '--toolchain', str(args.toolchain.resolve())],
        work/'r028-build.log')

    # (2) The parent (the R028 stage output) and the DSP section it packages.
    parent = r028_work/'sem/r028'
    dsp = r028_work/'sem/dsp-r028/section_7.bin'
    for required in (parent/'main-os.bin', parent/'build-receipt.json',
                     parent/'expanded/main-os.bin', dsp):
        if not required.is_file():
            raise ValueError(f'R028 build did not produce {required}')

    # (3) The mod-layer stage: --v1.5 applies the V1.5 spec set (the V1.4
    # set -- the four dnfw mods minus sendloop, the specs_v11 UI mods, the
    # specs_v13 sysmeter and the specs_v14 plockfix revert -- plus
    # specs_v15 lfowaves, the dnfw LFO-waves mod) over the R028 parent. The
    # stage verifies the parent receipt, the stock bytes and every spec pin
    # refuse-on-mismatch.
    stage = [str(ROOT/'port/mods/build_dn2_v1_mods.py'),
             '--parent', str(parent), '--out', str(work/'v15'),
             '--v1.5']
    # NB: no --mods spot exists on the build.py CLI (two-spot delegation
    # constraint), so this passthrough is unreachable from it today; the
    # getattr below future-proofs it for a future caller -- keep it.
    mods = getattr(args, 'mods', None)
    if mods:
        stage += ['--mods', str(mods)]
    run('02-V1.5-mod-layer staging', stage, work/'stage-build.log')

    # (4) Package: section 3 = the staged V1.5 MAIN, section 7 = R028's DSP
    # (unchanged -- V1.5 has no DSP-side work).
    result = work/'V1.5.syx'
    if result.exists():
        raise FileExistsError(f'Refusing to overwrite {result}')
    print('Packaging V1.5', flush=True)
    with (work/'packaging.log').open('w') as log:
        subprocess.run([paths['container_tool'], '-i', str(private['dn2']),
                        '-c', '3', str(work/'v15/main-os.bin'),
                        '-c', '7', str(dsp), '-o', str(result)],
                       stdout=log, stderr=subprocess.STDOUT, check=True)

    # (5) Verify every output against the committed manifest.
    expected = json.loads((ROOT/'releases'/'v1.5.json').read_text())['outputs']
    for path, key in ((work/'v15/main-os.bin', 'main_sha256'),
                      (work/'v15/expanded/main-os.bin', 'expanded_main_sha256'),
                      (work/'v15/runtime.bin', 'runtime_sha256'),
                      (dsp, 'dsp_sha256')):
        if _sha256(path) != expected[key]:
            raise ValueError(f'V1.5 output hash mismatch: {path} '
                             f'differs from outputs.{key}')
    verify(result, {'bytes': expected['sysex_bytes'],
                    'sha256': expected['sysex_sha256']}, 'V1.5 output')

    # (6) Copy to --out (exclusive-create, outside the repo).
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open('xb') as target, result.open('rb') as source:
        shutil.copyfileobj(source, target)

    # (7) Print the sha256.
    print(f'Exact V1.5 verified: {out}')
    print(f'SHA-256: {expected["sysex_sha256"]}')
    print(f'Private intermediate files and logs retained at {work}')