import { test as base } from '@playwright/test';
import { writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { randomUUID } from 'node:crypto';

export { expect } from '@playwright/test';

const samples = process.env.BUTLER_COVERAGE_SAMPLES;

function readHits(rememberOutgoing = false) {
  const hits = Object.fromEntries(Object.entries(globalThis.__butlerCoverage || {}).map(([path, data]) => [
    path, {
      s: Object.keys(data.s).filter(id => data.s[id] > 0),
      f: Object.keys(data.f).filter(id => data.f[id] > 0),
      b: Object.entries(data.b).flatMap(([id, arms]) =>
        arms.flatMap((hits, index) => hits > 0 ? [[id, index]] : [])),
    },
  ]));
  // A binding call may be dropped when a document is destroyed. The next document in
  // the same tab and origin can still read the previous hits synchronously saved here.
  try {
    const key = '__butlerCoveragePending';
    const pending = JSON.parse(sessionStorage.getItem(key) ?? '[]');
    if (rememberOutgoing) sessionStorage.setItem(key, JSON.stringify([...pending, hits]));
    else {
      sessionStorage.removeItem(key);
      return [...pending, hits];
    }
  } catch { /* Workers and opaque-origin frames have no sessionStorage. */ }
  return [hits];
}

function mergeHits(coverage, sample) {
  for (const [file, hits] of Object.entries(sample)) {
    const found = coverage.get(file) ?? { s: new Set(), f: new Set(), b: new Set() };
    for (const id of hits.s) found.s.add(id);
    for (const id of hits.f) found.f.add(id);
    for (const [id, index] of hits.b) found.b.add(`${id}:${index}`);
    coverage.set(file, found);
  }
}

async function capture(target, coverage) {
  try {
    for (const sample of await target.evaluate(readHits)) mergeHits(coverage, sample);
  } catch (error) {
    // A frame can navigate or a worker can stop while a snapshot is requested.
    if (!/detached|destroyed|closed|navigation/i.test(error.message)) throw error;
  }
}

async function watchContext(context, coverage) {
  await context.exposeBinding('__recordButlerCoverage', (_source, hits) => mergeHits(coverage, hits));
  // Capture the outgoing document even when a test reloads or changes origin.
  await context.addInitScript(`addEventListener('pagehide', () => {
    const [sample] = (${readHits})(true);
    void globalThis.__recordButlerCoverage(sample).catch(() => {});
  });`);
  const snapshotPage = page => Promise.all(page.frames().map(frame => capture(frame, coverage)));
  const instrumentPage = page => {
    const close = page.close.bind(page);
    page.close = async options => {
      await snapshotPage(page);
      return close(options);
    };
  };
  context.on('page', instrumentPage);
  context.pages().forEach(instrumentPage);
  const snapshot = async () => {
    await Promise.all(context.pages().map(snapshotPage));
    await Promise.all(context.serviceWorkers().map(worker => capture(worker, coverage)));
  };
  const close = context.close.bind(context);
  context.close = async options => {
    await snapshot();
    return close(options);
  };
  return snapshot;
}

export const test = samples ? base.extend({
  browserCoverage: [async ({ browser, context }, use) => {
    const coverage = new Map();
    const snapshots = new Set([await watchContext(context, coverage)]);
    const newContext = browser.newContext;
    browser.newContext = async options => {
      const extra = await newContext.call(browser, options);
      const snapshot = await watchContext(extra, coverage);
      snapshots.add(snapshot);
      extra.once('close', () => snapshots.delete(snapshot));
      return extra;
    };
    try {
      await use();
    } finally {
      browser.newContext = newContext;
      await Promise.all(Array.from(snapshots, snapshot => snapshot()));
      if (coverage.size > 0) {
        const result = Object.fromEntries(Array.from(coverage, ([file, found]) => [
          file, { s: [...found.s], f: [...found.f], b: Array.from(found.b, key => key.split(':').map(Number)) },
        ]));
        await writeFile(join(samples, randomUUID() + '.json'), JSON.stringify(result));
      }
    }
  }, { auto: true }],
}) : base;
