import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';
import { validateAndRewriteDevProxyHeaders } from '../../../src/devProxy';

test.describe('Tier 1: Feature 10 - Safe Data Portability (Export)', () => {
  let exportBundle: any;

  test('T1.10.1: Trigger full workspace export; verify HTTP 200 JSON bundle', async ({ request }) => {
    const res = await request.get('/api/v1/data/export', { headers: LOOPBACK_AUTH_HEADERS });
    expect(res.status()).toBe(200);
    exportBundle = await res.json();
    expect(exportBundle).toBeDefined();
    expect(exportBundle.manifest).toBeDefined();
  });

  test('T1.10.2: Verify export bundle format conforms to hire-steward-export-v1', async () => {
    expect(exportBundle).toBeDefined();
    expect(exportBundle.manifest.format_version).toBe('hire-steward-export-v1');
    expect(exportBundle.manifest.product).toBe('hire-steward');
  });

  test('T1.10.3: Verify export manifest contains entity record counts', async () => {
    expect(exportBundle).toBeDefined();
    expect(exportBundle.manifest.record_counts).toBeDefined();
    expect(typeof exportBundle.manifest.record_counts.job_postings).toBe('number');
    expect(typeof exportBundle.manifest.record_counts.candidate_facts).toBe('number');
  });

  test('T1.10.4: Assert checksum_sha256 in manifest is a valid 64-character hex string', async () => {
    expect(exportBundle).toBeDefined();
    expect(exportBundle.manifest.checksum_sha256).toBeDefined();
    expect(exportBundle.manifest.checksum_sha256).toMatch(/^[a-f0-9]{64}$/i);
  });

  test('T1.10.5: Verify sensitive credentials and API keys are strictly excluded from export bundle', async () => {
    expect(exportBundle).toBeDefined();
    const bundleString = JSON.stringify(exportBundle);
    expect(bundleString).not.toContain('anthropic_api_key');
    expect(bundleString).not.toContain('openai_api_key');
    expect(bundleString).not.toContain('groq_api_key');
    expect(bundleString).not.toContain('gemini_api_key');
  });
});

test.describe('Tier 1: Feature 11 - Safe Data Portability (Import)', () => {
  let validBundle: any;
  let previewToken: string;

  test.beforeAll(async ({ request }) => {
    const expRes = await request.get('/api/v1/data/export', { headers: LOOPBACK_AUTH_HEADERS });
    validBundle = await expRes.json();
  });

  test('T1.11.1: Submit valid export bundle to preview endpoint; assert dry-run summary', async ({ request }) => {
    expect(validBundle).toBeDefined();
    const prevRes = await request.post('/api/v1/data/import/preview', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: validBundle,
    });
    expect(prevRes.status()).toBe(200);
    const prevData = await prevRes.json();
    expect(prevData.is_valid).toBe(true);
    expect(prevData.checksum_verified).toBe(true);
    expect(prevData.preview_token).toBeDefined();
    previewToken = prevData.preview_token;
  });

  test('T1.11.2: Verify collision counts and warnings are reported during import preview', async ({ request }) => {
    const prevRes = await request.post('/api/v1/data/import/preview', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: validBundle,
    });
    expect(prevRes.status()).toBe(200);
    const prevData = await prevRes.json();
    expect(prevData.collision_counts).toBeDefined();
    expect(Array.isArray(prevData.warnings)).toBe(true);
  });

  test('T1.11.3: Submit commit request with valid preview token; verify successful execution', async ({ request }) => {
    expect(previewToken).toBeDefined();
    const commitRes = await request.post('/api/v1/data/import/commit', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        bundle: validBundle,
        preview_token: previewToken,
        overwrite_existing: false,
      },
    });
    expect(commitRes.status()).toBe(200);
    const commitData = await commitRes.json();
    expect(commitData.status).toBe('COMPLETED');
    expect(commitData.restored_counts).toBeDefined();
  });

  test('T1.11.4: Submit import commit with forged/invalid preview token; assert rejection', async ({ request }) => {
    const badCommitRes = await request.post('/api/v1/data/import/commit', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        bundle: validBundle,
        preview_token: 'forged-token-abc-xyz-12345',
        overwrite_existing: false,
      },
    });
    expect(badCommitRes.status()).toBe(422);
  });

  test('T1.11.5: Navigate to Portability view in UI; verify export and import controls render', async ({ page }) => {
    await page.goto('/workbench', { waitUntil: 'domcontentloaded' });
    const portNavBtn = page.locator('#nav-portability-btn');
    await portNavBtn.click();

    const mainContent = page.locator('#main-content');
    await expect(mainContent).toContainText(/Export|Import|Backup/i);
  });
});

test.describe('Tier 1: Feature 13 - Local-First Request Guard (CSRF)', () => {
  test('T1.13.1: Send mutating POST with valid Origin http://127.0.0.1:8765; assert permitted', async ({ request }) => {
    const res = await request.post('/api/v1/system/worker/pause', {
      headers: {
        ...LOOPBACK_AUTH_HEADERS,
        'Origin': 'http://127.0.0.1:8765',
        'Host': '127.0.0.1:8765',
      },
    });
    expect(res.status()).toBe(503);
    expect(await res.json()).toEqual({ detail: 'WORKER_UNAVAILABLE' });
  });

  test('T1.13.2: Send mutating POST with valid Origin http://localhost:8765; assert permitted', async ({ request }) => {
    const res = await request.post('/api/v1/system/worker/resume', {
      headers: {
        ...LOOPBACK_AUTH_HEADERS,
        'Origin': 'http://localhost:8765',
        'Host': 'localhost:8765',
      },
    });
    expect(res.status()).toBe(503);
    expect(await res.json()).toEqual({ detail: 'WORKER_UNAVAILABLE' });
  });

  test('T1.13.3: Send mutating POST with external untrusted Origin; assert 403 Forbidden', async ({ request }) => {
    const res = await request.post('/api/v1/system/worker/pause', {
      headers: {
        ...LOOPBACK_AUTH_HEADERS,
        'Origin': 'https://evil-attacker-site.com',
        'Host': '127.0.0.1:8765',
      },
    });
    expect(res.status()).toBe(403);
    const body = await res.json();
    expect(body.detail).toBe('LOCAL_LOOPBACK_REQUIRED');
  });

  test('T1.13.4: Send mutating POST with null Origin; assert 403 Forbidden', async ({ request }) => {
    const res = await request.post('/api/v1/system/worker/pause', {
      headers: {
        ...LOOPBACK_AUTH_HEADERS,
        'Origin': 'null',
        'Host': '127.0.0.1:8765',
      },
    });
    expect(res.status()).toBe(403);
  });

  test('T1.13.5: Send read-only GET with loopback origin; assert permitted', async ({ request }) => {
    const res = await request.get('/health', {
      headers: {
        ...LOOPBACK_AUTH_HEADERS,
        'Origin': 'http://127.0.0.1:8765',
      },
    });
    expect(res.status()).toBe(200);
  });
});

test.describe('Tier 1: Feature 14 - Response Security Headers', () => {
  test('T1.14.1: Inspect response headers on root /; verify Cross-Origin-Resource-Policy', async ({ request }) => {
    const res = await request.get('/', { headers: LOOPBACK_AUTH_HEADERS });
    const headers = res.headers();
    expect(headers['cross-origin-resource-policy']).toBe('same-origin');
  });

  test('T1.14.2: Verify Cross-Origin-Opener-Policy is set to same-origin', async ({ request }) => {
    const res = await request.get('/', { headers: LOOPBACK_AUTH_HEADERS });
    const headers = res.headers();
    expect(headers['cross-origin-opener-policy']).toBe('same-origin');
  });

  test('T1.14.3: Verify X-Content-Type-Options is set to nosniff', async ({ request }) => {
    const res = await request.get('/health', { headers: LOOPBACK_AUTH_HEADERS });
    const headers = res.headers();
    expect(headers['x-content-type-options']).toBe('nosniff');
  });

  test('T1.14.4: Verify X-Frame-Options is set to DENY', async ({ request }) => {
    const res = await request.get('/health', { headers: LOOPBACK_AUTH_HEADERS });
    const headers = res.headers();
    expect(headers['x-frame-options']).toBe('DENY');
  });

  test('T1.14.5: Verify security headers attached across API endpoints', async ({ request }) => {
    const res = await request.get('/api/v1/system/status', { headers: LOOPBACK_AUTH_HEADERS });
    const headers = res.headers();
    expect(headers['x-content-type-options']).toBe('nosniff');
    expect(headers['x-frame-options']).toBe('DENY');
  });
});

test.describe('Tier 1: Feature 15 - Vite Dev Proxy Allowlist', () => {
  test('T1.15.1: Test dev proxy rewrites origin for allowed localhost:5173', () => {
    const headers: Record<string, string> = { origin: 'http://localhost:5173' };
    const modified: Record<string, string> = {};
    const result = validateAndRewriteDevProxyHeaders(
      headers,
      (k, v) => { modified[k] = v; },
      'http://127.0.0.1:8765'
    );
    expect(result.originRewritten).toBe(true);
    expect(modified['origin']).toBe('http://127.0.0.1:8765');
  });

  test('T1.15.2: Test dev proxy rewrites origin for allowed 127.0.0.1:5173', () => {
    const headers: Record<string, string> = { origin: 'http://127.0.0.1:5173' };
    const modified: Record<string, string> = {};
    const result = validateAndRewriteDevProxyHeaders(
      headers,
      (k, v) => { modified[k] = v; },
      'http://127.0.0.1:8765'
    );
    expect(result.originRewritten).toBe(true);
    expect(modified['origin']).toBe('http://127.0.0.1:8765');
  });

  test('T1.15.3: Test dev proxy rejects untrusted external origin without rewrite', () => {
    const headers: Record<string, string> = { origin: 'http://malicious-site.com' };
    const modified: Record<string, string> = {};
    const result = validateAndRewriteDevProxyHeaders(
      headers,
      (k, v) => { modified[k] = v; },
      'http://127.0.0.1:8765'
    );
    expect(result.originRewritten).toBe(false);
    expect(modified['origin']).toBeUndefined();
  });

  test('T1.15.4: Test dev proxy rewrites referer for allowed dev port', () => {
    const headers: Record<string, string> = { referer: 'http://localhost:5173/workbench' };
    const modified: Record<string, string> = {};
    const result = validateAndRewriteDevProxyHeaders(
      headers,
      (k, v) => { modified[k] = v; },
      'http://127.0.0.1:8765'
    );
    expect(result.refererRewritten).toBe(true);
    expect(modified['referer']).toBe('http://127.0.0.1:8765/');
  });

  test('T1.15.5: Test dev proxy ignores invalid or untrusted referer URL', () => {
    const headers: Record<string, string> = { referer: 'http://evil.com/phishing' };
    const modified: Record<string, string> = {};
    const result = validateAndRewriteDevProxyHeaders(
      headers,
      (k, v) => { modified[k] = v; },
      'http://127.0.0.1:8765'
    );
    expect(result.refererRewritten).toBe(false);
    expect(modified['referer']).toBeUndefined();
  });
});
