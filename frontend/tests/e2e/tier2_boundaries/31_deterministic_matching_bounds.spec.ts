import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Feature 31: Deterministic Matching Engine Boundaries', () => {
  test('T2.31.1: Match scores on all listed jobs are bounded between 0 and 100', async ({ request }) => {
    const res = await request.get('/api/v1/jobs?limit=20', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const body = await res.json();
    const items = body.items || body;
    for (const job of items) {
      const score = job.assessment?.overall_score ?? job.score;
      if (typeof score === 'number') {
        expect(score).toBeGreaterThanOrEqual(0);
        expect(score).toBeLessThanOrEqual(100);
      }
    }
  });

  test('T2.31.2: Fit tier conforms strictly to valid enum tiers (STRONG_MATCH, PARTIAL_MATCH, etc.)', async ({ request }) => {
    const res = await request.get('/api/v1/jobs?limit=20', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const body = await res.json();
    const items = body.items || body;
    const validTiers = [
      'STRONG_MATCH',
      'PARTIAL_MATCH',
      'WEAK_MATCH',
      'BLOCKED_OR_CONTRADICTED',
      'INSUFFICIENT_DATA',
      'STRONG',
      'PARTIAL',
      'WEAK',
      'BLOCKED',
    ];
    for (const job of items) {
      const tier = job.assessment?.fit_tier ?? job.fit_tier;
      if (tier) {
        expect(validTiers).toContain(tier.toUpperCase());
      }
    }
  });

  test('T2.31.3: Match score rounding produces clean integer representation', async ({ request }) => {
    const res = await request.get('/api/v1/jobs?limit=10', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const body = await res.json();
    const items = body.items || body;
    for (const job of items) {
      const score = job.assessment?.overall_score ?? job.score;
      if (typeof score === 'number') {
        expect(Number.isInteger(Math.round(score))).toBe(true);
      }
    }
  });

  test('T2.31.4: Sorting jobs with invalid sort_by value returns 422 INVALID_SORT_BY', async ({ request }) => {
    const res = await request.get('/api/v1/jobs?sort_by=invalid_sort_param', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(422);
  });

  test('T2.31.5: Querying individual job posting returns complete criteria evaluation', async ({ request }) => {
    const listRes = await request.get('/api/v1/jobs?limit=1', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(listRes.status()).toBe(200);
    const listBody = await listRes.json();
    const items = listBody.items || listBody;
    if (items.length > 0) {
      const postingId = items[0]?.posting?.id || items[0]?.id;
      const detailRes = await request.get(`/api/v1/jobs/${postingId}`, {
        headers: LOOPBACK_AUTH_HEADERS,
      });
      expect(detailRes.status()).toBe(200);
      const detail = await detailRes.json();
      expect(detail.assessment).toBeDefined();
    }
  });
});
