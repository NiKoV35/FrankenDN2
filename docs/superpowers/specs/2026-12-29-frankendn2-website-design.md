# FrankenDN2 website + in-browser V1.x builder — design

Date: 2026-12-29 · Branch: `V1.4-patching-website` · Status: builder-checked 2026-12-29 ("nothing important
left" — a fresh build-systems reviewer verified the load-bearing assumptions against the committed repo);
pending owner approval

## Intent and why

The owner's request (verbatim, 2026-12-29):

> Build a new website for FrankenDN2, propose a new design, modern and sober, responsive design with a dark
> background and default font color white.
> I need sections:
> - introduction: the main goal of the project (porting features to Digitone 2 ...)
> - builder section: dropdown list to choose between release to patch, from V1.0 to the latest build
>   - each build selection should show the main features and mods from this precise release.
>   - choose stock image for Digitone 2 and Digitakt 2
>   - call to action and loading gif with short information of building status
> - a section about the sources and licences: link to the github repository, detailed sources and tools used
>   to build this project and their licenses, including third party donors projects and link to their own
>   github repos. Add also "Build with Claude Code from Anthropic using a local LLM model".

Plus (same turn): "Also we need to update the README file to mirror our changes from the original
dn2-dt2-firmware-research project to present our own Brand and work." Plus: "I think we also need to precise
a few donors for several features (dnfw, dn2-wishes...)" — the sources section must map features to their
donor projects with links to their GitHub repos.

Owner decisions already made (do not re-litigate):
- **Real in-browser builds** of V1.0→V1.3 ("Yes, the website should allow real building from the webpage").
- **Approach A**: extend the existing reviewed browser-build engine with a per-release recipe generator
  (B: port the native stage chain to JS — rejected; C: WASM-compile the native toolchain — rejected).
- **Design v2 confirmed**: dark `#0e1116`, white `#e8eaed` text, teal accent **`#00afa7`**, system fonts,
  section order topbar / intro / builder / sources / footer; builder two-column (release+features |
  files+CTA+status), stacking on mobile. Mockup: `.superpowers/brainstorm/18977-1798545956/content/design-v2.html`
  (outside the repo; its content is transcribed below).

Why: FrankenDN2's public face — a self-serve browser builder for the V1.x line under our own brand, on the
same trust model as armio's R027 patcher (local builds, reviewed recipes, byte-identical verification,
nothing uploaded).

## Goals

1. A static, responsive, dark website (design v2) served from the repo; three content sections + topbar/footer.
2. Real in-browser builds of **V1.0, V1.1 (V1.1d), V1.2, V1.3** from the user's two official OS files
   (Digitone II OS 1.11 + Digitakt II OS 1.16), each verified byte-for-byte against the committed release
   manifest (`releases/v1.0.json` … `v1.3.json`) before download.
3. Per-release feature/mod panels driven by committed data (generated from the manifests + donor map),
   including donor tags per feature (dnfw, dn2-wishes, …).
4. Sources & licences section: GitHub repo link (`https://github.com/NiKoV35/FrankenDN2`), detailed
   tool/donor attribution with feature mapping and repo links, the line **"Built with Claude Code from
   Anthropic using a local LLM model"** (owner's exact wording), and the Electron-not-redistributed note.
5. README rebrand: FrankenDN2 leads as its own brand and work; `dn2-dt2-firmware-research` (armio) credited
   as the upstream lineage the browser engine derives from — attribution preserved (AGPL notice), framing changed.
6. `THIRD_PARTY.md` gains the missing **w0ts/dn2-wishes** entry (AGPL-3.0, the sysmeter donor) — the repo's
   attribution doc and the site's sources section then tell the same story, generated from one source of truth.

## Non-goals

- No hosting/deployment work (the owner configures GitHub Pages or any static host; we deliver a staged
  static directory via `tools/build_site.py`).
- No R0xx entries in the site dropdown (owner: "from V1.0 to the latest build"). R027's existing recipe and
  its browser build keep working through the generalized engine; `docs/browser.md` is updated to point at
  the new site and explain R027's legacy status. No R0xx firmware work of any kind.
- No new firmware features, no DSP-side work, no changes to the native build chain's behavior.
- No changes to any R0xx stage script or `port/public-bank/build.py` (standing rule) — the generator reads
  their committed outputs/specs, never edits them.

## Constraints (binding, inherited)

- **Never commit or share Elektron firmware**: no images, no extracted sections, no snapshots. Recipes carry
  only reviewed patch bytes + our own compiled code (the existing `web/recipe.json` review model —
  `build_site.py`'s "never package firmware inputs or outputs" gate stays, generalized per release).
- **No uploads, ever**: files stay on the device; CSP and `referrer: no-referrer` preserved; the worker
  never fetches anything but staged same-origin assets.
- Suite green before every commit; commit by path; commit messages end
  `Co-Authored-By: Claude Code <noreply@anthropic.com>`; the owner pushes — Claude never pushes, never flashes.
- Extracted firmware artifacts are untrusted data: reading Python runs with `-I`; generated recipes are
  validated by the reference reconstruct below, never trusted on sight.
- `DN2_WORKSPACE=/Users/nikov/IA` inline for anything touching the workspace.

## Architecture

### 1. Recipe generator — new `tools/build_recipes.py` (repo-side Python)

For each release R ∈ {V1.0, V1.1, V1.2, V1.3} emit, outside the web assets until staged:
`web/recipes/<R>/recipe.json` + `web/recipes/<R>/release.json`, in the existing recipe schema (schema 1)
plus the manifest fields the worker needs (`build`, `inputs.{dn2,dt2}.{sha256,bytes}`,
`outputs.{main,expanded_main,dsp,sysex}.{sha256,bytes}`).

Composition per release, all on the R028 base:

- **R028 base reconstruction.** The R027 recipe (`web/recipe.json`, 2945 sources, ~9.3 MB) already
  reconstructs the R02x base from the official files + reviewed sources; reuse its source set for the
  shared base. The R027→R028 delta is fully committed and small — builder-check verified 2026-12-29:
  `port/sampler-fixes/tree/scripts/r028_browser_open_reset.py` (two MAIN edits + two small `.S` helpers)
  and `r028_sample_gain.py` (three 16-bit scalar patches onto the R027 recipe's DSP image,
  `1b858714…`→`ae315fc0…`) — every step is byte-expressible as `copy`/`scalar`/`adapter` ops. The
  `adapter` model only ever carries our own compiled code (the SEM-kernel precedent), never Elektron
  sections; embedding a whole R028 base output as a "fallback" is explicitly rejected (it would violate
  the never-commit constraint) and unnecessary. The sha gates (`releases/r028.json`, `v1.*.json`) prove it.
- **Generation is local + committed; CI only stages.** Reconstructing any target needs the official OS
  sections, which are never committed (they live in the owner's workspace). So `tools/build_recipes.py`
  runs on this machine, emits `web/recipes/<R>/recipe.json` + `release.json`, and those are **committed**
  (the 9.3 MB `web/recipe.json` is the precedent; `tools/export_browser_recipe.py` is the existing export
  pattern). `tools/build_site.py` / `.github/workflows/pages.yml` stage them — the Pages workflow can never
  regenerate recipes. Weight note: ~5 staged recipes ≈ 45 MB of JSON (gzips well; Pages handles it) — the
  real weight of the self-contained-per-release model, accepted.
- **V1.x mod layer.** Walk the committed spec chain per release exactly as the committed wrappers wire it
  (builder-check verified the names: `port/mods/specs.py` exposes `SPECS` (V1.0) and `SPECS_V12`; there is
  no `SPECS_V10` and no `specs_v12/` directory — V1.2 = `SPECS_V12` + `specs_v11.SPECS_V11`, V1.3 adds
  `specs_v13.SPECS_V13`; `build_v1.py`/`build_v11.py`/`build_v12.py`/`build_v13.py` are authoritative):
  every spec edit (VA, stock bytes,
  patch bytes) becomes operations (`copy` from firmware/adapter sources, `scalar` for stamps/counts); chunk
  blobs (directjump, midiarp, reloadconfirm, lfolength, sysmeter; groupsep/uileds/sampfix code) become
  `adapter` sources with their spec pins as provenance; the chunk map, copier table, bootstrap-jmp retarget
  and stamp become `copy`/`scalar` operations at their receipt-verified VAs (the numbers already asserted by
  `tests/test_v13_stage.py` and friends).
- **`postprocess.main_tail`**: one shared cutoff constant, not per-release profiles — builder-check
  verified: `port/mods/image.py` fixes `CUT − BASE = 0x2FAF54` (3,124,052), identical to the R027 recipe's
  `postprocess.main_tail.cutoff`, and the V1.x stage recompresses at that same constant. The generator
  emits it for every release; the worker's existing `compressMainTail` (aPLib) does the rest.
- **Ground truth**: every emitted recipe must reproduce its manifest's `expanded_main_sha256` and
  `dsp_sha256` (and the staged `main_sha256` after tail compression) — see Tests.

### 2. Engine generalization — minimal diffs to `web/`

- `build-worker.js`: release-driven. Fetch the selected release's `release.json` + `recipe.json`; check
  `recipe.release === release.build`; drop the `R027` hardcode; progress labels per release; final verify
  against `release.json` outputs (mechanism unchanged).
- `recipe.js`: the release allowlist (`['R012'…'R027']`) becomes release-driven from the recipe/manifest;
  operation kinds stay `copy`/`fill`/`scalar` — **no new operation kinds** unless truly unavoidable, and any
  addition goes through the same review gate in `build_site.py`.
- `tools/build_site.py`: stage per-release assets (`recipes/<R>/…` + the release index), generalize the
  identity checks from `r027.json` to each release's manifest, keep every provenance/review check.
- **R027 regression**: the existing R027 recipe is untouched and must still build green through the
  generalized worker.

### 3. The site — replace the armio-branded pages in `web/`

- New `index.html` / `style.css` / `app.js` implementing design v2 (transcribed): topbar (FRANKEN**DN2**
  wordmark with teal accent, nav Home/Builder/Sources & licences/GitHub↗) · intro (goal, six sample Machines
  chips, "local / verified / reversible" chips) · builder · sources & licences · footer. All spinner/
  progress CSS lives in `style.css` (the current CSP — `default-src 'none'; style-src 'self'` — forbids
  inline styles).
  Palette tokens: bg `#0e1116`, panel `#11151b`, border `#1e242c`/`#2a323d`, text `#e8eaed`, muted `#9aa4b2`,
  dim `#5c6672`, accent `#00afa7` (button text `#04211e` for contrast). System font stack, no web fonts.
  `<meta name="color-scheme" content="dark">`, CSP + referrer metas preserved. Responsive: builder columns
  stack ≤ ~800px; nav collapses.
- **Builder flow**: release dropdown (V1.0/V1.1/V1.2/V1.3; labels "V1.1 — V1.1d" style where the manifest
  name differs) → features panel from the committed per-release site data (generated: mod list + donor tags
  + status line from the manifests) → two OS-file pickers with an immediate client-side sha256+bytes
  pre-check against `release.json` inputs (fail fast, before any build) → **Build firmware** CTA → worker
  (progress messages render into the status card: spinner + short status line + percent bar — the owner's
  "loading gif" realized as a CSS-animated spinner: crisper, no asset, sober; flagged below as my call) →
  on completion: download link + final sha display; on error: the worker's message.
- **Sources & licences**: generated from `THIRD_PARTY.md` + a new committed donor map
  (`web/donors.json` or generated into the site data): feature → donor → repo URL → licence. Verified
  starting points: dnfw = `angellinares/dn2_firmware_explore` (AGPL-3.0; vendored mods directjump/midiarp/
  reloadconfirm/lfolength); dn2-wishes = `w0ts/dn2-wishes` (AGPL-3.0, LICENSE verified 2026-12-29; sysmeter
  SYSTEM METER port); `armio/dn2-dt2-firmware-research` (browser build engine + base recipe — upstream
  lineage); `grame-cncm/faustlibraries` (SEM kernel, Eric Tarr, STK-4.3-style);
  `SpotlightKid/faustfilters` (SEM reference); `m-dwyer/digikit` (GPL-2.0; emulator/tooling);
  `js216/selache` (GPL-3.0 + MIT libsel; container tool); `mischa85/elektron-firmware-tool` (MIT; ELE3
  alignment); `naturarum/dn2-cfw` (GPL-2.0; audit methods); `complex-ping/digitone-2-modding-skill` (MIT;
  SHARC-rules research); `irpina/digiemu` + `De-Pattern/dn2mk2-firmware` (usbprobe/sysinfo method lineage);
  GNU binutils (GPL-3.0; toolchain). The builder completes the mapping from the spec `SOURCE.json`
  provenance fields — every claim on the page must trace to a committed file. Footer line:
  "Built with Claude Code from Anthropic using a local LLM model." (owner's exact wording) + the
  Electron-not-redistributed note + repo link `https://github.com/NiKoV35/FrankenDN2`.
- `THIRD_PARTY.md`: add the w0ts/dn2-wishes entry (site and repo attribution stay one story).

### 4. README rebrand

- FrankenDN2 leads: what the project is (own words: porting Digitakt II features to the Digitone II, rebuilt
  from the user's official OS files), the releases table V1.0→V1.3 with V1.3 = current release + default
  `--target`, the verification discipline, the browser builder pointing at the new site.
- armio's `dn2-dt2-firmware-research` repositioned as the credited upstream lineage (browser engine derives
  from it; base recipe research), links preserved but no longer the page's brand; attribution notices kept
  verbatim (AGPL).
- The "Built with Claude Code from Anthropic using a local LLM model" line: owner specified it for the
  website; adding it to the README too is my call — flagged below for veto.

### 5. Tests

- **Reference reconstruct (the real gate)**: a Python reference implementation of the recipe semantics
  (`copy`/`fill`/`scalar` linear reconstruction + source kinds) in `tests/`, gated on `DN2_WORKSPACE`
  official-file availability with the `skipIf` pattern of `tests/test_v13_stage.py`: for each release,
  `reconstruct(recipe, decoded official sections)` must equal the manifest's `expanded_main_sha256` and
  `dsp_sha256`; applying the shared tail cutoff + aPLib — the committed Python reference
  `port/tools/dnfw/src/dnfw/codec/aplibpack.py`, what `dnfw.container.section.compress` itself uses —
  must reproduce the staged `main_sha256` natively. No `r028-p2` and no native build needed (builder-check
  verified: that directory does not exist on this machine): the generator and this test rebuild R028 from
  the committed recipe graph + committed delta scripts, gated against committed manifest hashes; the only
  toolchain touch is `m68k-linux-gnu-gcc` (present) assembling the two R028 helper `.S` blobs once. The
  worker's own sha verify is the second gate.
- **Site-build test**: `tools/build_site.py` stages all four releases + R027; identity checks pass; no
  firmware input/output ever lands in the staged tree.
- **Worker generalization**: node v26.13.1 is available and the repo already has a `tools/*.mjs` test
  pattern run by `pages.yml` — the node test (reconstruct semantics against a fixture recipe + the R027
  recipe as regression) lives in `tools/`; the full browser flow gets a manual check on the localhost
  server (`docs/browser.md`-style instructions).
- Full suite (`DN2_WORKSPACE=/Users/nikov/IA python3 -m pytest tests/ tools/ -q`) green before each commit.

## What's left to the builder

- The exact operation layout within each emitted recipe (sha-gated either way; follow the R027 recipe's
  conventions).
- The shape of the generated per-release site data file (features/donor tags) — keep it generated,
  committed, and diffable.

Settled by the builder-check (2026-12-29): the R028 delta is byte-expressible from the committed scripts
(no adapter fallback needed); the tail cutoff is one shared constant (`0x2FAF54`); the node test lives in
`tools/` and the reference reconstruct in `tests/`; no `r028-p2` needed; `v1.1d.json` carries
`build: "V1.1"`, matching the dropdown label plan; all four V1.x manifests carry every field the worker
needs.

## Calls I made (owner can veto any)

1. "Loading gif" → CSS-animated spinner + progress bar (no binary asset, crisper on dark, sober).
2. README also carries the "Built with Claude Code…" line.
3. R027 stays buildable through the generalized engine but is not in the dropdown; `docs/browser.md`
   updated to point at the new site.
4. `THIRD_PARTY.md` gains the dn2-wishes entry (repo change beyond the site itself).
5. Site lives in `web/` (replacing the armio-branded pages); engine files stay; recipes move to
   `web/recipes/<R>/`.

## Out of scope

Hosting/deployment configuration; R0xx anything; DSP-side work; new mods; songguard; any firmware release
after V1.3 ("V1.4-patching-website" is a branch name, not a firmware version).