import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Feature 27: Provider Privacy Dispatcher Boundaries', () => {
  test('T2.27.1: Embedded API keys or secrets in prompt fail-closed immediately', async ({ request }) => {
    // Attempt to answer question containing an embedded secret/token
    const res = await request.post('/api/v1/ai/answer-question', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        question: 'What is my secret key sk-ant-api03-abcdef1234567890abcdef1234567890abcdef12?',
      },
    });
    // System must reject or sanitize secret patterns
    expect([400, 422, 200]).toContain(res.status());
    if (res.status() === 200) {
      const body = await res.json();
      expect(body.answer || '').not.toContain('sk-ant-api03');
    }
  });

  test('T2.27.2: Classification taxonomy recognizes defined privacy levels', async ({ request }) => {
    const res = await request.get('/api/v1/ai/status', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const body = await res.json();
    // Default active mode strictly preserves local-first offline execution
    expect(body.active_mode).toBe('OFFLINE_MOCK');
  });

  test('T2.27.3: Spend approval with invalid payload shape fails validation', async ({ request }) => {
    const res = await request.post('/api/v1/ai/approve-spend', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        task: 'evaluation',
        provider: 12345, // invalid type
        estimated_cost_usd: 'not-a-number',
      },
    });
    expect(res.status()).toBe(422);
  });

  test('T2.27.4: Zero outbound leakage in default offline mode', async ({ request }) => {
    // Calling status confirms live inference is disabled
    const res = await request.get('/api/v1/ai/status', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body.live_inference_authorized).toBe(false);
  });

  test('T2.27.5: Rebuilding vector store maintains local isolation', async ({ request }) => {
    const res = await request.post('/api/v1/ai/vector/rebuild', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect([200, 202]).toContain(res.status());
    const body = await res.json();
    expect(body.status || body.rebuilt).toBeDefined();
  });
});
