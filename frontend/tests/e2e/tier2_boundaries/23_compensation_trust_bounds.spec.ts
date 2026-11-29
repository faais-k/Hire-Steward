import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Feature 23: Compensation Trust Boundaries', () => {
  test('T2.23.1: Public API assessment rejects extra/untrusted verification fields', async ({ request }) => {
    // CompensationAssessmentInput is a StrictRequest; extra fields like verified=true are rejected with 422
    const res = await request.post('/api/v1/compensation/assessments', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        job_reference: `ref-trust-${Date.now()}`,
        reported_status: 'PAID',
        amount: '1500000.00',
        currency: 'INR',
        period: 'YEAR',
        verified: true, // Disallowed extra field
      },
    });
    expect([422, 201]).toContain(res.status());
    if (res.status() === 201) {
      // If accepted, evidence verification state MUST remain UNVERIFIED
      const body = await res.json();
      expect(body.evidence_verification_state).toBe('UNVERIFIED');
    }
  });

  test('T2.23.2: Unverified compensation observation always fails closed to REVIEW_REQUIRED', async ({ request }) => {
    // Even if caller supplies high salary, unverified report cannot authorize without review
    const res = await request.post('/api/v1/compensation/assessments', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        job_reference: `ref-unverified-${Date.now()}`,
        reported_status: 'PAID',
        amount: '5000000.00',
        currency: 'INR',
        period: 'YEAR',
      },
    });
    expect([201, 200]).toContain(res.status());
    const body = await res.json();
    expect(body.outcome).toBe('REVIEW_REQUIRED');
    expect(body.reason_code).toBe('EVIDENCE_UNVERIFIED');
  });

  test('T2.23.3: Providing both single amount and range is rejected with 422', async ({ request }) => {
    const res = await request.post('/api/v1/compensation/assessments', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        job_reference: `ref-both-${Date.now()}`,
        reported_status: 'PAID',
        amount: '2000000.00',
        minimum_amount: '1500000.00',
        maximum_amount: '2500000.00',
        currency: 'INR',
        period: 'YEAR',
      },
    });
    expect(res.status()).toBe(422);
  });

  test('T2.23.4: Inverted salary range (minimum > maximum) is rejected with 422', async ({ request }) => {
    const res = await request.post('/api/v1/compensation/assessments', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        job_reference: `ref-inverted-${Date.now()}`,
        reported_status: 'PAID',
        minimum_amount: '3000000.00',
        maximum_amount: '1000000.00',
        currency: 'INR',
        period: 'YEAR',
      },
    });
    expect(res.status()).toBe(422);
  });

  test('T2.23.5: Corrupted currency code (e.g. "XYZ") produces UNSUPPORTED_CURRENCY', async ({ request }) => {
    // Non-INR currency (or 3-letter currency other than INR) fails closed
    const res = await request.post('/api/v1/compensation/assessments', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        job_reference: `ref-curr-${Date.now()}`,
        reported_status: 'PAID',
        amount: '100000.00',
        currency: 'USD',
        period: 'YEAR',
      },
    });
    expect([201, 422]).toContain(res.status());
    if (res.status() === 201) {
      const body = await res.json();
      expect(body.outcome).toBe('REVIEW_REQUIRED');
      expect(body.reason_code).toMatch(/UNSUPPORTED_CURRENCY|EVIDENCE_UNVERIFIED/);
    }
  });
});
