import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

// Deterministic SHA-256 of empty JSON object "{}" without manifest
const EMPTY_BUNDLE_CHECKSUM = '44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a';

function makeValidMinimalBundle() {
  return {
    manifest: {
      format_version: 'hire-steward-export-v1',
      product: 'hire-steward',
      exported_at: new Date().toISOString(),
      checksum_sha256: EMPTY_BUNDLE_CHECKSUM,
      record_counts: {},
    },
  };
}

test.describe('Feature 11: Safe Data Portability (Import) Boundaries', () => {
  test('T2.11.1: Submit corrupted JSON payload to /preview asserts 422 validation error', async ({ request }) => {
    const res = await request.post('/api/v1/data/import/preview', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        invalid_root_key: 'not_a_bundle',
      },
    });
    expect([422, 400]).toContain(res.status());
    const body = await res.json();
    expect(body.detail).toBeDefined();
  });

  test('T2.11.2: Submit export bundle with unsupported future version asserts 422', async ({ request }) => {
    const futureBundle = {
      manifest: {
        format_version: 'hire-steward-export-v999.0',
        product: 'hire-steward',
        checksum_sha256: '0'.repeat(64),
        record_counts: {},
      },
    };
    const res = await request.post('/api/v1/data/import/preview', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: futureBundle,
    });
    expect(res.status()).toBe(422);
    const body = await res.json();
    expect(body.detail).toContain('VALIDATION_ERROR');
  });

  test('T2.11.3: Submit commit import with forged preview token asserts 422 IMPORT_ERROR', async ({ request }) => {
    const bundle = makeValidMinimalBundle();

    const commitRes = await request.post('/api/v1/data/import/commit', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        bundle,
        preview_token: 'forged_fake_token_12345',
        overwrite_existing: false,
      },
    });
    expect(commitRes.status()).toBe(422);
    const body = await commitRes.json();
    expect(body.detail).toContain('IMPORT_ERROR');
  });

  test('T2.11.4: Preview import of valid bundle returns preview token and collision report', async ({ request }) => {
    const bundle = makeValidMinimalBundle();

    const previewRes = await request.post('/api/v1/data/import/preview', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: bundle,
    });
    expect(previewRes.status()).toBe(200);
    const preview = await previewRes.json();
    expect(preview.preview_token).toBeDefined();
    expect(preview.is_valid).toBe(true);
    expect(preview.collision_counts).toBeDefined();
  });

  test('T2.11.5: Commit import with missing bundle field returns 422', async ({ request }) => {
    const res = await request.post('/api/v1/data/import/commit', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        preview_token: 'token',
      },
    });
    expect([422, 400]).toContain(res.status());
  });
});
