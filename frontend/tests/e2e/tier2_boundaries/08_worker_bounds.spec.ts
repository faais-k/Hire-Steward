import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Feature 08: Durable Database Worker & Queue Boundaries', () => {
  test('T2.08.1: List tasks with non-existent status filter returns empty list safely', async ({ request }) => {
    const res = await request.get('/api/v1/system/tasks', {
      headers: LOOPBACK_AUTH_HEADERS,
      params: { status: 'NON_EXISTENT_STATUS_123' },
    });
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body.total).toBe(0);
    expect(body.tasks).toEqual([]);
  });

  test('T2.08.2: Query non-existent task ID asserts 404 TASK_NOT_FOUND', async ({ request }) => {
    const res = await request.get('/api/v1/system/tasks/00000000-0000-0000-0000-000000000000', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(404);
    const body = await res.json();
    expect(body.detail).toContain('TASK_NOT_FOUND');
  });

  test('T2.08.3: Retry non-existent task asserts 404 TASK_NOT_FOUND', async ({ request }) => {
    const res = await request.post('/api/v1/system/tasks/00000000-0000-0000-0000-000000000000/retry', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(404);
    const body = await res.json();
    expect(body.detail).toContain('TASK_NOT_FOUND');
  });

  test('T2.08.4: Cancel non-existent task asserts 404 TASK_NOT_FOUND', async ({ request }) => {
    const res = await request.post('/api/v1/system/tasks/00000000-0000-0000-0000-000000000000/cancel', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(404);
    const body = await res.json();
    expect(body.detail).toContain('TASK_NOT_FOUND');
  });

  test('T2.08.5: Pause and resume report the worker is unavailable', async ({ request }) => {
    const pauseRes = await request.post('/api/v1/system/worker/pause', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(pauseRes.status()).toBe(503);
    expect(await pauseRes.json()).toEqual({ detail: 'WORKER_UNAVAILABLE' });

    const resumeRes = await request.post('/api/v1/system/worker/resume', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(resumeRes.status()).toBe(503);
    expect(await resumeRes.json()).toEqual({ detail: 'WORKER_UNAVAILABLE' });
  });
});
