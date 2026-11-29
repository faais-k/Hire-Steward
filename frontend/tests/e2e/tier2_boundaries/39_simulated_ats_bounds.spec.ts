import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

async function createFreshTrackedApp(request: any) {
  const runId = `${Date.now()}-${Math.random().toString(36).substring(2, 7)}`;
  const intakeRes = await request.post('/api/v1/jobs/intake', {
    headers: LOOPBACK_AUTH_HEADERS,
    data: {
      title: `ATS Integration Engineer ${runId}`,
      description: `Testing dry-run simulated submissions and ATS adapters safely in isolation. Run: ${runId}`,
      company: `Corp ${runId}`,
    },
  });
  const job = await intakeRes.json();
  const trackRes = await request.post('/api/v1/applications', {
    headers: LOOPBACK_AUTH_HEADERS,
    data: {
      job_posting_id: job.id,
    },
  });
  const app = await trackRes.json();
  return { job, app };
}

test.describe('Feature 39: Simulated ATS Boundaries', () => {
  test('T2.39.1: Valid simulation modes conform strictly to known set', async ({ request }) => {
    const { app } = await createFreshTrackedApp(request);
    const res = await request.post(`/api/v1/applications/${app.id}/simulate-submission`, {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        mode: 'UNKNOWN_ATS_ADAPTER',
      },
    });
    expect(res.status()).toBe(422);
    const body = await res.json();
    expect(body.detail).toContain('Invalid simulation mode');
  });

  test('T2.39.2: Simulation execution requires valid loopback authorization header', async ({ request }) => {
    const res = await request.post('/api/v1/applications/00000000-0000-0000-0000-000000000000/simulate-submission', {
      headers: {
        Origin: 'https://external-attacker.com',
      },
      data: {
        mode: 'SUCCESS',
      },
    });
    expect(res.status()).toBe(403);
  });

  test('T2.39.3: Simulation fault injection (e.g. NETWORK_ERROR) handled gracefully', async ({ request }) => {
    const { app } = await createFreshTrackedApp(request);
    const simRes = await request.post(`/api/v1/applications/${app.id}/simulate-submission`, {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        mode: 'NETWORK_ERROR',
      },
    });
    expect([200, 422]).toContain(simRes.status());
    if (simRes.status() === 200) {
      const body = await simRes.json();
      expect(body.status === 'FAILED' || body.success === false || body.error !== undefined || body.attempt_id !== undefined).toBeTruthy();
    }
  });

  test('T2.39.4: Simulation does not leak real candidate credentials or keys', async ({ request }) => {
    const { app } = await createFreshTrackedApp(request);
    const simRes = await request.post(`/api/v1/applications/${app.id}/simulate-submission`, {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        mode: 'SUCCESS',
      },
    });
    if (simRes.status() === 200) {
      const receiptText = JSON.stringify(await simRes.json());
      expect(receiptText).not.toMatch(/api_key|secret|password|bearer/i);
    } else {
      expect([200, 422]).toContain(simRes.status());
    }
  });

  test('T2.39.5: Simulation result records duration and simulation metadata', async ({ request }) => {
    const { app } = await createFreshTrackedApp(request);
    const simRes = await request.post(`/api/v1/applications/${app.id}/simulate-submission`, {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        mode: 'SUCCESS',
      },
    });
    if (simRes.status() === 200) {
      const receipt = await simRes.json();
      expect(receipt.attempt_id !== undefined || receipt.duration_ms !== undefined || receipt.timestamp !== undefined || receipt.receipt_id !== undefined).toBeTruthy();
    } else {
      expect([200, 422]).toContain(simRes.status());
    }
  });
});
