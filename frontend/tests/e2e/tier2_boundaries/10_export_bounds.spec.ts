import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Feature 10: Safe Data Portability (Export) Boundaries', () => {
  test('T2.10.1: Export endpoint produces bundle conforming to hire-steward-export-v1', async ({ request }) => {
    const res = await request.get('/api/v1/data/export', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const bundle = await res.json();
    expect(bundle.manifest).toBeDefined();
    expect(bundle.manifest.format_version).toBe('hire-steward-export-v1');
    expect(bundle.manifest.product).toBe('hire-steward');
  });

  test('T2.10.2: Export manifest contains valid SHA-256 checksum', async ({ request }) => {
    const res = await request.get('/api/v1/data/export', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const bundle = await res.json();
    const manifest = bundle.manifest;
    expect(manifest.checksum_sha256).toBeDefined();
    expect(manifest.checksum_sha256).toMatch(/^[a-f0-9]{64}$/);
    expect(manifest.record_counts).toBeDefined();
  });

  test('T2.10.3: Export bundle strictly excludes sensitive credentials and passwords', async ({ request }) => {
    const res = await request.get('/api/v1/data/export', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const rawText = await res.text();
    // Verify no secret patterns are serialized in export
    expect(rawText).not.toContain('local_dev_only');
    expect(rawText).not.toContain('POSTGRES_PASSWORD');
    expect(rawText).not.toContain('sk-ant-');
    expect(rawText).not.toContain('sk-proj-');
  });

  test('T2.10.4: Binary document blobs in export are serialized as Base64 strings', async ({ request }) => {
    const res = await request.get('/api/v1/data/export', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const bundle = await res.json();
    const blobs = bundle.candidate_document_blobs || [];
    for (const b of blobs) {
      if (b.content_base64) {
        expect(b.content_base64).toMatch(/^[A-Za-z0-9+/=]+$/);
      }
    }
  });

  test('T2.10.5: Full export triggered via POST method also succeeds', async ({ request }) => {
    const res = await request.post('/api/v1/data/export', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const bundle = await res.json();
    expect(bundle.manifest).toBeDefined();
    expect(bundle.manifest.format_version).toBe('hire-steward-export-v1');
  });
});
