// FrankenDN2 site flow: site-data -> dropdown/features -> pickers ->
// precheck -> worker -> status card -> download. Pure presentation logic
// (labels, identity precheck, status states) lives in ui-core.js.
import { addedBlock, buildLabel, formatDownloadName, precheckIdentity, statusState } from './ui-core.js';

const $ = (id) => document.getElementById(id);
const FILE_KEYS = ['dn2', 'dt2'];
// Display labels handed to precheckIdentity so a mismatch names the file.
const FILE_LABELS = { dn2: 'Digitone II OS 1.11', dt2: 'Digitakt II OS 1.16' };
const selected = new Map();
const revisions = new Map();
let siteData = null, release = null, releaseId = null;
let worker = null, outputURL = null;
let buildRevision = 0, loadRevision = 0, ctaEnabled = true;
const hex = (buffer) => Array.from(new Uint8Array(buffer), (b) => b.toString(16).padStart(2, '0')).join('');
const digest = async (buffer) => hex(await crypto.subtle.digest('SHA-256', buffer));

function clearOutput() {
  if (outputURL) URL.revokeObjectURL(outputURL);
  outputURL = null;
  $('download').removeAttribute('href');
  $('result').hidden = true;
}

function setError(message = '') {
  $('error').textContent = message;
  $('error').hidden = !message;
}

function updateReady() {
  $('build').disabled = !ctaEnabled || !!worker || !release || selected.size !== FILE_KEYS.length;
}

// Render one statusState (ui-core) into the status card; the enabled flag
// owns the CTA so a completed build holds it down and an error lifts it.
function applyStatus(state) {
  ctaEnabled = state.enabled;
  $('spinner').hidden = !state.spinner;
  $('build-status').textContent = state.text;
  $('progress').value = state.percent;
  updateReady();
}

function stopWorker() {
  buildRevision++;
  worker?.terminate();
  worker = null;
  $('inputs').disabled = false;
  $('cancel').hidden = true;
  updateReady();
}

function donorTag(name) {
  const donor = siteData.donors.find((d) => d.name === name);
  const el = document.createElement(donor ? 'a' : 'span');
  el.className = 'tag';
  el.textContent = name;
  if (donor) {
    el.href = donor.url;
    el.target = '_blank';
    el.rel = 'noopener';
  }
  return el;
}

function renderFeatures(entry) {
  $('release-status').textContent = entry.status;
  const host = $('features');
  host.replaceChildren();
  // The "Added in this release" block (owner directive 2026-12-30): a
  // small distinct summary above the features list; textContent-only.
  const added = addedBlock(entry);
  if (added) {
    const block = document.createElement('div');
    block.className = 'added-block';
    const heading = document.createElement('h4');
    heading.textContent = added.heading;
    const list = document.createElement('ul');
    for (const item of added.items) {
      const li = document.createElement('li');
      li.textContent = item;
      list.append(li);
    }
    block.append(heading, list);
    host.append(block);
  }
  for (const feature of entry.features) {
    const item = document.createElement('article');
    item.className = 'feature-item';
    const name = document.createElement('h4');
    name.textContent = feature.name;
    const summary = document.createElement('p');
    summary.textContent = feature.summary;
    const tags = document.createElement('p');
    tags.className = 'tags';
    for (const donor of feature.donors) tags.append(donorTag(donor));
    item.append(name, summary, tags);
    host.append(item);
  }
}

function renderSources() {
  const host = $('donors');
  host.replaceChildren();
  for (const donor of siteData.donors) {
    const card = document.createElement('article');
    card.className = 'donor';
    const name = document.createElement('h3');
    const link = document.createElement('a');
    link.href = donor.url;
    link.target = '_blank';
    link.rel = 'noopener';
    link.textContent = donor.name;
    name.append(link);
    const repo = document.createElement('p');
    repo.className = 'donor-repo';
    repo.textContent = donor.repo;
    const licence = document.createElement('p');
    licence.className = 'donor-licence';
    licence.textContent = donor.licence;
    const what = document.createElement('p');
    what.className = 'donor-what';
    what.textContent = donor.what;
    card.append(name, repo, licence, what);
    host.append(card);
  }
}

function renderFooter() {
  $('claude-line').textContent = siteData.claude_line;
  $('elektron-note').textContent = siteData.elektron_note;
  $('repo-link').href = siteData.repo_url;
  $('repo-link').textContent = siteData.repo_url.replace(/^https?:\/\//, '');
}

function renderDropdown() {
  const select = $('release');
  select.replaceChildren();
  for (const entry of siteData.builds) {
    const option = document.createElement('option');
    option.value = entry.id;
    option.textContent = buildLabel(entry);
    select.append(option);
  }
  select.value = siteData.builds.at(-1).id; // the latest release by default
}

function validateSiteData(data) {
  if (data?.schema !== 1 || !Array.isArray(data.builds) || data.builds.length === 0 ||
      !Array.isArray(data.donors)) {
    throw new Error('Site data is incomplete. This page is not ready to build.');
  }
  for (const entry of data.builds) {
    if (typeof entry.id !== 'string' || !entry.id || typeof entry.label !== 'string' ||
        typeof entry.manifest_name !== 'string' || typeof entry.status !== 'string' ||
        !Array.isArray(entry.features) || !Array.isArray(entry.added)) {
      throw new Error('Site data is incomplete. This page is not ready to build.');
    }
  }
}

async function loadRelease(id) {
  const response = await fetch(`./recipes/${encodeURIComponent(id)}/release.json`, { cache: 'no-cache' });
  if (!response.ok) throw new Error(`The ${id} build record is unavailable. Reload the page before choosing files.`);
  const candidate = await response.json();
  if (candidate.build !== id || !Number.isSafeInteger(candidate.outputs?.sysex_bytes) ||
      candidate.outputs.sysex_bytes <= 0 || !/^[a-f0-9]{64}$/.test(candidate.outputs?.sysex_sha256)) {
    throw new Error('The build record is incomplete. This release is not ready to build.');
  }
  for (const key of FILE_KEYS) {
    const input = candidate.inputs?.[key];
    if (!Number.isSafeInteger(input?.bytes) || input.bytes <= 0 || !/^[a-f0-9]{64}$/.test(input?.sha256)) {
      throw new Error('The input manifest failed validation.');
    }
  }
  return candidate;
}

// Dropdown change (and first load): load the release record, render its
// features panel, re-arm the pickers and re-check any already-picked files
// against this release's inputs.
async function selectRelease() {
  const revision = ++loadRevision;
  releaseId = $('release').value;
  stopWorker();
  clearOutput();
  setError();
  ctaEnabled = true;
  $('spinner').hidden = true;
  $('progress').value = 0;
  const entry = siteData.builds.find((b) => b.id === releaseId);
  if (entry) renderFeatures(entry);
  $('build-status').textContent = 'Loading the build record…';
  try {
    const loaded = await loadRelease(releaseId);
    if (revision !== loadRevision) return;
    release = loaded;
    $('inputs').disabled = false;
    $('build-status').textContent = 'Select both files to begin.';
  } catch (error) {
    if (revision !== loadRevision) return;
    release = null;
    $('inputs').disabled = true;
    $('build-status').textContent = error.message;
    setError(error.message);
  }
  for (const key of FILE_KEYS) if (revision === loadRevision && $(key).files[0]) await selectFile(key);
  updateReady();
}

// File pickers: hash and precheckIdentity immediately on selection -- the
// build fails fast here, before any worker runs (review focus #1).
async function selectFile(key) {
  const revision = (revisions.get(key) || 0) + 1;
  revisions.set(key, revision);
  selected.delete(key);
  clearOutput();
  setError();
  ctaEnabled = true;
  $('spinner').hidden = true;
  $('progress').value = 0;
  $('build-status').textContent = 'Select both files to begin.';
  const file = $(key).files[0];
  const zone = $(`${key}-zone`), status = $(`${key}-status`);
  zone.classList.remove('valid', 'invalid');
  if (!file) { status.textContent = ''; return; }
  status.textContent = 'Checking file…';
  try {
    if (!release) throw new Error('The build record is unavailable. Reload the page before choosing files.');
    if (!file.name.toLowerCase().endsWith('.syx')) throw new Error('Choose the extracted .syx file, not a ZIP archive.');
    const expected = release.inputs[key];
    const actual = await digest(await file.arrayBuffer());
    if (revisions.get(key) !== revision) return;
    const check = precheckIdentity({ bytes: file.size, sha256: actual }, expected, FILE_LABELS[key]);
    if (!check.ok) throw new Error(check.message);
    selected.set(key, file);
    zone.classList.add('valid');
    status.textContent = `${file.name} — verified`;
  } catch (error) {
    if (revisions.get(key) !== revision) return;
    zone.classList.add('invalid');
    status.textContent = error.message;
  }
  if (selected.size === FILE_KEYS.length) $('build-status').textContent = 'Files verified. Ready.';
  updateReady();
}

$('cancel').addEventListener('click', () => {
  stopWorker();
  clearOutput();
  ctaEnabled = true;
  $('spinner').hidden = true;
  $('progress').value = 0;
  $('build-status').textContent = 'Cancelled. Ready to try again.';
  updateReady();
});

$('build').addEventListener('click', async () => {
  if (worker || selected.size !== FILE_KEYS.length || !release) return;
  const revision = ++buildRevision;
  clearOutput();
  setError();
  $('inputs').disabled = true;
  $('cancel').hidden = false;
  applyStatus(statusState({ type: 'progress', message: 'Preparing local build…', progress: 0 }));
  const fail = (message) => {
    if (revision !== buildRevision) return;
    stopWorker();
    clearOutput();
    setError(message);
    applyStatus(statusState({ type: 'error', message }));
  };
  try {
    worker = new Worker('./build-worker.js', { type: 'module' });
    updateReady();
    worker.onerror = (event) => {
      event.preventDefault();
      fail('The local builder could not run. Reload the page and retry in a current browser.');
    };
    worker.onmessage = async ({ data }) => {
      if (revision !== buildRevision) return;
      if (data.type === 'complete') {
        try {
          applyStatus(statusState({ type: 'progress', message: 'Verifying the completed firmware…', progress: 99 }));
          if (!(data.buffer instanceof ArrayBuffer) || data.buffer.byteLength !== release.outputs.sysex_bytes) {
            throw new Error('Output size verification failed. The firmware cannot be downloaded.');
          }
          const actual = await digest(data.buffer);
          if (revision !== buildRevision) return;
          if (actual !== release.outputs.sysex_sha256) throw new Error('Output hash verification failed. The firmware cannot be downloaded.');
          stopWorker();
          outputURL = URL.createObjectURL(new Blob([data.buffer], { type: 'application/octet-stream' }));
          $('download').href = outputURL;
          $('download').download = formatDownloadName(releaseId);
          $('output-hash').textContent = actual;
          $('result-summary').textContent = `${releaseId} · ${data.buffer.byteLength.toLocaleString()} bytes · Verified`;
          $('result').hidden = false;
          $('download').focus();
          applyStatus(statusState({ type: 'complete' }));
        } catch (error) { fail(error.message); }
      } else {
        // progress + error both render through statusState; an error stops
        // the spinner, shows the worker's message and re-enables the CTA
        // (review focus #3).
        applyStatus(statusState(data));
        if (data.type === 'error') {
          stopWorker();
          clearOutput();
          setError(String(data.message || 'The build failed its checks.'));
        }
      }
    };
    const [dn2, dt2] = await Promise.all(FILE_KEYS.map((key) => selected.get(key).arrayBuffer()));
    if (revision !== buildRevision) return;
    worker.postMessage({ type: 'build', release: releaseId, inputs: { dn2, dt2 } }, [dn2, dt2]);
  } catch (error) { fail(error.message); }
});

for (const key of FILE_KEYS) $(key).addEventListener('change', () => selectFile(key));

try {
  if (!crypto.subtle) throw new Error('Open this page over HTTPS or localhost to enable file verification.');
  const response = await fetch('./site-data.json', { cache: 'no-cache' });
  if (!response.ok) throw new Error('Site data is unavailable. Reload the page before building.');
  siteData = await response.json();
  validateSiteData(siteData);
  renderDropdown();
  renderSources();
  renderFooter();
  $('release').addEventListener('change', () => selectRelease());
  await selectRelease();
} catch (error) {
  $('release-status').textContent = error.message;
  $('build-status').textContent = error.message;
  setError(error.message);
}