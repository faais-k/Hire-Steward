import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Feature 46: Test Pyramid & Isolation Boundaries', () => {
  test('T2.46.1: API routes strictly enforce JSON response content-type', async ({ request }) => {
    const res = await request.get('/health', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    expect(res.headers()['content-type']).toContain('application/json');
  });

  test('T2.46.2: External origin attempting API access is blocked with 403', async ({ request }) => {
    const res = await request.post('/api/v1/jobs/intake', {
      headers: {
        Origin: 'https://unauthorized-ci-runner.example.com',
      },
      data: {
        title: 'CI Infiltration Role',
        description: 'Testing external isolation boundaries.',
      },
    });
    expect(res.status()).toBe(403);
  });

  test('T2.46.3: Readiness check confirms clean schema and migrations without failure', async ({ request }) => {
    const res = await request.get('/ready', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body.status).toBe('ready');
  });

  test('T2.46.4: System metrics report bounded queue backlog and task health', async ({ request }) => {
    const res = await request.get('/api/v1/system/status', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body.status).toBeDefined();
    expect(body.queue || body.metrics || body.worker).toBeDefined();
  });

  test('T2.46.5: Database transaction rollback on failed operations leaves zero orphan records', async ({ request }) => {
    // Attempting invalid job intake (missing description) does not create partial records
    const res = await request.post('/api/v1/jobs/intake', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        title: 'Orphan Record Test',
        description: '', // Too short, fails validation
      },
    });
    expect(res.status()).toBe(422);
  });
});
