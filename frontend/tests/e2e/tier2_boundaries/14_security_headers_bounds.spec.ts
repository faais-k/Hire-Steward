import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Feature 14: Response Security Headers Boundaries', () => {
  test('T2.14.1: Verify Cross-Origin-Resource-Policy: same-origin on root and API responses', async ({ request }) => {
    const res = await request.get('/ready', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const headers = res.headers();
    expect(headers['cross-origin-resource-policy']).toBe('same-origin');
  });

  test('T2.14.2: Verify Cross-Origin-Opener-Policy: same-origin on responses', async ({ request }) => {
    const res = await request.get('/health', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const headers = res.headers();
    expect(headers['cross-origin-opener-policy']).toBe('same-origin');
  });

  test('T2.14.3: Verify X-Content-Type-Options: nosniff attached to prevent MIME confusion', async ({ request }) => {
    const res = await request.get('/api/v1/system/status', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const headers = res.headers();
    expect(headers['x-content-type-options']).toBe('nosniff');
  });

  test('T2.14.4: Verify X-Frame-Options: DENY prevents clickjacking in iframes', async ({ request }) => {
    const res = await request.get('/', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    const headers = res.headers();
    expect(headers['x-frame-options']).toBe('DENY');
  });

  test('T2.14.5: Error responses (404 Not Found) still attach all security headers', async ({ request }) => {
    const res = await request.get('/api/v1/non-existent-route-for-security-headers', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(404);
    const headers = res.headers();
    expect(headers['cross-origin-resource-policy']).toBe('same-origin');
    expect(headers['cross-origin-opener-policy']).toBe('same-origin');
    expect(headers['x-content-type-options']).toBe('nosniff');
    expect(headers['x-frame-options']).toBe('DENY');
  });
});
