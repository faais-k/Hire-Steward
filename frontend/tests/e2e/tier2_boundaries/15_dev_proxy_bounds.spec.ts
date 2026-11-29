import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Feature 15: Vite Dev Proxy & Host Allowlist Boundaries', () => {
  test('T2.15.1: Loopback client access via 127.0.0.1 is permitted', async ({ request }) => {
    const res = await request.get('/health', {
      headers: {
        'Host': '127.0.0.1:8000',
        'Origin': 'http://127.0.0.1:8000',
      },
    });
    expect(res.status()).toBe(200);
  });

  test('T2.15.2: Loopback client access via localhost is permitted', async ({ request }) => {
    const res = await request.get('/health', {
      headers: {
        'Host': 'localhost:8000',
        'Origin': 'http://localhost:8000',
      },
    });
    expect(res.status()).toBe(200);
  });

  test('T2.15.3: Non-allowlisted Host header (evil.com) rejected by TrustedHostMiddleware with 400', async ({ request }) => {
    const res = await request.get('/health', {
      headers: {
        'Host': 'evil.com',
        'Origin': 'http://127.0.0.1:8000',
      },
    });
    expect(res.status()).toBe(400);
  });

  test('T2.15.4: Request with explicit X-Correlation-ID echoes identical header in response', async ({ request }) => {
    const customCorrelationId = 'custom-e2e-cor-987654321';
    const res = await request.get('/health', {
      headers: {
        ...LOOPBACK_AUTH_HEADERS,
        'X-Correlation-ID': customCorrelationId,
      },
    });
    expect(res.status()).toBe(200);
    const headers = res.headers();
    expect(headers['x-correlation-id']).toBe(customCorrelationId);
  });

  test('T2.15.5: Request without correlation ID receives generated 32-hex correlation ID', async ({ request }) => {
    const res = await request.get('/health', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const headers = res.headers();
    expect(headers['x-correlation-id']).toBeDefined();
    expect(headers['x-correlation-id']).toMatch(/^[a-f0-9]{32}$/);
  });
});
