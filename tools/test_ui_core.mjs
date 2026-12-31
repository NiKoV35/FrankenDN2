// Pure-helper gates for the site UI (web/ui-core.js) -- DOM-free, node-runnable.
// Pins review focus #1 (the identity precheck fails fast before any worker and
// its message names the file label and the field that differs) and review
// focus #3 (error mid-build: the spinner stops, the worker's message shows,
// the CTA re-enables for retry). Mirrors tools/test_browser_recipe.mjs style.
import assert from 'node:assert/strict';
import { addedBlock, buildLabel, formatDownloadName, precheckIdentity, statusState } from '../web/ui-core.js';

// Download names: FrankenDN2_<build>.syx for every release id.
for (const build of ['V1.0', 'V1.1', 'V1.2', 'V1.3', 'V1.4', 'V1.5', 'V1.6', 'R027']) {
  assert.equal(formatDownloadName(build), `FrankenDN2_${build}.syx`);
}

// Identity precheck (review focus #1): ok / wrong-sha / wrong-bytes, each
// mismatch message naming the caller-supplied file label and the differing field.
const dn2 = { bytes: 2389280, sha256: 'a'.repeat(64) };
const dt2 = { bytes: 1880864, sha256: 'b'.repeat(64) };
const matching = precheckIdentity(dn2, { ...dn2 }, 'Digitone II OS 1.11');
assert.equal(matching.ok, true);
assert.ok(matching.message.length > 0);

const wrongSha = precheckIdentity({ ...dn2, sha256: 'c'.repeat(64) }, dn2, 'Digitone II OS 1.11');
assert.equal(wrongSha.ok, false);
assert.ok(wrongSha.message.includes('Digitone II OS 1.11'), wrongSha.message);
assert.match(wrongSha.message, /sha-?256/i);
assert.doesNotMatch(wrongSha.message, /size/i); // names the differing field only

const wrongBytes = precheckIdentity({ ...dt2, bytes: 1880865 }, dt2, 'Digitakt II OS 1.16');
assert.equal(wrongBytes.ok, false);
assert.ok(wrongBytes.message.includes('Digitakt II OS 1.16'), wrongBytes.message);
assert.match(wrongBytes.message, /size/i);
assert.doesNotMatch(wrongBytes.message, /sha-?256/i); // names the differing field only

// Status-card state machine (review focus #3): progress spins with the worker's
// message and percent; complete stops the spinner and holds the CTA down
// (download shown); error stops the spinner, shows the worker's message and
// re-enables the CTA for retry.
const running = statusState({ type: 'progress', message: 'Reading reviewed build recipe', progress: 55 });
assert.equal(running.spinner, true);
assert.equal(running.enabled, false);
assert.equal(running.percent, 55);
assert.equal(running.text, 'Reading reviewed build recipe');

const clamped = statusState({ type: 'progress', message: 'x', progress: 150 });
assert.equal(clamped.percent, 100);
const floored = statusState({ type: 'progress', message: 'x', progress: -5 });
assert.equal(floored.percent, 0);
const noProgress = statusState({ type: 'progress', message: 'x' });
assert.equal(noProgress.percent, 0);

const done = statusState({ type: 'complete' });
assert.equal(done.spinner, false);
assert.equal(done.enabled, false);

const failed = statusState({ type: 'error', message: 'Output hash verification failed.' });
assert.equal(failed.spinner, false);
assert.equal(failed.enabled, true);
assert.equal(failed.text, 'Output hash verification failed.');

// Defensive defaults for anything else (unknown event shapes never strand the UI).
const unknown = statusState({ type: 'weird' });
assert.equal(unknown.spinner, false);
assert.equal(unknown.enabled, true);

// Dropdown labels: a passthrough of the site-data label field.
assert.equal(buildLabel({ id: 'V1.3', label: 'V1.3' }), 'V1.3');
assert.equal(buildLabel({ id: 'V1.1', label: 'V1.1 — V1.1d' }), 'V1.1 — V1.1d');

// "Added in this release" block (owner website directive 2026-12-30): null
// when the build adds nothing (empty list, missing field, no entry); a
// heading + items block otherwise, falsy items filtered.
assert.deepEqual(addedBlock({ added: ['x'] }),
  { heading: 'Added in this release', items: ['x'] });
assert.equal(addedBlock({ added: [] }), null);
assert.equal(addedBlock({}), null);
assert.equal(addedBlock(undefined), null);
assert.deepEqual(addedBlock({ added: ['x', '', null, undefined, 0] }),
  { heading: 'Added in this release', items: ['x'] });

console.log('Site UI pure-helper checks passed');