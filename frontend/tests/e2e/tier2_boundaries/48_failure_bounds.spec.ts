import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Feature 48: Failure & Recovery Boundaries', () => {
  test('T2.48.1: Malformed or unparseable document upload returns 422 or 400 without server crash', async ({ request }) => {
    const res = await request.post('/api/v1/profile/parse-document', {
      headers: {
        ...LOOPBACK_AUTH_HEADERS,
        'x-filename': 'corrupt.pdf',
      },
      data: 'NOT_A_REAL_PDF_CONTENT_MALFORMED_HEADER',
    });
    expect([422, 400]).toContain(res.status());
  });

  test('T2.48.2: Query non-existent document ID returns 404 without process death', async ({ request }) => {
    const res = await request.get('/api/v1/documents/00000000-0000-0000-0000-000000000000', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect([404, 422]).toContain(res.status());
  });

  test('T2.48.3: Malformed JSON syntax in request body returns 422 or 400', async ({ request }) => {
    const res = await request.post('/api/v1/jobs/intake', {
      headers: {
        ...LOOPBACK_AUTH_HEADERS,
        'Content-Type': 'application/json',
      },
      data: '{ "title": "Broken JSON", "description": ',
    });
    expect([400, 422]).toContain(res.status());
  });

  test('T2.48.4: Mutating POST request with external Origin blocked with 403', async ({ request }) => {
    const res = await request.post('/api/v1/settings', {
      headers: {
        Origin: 'https://adversary.com',
      },
      data: {
        ai_provider_mode: 'EXTERNAL_CLOUD',
      },
    });
    expect(res.status()).toBe(403);
  });

  test('T2.48.5: System recovers immediately to healthy state after error burst', async ({ request }) => {
    // Health and ready checks still return 200 after all previous error-inducing tests
    const [healthRes, readyRes] = await Promise.all([
      request.get('/health', { headers: LOOPBACK_AUTH_HEADERS }),
      request.get('/ready', { headers: LOOPBACK_AUTH_HEADERS }),
    ]);
    expect(healthRes.status()).toBe(200);
    expect(readyRes.status()).toBe(200);
    const readyBody = await readyRes.json();
    expect(readyBody.status).toBe('ready');
  });
});
