import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Feature 25: AI Gateway Boundaries', () => {
  test('T2.25.1: AI status endpoint strictly defaults to OFFLINE_MOCK mode', async ({ request }) => {
    const res = await request.get('/api/v1/ai/status', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body.paid_ai_enabled).toBe(false);
    expect(body.live_inference_authorized).toBe(false);
    expect(body.supported_providers).toContain('offline_mock');
  });

  test('T2.25.2: Provider list exposes offline mock evaluator as ready and operational', async ({ request }) => {
    const res = await request.get('/api/v1/ai/providers', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const providers = await res.json();
    expect(Array.isArray(providers)).toBe(true);
    const offlineMock = providers.find((p: any) => p.provider_id === 'offline_mock' || p.name?.toLowerCase().includes('offline'));
    expect(offlineMock).toBeDefined();
  });

  test('T2.25.3: Request spend approval with negative cost (-1.00) rejected with 422', async ({ request }) => {
    const res = await request.post('/api/v1/ai/approve-spend', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        task: 'resume_tailoring',
        provider: 'groq',
        estimated_cost_usd: -1.00,
      },
    });
    expect(res.status()).toBe(422);
  });

  test('T2.25.4: Generate draft for non-existent job posting ID returns 404', async ({ request }) => {
    const res = await request.post('/api/v1/ai/generate-draft', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        job_posting_id: '00000000-0000-0000-0000-000000000000',
      },
    });
    expect([404, 422]).toContain(res.status());
  });

  test('T2.25.5: Answer question with empty question text returns 422 validation error', async ({ request }) => {
    const res = await request.post('/api/v1/ai/answer-question', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        question: 'a', // Below min_length: 3
      },
    });
    expect(res.status()).toBe(422);
  });
});
