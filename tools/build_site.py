#!/usr/bin/env python3
"""Stage only reviewed browser assets; never package firmware inputs or outputs.

Generalized per release (Task 6): every build in ``BUILDS`` is staged from
``web/recipes/<R>/`` after per-release identity checks against the committed
manifest -- the second gate behind the browser engine's runtime ``supportedBuild``
check (``web/recipe.js``); the Python reference reconstruct deliberately drops
the release/schema allowlist, so staging owns that verification. Recipes are
generated locally and committed; this stager never regenerates them.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]
# Recipe dir == build id; manifests stay repo-side (never staged).
BUILDS = {'R027': 'releases/r027.json', 'V1.0': 'releases/v1.0.json',
          'V1.1': 'releases/v1.1d.json', 'V1.2': 'releases/v1.2.json',
          'V1.3': 'releases/v1.3.json', 'V1.4': 'releases/v1.4.json',
          'V1.5': 'releases/v1.5.json', 'V1.6': 'releases/v1.6.json'}
# Flat site assets staged verbatim: the tuple the single-release builder
# staged, minus the per-release recipe.json/release.json (they stage under
# recipes/<R>/ now), plus ui-core.js (pure UI helpers) and site-data.json
# (donor map + per-release feature panels) joining in Task 8; favicon.svg
# (the owner-approved DN2 monogram) joining 2026-12-30.
FILES = ('index.html', 'style.css', 'app.js', 'build-worker.js', 'recipe.js',
         'firmware-codec.js', 'generated.js', 'codec-native.mjs', 'codec-native.wasm',
         'codec-LICENSE.txt', 'sem-kernel-LICENSE.txt', 'ui-core.js', 'site-data.json',
         'favicon.svg')
# codec-native.mjs/.wasm + codec-LICENSE.txt are machine-local, gitignored
# outputs (web/build-codec.sh, emsdk-pinned); CI builds them before staging,
# so the strict missing-asset gate below stays.
OP_KINDS = ('copy', 'fill', 'scalar')
PROVENANCE_KINDS = ('adapter', 'generated', 'computed', 'derived')
IMAGE_MANIFEST_KEYS = (('main_expanded', 'expanded_main_sha256'),
                       ('dsp', 'dsp_sha256'))


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def verify_release(build_id, recipe, release, manifest, root):
    """Per-release identity gate.

    ``recipe`` + ``release.json`` must agree with each other and with the
    committed manifest (recipe.release == build id == release.build; schema 1;
    inputs equal to the manifest inputs; per-image sha vs manifest outputs;
    op byte-sums; op kinds copy/fill/scalar only; release.json's
    {build, inputs, outputs} == the manifest projection), and every provenance
    entry must resolve to a committed file under ``root`` with a matching
    sha256. Raises ``ValueError`` on any drift -- never stage a mismatch.
    """
    if (recipe.get('release') != build_id or release.get('build') != build_id or
            manifest.get('build') != build_id):
        raise ValueError(f'{build_id}: release identity differs')
    if recipe.get('schema') != 1:
        raise ValueError(f'{build_id}: unsupported recipe schema')
    for key in ('inputs', 'outputs'):
        if key not in manifest:
            raise ValueError(f'{build_id}: malformed manifest (missing {key})')
    if recipe.get('inputs') != manifest['inputs']:
        raise ValueError(f'{build_id}: browser recipe inputs differ from manifest')
    for image, key in IMAGE_MANIFEST_KEYS:
        identity = recipe['images'][image]
        if identity['sha256'] != manifest['outputs'][key]:
            raise ValueError(f'{build_id} {image}: release identity differs')
        if sum(op['bytes'] for op in identity['operations']) != identity['bytes']:
            raise ValueError(f'{build_id} {image}: incomplete recipe')
    proofs = []
    for spec in recipe['sources'].values():
        if spec['kind'] in PROVENANCE_KINDS:
            proofs.extend(spec['provenance'])
    for image in [*recipe['images'].values(),
                  *(spec for spec in recipe['sources'].values() if spec['kind'] == 'derived')]:
        for op in image['operations']:
            if op['kind'] not in OP_KINDS:
                raise ValueError(f'{build_id}: unreviewed recipe operation')
            if 'provenance' in op:
                proofs.append(op['provenance'])
    for proof in proofs:
        path = Path(proof['source'])
        if path.is_absolute() or '..' in path.parts:
            raise ValueError(f'{build_id}: non-public source provenance')
        if _sha256(root / path) != proof['sha256']:
            raise ValueError(f'{build_id}: source provenance changed: {path}')
    if release != {key: manifest[key] for key in ('build', 'inputs', 'outputs')}:
        raise ValueError(f'{build_id}: release record differs from manifest')


def build(output, root=ROOT):
    for build_id, manifest_rel in BUILDS.items():
        manifest = json.loads((root / manifest_rel).read_text())
        recipe_dir = root / 'web' / 'recipes' / build_id
        recipe = json.loads((recipe_dir / 'recipe.json').read_text())
        release = json.loads((recipe_dir / 'release.json').read_text())
        verify_release(build_id, recipe, release, manifest, root)
    codec = json.loads((root / 'web/codec-build.json').read_text())
    for name, expected in codec['sources'].items():
        if _sha256(root / name) != expected:
            raise ValueError(f'Codec source changed: {name}')
    staged_names = [*FILES, *(f'{build_id}/{path.name}' for build_id in BUILDS
                              for path in (root / 'web' / 'recipes' / build_id).iterdir())]
    # Firmware gate: no staged file may end in .syx -- checked before the
    # output tree exists so a refusal never leaves a partial site behind.
    for name in staged_names:
        if name.casefold().endswith('.syx'):
            raise ValueError(f'Firmware artifact in staged tree: {name}')
    for name in FILES:
        path = root / 'web' / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f'Missing or unreviewed site asset: {name}')
    for build_id in BUILDS:
        for path in (root / 'web' / 'recipes' / build_id).iterdir():
            if path.is_symlink() or not path.is_file():
                raise ValueError(f'Missing or unreviewed recipe asset: {build_id}/{path.name}')
    output.mkdir(parents=True, exist_ok=False)
    for name in FILES:
        shutil.copyfile(root / 'web' / name, output / name)
    for build_id in BUILDS:
        target = output / 'recipes' / build_id
        target.mkdir(parents=True)
        for path in sorted((root / 'web' / 'recipes' / build_id).iterdir()):
            shutil.copyfile(path, target / path.name)
    print(f'Staged {len(FILES)} browser assets + {len(BUILDS)} release recipe '
          f'pairs; no firmware inputs or outputs.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    build(parser.parse_args().out)