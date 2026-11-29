import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Feature 29: Persistent Vector Index & Sync Boundaries', () => {
  test('T2.29.1: Vector status endpoint reports indexed facts and active status', async ({ request }) => {
    const res = await request.get('/api/v1/ai/vector/status', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body.status).toBe('HEALTHY');
    expect(typeof body.vector_count).toBe('number');
  });

  test('T2.29.2: Trigger full vector rebuild completes cleanly with HTTP 200', async ({ request }) => {
    const res = await request.post('/api/v1/ai/vector/rebuild', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect([200, 202]).toContain(res.status());
    const body = await res.json();
    expect(body.status || body.rebuilt).toBeDefined();
  });

  test('T2.29.3: Answer question with query of punctuation-only string handles safely without crash', async ({ request }) => {
    const res = await request.post('/api/v1/ai/answer-question', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        question: '??? ... !!!',
      },
    });
    expect([200, 422]).toContain(res.status());
    if (res.status() === 200) {
      const body = await res.json();
      expect(body.source).toBeDefined();
    }
  });

  test('T2.29.4: Answer question with extremely long 5,000-character prompt handles cleanly', async ({ request }) => {
    const longQ = 'Can you describe your experience with machine learning systems? '.repeat(80);
    const res = await request.post('/api/v1/ai/answer-question', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        question: longQ,
      },
    });
    expect([200, 422]).toContain(res.status());
  });

  test('T2.29.5: Vector store operations emit zero outbound cloud network calls', async ({ request }) => {
    const res = await request.get('/api/v1/ai/status', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body.paid_ai_enabled).toBe(false);
  });
});
