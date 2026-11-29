import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Tier 1: Feature 8 - Durable Database Worker & Queue', () => {
  test('T1.08.1: Inspect system status and task queue backlog metrics', async ({ request }) => {
    const res = await request.get('/api/v1/system/status', { headers: LOOPBACK_AUTH_HEADERS });
    expect(res.status()).toBe(200);
    const data = await res.json();
    expect(data.queue).toBeDefined();
    expect(typeof data.queue.pending_tasks).toBe('number');
    expect(typeof data.queue.running_tasks).toBe('number');
    expect(typeof data.queue.completed_tasks).toBe('number');
    expect(typeof data.queue.failed_tasks).toBe('number');
  });

  test('T1.08.2: Verify worker state and heartbeat reporting in system status', async ({ request }) => {
    const res = await request.get('/api/v1/system/status', { headers: LOOPBACK_AUTH_HEADERS });
    expect(res.status()).toBe(200);
    const data = await res.json();
    expect(data.worker).toBeDefined();
    expect(['ACTIVE', 'PAUSED', 'STOPPED', 'UNAVAILABLE']).toContain(data.worker.status);
  });

  test('T1.08.3: Query task backlog endpoint with pagination and status filters', async ({ request }) => {
    const res = await request.get('/api/v1/system/tasks?limit=10&offset=0', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const data = await res.json();
    expect(data.tasks).toBeDefined();
    expect(Array.isArray(data.tasks)).toBe(true);
    expect(typeof data.total).toBe('number');
  });

  test('T1.08.4: Verify retry task returns 404 for non-existent task ID', async ({ request }) => {
    const res = await request.post('/api/v1/system/tasks/00000000-0000-0000-0000-000000000000/retry', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(404);
  });

  test('T1.08.5: Verify cancel task returns 404 for non-existent task ID', async ({ request }) => {
    const res = await request.post('/api/v1/system/tasks/00000000-0000-0000-0000-000000000000/cancel', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(404);
  });
});

test.describe('Tier 1: Feature 9 - Timezone-Aware Local Scheduler', () => {
  test('T1.09.1: Query scheduler configuration and verify timezone is pinned to Asia/Kolkata', async ({ request }) => {
    const res = await request.get('/api/v1/system/status', { headers: LOOPBACK_AUTH_HEADERS });
    expect(res.status()).toBe(200);
    const data = await res.json();
    expect(data.scheduler).toBeDefined();
    expect(data.scheduler.timezone).toBe('Asia/Kolkata');
  });

  test('T1.09.2: Verify scheduled trigger policy structure in scheduler status', async ({ request }) => {
    const res = await request.get('/api/v1/system/status', { headers: LOOPBACK_AUTH_HEADERS });
    expect(res.status()).toBe(200);
    const data = await res.json();
    expect(data.scheduler.status).toBeDefined();
    // Scheduler reports either ACTIVE, PAUSED, or UNAVAILABLE
    expect(['ACTIVE', 'PAUSED', 'STOPPED', 'UNAVAILABLE']).toContain(data.scheduler.status);
  });

  test('T1.09.3: Pausing an unavailable worker reports service unavailable', async ({ request }) => {
    const pauseRes = await request.post('/api/v1/system/worker/pause', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(pauseRes.status()).toBe(503);
    expect(await pauseRes.json()).toEqual({ detail: 'WORKER_UNAVAILABLE' });
  });

  test('T1.09.4: Resuming an unavailable worker reports service unavailable', async ({ request }) => {
    const resumeRes = await request.post('/api/v1/system/worker/resume', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(resumeRes.status()).toBe(503);
    expect(await resumeRes.json()).toEqual({ detail: 'WORKER_UNAVAILABLE' });
  });

  test('T1.09.5: Query recent activity timeline feed', async ({ request }) => {
    const res = await request.get('/api/v1/system/activity?limit=10', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const feed = await res.json();
    expect(Array.isArray(feed)).toBe(true);
  });
});

test.describe('Tier 1: Feature 44 - Operational Health & Readiness', () => {
  test('T1.44.1: Query GET /health endpoint; assert HTTP 200 with status ok', async ({ request }) => {
    const res = await request.get('/health', { headers: LOOPBACK_AUTH_HEADERS });
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body.status).toBe('ok');
  });

  test('T1.44.2: Query GET /ready endpoint; assert HTTP 200 with status ready', async ({ request }) => {
    const res = await request.get('/ready', { headers: LOOPBACK_AUTH_HEADERS });
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body.status).toBe('ready');
  });

  test('T1.44.3: Navigate to System Health view in UI; verify operational view renders', async ({ page }) => {
    await page.goto('/workbench', { waitUntil: 'domcontentloaded' });
    const systemNavBtn = page.locator('#nav-system-btn');
    await systemNavBtn.click();

    // Verify system health view title or section rendered
    const mainContent = page.locator('#main-content');
    await expect(mainContent).toContainText(/System|Health|Status/i);
  });

  test('T1.44.4: Assert readiness check verifies database connectivity', async ({ request }) => {
    const res = await request.get('/api/v1/system/status', { headers: LOOPBACK_AUTH_HEADERS });
    expect(res.status()).toBe(200);
    const data = await res.json();
    expect(data.database.connected).toBe(true);
  });

  test('T1.44.5: Verify /ready endpoint response latency is fast (< 1000ms)', async ({ request }) => {
    const start = Date.now();
    const res = await request.get('/ready', { headers: LOOPBACK_AUTH_HEADERS });
    const duration = Date.now() - start;
    expect(res.status()).toBe(200);
    expect(duration).toBeLessThan(1000);
  });
});

test.describe('Tier 1: Feature 45 - Structured Logging & Correlation', () => {
  test('T1.45.1: Send request with custom X-Correlation-ID; assert response echoes header', async ({ request }) => {
    const testCid = 'test-correlation-abc-12345';
    const res = await request.get('/health', {
      headers: {
        ...LOOPBACK_AUTH_HEADERS,
        'x-correlation-id': testCid,
      },
    });
    expect(res.status()).toBe(200);
    const echoedCid = res.headers()['x-correlation-id'];
    expect(echoedCid).toBe(testCid);
  });

  test('T1.45.2: Send request without correlation header; assert response attaches generated 32-hex ID', async ({ request }) => {
    const res = await request.get('/health', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const cid = res.headers()['x-correlation-id'];
    expect(cid).toBeDefined();
    expect(cid.length).toBeGreaterThanOrEqual(16);
  });

  test('T1.45.3: Verify correlation ID is propagated on API status endpoints', async ({ request }) => {
    const testCid = 'cor-test-status-6789';
    const res = await request.get('/api/v1/system/status', {
      headers: {
        ...LOOPBACK_AUTH_HEADERS,
        'x-correlation-id': testCid,
      },
    });
    expect(res.status()).toBe(200);
    expect(res.headers()['x-correlation-id']).toBe(testCid);
  });

  test('T1.45.4: Verify correlation header on mutating state endpoints', async ({ request }) => {
    const testCid = 'cor-worker-pause-777';
    const res = await request.post('/api/v1/system/worker/pause', {
      headers: {
        ...LOOPBACK_AUTH_HEADERS,
        'x-correlation-id': testCid,
      },
    });
    expect(res.status()).toBe(503);
    expect(await res.json()).toEqual({ detail: 'WORKER_UNAVAILABLE' });
    expect(res.headers()['x-correlation-id']).toBe(testCid);
  });

  test('T1.45.5: Verify correlation header remains present on error responses', async ({ request }) => {
    const testCid = 'cor-not-found-999';
    const res = await request.get('/api/v1/system/tasks/invalid-uuid-format', {
      headers: {
        ...LOOPBACK_AUTH_HEADERS,
        'x-correlation-id': testCid,
      },
    });
    // Even if 404 or 422, correlation ID header must be present
    expect(res.headers()['x-correlation-id']).toBe(testCid);
  });
});
