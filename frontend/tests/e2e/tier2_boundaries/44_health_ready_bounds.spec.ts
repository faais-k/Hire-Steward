import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Feature 44: Operational Health & Readiness Boundaries', () => {
  test('T2.44.1: Query /health returns 200 with status ok', async ({ request }) => {
    const res = await request.get('/health', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body.status).toBe('ok');
  });

  test('T2.44.2: Query /ready returns 200 with database connectivity and schema readiness', async ({ request }) => {
    const res = await request.get('/ready', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body.status).toBe('ready');
  });

  test('T2.44.3: Health endpoint latency is strictly bounded under 500ms', async ({ request }) => {
    const start = Date.now();
    const res = await request.get('/health', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    const elapsed = Date.now() - start;
    expect(res.status()).toBe(200);
    expect(elapsed).toBeLessThan(500);
  });

  test('T2.44.4: Responses from /health and /ready strictly omit sensitive passwords and secret keys', async ({ request }) => {
    const [resHealth, resReady] = await Promise.all([
      request.get('/health', { headers: LOOPBACK_AUTH_HEADERS }),
      request.get('/ready', { headers: LOOPBACK_AUTH_HEADERS }),
    ]);
    const textHealth = await resHealth.text();
    const textReady = await resReady.text();

    expect(textHealth).not.toMatch(/password|secret_key|api_key|sk-ant|auth_token/i);
    expect(textReady).not.toMatch(/password|secret_key|api_key|sk-ant|auth_token/i);
  });

  test('T2.44.5: Multiple sequential health checks execute cleanly without error', async ({ request }) => {
    for (let i = 0; i < 5; i++) {
      const res = await request.get('/health', {
        headers: LOOPBACK_AUTH_HEADERS,
      });
      expect(res.status()).toBe(200);
    }
  });
});
