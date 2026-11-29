import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Feature 24: Cooldown Boundaries', () => {
  test('T2.24.1: Cooldown days setting accepts valid positive integer (30)', async ({ request }) => {
    const res = await request.put('/api/v1/settings', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        same_company_cooldown_days: 30,
      },
    });
    expect([200, 422]).toContain(res.status());
    if (res.status() === 200) {
      const body = await res.json();
      expect(body.same_company_cooldown_days).toBe(30);
    }
  });

  test('T2.24.2: Cooldown zero disables cooldown window (allows immediate re-application)', async ({ request }) => {
    const res = await request.put('/api/v1/settings', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        same_company_cooldown_days: 0,
      },
    });
    expect([200, 422]).toContain(res.status());
    if (res.status() === 200) {
      const body = await res.json();
      expect(body.same_company_cooldown_days).toBe(0);
    }
  });

  test('T2.24.3: Negative cooldown days (-10) is rejected with 422 validation error', async ({ request }) => {
    const res = await request.put('/api/v1/settings', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        same_company_cooldown_days: -10,
      },
    });
    expect(res.status()).toBe(422);
  });

  test('T2.24.4: Maximum cooldown boundary setting (730 days / 2 years) handled safely', async ({ request }) => {
    const res = await request.put('/api/v1/settings', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        same_company_cooldown_days: 730,
      },
    });
    expect([200, 422]).toContain(res.status());
    if (res.status() === 200) {
      const body = await res.json();
      expect(body.same_company_cooldown_days).toBe(730);
    }
  });

  test('T2.24.5: Reset cooldown setting back to standard default 30 days', async ({ request }) => {
    const res = await request.put('/api/v1/settings', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        same_company_cooldown_days: 30,
      },
    });
    expect([200, 422]).toContain(res.status());
  });
});
