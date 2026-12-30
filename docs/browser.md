# Browser builder

Build the FrankenDN2 V1.x releases in a current desktop browser without
installing the native toolchain. You need the original Digitone II OS 1.11
and Digitakt II OS 1.16 `.syx` files. No sample bank or factory sample
library is required.

1. Open the [FrankenDN2 site](https://nikov35.github.io/FrankenDN2/) — the
   repository's GitHub Pages site.
2. Choose a release (V1.3, the current release, is selected by default),
   select both OS files and click **Build firmware**.
3. When verification finishes, download the `.syx` file.

The dropdown offers the V1.x line: **V1.0, V1.1 (V1.1d), V1.2 and V1.3**,
each built on the R028 base — six sampler Machines, the SEM filter, Recorder,
42-channel USB audio, sample-storage setup and slice persistence. Each
release's feature panel lists its mods and the donor projects behind them;
the panels and the Sources & licences section render from the committed
release manifests and donor map, the same data the repo's attribution docs
carry.

## Trust model

Files stay on your device. The page checks both OS files' exact sha256 and
byte counts against the release manifest before any build starts, builds
locally in a worker, and verifies the result byte-for-byte against the
committed manifest's output hashes before offering the download — a mismatch
fails the build; nothing mismatched is ever offered. Nothing is uploaded,
nothing is stored between visits and the page never flashes your instrument.

The recipes are reviewed patch bytes plus our own compiled code — never
Elektron sections. A few values derived from Elektron data (the SEM graph's
log-cutoff table and TYPE icons) are computed in the browser from your own OS
file; the recipe contains only the formula names. Cancel closes the build
worker; selected files can be reused for another attempt.

Nothing regenerates in CI: the recipes are generated locally, sha-gated
against the manifests and committed under `web/recipes/<R>/`
(`recipe.json` + `release.json` per release); the Pages workflow only stages
them, and `tools/build_site.py` refuses to stage a recipe that drifts from
its manifest.

## R027: legacy target

R027 is not in the dropdown. It is a legacy target: its committed recipe
still builds through the same generalized engine — the worker reconstructs
it and verifies it against the [R027 release hash](../releases/r027.json) —
and the [native builder](../README.md#build) reproduces it too. R027 is
owner-tested, not instrumented, and **USB audio is untested on R027**; stay
on R012 if you rely on it. The current line is V1.x; see the [release
manifest](../releases/r027.json) for R027's changes and limits. Back up
projects and samples and keep an official recovery OS before installing with
Elektron Transfer.

## Run the site locally

The Pages workflow builds the codec with Emscripten 4.0.22 and stages the
site with `tools/build_site.py`. Run the same staging yourself with
Emscripten 4.0.22 available (the version the workflow pins; CI runs the same
script):

```sh
sh web/build-codec.sh
python3 tools/build_site.py --out build/site
python3 -m http.server 8000 --directory build/site --bind 127.0.0.1
```

Open `http://127.0.0.1:8000`. Building from a `file://` page is unsupported;
file verification requires HTTPS or localhost. `tools/build_site.py` stages
`web/` — the pages, `site-data.json`, the codec and the per-release recipes —
behind the same provenance and review checks the commit-time gates enforce,
and never packages firmware inputs or outputs.

## Regenerating the recipes

Recipe regeneration is a local, committed step, never CI. With the two
official OS files in your private workspace, `python3 tools/build_recipes.py`
reconstructs the R028 base from the committed recipe graph, runs the
committed V1.x staging code, and re-emits every release through the reviewed
exporter, self-verified against the manifests by the reference reconstruct
before it is written to `web/recipes/<R>/`. The emitted recipes are reviewed
like any other change and committed; the firmware inputs and outputs stay in
your workspace.

The browser reconstructs the same pinned result as the
[native source build](../README.md#build). The [publication guide](publication.md)
explains how vendor bytes remain in the user's input files. Generated WebAssembly
contains only the original open-source container tool, with its licence retained.