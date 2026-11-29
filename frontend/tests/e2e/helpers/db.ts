import { execFileSync } from 'node:child_process';
import path from 'node:path';
import os from 'node:os';
import { fileURLToPath } from 'node:url';

export const projectRoot = fileURLToPath(new URL('../../../../', import.meta.url));
const workspaceScript = path.join('frontend', 'tests', 'e2e', 'helpers', 'workspace.py');

export interface DbIdentity {
  currentDatabase: string;
  isSafe: boolean;
  tableCount: number;
}

export function runWorkspaceCommand(action: 'cleanup' | 'identity' | 'query' | 'python', input?: string): string {
  const databaseUrl = process.env.JOBPILOT_E2E_DATABASE_URL;
  if (!databaseUrl) {
    throw new Error('Set JOBPILOT_E2E_DATABASE_URL to the dedicated loopback jobpilot_e2e database.');
  }
  if (!/^[a-f0-9]{32}$/.test(process.env.JOBPILOT_E2E_RUN_ID ?? '')) {
    throw new Error('Start these helpers through the Playwright runner.');
  }
  // Cleanup uses the already installed runtime so lockfile edits cannot strand the run schema.
  const syncMode = action === 'cleanup' ? '--no-sync' : '--locked';
  const args = ['run', syncMode, '--offline', '--no-env-file', 'python', workspaceScript, action];
  return execFileSync('uv', args, {
    cwd: projectRoot,
    encoding: 'utf8',
    input,
    timeout: 45000,
    env: {
      ...process.env,
      DATABASE_URL: '',
      PYTHONPATH: projectRoot,
      TMPDIR: os.tmpdir(),
      TMP: os.tmpdir(),
      TEMP: os.tmpdir(),
      JOBPILOT_E2E_DATABASE_URL: databaseUrl,
    },
  }).trim();
}

export function verifyE2eDatabaseIdentity(): DbIdentity {
  if (!process.env.JOBPILOT_E2E_DATABASE_URL) {
    throw new Error('Set JOBPILOT_E2E_DATABASE_URL before checking the E2E database.');
  }
  try {
    return JSON.parse(runWorkspaceCommand('identity')) as DbIdentity;
  } catch {
    throw new Error('E2E database identity check failed.');
  }
}

export function runDbQuery(sql: string): void {
  runWorkspaceCommand('query', sql);
}

export function runPython(code: string): string {
  return runWorkspaceCommand('python', code);
}
