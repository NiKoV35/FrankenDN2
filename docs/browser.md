# Browser builder

Build the FrankenDN2 V1.x releases in a current desktop browser without
installing the native toolchain. You need the original Digitone II OS 1.11
and Digitakt II OS 1.16 `.syx` files. No sample bank or factory sample
library is required.

1. Open the [FrankenDN2 site](https://nikov35.github.io/FrankenDN2/) — the
   repository's GitHub Pages site.
2. Choose a release (V1.6, the current release, is selected by default),
   select both OS files and click **Build firmware**.
3. When verification finishes, download the `.syx` file.

The dropdown offers **all seven releases V1.0–V1.6** (owner decision
2027-01-01: "add all releases ... in the dropdown list of the website") —
V1.6 the current release (hardware-confirmed 2027-01-01, the 2-click
switchfix trial) is selected by default: the site picks the last entry, and
V1.6 is also the default build target. Every release's feature panel lists
every feature and mod the release carries, with their sources and donors —
the V1.6 panel mirrors the README's "What's in V1.6" table (the eight base
capabilities, the nine mods V1.4 had, the lfowaves and switchfix rows);
the older releases' panels carry their own manifests' feature sets (V1.0
and V1.1 include the sendloop row, which left the lineage in V1.2). The
panel and the Sources & licences section render from the committed site
data (`tools/build_site_data.py` generates it from the donor map, the
release manifests and the curated panel constants).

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

`tools/build_site.py` refuses an existing output directory, so a second run
fails: remove `build/site` first, or point `--out` at a fresh directory.

Open `http://127.0.0.1:8000`. Building from a `file://` page is unsupported;
file verification requires HTTPS or localhost. `tools/build_site.py` stages
`web/` — the pages, `site-data.json`, the codec and the per-release recipes —
behind the same provenance and review checks the commit-time gates enforce,
and never packages firmware inputs or outputs.

### Manual browser checklist (owner-run)

Serve the staged site as above, then work through this list. Where an
automated gate exists, it is named — the checklist covers what no unit test
can.

1. The page renders dark and responsive; nav and sections follow design v2;
   the spinner CSS animates.
2. The dropdown offers all seven releases V1.0–V1.6 (V1.6 selected by
   default), with the right labels; the features panel lists all nineteen
   features and mods (the README's "What's in V1.6" table); source/donor
   tags render (donor chips link out).
3. **Wrong-file precheck**: pick a non-OS file or a stale OS → an immediate
   fail-fast message naming the file; no worker starts (pinned:
   `tools/test_ui_core.mjs` precheck cases).
4. **Build V1.6** with `~/IA/Digitone_II_OS1.11.syx` +
   `~/IA/Digitakt_II_OS1.16.syx` → the progress card advances → download
   `FrankenDN2_V1.6.syx`; its sha256 starts `d13ed7c2…` (full value:
   `releases/v1.6.json` → `outputs.sysex_sha256`). All seven releases are
   selectable; R027 (`d7894e04…`) stays out of the dropdown — a legacy
   target (see above), exercised through its staged recipe only if the
   engine path is exercised.
5. Cancel mid-build → the spinner stops, the worker's message shows and the
   CTA re-enables — a stuck spinner reads as "still building" (pinned:
   `tools/test_ui_core.mjs` status-state cases).
6. Sources section (desktop: right column, directly under the Files and
   build panel; donor cards two per row): every donor card links to its
   repo; the claude_line + elektron_note + repo URL render; compare
   against `THIRD_PARTY.md` (pinned: `tests/test_site_data.py`
   donor/licence cross-reference).
7. Mobile width (≤ 800px): the builder columns stack; the nav collapses.

**Handoff notes:**

- The owner runs the browser checks and every flash — Claude never flashes.
- The site URLs in README.md and this file point at
  `https://nikov35.github.io/FrankenDN2/` — they resolve only once the owner
  enables GitHub Pages. With a custom domain it is a one-line update in
  README.md + docs/browser.md.
- Visual fidelity (item 1): the intro chips follow the committed design-doc
  transcription — six sample-Machines chips plus the local/verified/reversible
  chips. The brainstorm mockup (outside the repo) showed three state chips
  ("V1.3 — current release / hardware-confirmed / donor-free build chain"),
  an intro kicker "OPEN HARDWARE MOD · AGPL-3.0" and a bottom strip
  "FrankenDN2 · AGPL-3.0-or-later · builds stay on your device". If the
  mockup's arrangement reads better at review, say so — it is a one-line
  tweak.
- Items 4–5 need the real codec: run `sh web/build-codec.sh` (Emscripten
  4.0.22) before staging. Without Emscripten locally the page still renders
  and items 1–3 and 6–7 work, but a build fails when the worker loads the
  codec — check those two items on the deployed Pages site instead.

## Regenerating the recipes

Recipe regeneration is a local, committed step, never CI. With the two
official OS files in your private workspace, `python3 tools/build_recipes.py`
reconstructs the R028 base from the committed recipe graph, runs the
committed V1.x staging code, and re-emits every release through the reviewed
exporter, self-verified against the manifests by the reference reconstruct
before it is written to `web/recipes/<R>/`. The emitted recipes are reviewed
like any other change and committed; the firmware inputs and outputs stay in
your workspace. Regeneration is toolchain-pinned: `placement.json` records the
sha256 of the machine-local binutils binaries under `.toolchain/binutils-build`,
so regenerating on a different machine fails loudly at the exporter's
provenance gate until the new `placement.json` is committed.

The browser reconstructs the same pinned result as the
[native source build](../README.md#build). The [publication guide](publication.md)
explains how vendor bytes remain in the user's input files. Generated WebAssembly
contains only the original open-source container tool, with its licence retained.