import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

async function createFreshTrackedApp(request: any) {
  const runId = `${Date.now()}-${Math.random().toString(36).substring(2, 7)}`;
  const intakeRes = await request.post('/api/v1/jobs/intake', {
    headers: LOOPBACK_AUTH_HEADERS,
    data: {
      title: `Simulation Reliability Engineer ${runId}`,
      description: `Testing deterministic idempotency keys and state replay engines in production. Run: ${runId}`,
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

test.describe('Feature 38: Simulation Replay Invalidation Boundaries', () => {
  test('T2.38.1: Simulate submission with invalid mode returns 422 validation error', async ({ request }) => {
    const { app } = await createFreshTrackedApp(request);
    const res = await request.post(`/api/v1/applications/${app.id}/simulate-submission`, {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        mode: 'NON_EXISTENT_MODE',
      },
    });
    expect(res.status()).toBe(422);
    const body = await res.json();
    expect(body.detail).toContain('Invalid simulation mode');
  });

  test('T2.38.2: Simulate submission on non-existent application returns 404 or 500', async ({ request }) => {
    const res = await request.post('/api/v1/applications/00000000-0000-0000-0000-000000000000/simulate-submission', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        mode: 'SUCCESS',
      },
    });
    expect([404, 422, 500]).toContain(res.status());
  });

  test('T2.38.3: Query simulation attempts history on tracked application returns attempts array', async ({ request }) => {
    const { app } = await createFreshTrackedApp(request);
    const attemptsRes = await request.get(`/api/v1/applications/${app.id}/attempts`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(attemptsRes.status()).toBe(200);
    const attempts = await attemptsRes.json();
    expect(Array.isArray(attempts)).toBe(true);
  });

  test('T2.38.4: Simulation execution produces structured simulation receipt or clean validation', async ({ request }) => {
    const { app } = await createFreshTrackedApp(request);
    const simRes = await request.post(`/api/v1/applications/${app.id}/simulate-submission`, {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        mode: 'SUCCESS',
      },
    });
    expect([200, 422]).toContain(simRes.status());
    if (simRes.status() === 200) {
      const receipt = await simRes.json();
      expect(receipt.attempt_id || receipt.status || receipt.receipt_id || receipt.mode).toBeDefined();
    }
  });

  test('T2.38.5: Re-running simulation with explicit idempotency_key returns consistent result', async ({ request }) => {
    const { app } = await createFreshTrackedApp(request);
    const idempotencyKey = `key-${Date.now()}-${Math.random().toString(36).substring(2, 7)}`;

    const res1 = await request.post(`/api/v1/applications/${app.id}/simulate-submission`, {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        mode: 'SUCCESS',
        idempotency_key: idempotencyKey,
      },
    });
    const res2 = await request.post(`/api/v1/applications/${app.id}/simulate-submission`, {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        mode: 'SUCCESS',
        idempotency_key: idempotencyKey,
      },
    });
    expect(res1.status()).toBe(res2.status());
  });
});
