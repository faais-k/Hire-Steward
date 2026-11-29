import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Feature 02: Candidate Profile Onboarding Boundaries', () => {
  test('T2.02.1: Reject an oversized candidate name and preserve the saved profile', async ({ request }) => {
    const before = await request.put('/api/v1/profile', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: { name: 'Profile length regression fixture' },
    });
    await expect(before).toBeOK();
    const longName = 'A'.repeat(5000);
    const res = await request.put('/api/v1/profile', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: { name: longName },
    });
    expect(res.status()).toBe(422);
    expect(await res.json()).toEqual({ detail: 'INVALID_REQUEST' });

    const after = await request.get('/api/v1/profile', { headers: LOOPBACK_AUTH_HEADERS });
    await expect(after).toBeOK();
    expect((await after.json()).profile).toEqual((await before.json()).profile);
  });

  test('T2.02.2: Assess completeness with empty profile asserts 0% or low baseline score', async ({ request }) => {
    const res = await request.post('/api/v1/profile/completeness', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        name: '',
        headline: '',
        summary: '',
        contact_info: {},
        skills: [],
        experiences: [],
        educations: [],
      },
    });
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body.percentage).toBe(0);
    expect(body.missing_elements.length).toBeGreaterThan(0);
  });

  test('T2.02.3: Malformed contact info handles safely without crash', async ({ request }) => {
    const res = await request.put('/api/v1/profile', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        contact_info: {
          email: 'invalid-email-format-without-at',
          phone: '+++not-a-number---',
        },
      },
    });
    expect([200, 422]).toContain(res.status());
  });

  test('T2.02.4: Profile containing XSS script payload is safely stored without HTML execution', async ({ request }) => {
    const xssPayload = '<script>alert("xss")</script><img src=x onerror=alert(1)>';
    const res = await request.put('/api/v1/profile', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: { headline: xssPayload },
    });
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body.headline).toBe(xssPayload);
  });

  test('T2.02.5: Multi-byte UTF-8 candidate names (Arabic, Chinese, emojis) stored intact', async ({ request }) => {
    const unicodeName = 'فازل 艾利克斯 🚀 Engineering Lead';
    const res = await request.put('/api/v1/profile', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: { name: unicodeName },
    });
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body.name).toBe(unicodeName);

    // Verify GET retrieves identical unicode string
    const getRes = await request.get('/api/v1/profile', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(getRes.status()).toBe(200);
    const getBody = await getRes.json();
    expect(getBody.name).toBe(unicodeName);
  });
});
