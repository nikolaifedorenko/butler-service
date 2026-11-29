/* Run Playwright against an instrumented copy, leaving the shipped static files untouched. */
import { spawn } from 'node:child_process';
import { cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { once } from 'node:events';
import { createRequire } from 'node:module';
import instrument from 'istanbul-lib-instrument';
import istanbul from 'istanbul-lib-coverage';

const require = createRequire(import.meta.url);
const work = await mkdtemp(join(tmpdir(), 'butler-browser-coverage-'));
const staticCopy = join(work, 'static');
const samples = join(work, 'samples');
const report = 'test-results/browser-coverage.json';

try {
  await mkdir(samples);
  await cp('static', staticCopy, { recursive: true });
  const files = (await readdir('static/js', { recursive: true, withFileTypes: true }))
    .filter(entry => entry.isFile() && entry.name.endsWith('.js'))
    .map(entry => join(entry.parentPath, entry.name));
  files.push('static/sw.js');

  const instrumenter = instrument.createInstrumenter({
    coverageVariable: '__butlerCoverage',
    coverageGlobalScope: 'globalThis',
    coverageGlobalScopeFunc: false,
    compact: false,
  });
  const coverage = istanbul.createCoverageMap({});
  for (const file of files.sort()) {
    const source = await readFile(file, 'utf8');
    const instrumented = instrumenter.instrumentSync(source, file);
    coverage.addFileCoverage(instrumenter.lastFileCoverage());
    await writeFile(join(work, file), instrumented);
  }
  const runner = spawn(process.execPath, [require.resolve('@playwright/test/cli'), 'test', ...process.argv.slice(2)], {
    stdio: 'inherit',
    env: { ...process.env, BUTLER_COVERAGE_STATIC: staticCopy, BUTLER_COVERAGE_SAMPLES: samples },
  });
  const [code] = await once(runner, 'exit');
  process.exitCode = code ?? 1;

  const snapshots = await readdir(samples);
  for (const name of snapshots) {
    const hits = JSON.parse(await readFile(join(samples, name), 'utf8'));
    for (const [file, count] of Object.entries(hits)) {
      const data = coverage.fileCoverageFor(file).data;
      for (const id of count.s) data.s[id] = 1;
      for (const id of count.f) data.f[id] = 1;
      for (const [id, index] of count.b) data.b[id][index] = 1;
    }
  }
  const totals = coverage.getCoverageSummary();
  const output = {
    totals: Object.fromEntries(['lines', 'branches'].map(key => [key, totals[key]])),
    files: Object.fromEntries(coverage.files().map(file => {
      const record = coverage.fileCoverageFor(file);
      return [file, { ...record.data, summary: record.toSummary().data }];
    })),
  };
  await mkdir('test-results', { recursive: true });
  await writeFile(report, JSON.stringify(output, null, 2) + '\n');
  for (const [label, data] of Object.entries(output.totals)) {
    console.log(`JavaScript ${label}: ${data.covered}/${data.total} (${data.pct}%)`);
  }
  if (snapshots.length === 0 || totals.lines.covered === 0 || totals.branches.total === 0) {
    console.error('No browser coverage was collected from the instrumented application.');
    process.exitCode = 1;
  }
} finally {
  await rm(work, { recursive: true, force: true });
}
