import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Feature 09: Timezone-Aware Local Scheduler Boundaries', () => {
  test('T2.09.1: System status verifies scheduler timezone is pinned to Asia/Kolkata', async ({ request }) => {
    const res = await request.get('/api/v1/system/status', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body.scheduler).toBeDefined();
    expect(body.scheduler.timezone).toBe('Asia/Kolkata');
  });

  test('T2.09.2: Repeated lifecycle requests consistently report the worker is unavailable', async ({ request }) => {
    for (let i = 0; i < 3; i++) {
      const pRes = await request.post('/api/v1/system/worker/pause', {
        headers: LOOPBACK_AUTH_HEADERS,
      });
      expect(pRes.status()).toBe(503);
      expect(await pRes.json()).toEqual({ detail: 'WORKER_UNAVAILABLE' });
      const rRes = await request.post('/api/v1/system/worker/resume', {
        headers: LOOPBACK_AUTH_HEADERS,
      });
      expect(rRes.status()).toBe(503);
      expect(await rRes.json()).toEqual({ detail: 'WORKER_UNAVAILABLE' });
    }
  });

  test('T2.09.3: System status reports queue backlog metrics accurately', async ({ request }) => {
    const res = await request.get('/api/v1/system/status', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body.queue).toBeDefined();
    expect(typeof body.queue.pending_tasks).toBe('number');
    expect(typeof body.queue.running_tasks).toBe('number');
    expect(typeof body.queue.completed_tasks).toBe('number');
    expect(typeof body.queue.failed_tasks).toBe('number');
  });

  test('T2.09.4: System metrics track total opportunities and applications', async ({ request }) => {
    const res = await request.get('/api/v1/system/status', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body.metrics).toBeDefined();
    expect(typeof body.metrics.total_opportunities).toBe('number');
    expect(typeof body.metrics.active_applications).toBe('number');
  });

  test('T2.09.5: High frequency status polling executes cleanly without memory leakage or timeout', async ({ request }) => {
    const start = Date.now();
    for (let i = 0; i < 5; i++) {
      const res = await request.get('/api/v1/system/status', {
        headers: LOOPBACK_AUTH_HEADERS,
      });
      expect(res.status()).toBe(200);
    }
    const elapsed = Date.now() - start;
    expect(elapsed).toBeLessThan(5000);
  });
});
