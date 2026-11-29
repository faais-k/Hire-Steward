/** @vitest-environment node */
import { readFileSync } from 'node:fs';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { runWorkspaceCommand, verifyE2eDatabaseIdentity } from './e2e/helpers/db';

const execFile = vi.hoisted(() => vi.fn());
vi.mock('node:child_process', () => ({ execFileSync: execFile }));

const configSource = readFileSync(new URL('../playwright.config.ts', import.meta.url), 'utf8');

describe('Playwright workspace isolation', () => {
  afterEach(() => {
    vi.unstubAllEnvs();
    execFile.mockReset();
  });

  it('takes PostgreSQL credentials only from the dedicated test variable', () => {
    expect(configSource).toContain('JOBPILOT_E2E_DATABASE_URL');
    expect(configSource.match(/postgres(?:ql)?(?:\+psycopg)?:\/\//g)).toBeNull();
  });

  it('keeps the database URL out of serialized Playwright configuration', () => {
    expect(configSource).not.toMatch(/\bJOBPILOT_E2E_DATABASE_URL\s*:/);
  });

  it('uses a separate app port and separate evidence and vector roots', () => {
    expect(configSource).not.toContain('127.0.0.1:8000');
    expect(configSource).toContain('EVIDENCE_STORAGE_ROOT');
    expect(configSource).toContain('VECTOR_STORAGE_ROOT');
    expect(configSource).toContain('reuseExistingServer: false');
  });

  it('fails before spawning if the explicit test URL is missing', () => {
    vi.stubEnv('JOBPILOT_E2E_DATABASE_URL', '');
    expect(() => verifyE2eDatabaseIdentity()).toThrow(/JOBPILOT_E2E_DATABASE_URL/);
    expect(execFile).not.toHaveBeenCalled();
  });

  it('never propagates subprocess output when the identity check fails', () => {
    vi.stubEnv('JOBPILOT_E2E_DATABASE_URL', 'postgresql+psycopg://test-user@127.0.0.1:5432/jobpilot_e2e');
    vi.stubEnv('JOBPILOT_E2E_RUN_ID', '36ceccfa33304cb2aae0260b405dc414');
    execFile.mockImplementation(() => { throw new Error('PRIVATE_SUBPROCESS_OUTPUT'); });
    expect(() => verifyE2eDatabaseIdentity()).toThrow(/^E2E database identity check failed\.$/);
    expect(execFile).toHaveBeenCalledOnce();
  });

  it('reports the identity of the verified run schema', () => {
    vi.stubEnv('JOBPILOT_E2E_DATABASE_URL', 'postgresql+psycopg://test-user@127.0.0.1:5432/jobpilot_e2e');
    vi.stubEnv('JOBPILOT_E2E_RUN_ID', '36ceccfa33304cb2aae0260b405dc414');
    const result = { currentDatabase: 'jobpilot_e2e', isSafe: true, tableCount: 28 };
    execFile.mockReturnValue(JSON.stringify(result));
    expect(verifyE2eDatabaseIdentity()).toEqual(result);
    expect(execFile.mock.calls[0]?.[0]).toBe('uv');
  });

  it('uses the already installed environment for teardown when dependency inputs have changed', () => {
    vi.stubEnv('JOBPILOT_E2E_DATABASE_URL', 'postgresql+psycopg://test-user@127.0.0.1:5432/jobpilot_e2e');
    vi.stubEnv('JOBPILOT_E2E_RUN_ID', '36ceccfa33304cb2aae0260b405dc414');
    execFile.mockReturnValue('');
    runWorkspaceCommand('cleanup');
    expect(execFile.mock.calls[0]?.[1]).toContain('--no-sync');
  });
});
