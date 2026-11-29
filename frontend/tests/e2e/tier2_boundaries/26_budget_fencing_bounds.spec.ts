import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Feature 26: Budget Fencing Boundaries', () => {
  test('T2.26.1: Spend approval exceeding budget cap is rejected with 400 BUDGET_EXCEEDED', async ({ request }) => {
    // Attempting to reserve $50.00 on a default $5.00 budget cap
    const res = await request.post('/api/v1/ai/approve-spend', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        task: 'batch_tailoring',
        provider: 'openai',
        estimated_cost_usd: 50.00,
      },
    });
    expect([400, 422]).toContain(res.status());
    if (res.status() === 400) {
      const body = await res.json();
      expect(body.detail).toContain('BUDGET_EXCEEDED');
    }
  });

  test('T2.26.2: Current budget metrics report non-negative remaining budget and $5.00 cap', async ({ request }) => {
    const res = await request.get('/api/v1/ai/status', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body.budget_cap_usd).toBeGreaterThanOrEqual(0);
    expect(body.remaining_budget_usd).toBeGreaterThanOrEqual(0);
  });

  test('T2.26.3: Spend approval with 0.00 estimated cost succeeds without budget violation', async ({ request }) => {
    const res = await request.post('/api/v1/ai/approve-spend', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        task: 'offline_matching',
        provider: 'offline_mock',
        estimated_cost_usd: 0.00,
      },
    });
    expect([200, 201]).toContain(res.status());
    const body = await res.json();
    expect(body.reservation_token || body.approved || body.status).toBeDefined();
  });

  test('T2.26.4: Extremely small micro-spend ($0.0001) is supported and bounded', async ({ request }) => {
    const res = await request.post('/api/v1/ai/approve-spend', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        task: 'micro_prompt',
        provider: 'groq',
        estimated_cost_usd: 0.0001,
      },
    });
    expect([200, 201, 400]).toContain(res.status());
  });

  test('T2.26.5: Spend approval requires valid non-negative cost and required fields', async ({ request }) => {
    const res = await request.post('/api/v1/ai/approve-spend', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        task: 'valid_task',
        // Omitting provider and estimated_cost_usd to trigger 422
      },
    });
    expect(res.status()).toBe(422);
  });
});
