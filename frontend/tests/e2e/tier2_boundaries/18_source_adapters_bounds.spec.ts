import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Feature 18: Modular Source Adapters Boundaries', () => {
  test('T2.18.1: Source registry returns standardized adapters for Greenhouse, Lever, Ashby, Manual, Fixtures', async ({ request }) => {
    const res = await request.get('/api/v1/sources', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const sources = await res.json();
    const names = sources.map((s: { source_name: string }) => s.source_name);
    expect(names).toContain('greenhouse');
    expect(names).toContain('lever');
    expect(names).toContain('ashby');
    expect(names).toContain('manual');
    expect(names).toContain('fixtures');
  });

  test('T2.18.2: All external adapters strictly enforce read-only access', async ({ request }) => {
    const res = await request.get('/api/v1/sources', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const sources = await res.json();
    for (const s of sources) {
      expect(s.is_read_only).toBe(true);
    }
  });

  test('T2.18.3: Configured rate limits per minute are positive integers', async ({ request }) => {
    const res = await request.get('/api/v1/sources', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const sources = await res.json();
    for (const s of sources) {
      expect(s.rate_limit_requests_per_minute).toBeGreaterThan(0);
    }
  });

  test('T2.18.4: Poll intervals are bounded to prevent abusive polling', async ({ request }) => {
    const res = await request.get('/api/v1/sources', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const sources = await res.json();
    for (const s of sources) {
      expect(s.min_poll_interval_seconds).toBeGreaterThanOrEqual(60);
    }
  });

  test('T2.18.5: Live fetching is disabled by default adhering to offline policy', async ({ request }) => {
    const res = await request.get('/api/v1/sources', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const sources = await res.json();
    for (const s of sources) {
      expect(s.live_fetching_enabled).toBe(false);
    }
  });
});
