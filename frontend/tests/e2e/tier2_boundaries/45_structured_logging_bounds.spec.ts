import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Feature 45: Structured Logging & Correlation Boundaries', () => {
  test('T2.45.1: Request with custom correlation ID echoes identical header in response', async ({ request }) => {
    const customCorId = `cor-${Date.now()}-${Math.random().toString(36).substring(2, 9)}`;
    const res = await request.get('/health', {
      headers: {
        ...LOOPBACK_AUTH_HEADERS,
        'X-Correlation-ID': customCorId,
      },
    });
    expect(res.status()).toBe(200);
    expect(res.headers()['x-correlation-id']).toBe(customCorId);
  });

  test('T2.45.2: Request without correlation ID generates valid 32-hex correlation ID', async ({ request }) => {
    const res = await request.get('/health', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const corId = res.headers()['x-correlation-id'];
    expect(corId).toBeDefined();
    expect(corId.length).toBeGreaterThanOrEqual(16);
  });

  test('T2.45.3: Invalid correlation ID is replaced with a generated ID', async ({ request }) => {
    const invalidId = 'contains spaces';
    const res = await request.get('/health', {
      headers: {
        ...LOOPBACK_AUTH_HEADERS,
        'X-Correlation-ID': invalidId,
      },
    });
    expect(res.status()).toBe(200);
    expect(res.headers()['x-correlation-id']).toMatch(/^[a-f0-9]{32}$/);
  });

  test('T2.45.4: 404 Not Found error responses include x-correlation-id header', async ({ request }) => {
    const res = await request.get('/api/v1/non-existent-endpoint-404', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(404);
    expect(res.headers()['x-correlation-id']).toBeDefined();
  });

  test('T2.45.5: 422 Unprocessable Entity error responses include x-correlation-id header', async ({ request }) => {
    const res = await request.post('/api/v1/ai/answer-question', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        question: 'a', // invalid
      },
    });
    expect(res.status()).toBe(422);
    expect(res.headers()['x-correlation-id']).toBeDefined();
  });
});
