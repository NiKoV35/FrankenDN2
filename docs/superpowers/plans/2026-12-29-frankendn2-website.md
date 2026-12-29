# FrankenDN2 website + in-browser V1.x builder — implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ship the dark FrankenDN2 website with real in-browser builds of V1.0→V1.3 (verified byte-for-byte against the committed release manifests), the sources & licences section, the README rebrand, and the `THIRD_PARTY.md` dn2-wishes entry.

**Architecture:** A repo-side Python generator (`tools/build_recipes.py`) reconstructs R027 from the committed recipe graph, rebuilds R028 from the committed delta scripts, runs the committed V1.x staging code, and emits per-release recipes (`web/recipes/<R>/recipe.json` + `release.json`) through the existing reviewed exporter (`tools/export_browser_recipe.py`). A Python reference reconstruct (`tools/recipe_reference.py`) mirrors `web/recipe.js` semantics and is the test gate for every emitted recipe. The browser engine is generalized release-driven (worker/recipe.js/build_site.py); the site itself is a static dark rewrite of `web/`. Nothing is uploaded; nothing regenerates in CI — recipes are committed, CI only stages.

**Tech Stack:** Python 3 (stdlib + vendored `port/tools/dnfw`), Node v26.13.1 (`tools/*.mjs` tests), browser ES modules + WebCrypto + the prebuilt WASM codec (emsdk 4.0.22, unchanged), m68k assembly via the machine-local `.toolchain/binutils-build` tree, GitHub Pages (static staging only).

**Spec:** `docs/superpowers/specs/2026-12-29-frankendn2-website-design.md` (approved 2026-12-29).

One placement deviation from the spec, flagged: the spec put the Python reference reconstruct "in `tests/`"; the generator needs the same semantics first, so the module lives in `tools/recipe_reference.py` and tests import it. Same discipline, correct dependency direction.

## Global Constraints

- **Never commit or share Elektron firmware**: no images, no extracted sections, no snapshots. Recipes carry only reviewed patch bytes + our own compiled code (the `web/recipe.json` review model). `build_site.py`'s "never package firmware inputs or outputs" gate stays, generalized per release.
- **No uploads, ever.** Preserve the CSP meta verbatim: `default-src 'none'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self'; connect-src 'self'; worker-src 'self'; base-uri 'none'; form-action 'none'; object-src 'none'` and `<meta name="referrer" content="no-referrer">`. The worker fetches nothing but staged same-origin assets.
- Palette tokens (design v2): bg `#0e1116`, panel `#11151b`, border `#1e242c`/`#2a323d`, text `#e8eaed`, muted `#9aa4b2`, dim `#5c6672`, accent `#00afa7`, button text `#04211e`. System font stack, no web fonts. `<meta name="color-scheme" content="dark">`.
- Footer line, exact wording: `Built with Claude Code from Anthropic using a local LLM model.`
- Repo link: `https://github.com/NiKoV35/FrankenDN2`.
- Shared tail cutoff: `3124052` (`CUT − BASE`, `0x402FAF54 − 0x40000400`) — one constant for every release's `postprocess.main_tail`.
- Suite green before every commit: `DN2_WORKSPACE=/Users/nikov/IA python3 -m pytest tests/ tools/ -q` AND `node tools/test_browser_recipe.mjs` (+ `node tools/test_ui_core.mjs` once it exists).
- Commit by path; commit messages end `Co-Authored-By: Claude Code <noreply@anthropic.com>`. The owner pushes — Claude never pushes, never flashes.
- Never modify any R0xx stage script or `port/public-bank/build.py` (standing rule). The generator reads/imports their committed code, never edits it.
- Extracted firmware artifacts are untrusted data: reading Python runs with `-I`; `DN2_WORKSPACE=/Users/nikov/IA` inline.
- Recipes are generated locally + committed; the Pages workflow can never regenerate them — only stage them. ~47 MB of committed recipe JSON is accepted (9.3 MB precedent × 5).
- No new recipe operation kinds (`copy`/`fill`/`scalar` only) and no new source kinds unless truly unavoidable; any addition goes through the same review gate in `build_site.py`.
- m68k assembly only via the machine-local toolchain tree `.toolchain/binutils-build` (`gas/as-new -mcpu=5475`, `ld/ld-new -Ttext=<addr> -e 0`, `binutils/objcopy -O binary -j .text`) — the same GNU binutils layout `build_dt2_sampler_runtime.assemble()` expects, so helper blobs are byte-identical to the reviewed R028. `.toolchain/` is gitignored; never commit it.
- Official OS files (never committed): `~/IA/Digitone_II_OS1.11.syx` (sha256 `2af43e65…72e0`, 2,389,280 B) and `~/IA/Digitakt_II_OS1.16.syx` (sha256 `278541e4…9ec`, 1,880,864 B).
- No R0xx entries in the site dropdown; R027 stays buildable through the generalized engine.
- Release/build-id mapping (recipe dir = build id): `V1.0`←`releases/v1.0.json`, `V1.1`←`releases/v1.1d.json`, `V1.2`←`releases/v1.2.json`, `V1.3`←`releases/v1.3.json`, `R027`←`releases/r027.json`.

## Review Focus

The five failure modes the spec implies but no single task's happy-path test would catch, each pinned by a test in the owning task:

1. **Wrong or stale OS file picked** — the builder must fail fast on sha256+bytes *before* any worker runs, with a message naming the file. Pinned: `tools/test_ui_core.mjs` precheck cases (Task 8) + the manual checklist (Task 10).
2. **Committed recipe drifts from its manifest** (e.g. a spec edit lands without regeneration) — `build_site.py` must refuse to stage, never publish a mismatched recipe. Pinned: `tools/test_build_site.py` tamper cases (Task 6).
3. **Worker error or cancel mid-build** — the spinner must stop, the worker's message must show, and the CTA must re-enable (a stuck spinner reads as "still building"). Pinned: `tools/test_ui_core.mjs` status-state cases (Task 8).
4. **Donor/licence claim drifts from `THIRD_PARTY.md` and the spec pins** — the site's sources section must tell the same story as the repo's attribution doc. Pinned: `tests/test_site_data.py` cross-reference (Task 7).
5. **Non-deterministic recipe regeneration** (toolchain or dict-order drift) — regenerating a committed recipe must be byte-identical, or a future regeneration silently invalidates the sha gates. Pinned: `tests/test_build_recipes.py` determinism case (Task 4).

Also implied but not unit-testable: mobile stacking and the full browser flow — covered by the Task 10 manual checklist (design v2: builder columns stack ≤ ~800px).

---

### Task 1: Python reference reconstruct — `tools/recipe_reference.py`

The gate for everything else: a Python mirror of `web/recipe.js` semantics that can reconstruct any committed recipe from decoded official sections. Proven by reproducing R027's manifest hashes from `web/recipe.json`.

**Files:**
- Create: `tools/recipe_reference.py`
- Test: `tests/test_recipe_reference.py`

**Interfaces:**
- Consumes: `tools/export_browser_recipe.py` — import `sha`, `original_data`, `computed_data` from it (do not copy). Vendored dnfw via `sys.path` insert of `port/tools/dnfw/src` (the `port/mods/image.py` pattern).
- Produces (Tasks 2–4 consume these exact names):
  - `decode_official(path: Path, name: str) -> dict` — returns `{name: {'sections': {3: bytes, 7: bytes}}}`. Uses `dnfw.firmware.load(raw)` → `container.find(3)`/`find(7)`; payload = `Section.unpack()` when the section is an aPLib stream, else the raw payload (`raw_payload` semantics). Raises `ValueError` on any parse/checksum failure.
  - `reconstruct(recipe: dict, decoded: dict | None = None) -> dict[str, bytes]` — mirrors `applyRecipe`: resolve `recipe['sources']` **in insertion order** (firmware from `decoded[input]['sections'][section]`; adapter = base64 decode + donor-hole zero checks; generated via `original_data(spec['generator'])`; computed via `computed_data(...)` with the firmware-input check; derived = recursive `reconstruct` of its operations), verify every source against `{bytes, sha256}`, then reconstruct each image (`copy`/`fill`/`scalar` linear; scalar requires `provenance.source`; reject unexplained tails and bounds overruns with `ValueError`).
  - `compress_tail(expanded: bytes, cutoff: int) -> bytes` — `expanded[:cutoff]` + the aPLib tail blob exactly as `web/firmware-codec.js` `compressMainTail` produces it (mirror the committed JS; the dnfw reference `dnfw.container.section.compress(3, 0x402FAF54, tail).stored` is the cross-check). Used to reproduce staged `main_sha256` natively.

- [ ] **Step 1: Write the synthetic tests (always run)**

`tests/test_recipe_reference.py`, class `ReferenceSyntheticTests` — mirror the `tools/test_browser_recipe.mjs` fixture (4-byte input `10 20 30 40`, output `20 30 00 12 34`, a copy/fill/scalar image + one derived layer + one adapter base64 source):
- `test_reconstructs_fixture` — `reconstruct(recipe, decoded)` equals the fixture output for the image.
- `test_reconstructs_derived_layer` — a derived source referencing the image source reconstructs to its declared sha.
- `test_refuses_identity_mismatch` — flip one decoded byte → `ValueError` matching `/identity mismatch/`.
- `test_refuses_unexplained_tail` — drop the last operation → `ValueError` matching `/unexplained/`.
- `test_refuses_bad_scalar` — scalar `bytes=3` or `value >= 2**(size*8)` → `ValueError`.
- `test_refuses_unknown_operation_kind` — `kind='literal'` → `ValueError`.

- [ ] **Step 2: Run the synthetic tests, verify they fail**

Run: `DN2_WORKSPACE=/Users/nikov/IA python3 -I -m pytest tests/test_recipe_reference.py -q`
Expected: FAIL (module does not exist).

- [ ] **Step 3: Implement `tools/recipe_reference.py`**

`decode_official`, `reconstruct`, `compress_tail` per the Interfaces block. Read `web/recipe.js` (82 lines) and `web/firmware-codec.js` `compressMainTail` first — the JS is the behavioral spec; match its error strings where the tests assert them. `tools/` and `tests/` are not packages: import `sha`/`original_data`/`computed_data` from `tools/export_browser_recipe.py` via the house `importlib.util.spec_from_file_location` file-load pattern (`tools/test_browser_recipe.py` lines 10–11 do exactly this).

- [ ] **Step 4: Run the synthetic tests, verify they pass**

Run: `DN2_WORKSPACE=/Users/nikov/IA python3 -I -m pytest tests/test_recipe_reference.py -q`
Expected: PASS (6 tests).

- [ ] **Step 5: Write the real-file gate (skipIf on official files)**

Same file, class `ReferenceRealFilesTests`, gated:

```python
WORKSPACE = Path(os.environ.get('DN2_WORKSPACE', '/Users/nikov/IA'))
DN2, DT2 = WORKSPACE/'Digitone_II_OS1.11.syx', WORKSPACE/'Digitakt_II_OS1.16.syx'
needs_official = unittest.skipUnless(DN2.is_file() and DT2.is_file(),
                                     'official OS files absent')
```

- `test_r027_recipe_reconstructs_to_manifest` — decode both files; `reconstruct(json.load(open('web/recipe.json')), decoded)`; assert `main_expanded` sha == `releases/r027.json` `outputs.expanded_main_sha256` (`779d7f39…`) and `dsp` sha == `outputs.dsp_sha256` (`1b858714…`); assert `compress_tail(main_expanded, 3124052)` sha == `outputs.main_sha256` (`6117176f…`). This one test pins decode semantics (aPLib-vs-raw), source resolution order, and tail compression against committed hashes.

- [ ] **Step 6: Run the full suite, verify green**

Run: `DN2_WORKSPACE=/Users/nikov/IA python3 -I -m pytest tests/ tools/ -q`
Expected: PASS, no new failures.

- [ ] **Step 7: Commit**

```bash
git add -- tools/recipe_reference.py tests/test_recipe_reference.py
git commit -m "Add the Python reference reconstruct: recipe semantics mirror, R027 gate

Co-Authored-By: Claude Code <noreply@anthropic.com>" -- tools/recipe_reference.py tests/test_recipe_reference.py
```

---

### Task 2: R028 reconstruction — `tools/build_recipes.py` (part 1)

Rebuild the reviewed R028 base from the committed recipe graph + the committed delta scripts, gated byte-exactly against `releases/r028.json`. No native build, no `r028-p2` (neither exists on this machine); the only toolchain touch is assembling the two R028 helper `.S` blobs with `.toolchain/binutils-build`.

**Files:**
- Create: `tools/build_recipes.py`
- Test: `tests/test_build_recipes.py`

**Interfaces:**
- Consumes: Task 1's `decode_official`/`reconstruct`/`compress_tail`; committed `web/recipe.json`; `port/mods/image.py` constants (`BASE`, `CUT`, `CAVE`, `SCRATCH`, `RUNTIME_SOURCE`=0x4033259C, `RUNTIME_BYTES`=490996, `RUNTIME_LIMIT`, `STAMP_VA`, `sha`); `port/sampler-fixes/tree/scripts/r028_browser_open_reset.py` (`apply(ctx)`, `GATE2`, `PATCH_ADDRESS`/`PATCH_BEFORE`, `SETTER_HOOK`/`SETTER_BEFORE`/`SETTER_CONTINUE`, `PERSIST_SOURCE`); `r028_sample_gain.py` (`PARENT_SHA`, `OUTPUT_SHA`, `PATCHES`); `build_dn2_sampler_fixes_r014.MARKER` (= 0x47aa5a0c) and `build_dn2_recovery_tail` (`tail.compress`, `tail.wrapper_bytes`, `tail.BASE/CUT/CAVE`) — all imported, never edited; `.toolchain/binutils-build` for assembly.
- Produces (Tasks 3–4 consume):
  - `RELEASES: tuple` — `(('V1.0','releases/v1.0.json',None), ('V1.1','releases/v1.1d.json','v11'), ('V1.2','releases/v1.2.json','v12'), ('V1.3','releases/v1.3.json','v13'))`.
  - `resolve_inputs() -> tuple[Path, Path]` — the two official files via `DN2_WORKSPACE` (default `/Users/nikov/IA`); verify sha256+bytes against `releases/r027.json` `inputs` before anything else.
  - `reconstruct_r027(decoded: dict) -> dict[str, bytes]` — Task 1 reconstruct of `web/recipe.json`; gate against `r027.json` outputs.
  - `class RecordingContext` — mirrors `build_dn2_audit_fixes_r015.PatchContext`'s two used methods and address mapping: `__init__(parent: Path, work: Path, doc: dict)` reading `parent/expanded/{main-os.bin,build-receipt.json,runtime.bin}`; `.replace(address, expected, replacement)` (runtime-range vs file-offset mapping exactly as PatchContext does; records `{address, offset, before, after}` in `.edits`; refuses preimage mismatch); `.append_asm(name, source)` (appends at `len(self.image)`, assembles via `.toolchain/binutils-build` — `gas/as-new -mcpu=5475` → `ld/ld-new -Ttext=<addr> -e 0` → `binutils/objcopy -O binary -j .text`, 4-byte pad; records `{name, address, offset, bytes, sha256}` in `.additions`; returns the address). Attributes: `.image` (bytearray), `.base`, `.source`, `.runtime_offset`, `.original_size`, `.bootstrap`, `.doc`, `.work`.
  - `assemble_helper(source: str, address: int, work: Path, name: str) -> bytes` — the `.toolchain/binutils-build` invocation, factored out so `append_asm` and tests share it.
  - `build_r028(work: Path, r027_parent: Path) -> dict` — keys `expanded` (bytes), `staged` (bytes), `runtime` (bytes), `dsp` (bytes), `receipt_doc` (dict), and `edits`/`additions` (the `RecordingContext`'s recorded lists — Task 4's emitter needs them for provenance-tracked operations). See Step 3 for the exact sequence.
  - `fabricate_r027_parent(work: Path, r027: dict[str, bytes]) -> Path` — writes `expanded/main-os.bin` (the r027 expanded image), `runtime.bin` (slice `[RUNTIME_SOURCE-BASE : +RUNTIME_BYTES]`), `build-receipt.json` (minimal doc: `build: 'R027'`, `main_sha256`, `runtime_sha256`, `runtime_copy: {destination: hex(SCRATCH), source: hex(RUNTIME_SOURCE), bytes: RUNTIME_BYTES}`, `bootstrap: hex(BASE + runtime_end)`, `runtime_limit: hex(RUNTIME_LIMIT)`).
  - `fabricate_r028_parent(work: Path, r028: dict) -> Path` — the R028 parent directory `port/mods/build_dn2_v1_mods.py::_verify_parent` accepts: `main-os.bin` (staged), `expanded/main-os.bin` (expanded), `build-receipt.json` with `build: 'R028'`, `main_sha256`, and `boot_tail: {stored_bytes, expanded_tail_bytes, stored_sha256, tail_sha256, expanded_main_sha256, expanded_main_bytes, wrapper_bytes, wrapper_sha256}` (all computed from the reconstruction; `image.expand`'s reader is the spec for the format).

- [ ] **Step 1: Write the failing gate test**

`tests/test_build_recipes.py`, class `BuildR028Tests`, same `skipUnless` official-files gate as Task 1 (plus `.toolchain/binutils-build/gas/as-new` existence):

- `test_r028_reconstruction_matches_manifest` — `build_r028(tmp_work, fabricate_r027_parent(tmp, reconstruct_r027(decoded)))`; assert `expanded` sha == `r028.json` `outputs.expanded_main_sha256` (`a91fcb8d…`), `staged` sha == `outputs.main_sha256` (`5c3ddd55…`), `runtime` sha == `outputs.runtime_sha256` (`2f2f2147…`), `dsp` sha == `outputs.dsp_sha256` (`ae315fc0…`).
- `test_dsp_scalars_are_the_committed_patches` — the generator's DSP result equals the r027 dsp with exactly `r028_sample_gain.PATCHES` applied (offset/old/new asserted from the script, not retyped).

Run: `DN2_WORKSPACE=/Users/nikov/IA python3 -I -m pytest tests/test_build_recipes.py -q` → FAIL (module missing).

- [ ] **Step 2: Implement `resolve_inputs`, `reconstruct_r027`, `fabricate_r027_parent`**

Per the Interfaces block. The fabricated R027 receipt only needs the fields `PatchContext.__init__`'s `need()` checks read; everything else is filled by `build_r028`.

- [ ] **Step 3: Implement `assemble_helper`, `RecordingContext`, `build_r028`**

`build_r028` sequence (mirrors `build_revision`'s steps that affect the gated outputs — every step's result is covered by the sha gates):
1. `ctx = RecordingContext(r027_parent, work/'asm', doc)`.
2. `result = r028_browser_open_reset.apply(ctx)` — records the two jsr retargets (`PATCH_ADDRESS`→helper, `SETTER_HOOK`→persist) and the two helper appends. Keep `result` for `placement.json` provenance (Task 4).
3. Bookkeeping exactly as `build_revision` does: `ctx.replace(MARKER, b'R027', b'R028')`; `ctx.replace(tail.BASE + 0xb2, b'\x4e\xf9' + BE(old_boot), b'\x4e\xf9' + BE(new_boot))` with `old_boot = int(doc['bootstrap'])`, `new_boot = tail.BASE + len(ctx.image)`; bootstrap count word `BE(original_size//4)` → `BE(len(runtime)//4)` replaced uniquely in `ctx.bootstrap`.
4. `expanded = bytes(ctx.image) + bootstrap`; `raw_tail = bytes(ctx.image[tail.CUT-tail.BASE:]) + bootstrap`; `blob = tail.compress(3, tail.CUT, raw_tail).stored`; `staged = expanded[:tail.CUT-tail.BASE] + blob` with the CAVE wrapper replaced by `tail.wrapper_bytes(len(blob), len(raw_tail))`.
5. DSP: start from the r027 `dsp` image; assert its sha == `PARENT_SHA`; apply `r028_sample_gain.PATCHES` (16-bit LE, old word asserted); assert final sha == `OUTPUT_SHA`.
6. `receipt_doc`: the R028 receipt fields (Step 1 of `fabricate_r028_parent`'s spec).

- [ ] **Step 4: Run the gate test, verify it passes**

Run: `DN2_WORKSPACE=/Users/nikov/IA python3 -I -m pytest tests/test_build_recipes.py -q`
Expected: PASS. **If the expanded/staged sha misses:** the helper assembly or a bookkeeping step diverged — debug by comparing `ctx.edits`/`ctx.additions` against the r028 receipt semantics in `build_revision`; do NOT relax any gate.

- [ ] **Step 5: Implement `fabricate_r028_parent`; full suite; commit**

Then:

```bash
DN2_WORKSPACE=/Users/nikov/IA python3 -I -m pytest tests/ tools/ -q   # green
git add -- tools/build_recipes.py tests/test_build_recipes.py
git commit -m "Rebuild R028 from the committed recipe graph and delta scripts, sha-gated

Co-Authored-By: Claude Code <noreply@anthropic.com>" -- tools/build_recipes.py tests/test_build_recipes.py
```

---

### Task 3: V1.x targets via the committed staging code — `tools/build_recipes.py` (part 2)

Produce each release's target `expanded_main`/`staged`/receipt by running the **committed** staging code (`port/mods/build_dn2_v1_mods.py::build`) on the fabricated R028 parent — never a re-implementation — gated against `releases/v1.x.json`.

**Files:**
- Modify: `tools/build_recipes.py`
- Test: `tests/test_build_recipes.py` (extend)

**Interfaces:**
- Consumes: Task 2's `build_r028`/`fabricate_r028_parent`; `port/mods/build_dn2_v1_mods.py` loaded via `importlib.util.spec_from_file_location` (the `tests/test_v13_stage.py` pattern — bare-name imports inside it resolve because the module inserts its own dirs; replicate its `_load_module` if needed).
- Produces (Task 4 consumes):
  - `stage_targets(r028_parent: Path, work: Path) -> dict[str, dict]` — for each `(build_id, manifest_path, flag)` in `RELEASES`: fresh tmp out dir per release; `receipt = stage.build(parent, out, **({flag: True} if flag else {}))` (V1.0 passes no flag); returns `{build_id: {'expanded': (out/'expanded/main-os.bin').read_bytes(), 'staged': (out/'main-os.bin').read_bytes(), 'receipt': receipt, 'manifest': json.loads(...)}}`.
  - The stage's own `_verify_parent` runs on every call — it re-checks the fabricated parent against `releases/r028.json` (double gate) and refuses on any guard/stock mismatch.

- [ ] **Step 1: Write the failing gate tests**

Extend `tests/test_build_recipes.py`, class `StageTargetsTests` (official-files gate):
- `test_v1x_targets_match_manifests` — `stage_targets(...)`; for each of V1.0/V1.1/V1.2/V1.3: `sha(expanded)` == manifest `outputs.expanded_main_sha256`, `sha(staged)` == `outputs.main_sha256`, and `compress_tail(expanded, 3124052)` == `outputs.main_sha256` (the recipe's tail-compression identity, pinned natively). Manifest hashes (from `releases/*.json`, do not retype): V1.0 `304e8644…`/`b80e8f54…`, V1.1 `0c7e1ef0…`/`38bb0554…`, V1.2 `6c610972…`/`123cd58b…`, V1.3 `f5fdd1c5…`/`48c10b9c…`.
- `test_stage_receives_a_verified_parent` — calling `stage_targets` with a tampered R028 parent (flip one byte in `expanded/main-os.bin` of a copy) raises `ValueError` (the parent-verification refusal path, not a silent pass).

Run: `DN2_WORKSPACE=/Users/nikov/IA python3 -I -m pytest tests/test_build_recipes.py -q` → FAIL (name missing).

- [ ] **Step 2: Implement `stage_targets`; run; suite; commit**

```bash
DN2_WORKSPACE=/Users/nikov/IA python3 -I -m pytest tests/test_build_recipes.py tests/ tools/ -q   # green
git add -- tools/build_recipes.py tests/test_build_recipes.py
git commit -m "Produce V1.x targets by running the committed staging code, sha-gated

Co-Authored-By: Claude Code <noreply@anthropic.com>" -- tools/build_recipes.py tests/test_build_recipes.py
```

---

### Task 4: Operation emission + recipe output — `tools/build_recipes.py` (part 3, CLI) + the committed `web/recipes/` tree

Emit the four V1.x recipes (+ relocate R027) through the reviewed exporter, self-verify each by reference reconstruct, and commit them. This is the design's "exact operation layout left to the builder" — bounded here by the sha gates and the determinism gate.

**Files:**
- Modify: `tools/build_recipes.py`
- Test: `tests/test_build_recipes.py` (extend)
- Create (committed output): `web/recipes/<R>/recipe.json`, `web/recipes/<R>/release.json` for R ∈ {R027, V1.0, V1.1, V1.2, V1.3}; `web/recipes/<R>/placement.json` for the four V1.x
- Move: `git mv web/recipe.json web/recipes/R027/recipe.json`

**Interfaces:**
- Consumes: Tasks 1–3; the R028 delta's recorded `edits`/`additions` (Task 2's `build_r028` return); `tools/export_browser_recipe.py::export(plan, root)` (the private-plan exporter: verifies every operation against target bytes — "operation differs at 0x…", "unexplained bytes… no recipe exported" — and every provenance against committed repo files); `build_dn2_recovery_tail` for `tail.compress`; the stage receipt's `mods_applied` (per-mod `edits: [{va, stock, new}]`), `chunk_map`, `copier: {va, bytes, sha256}`, `placement`, `stamp: {va, before, after}` fields.
- Produces:
  - `emit_layer(delta: dict, stage_result: dict, target: bytes) -> dict` — `{'operations': [...], 'adapters': {name: {'path'-free bytes, provenance, toolchain_sha256}}, 'placement': {...}}` (see Step 2 for the emission rules).
  - `write_recipes(out: Path, decoded: dict, work: Path) -> None` — the full pipeline; writes atomically (tmp dir, then move); `main()` CLI: `python3 tools/build_recipes.py [--out web/recipes] [--work DIR]`.
  - Recipe shape per release (schema 1): `sources` = the R027 graph's sources **copied verbatim in their original insertion order** (firmware/adapter/generated/computed/derived, unchanged) **plus** the new adapters **plus** the new derived layers appended last (dependency order: every derived layer's referenced sources appear earlier — `recipe.js` resolves in insertion order); `images` = `{'main_expanded': {sha256, bytes, operations: [copy of the new derived layer]}, 'dsp': {...}}`; `postprocess = {'main_tail': {'cutoff': 3124052}}`; `release` = the build id; `inputs` = the manifest's `inputs` verbatim.
  - `release.json` = `{'build', 'inputs', 'outputs'}` copied verbatim from the manifest (the worker's fields: `outputs.{main,expanded_main,dsp,sysex}_sha256`, `outputs.sysex_bytes`).
  - `placement.json` = the committed layout record for the release: `{copier_va, extents: [{id, va, bytes, sha256}], helpers: [{name, address, offset, bytes, sha256}], toolchain: {as, ld, objcopy paths + sha256 of each}, assembler_args}` — provenance source for placement-derived adapters and the assembly record.

- [ ] **Step 1: Write the failing pipeline tests**

Extend `tests/test_build_recipes.py`, class `RecipeOutputTests` (official-files gate; slow — one shared pipeline run in `setUpClass` writing to a tmp dir):
- `test_emitted_recipes_reconstruct_to_manifests` — for each V1.x: `reconstruct(emitted_recipe, decoded)` → `main_expanded` sha == manifest `expanded_main_sha256`; `dsp` sha == `dsp_sha256`; `compress_tail(main_expanded, 3124052)` sha == `main_sha256`.
- `test_recipes_are_deterministic` — run the pipeline twice; every emitted file byte-identical between runs (Review Focus #5).
- `test_exporter_accepts_every_operation` — implicit: `export()` raising anything fails the test (it verifies ops against target bytes and provenance against committed files).
- `test_r027_relocation_is_content_identical` — after `git mv`, `web/recipes/R027/recipe.json` sha256 == the pre-move `web/recipe.json` sha256 (the move changes nothing else), and `web/recipes/R027/release.json` equals the `r027.json` `{build, inputs, outputs}` projection.

Run → FAIL.

- [ ] **Step 2: Implement the emission rules in `emit_layer`**

Transform `r027.main_expanded` (3,841,812 B) → the V1.x target expanded, linearly, every byte explained (the exporter enforces both). Rules, in target order; track a source cursor over `r027.main_expanded` that advances by insertion amounts:
- **Unchanged runs** → `copy` from `r027.main_expanded` at the mapped offset (after the R028 helper insertion, target offsets past the runtime end map to source offsets − insertion length).
- **Recorded edits ≤ 4 bytes** (`ctx.edits` entries, the stamp, the bootstrap-jmp retargets) → `scalar` (width 1/2/4, `endian` from the byte order, `provenance = {source: <script/spec path that authored the bytes>, sha256, reason}`); a 6-byte `4e b9 <BE32 addr>` write emits as two scalars (2 B `0x4EB9` big + 4 B address big). Provenance sources: R028 delta edits → `port/sampler-fixes/tree/scripts/r028_browser_open_reset.py` (+ `build_dn2_recovery_tail.py` for the bootstrap/marker bookkeeping, matching the R027 layers' convention); stage edits → the owning spec file (`port/mods/specs*/<mod>.json`) or `port/mods/image.py` (stamp); copier retarget → `port/mods/build_dn2_v1_mods.py`.
- **Recorded edits > 4 bytes not already inside a blob** → `copy` from a per-release **authored-bytes adapter** (the edit `new` bytes concatenated in placement order; provenance = the spec/script files; `toolchain_sha256` = sha256 of that release's `placement.json`).
- **R028 helper blobs + V1.x chunk blobs (every selected mod's `code` block) + the copier code** → one `adapter` source each (base64; provenance: the `.py`/spec file that authored them + `placement.json`; `toolchain_sha256` = sha256 of `placement.json`, which records the exact assembler binaries and args; `donor_holes: []`). Copier code = `copier.generate(extents)` recomputed from the receipt's placement (deterministic, committed code); chunk blobs = the specs' `code.blob` hex.
- **Zero padding past the parent image end** → `fill` value 0.
- **DSP image**: operations = `[copy r025.dsp …]` unchanged + the three `r028_sample_gain.PATCHES` as scalars (provenance = that script) — or equivalently a derived `r028.dsp` layer; follow whichever keeps `images.dsp.operations` summing to the image (exporter-enforced).
- New derived layers: `<build>.main_expanded` (the layer above) with `provenance` = the list of scripts/specs whose bytes it carries; `images.main_expanded.operations` = `[copy <build>.main_expanded, 0, <bytes>]` (the R027 convention).

- [ ] **Step 3: Implement `write_recipes` + the CLI**

Pipeline: `resolve_inputs` → decode both files (`-I`-safe; decoded sections live only in memory/tmp) → `reconstruct_r027` → `fabricate_r027_parent` → `build_r028` → `fabricate_r028_parent` → `stage_targets` → per V1.x release: `emit_layer` → write `placement.json` → build the private plan (sources dict = R027 graph copy + new adapters + new derived layers, in dependency order; images with tmp target paths; `postprocess`; `release`; `inputs`) → `EXPORT.export(plan, ROOT)` → **self-verify**: `reconstruct(emitted, decoded)` sha-gates per Step 1 → write `recipe.json`/`release.json` into `out/<build>/`. The generator never writes `web/recipes/R027/recipe.json` — the `git mv` in Step 5 places the existing recipe (content identical, sha re-verified by `test_r027_relocation_is_content_identical`); it only writes `web/recipes/R027/release.json` (the `r027.json` `{build, inputs, outputs}` projection).

- [ ] **Step 4: Run the pipeline for real, run the tests**

Run: `DN2_WORKSPACE=/Users/nikov/IA python3 -I tools/build_recipes.py --out web/recipes --work /tmp/dn2-recipes-$$`
Then: `DN2_WORKSPACE=/Users/nikov/IA python3 -I -m pytest tests/test_build_recipes.py -q` → PASS (4 tests).
Sanity: `du -sh web/recipes` ≈ 45–50 MB total; `ls web/recipes` shows the five build dirs; no `.syx` anywhere under `web/`.

- [ ] **Step 5: Full suite + commit (large commit, by path)**

```bash
DN2_WORKSPACE=/Users/nikov/IA python3 -I -m pytest tests/ tools/ -q   # green
git mv web/recipe.json web/recipes/R027/recipe.json
git add -- web/recipes tools/build_recipes.py tests/test_build_recipes.py
git commit -m "Emit per-release browser recipes for V1.0-V1.3, sha-gated against the manifests

Relocates the R027 recipe to web/recipes/R027/ (content identical). Generated
locally from the committed recipe graph + delta scripts + committed staging
code; every operation verified by tools/export_browser_recipe.py and by the
reference reconstruct; determinism-tested. CI stages, never regenerates.

Co-Authored-By: Claude Code <noreply@anthropic.com>" -- web/recipes tools/build_recipes.py tests/test_build_recipes.py
```

---

### Task 5: Engine generalization — `web/recipe.js` + `web/build-worker.js`

Make the vendored engine release-driven. R027 must keep building through it unchanged (the mjs structural regression pins the recipe; the full R027 browser build is re-checked in Task 10's manual flow).

**Files:**
- Modify: `web/recipe.js`, `web/build-worker.js`
- Test: `tools/test_browser_recipe.mjs` (extend)

**Interfaces:**
- Produces:
  - `recipe.js`: `export function supportedBuild(build) { return typeof build === 'string' && (/^R\d{3}$/.test(build) || /^V1\.\d+$/.test(build)); }` — replaces the hardcoded `['R012','R013','R014','R020','R022','R027']` include-check in `applyRecipe` (same error message `Unsupported build recipe`). No other semantics change: same operation kinds, same source kinds, same insertion-order resolution.
  - `build-worker.js`: `onmessage` accepts `{type:'build', release, inputs}`; `build(releaseId, inputs)` validates `supportedBuild(releaseId)` **before** any URL construction, then fetches `recipes/${releaseId}/release.json` and `recipes/${releaseId}/recipe.json` (relative to the worker URL, `cache:'no-cache'`); all checks unchanged (input sha/bytes pre-verify, `recipe.release === release.build`, recipe-vs-release input identity, postprocess cutoff validity, expanded/main/dsp/sysex verifies); progress labels unchanged; `complete` message unchanged. The old flat `release.json`/`recipe.json` fetches go away.

- [ ] **Step 1: Extend the mjs tests (failing first)**

Append to `tools/test_browser_recipe.mjs`:
- `supportedBuild` cases: `'R027'`/`'R012'` true; `'V1.0'`/`'V1.1'`/`'V1.2'`/`'V1.3'` true; `'V1.1d'`, `'R999'`, `'V2'`, `''`, `null`, `'../V1.3'` false.
- Keep the existing `R999` rejection assertion (`/Unsupported build recipe/`) passing via `supportedBuild`.
- R027 structural regression (no firmware needed): load `web/recipes/R027/recipe.json`; assert `schema === 1`, `release === 'R027'`, every source kind ∈ {firmware, adapter, generated, computed, derived}, every operation kind ∈ {copy, fill, scalar}, every image's operation byte-sum == image `bytes`, every adapter has non-empty `provenance` + `toolchain_sha256`, every derived/computed/generated has non-empty `provenance`.
- V1.x structural regression: same assertions for each `web/recipes/V1.{0,1,2,3}/recipe.json` + `release.json` (`release.build === recipe.release`, `recipe.inputs` deep-equals `release.inputs`).

Run: `node tools/test_browser_recipe.mjs` → FAIL (supportedBuild missing).

- [ ] **Step 2: Implement the recipe.js + build-worker.js changes; run; suite; commit**

```bash
node tools/test_browser_recipe.mjs && DN2_WORKSPACE=/Users/nikov/IA python3 -I -m pytest tests/ tools/ -q
git add -- web/recipe.js web/build-worker.js tools/test_browser_recipe.mjs
git commit -m "Generalize the browser engine to release-driven recipes

The worker fetches recipes/<build>/{release,recipe}.json; recipe.js accepts
R0xx and V1.x builds. Operation and source kinds unchanged.

Co-Authored-By: Claude Code <noreply@anthropic.com>" -- web/recipe.js web/build-worker.js tools/test_browser_recipe.mjs
```

(Note: the old `web/app.js` is incompatible between this commit and Task 8 — expected mid-branch state; the suite never depended on it, and nothing stages until the owner pushes.)

---

### Task 6: Staging generalization — `tools/build_site.py` + `.github/workflows/pages.yml`

Stage all five releases + the site assets; keep every review gate; refuse drift (Review Focus #2).

**Files:**
- Modify: `tools/build_site.py`, `.github/workflows/pages.yml`
- Create: `tools/test_build_site.py`

**Interfaces:**
- Consumes: `web/recipes/**` (Task 4), `web/site-data.json` (Task 7 — this task stages it if present; Task 7 adds it to the FILES list), the manifests.
- Produces:
  - `build_site.build(output: Path, root: Path = ROOT) -> None` — generalized from the current 63-line version: `BUILDS = {'R027': 'releases/r027.json', 'V1.0': 'releases/v1.0.json', 'V1.1': 'releases/v1.1d.json', 'V1.2': 'releases/v1.2.json', 'V1.3': 'releases/v1.3.json'}`; for each build: load `root/web/recipes/<R>/recipe.json` + `release.json`, run the existing identity checks **per release** (recipe.release == build id == release.build; schema 1; `recipe.inputs == manifest.inputs`; per-image sha vs manifest `outputs.{expanded_main_sha256, dsp_sha256}`; op byte-sums; op kinds copy/fill/scalar only; all provenance resolve to committed files under `root` with matching sha256; `release.json`'s `{build, inputs, outputs}` == the manifest projection); stage `web/recipes/<R>/*`; stage the flat site assets (existing FILES tuple minus `recipe.json`/`release.json`, plus `site-data.json` once Task 7 lands — land this task with the tuple unchanged except the removals, Task 7 adds it); copy `releases` manifests? **No** — manifests stay repo-side; the staged tree carries `recipes/<R>/release.json` only. Keep the codec-build.json hash checks and the "no firmware inputs or outputs" guarantee (assert no staged file ends `.syx`).
  - `tools/test_build_site.py`: `test_stages_all_releases` — run `build(tmp_out, root=REPO)`; assert layout (`recipes/{R027,V1.0,V1.1,V1.2,V1.3}/recipe.json+release.json`, `index.html`, no `.syx`, R027 recipe sha == the committed one); `test_refuses_tampered_recipe` and `test_refuses_manifest_mismatch` — synthetic tiny root (tmp): a release whose recipe sha/inputs disagree with its manifest → `ValueError` (unit-test the per-release verify function directly with a tmp root, no 47 MB copy).

- [ ] **Step 1: Write the failing tests** (names/asserts above). Run: `DN2_WORKSPACE=/Users/nikov/IA python3 -I -m pytest tools/test_build_site.py -q` → FAIL.

- [ ] **Step 2: Implement `build(output, root)` + the verify extraction; run tests.**

- [ ] **Step 3: Update `.github/workflows/pages.yml`**

- paths filter: `releases/r027.json` → `releases/**` (and keep `web/**`, `port/**`, `tools/build_site.py`, the workflow itself).
- checks step: add `python3 tools/test_build_site.py` next to the existing `tools/test_browser_recipe.py` + `.mjs` checks; keep the emsdk-pinned codec build and `deploy-pages` unchanged. The workflow must never run `tools/build_recipes.py` (recipes are committed; CI stages only) — add a one-line comment saying so.

- [ ] **Step 4: Suite + commit**

```bash
DN2_WORKSPACE=/Users/nikov/IA python3 -I -m pytest tests/ tools/ -q && node tools/test_browser_recipe.mjs
git add -- tools/build_site.py tools/test_build_site.py .github/workflows/pages.yml
git commit -m "Stage per-release browser recipes; generalize the site identity gates

Co-Authored-By: Claude Code <noreply@anthropic.com>" -- tools/build_site.py tools/test_build_site.py .github/workflows/pages.yml
```

---

### Task 7: Sources data — `web/donors.json` + `tools/build_site_data.py` + `web/site-data.json`

The committed, generated, diffable site data: per-release feature panels (from the manifests' `changes` + the donor map) and the sources section content. Every claim traces to a committed file (Review Focus #4).

**Files:**
- Create: `web/donors.json`, `tools/build_site_data.py`, `web/site-data.json` (generated output, committed)
- Test: `tests/test_site_data.py`

**Interfaces:**
- Produces:
  - `web/donors.json`: `{'donors': [{'name', 'repo' (owner/name), 'url', 'licence', 'what', 'third_party': bool}]}` — verified starting points from the design (dnfw = `angellinares/dn2_firmware_explore` AGPL-3.0; dn2-wishes = `w0ts/dn2-wishes` AGPL-3.0, sysmeter; `armio/dn2-dt2-firmware-research` upstream lineage, browser engine; `grame-cncm/faustlibraries` SEM kernel; `SpotlightKid/faustfilters`; `m-dwyer/digikit` GPL-2.0; `js216/selache` GPL-3.0 + MIT libsel; `mischa85/elektron-firmware-tool` MIT; `naturarum/dn2-cfw` GPL-2.0; `complex-ping/digitone-2-modding-skill` MIT; `irpina/digiemu` + `De-Pattern/dn2mk2-firmware` method lineage; GNU binutils GPL-3.0; plus `frankendn2-original` for groupsep/uileds/sampfix — `third_party: false`).
  - `tools/build_site_data.py`: `build_site_data(root: Path) -> dict` + CLI `--out web/site-data.json` (writes deterministically: sorted keys inside entries, fixed order top-level). Output shape: `{'schema': 1, 'repo_url': 'https://github.com/NiKoV35/FrankenDN2', 'claude_line': 'Built with Claude Code from Anthropic using a local LLM model.', 'electron_note': 'Electron firmware is never redistributed; you supply your own OS files.', 'builds': [{'id', 'label', 'manifest_name', 'status', 'features': [{'name', 'summary', 'donors': [donor names]}], 'base_note'}], 'donors': [...]}` — `id`/`label` from the build-id mapping (`V1.1` labelled `V1.1 — V1.1d`); `status` lines from the manifests' `validation`/`status` fields (V1.3 = "current release · hardware-confirmed 2026-12-29"); features parsed from each manifest's `changes` list (one entry per mod where the text names it; donor tag per the donor map: directjump/midiarp/reloadconfirm/lfolength → dnfw; sysmeter → dn2-wishes; groupsep/uileds/sampfix → frankendn2-original; everything else → base/research lineage noted in `base_note`).
  - `tests/test_site_data.py` (always runs — committed files only): every feature `donors` name resolves in `donors.json`; every `third_party: true` donor's repo string appears in `THIRD_PARTY.md`; builds are exactly `['V1.0','V1.1','V1.2','V1.3']` in order; `claude_line` and `repo_url` exact; regeneration is deterministic (`build_site_data(root)` == the committed `web/site-data.json` parsed).

- [ ] **Step 1: Write `tests/test_site_data.py` (failing)** — asserts above, reading the to-be-created files.
- [ ] **Step 2: Author `web/donors.json`** from the design's verified list (re-verify each repo URL + licence against `THIRD_PARTY.md` and the repo's own pins while writing; `dn2-wishes` will gain its THIRD_PARTY entry in Task 9 — the test tolerates that ordering by Task 9's commit, so write the test to check against the union after Task 9, or land Task 9's THIRD_PARTY edit first if executing out of order — simplest: Task 7's test skips the THIRD_PARTY cross-check for `dn2-wishes` only until Task 9 lands, then that skip is removed in Task 9's test edit).
- [ ] **Step 3: Implement `tools/build_site_data.py`; generate `web/site-data.json`; run tests; suite; commit** (files: `web/donors.json tools/build_site_data.py web/site-data.json tests/test_site_data.py`; message `Add the committed site data: donor map + per-release feature panels`.)

---

### Task 8: The site UI — `web/index.html`, `web/style.css`, `web/app.js`, `web/ui-core.js`

Design v2 transcribed (spec §3 + the approved mockup): dark, sober, responsive; topbar / intro / builder / sources & licences / footer; builder two-column stacking ≤ ~800px. CSP + no-referrer metas preserved; `color-scheme` flips to `dark`. All spinner/progress CSS in `style.css` (no inline styles — CSP forbids them).

**Files:**
- Modify (rewrite): `web/index.html`, `web/style.css`, `web/app.js`
- Create: `web/ui-core.js` (DOM-free pure helpers, importable by node)
- Test: `tools/test_ui_core.mjs`
- Modify: `tools/build_site.py` FILES tuple (+ `ui-core.js`, `site-data.json`)

**Interfaces:**
- `web/ui-core.js` exports (pure, no DOM, no fetch):
  - `formatDownloadName(build) -> string` — `FrankenDN2_${build}.syx`.
  - `precheckIdentity(file: {bytes: number, sha256: string}, expected: {bytes: number, sha256: string}) -> {ok: boolean, message: string}` — byte-count and sha mismatch messages name which file field differs (`message` includes 'Digitone II OS 1.11'/'Digitakt II OS 1.16' passed in by the caller as `label`).
  - `statusState(event) -> {spinner: bool, text: string, percent: number, enabled: bool}` — `{type:'progress'}` → spinner on; `{type:'complete'}` → spinner off, `enabled: false` (download shown); `{type:'error'}` → spinner off, `enabled: true` (retry), text = the worker message (Review Focus #3).
  - `buildLabel(entry) -> string` — the dropdown label (`'V1.3 — sysmeter'` style, from site-data `label`).
- `web/app.js` (DOM flow): fetch `./site-data.json` → render intro chips, dropdown, sources grid, footer (claude_line + electron_note + repo link); on release change → fetch `./recipes/<id>/release.json` → render the features panel + arm the file pickers; file pickers hash each file (`crypto.subtle.digest`) and `precheckIdentity` immediately (fail fast before any worker — Review Focus #1); **Build firmware** CTA → `new Worker('./build-worker.js')`, `postMessage({type:'build', release, inputs:{dn2: ArrayBuffer, dt2: ArrayBuffer}})` (transferables); progress events render into the status card (CSS spinner + short status line + percent bar); `complete` → re-verify bytes+sha client-side (as the current app.js does), download link (`URL.createObjectURL`, name `formatDownloadName`) + final sha display; `error` → `statusState` error rendering. Cancel stops the worker (current app.js behavior kept).
- `web/index.html`: the five sections per the mockup; `<meta name="color-scheme" content="dark">`; CSP + referrer metas verbatim; `<script type="module" src="app.js">`; `<link rel="stylesheet" href="style.css">`; no inline styles/scripts; nav links `#builder`, `#sources`, GitHub ↗ `https://github.com/NiKoV35/FrankenDN2`.
- `web/style.css`: tokens as CSS custom properties (the exact palette values); system font stack; cards/panels/chips/buttons per the mockup; `@keyframes spin` spinner; `@media (max-width: 800px)` builder grid → one column, nav collapses; `color-scheme: dark` on `:root`.

- [ ] **Step 1: Write the failing mjs tests** — `tools/test_ui_core.mjs`: `formatDownloadName('V1.3') === 'FrankenDN2_V1.3.syx'`; `precheckIdentity` ok/wrong-sha/wrong-bytes cases (message names the label); `statusState` progress/complete/error transitions (spinner flags + enabled flags); `buildLabel` passthrough. Run: `node tools/test_ui_core.mjs` → FAIL (module missing).

- [ ] **Step 2: Implement `ui-core.js`; run the mjs test → PASS.**

- [ ] **Step 3: Write `index.html` + `style.css`** per the mockup transcription (spec §3 + design-v2 structure); verify no inline `style=` attributes exist (`grep -n 'style=' web/index.html` → empty) and the CSP meta is byte-identical to the constraint string.

- [ ] **Step 4: Write `app.js`**; wire site-data → dropdown/features → pickers → precheck → worker → status card → download. Update `tools/build_site.py` FILES (+ `ui-core.js`, `site-data.json`); run `python3 tools/test_build_site.py` + full suite + both mjs tests.

- [ ] **Step 5: Local smoke (no browser assertions — structural)**: `python3 tools/build_site.py --out build/site && ls build/site build/site/recipes` — layout complete, no `.syx`.

- [ ] **Step 6: Commit** (files: `web/index.html web/style.css web/app.js web/ui-core.js tools/test_ui_core.mjs tools/build_site.py`; message `Replace the armio-branded pages with the FrankenDN2 site (design v2, dark)`.)

---

### Task 9: Attribution + docs — `THIRD_PARTY.md`, `docs/browser.md`, `README.md`

- [ ] **Step 1: `THIRD_PARTY.md`** — add the w0ts/dn2-wishes bullet in the file's existing style: `* [w0ts/dn2-wishes](https://github.com/w0ts/dn2-wishes): AGPL-3.0. The SYSTEM METER port in `port/mods/src/sysmeter` (V1.3 sysmeter) derives from it (CPU+RAM scope re-anchored to OS 1.11; method lineage irpina/digihealth sysinfo → dn2mk2 usbprobe, GPL-2.0-or-later).` — verify the licence claim against `~/IA/repos/dn2-wishes/LICENSE` before writing. Then remove the Task 7 test's temporary dn2-wishes skip and re-run `tests/test_site_data.py`.

- [ ] **Step 2: `docs/browser.md`** — rewrite: the FrankenDN2 site (repo Pages) builds V1.0–V1.3 in-browser; same trust model (local, reviewed recipes, byte-verified, nothing uploaded, no auto-flash); where R027 stands (legacy — buildable through the same engine, not in the dropdown); local-run instructions updated for the new staging layout (`sh web/build-codec.sh` → `python3 tools/build_site.py --out build/site` → `python3 -m http.server 8000 --directory build/site --bind 127.0.0.1`); recipe regeneration is a local, committed step (`tools/build_recipes.py`), never CI.

- [ ] **Step 3: `README.md` rebrand** — FrankenDN2 leads as its own brand and work: what the project is (own words: porting Digitakt II features to the Digitone II, rebuilt from the user's official OS files); releases table V1.0→V1.3 (V1.3 = current release + default `--target`, hardware-confirmed 2026-12-29); the verification discipline (manifests, sha gates, refusal-on-mismatch); the browser builder pointing at the new site; armio's `dn2-dt2-firmware-research` repositioned as the credited upstream lineage (browser engine derives from it; links preserved; AGPL attribution notices kept **verbatim**); add the line `Built with Claude Code from Anthropic using a local LLM model.` (design call #2, owner-approved). Do not delete existing content that documents the native build chain — re-frame, don't erase.

- [ ] **Step 4: Suite green; commit** (files: `THIRD_PARTY.md docs/browser.md README.md tests/test_site_data.py`; message `Rebrand the README, credit dn2-wishes, point the docs at the new site`).

---

### Task 10: Integration + handoff

- [ ] **Step 1: Full verification run**

```bash
DN2_WORKSPACE=/Users/nikov/IA python3 -I -m pytest tests/ tools/ -q     # whole suite green
node tools/test_browser_recipe.mjs && node tools/test_ui_core.mjs        # mjs green
python3 tools/build_site.py --out build/site                              # stages clean
grep -rn "style=" build/site/index.html                                   # empty (CSP)
```

- [ ] **Step 2: Manual browser checklist** (serve `build/site` on `http://127.0.0.1:8000` via `python3 -m http.server`; the owner runs the flashes — Claude never flashes). Record in the commit message or `docs/browser.md`'s local-run section:
  1. Page renders dark, responsive; nav/sections per design v2; spinner CSS animates.
  2. Dropdown shows V1.0→V1.3 with the right labels; each selection swaps the features panel; donor tags render.
  3. **Wrong-file precheck**: pick a non-OS file or a stale OS → immediate fail-fast message, no worker starts (Review Focus #1).
  4. **Build V1.3** with `~/IA/Digitone_II_OS1.11.syx` + `~/IA/Digitakt_II_OS1.16.syx` → progress card advances → download `FrankenDN2_V1.3.syx`, sha `6ee31b81…` matching `releases/v1.3.json`. Repeat for V1.0 (`66746b13…`), V1.1 (`41c817b3…`), V1.2 (`aafebb2a…`), and R027 via its staged recipe if the engine path is exercised (`d7894e04…`).
  5. Cancel mid-build → spinner stops, CTA re-enables (Review Focus #3).
  6. Sources section: every donor card links to its repo; the claude_line + electron_note + repo URL render; compare against `THIRD_PARTY.md` (Review Focus #4).
  7. Mobile width (≤ 800px): builder columns stack; nav collapses.

- [ ] **Step 3: Owner handoff** — the branch `V1.4-patching-website` carries the commits; **the owner pushes** (Claude never pushes). Remind: V1.3-system-monitor's 4 commits (e64bbf2, e10fa0f, 04ff515, f0ef8f5) are still awaiting push; GitHub Pages hosting config is the owner's (design non-goal).

- [ ] **Step 4: Memory** — update `/Users/nikov/.claude/projects/-Users-nikov/memory/frankendn2-project.md` with Window 14 (website landed, recipe layout `web/recipes/<R>/`, generator + gates, owner-push state) and the `MEMORY.md` index line.

---

## Self-review notes (run after writing, fix inline)

- **Spec coverage:** §1 generator → Tasks 2–4; §2 engine → Task 5–6; §3 site → Tasks 7–8 (+9 docs); §4 README → Task 9; §5 tests → Tasks 1, 4, 5, 6, 7, 8, 10; THIRD_PARTY dn2-wishes → Task 9; donor precision (dnfw/dn2-wishes) → Task 7. The "loading gif → CSS spinner" call → Task 8. R027-out-of-dropdown-but-buildable → Tasks 5–6, 10.
- **Type consistency:** `reconstruct/compress_tail/decode_official` (Task 1) used by 2–4; `build_r028/fabricate_*_parent/stage_targets` (2–3) used by 4; `supportedBuild` (5) used by worker + mjs; `BUILDS`/`build(output, root)` (6) used by its test; `site-data.json` shape (7) consumed by 8; `ui-core` exports (8) tested in 8.
- **Proportion:** the plan is long because five subsystems ship in one branch; every task ends in a committed, gated deliverable. Operation-layout details are deliberately left to the emitter implementer under sha + determinism gates (the spec's explicit builder discretion), not transcribed here.