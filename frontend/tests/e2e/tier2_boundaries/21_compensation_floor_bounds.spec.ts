import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Feature 21: Deterministic Compensation Floor Boundaries', () => {
  test('T2.21.1: Setting compensation floor to INR 0.00 is a valid non-negative floor', async ({ request }) => {
    const res = await request.patch('/api/v1/settings/policies', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        minimum_compensation: {
          amount: '0.00',
          currency: 'INR',
          period: 'YEAR',
        },
      },
    });
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body.minimum_compensation.amount).toBe('0.00');
    expect(body.minimum_compensation.currency).toBe('INR');
  });

  test('T2.21.2: Setting compensation floor to negative amount (-500.00) rejected with 422', async ({ request }) => {
    const res = await request.patch('/api/v1/settings/policies', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        minimum_compensation: {
          amount: '-500.00',
          currency: 'INR',
          period: 'YEAR',
        },
      },
    });
    expect([422, 400]).toContain(res.status());
  });

  test('T2.21.3: Exponent with more than two decimal places (100.005) rejected with 422', async ({ request }) => {
    const res = await request.patch('/api/v1/settings/policies', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        minimum_compensation: {
          amount: '100.005',
          currency: 'INR',
          period: 'YEAR',
        },
      },
    });
    expect([422, 400]).toContain(res.status());
  });

  test('T2.21.4: Non-numeric string amount ("one million") rejected with 422', async ({ request }) => {
    const res = await request.patch('/api/v1/settings/policies', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        minimum_compensation: {
          amount: 'one million',
          currency: 'INR',
          period: 'YEAR',
        },
      },
    });
    expect([422, 400]).toContain(res.status());
  });

  test('T2.21.5: Restore standard default compensation floor (INR 100,000.00) succeeds', async ({ request }) => {
    const res = await request.patch('/api/v1/settings/policies', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        minimum_compensation: {
          amount: '100000.00',
          currency: 'INR',
          period: 'YEAR',
        },
      },
    });
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body.minimum_compensation.amount).toBe('100000.00');
  });
});
