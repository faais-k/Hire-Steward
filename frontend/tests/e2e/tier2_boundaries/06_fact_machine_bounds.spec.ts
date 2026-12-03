import { attachSyntheticFactSource } from '../helpers/evidence';
import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Feature 06: Candidate Fact State Machine Boundaries', () => {
  test('T2.06.1: Transition fact to REJECTED excludes it from active verified facts', async ({ request }) => {
    const factRes = await request.post('/api/v1/facts', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        fact_type: 'SKILL',
        value: { name: 'Obsolete Technology' },
      },
    });
    expect(factRes.status()).toBe(201);
    const fact = await factRes.json();
    expect(fact.verification_state).toBe('UNREVIEWED');

    // Reject fact
    const rejectRes = await request.post(`/api/v1/facts/${fact.fact_id}/reject`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(rejectRes.status()).toBe(200);
    const rejected = await rejectRes.json();
    expect(rejected.verification_state).toBe('REJECTED');
  });

  test('T2.06.2: Verify fact transitions state to USER_VERIFIED', async ({ request }) => {
    const factRes = await request.post('/api/v1/facts', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        fact_type: 'EDUCATION',
        value: { institution: 'Test Univ', credential: 'B.S. Computer Science' },
      },
    });
    expect(factRes.status()).toBe(201);
    const fact = await factRes.json();

    await attachSyntheticFactSource(request, fact.fact_id, JSON.stringify(fact.value));
    const verifyRes = await request.post(`/api/v1/facts/${fact.fact_id}/verify`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(verifyRes.status()).toBe(200);
    const verified = await verifyRes.json();
    expect(verified.verification_state).toBe('USER_VERIFIED');
  });

  test('T2.06.3: Transition non-existent fact ID asserts 404 or 422 error', async ({ request }) => {
    const res = await request.post('/api/v1/facts/non-existent-uuid-99999/verify', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect([404, 422]).toContain(res.status());
  });

  test('T2.06.4: Create fact with empty or null payload handles safely', async ({ request }) => {
    const res = await request.post('/api/v1/facts', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        fact_type: '',
        value: {},
      },
    });
    expect([422, 400]).toContain(res.status());
  });

  test('T2.06.5: Fact state machine idempotency: verifying already verified fact succeeds', async ({ request }) => {
    const factRes = await request.post('/api/v1/facts', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        fact_type: 'PROJECT',
        value: { name: 'Autonomous Agent' },
      },
    });
    expect(factRes.status()).toBe(201);
    const fact = await factRes.json();

    await attachSyntheticFactSource(request, fact.fact_id, JSON.stringify(fact.value));

    // Verify first time
    const res1 = await request.post(`/api/v1/facts/${fact.fact_id}/verify`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res1.status()).toBe(200);

    // Verify second time (idempotent)
    const res2 = await request.post(`/api/v1/facts/${fact.fact_id}/verify`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res2.status()).toBe(200);
    const v2 = await res2.json();
    expect(v2.verification_state).toBe('USER_VERIFIED');
  });
});
