import { defineConfig, devices } from '@playwright/test';
import { randomUUID } from 'node:crypto';
import path from 'node:path';
import os from 'node:os';
import { fileURLToPath } from 'node:url';
import { E2E_PORT, LOOPBACK_BASE_URL } from './tests/e2e/helpers/auth_headers';
import { projectRoot } from './tests/e2e/helpers/db';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const isCI = !!process.env.CI;
if (process.env.E2E_BASE_URL !== undefined) {
  throw new Error('Remove E2E_BASE_URL. Playwright starts its own loopback server.');
}
if (!process.env.JOBPILOT_E2E_DATABASE_URL) {
  throw new Error('Set JOBPILOT_E2E_DATABASE_URL to the dedicated loopback jobpilot_e2e database.');
}

const isPlaywrightWorker = typeof process.send === 'function' && process.env.TEST_WORKER_INDEX !== undefined;
const runId = isPlaywrightWorker ? process.env.JOBPILOT_E2E_RUN_ID : randomUUID().replaceAll('-', '');
if (!runId || !/^[a-f0-9]{32}$/.test(runId)) {
  throw new Error('Invalid Playwright run ID.');
}
process.env.JOBPILOT_E2E_RUN_ID = runId;
const storageRoot = path.join(os.tmpdir(), `hire-steward-e2e-${runId}`);
const artifactRoot = path.join(__dirname, 'test-results', 'codex-e2e', runId);

export default defineConfig({
  testDir: './tests/e2e',
  testMatch: /.*\.spec\.ts/,
  timeout: 30000,
  expect: {
    timeout: 5000,
  },
  fullyParallel: false,
  workers: 1,
  forbidOnly: isCI,
  retries: isCI ? 2 : 0,
  outputDir: path.join(artifactRoot, 'browser'),
  reporter: [
    ['./tests/e2e/helpers/teardown.ts'],
    ['list'],
    ['html', { outputFolder: path.join(artifactRoot, 'html'), open: 'never' }],
    ['json', { outputFile: path.join(artifactRoot, 'results.json') }],
  ],
  use: {
    baseURL: LOOPBACK_BASE_URL,
    headless: !process.env.HEADED,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    video: 'off',
  },
  projects: [
    {
      name: 'chromium',
      use: {
        ...devices['Desktop Chrome'],
        channel: 'chrome',
      },
    },
  ],
  webServer: {
    command: 'uv run --locked --offline --no-env-file python frontend/tests/e2e/helpers/workspace.py serve',
    port: E2E_PORT,
    reuseExistingServer: false,
    cwd: projectRoot,
    env: {
      // Playwright inherits the DSN from process.env and serializes this object in reports.
      JOBPILOT_E2E_RUN_ID: runId,
      TMPDIR: os.tmpdir(),
      TMP: os.tmpdir(),
      TEMP: os.tmpdir(),
      EVIDENCE_STORAGE_ROOT: path.join(storageRoot, 'evidence'),
      VECTOR_STORAGE_ROOT: path.join(storageRoot, 'vectors'),
      PYTHONPATH: projectRoot,
    },
    timeout: 60000,
  },
});
