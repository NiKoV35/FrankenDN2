// Pure, DOM-free helpers for the site UI (consumed by web/app.js).
// No DOM, no fetch, no side effects -- importable from node tests
// (tools/test_ui_core.mjs).
//
// Download names: FrankenDN2_<build>.syx for every release id.

/** Display name of the downloaded firmware for a release id. */
export function formatDownloadName(build) {
  return `FrankenDN2_${build}.syx`;
}

/**
 * Fail-fast identity check of a picked file against a release's expected
 * input (review focus #1). ``file`` and ``expected`` are
 * ``{bytes, sha256}``; on mismatch the message names the file's display
 * ``label`` (e.g. 'Digitone II OS 1.11') and the one field that differs --
 * byte count or SHA-256 -- so the user knows which file is wrong before any
 * worker runs.
 */
export function precheckIdentity(file, expected, label) {
  if (file.bytes !== expected.bytes) {
    return {
      ok: false,
      message: `${label}: file size differs from the official OS (expected ${expected.bytes} bytes, got ${file.bytes}).`,
    };
  }
  if (file.sha256 !== expected.sha256) {
    return {
      ok: false,
      message: `${label}: SHA-256 differs from the official OS. Use an unmodified copy of the original .syx file.`,
    };
  }
  return { ok: true, message: `${label}: identity verified.` };
}

const clampPercent = (value) =>
  Number.isFinite(value) ? Math.max(0, Math.min(100, value)) : 0;

/**
 * Worker message -> status-card state (review focus #3). ``progress`` spins
 * with the worker's message and percent; ``complete`` stops the spinner and
 * holds the CTA down (the download is shown instead); ``error`` stops the
 * spinner, shows the worker's message and re-enables the CTA for retry -- a
 * stuck spinner would otherwise read as "still building".
 */
export function statusState(event) {
  switch (event?.type) {
    case 'progress':
      return {
        spinner: true,
        text: String(event.message || 'Building…'),
        percent: clampPercent(event.progress),
        enabled: false,
      };
    case 'complete':
      return { spinner: false, text: 'Verified. Ready to download.', percent: 100, enabled: false };
    case 'error':
      return {
        spinner: false,
        text: String(event.message || 'The build failed its checks.'),
        percent: 0,
        enabled: true,
      };
    default:
      return { spinner: false, text: '', percent: 0, enabled: true };
  }
}

/** Dropdown label for a site-data build entry (e.g. 'V1.1 — V1.1d'). */
export function buildLabel(entry) {
  return entry.label;
}

export function addedBlock(entry) {
  // The "Added in this release" block (owner directive 2026-12-30): a small
  // summary above the features list; null when the build adds nothing.
  const items = Array.isArray(entry?.added) ? entry.added.filter(Boolean) : [];
  if (!items.length) return null;
  return { heading: 'Added in this release', items };
}