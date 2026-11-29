import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Tier 4: Journey 02 - Full Data Portability Round-Trip (Export, Preview, Commit & Integrity)', () => {
  let exportBundle: any = null;
  let previewToken = '';

  test.beforeAll(async ({ request }) => {
    const res = await request.post('/api/v1/data/export', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    exportBundle = await res.json();
  });

  test('1. Export complete workspace backup bundle with validated manifest and zero secrets', async ({
    request,
  }) => {
    const res = await request.post('/api/v1/data/export', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const bundle = await res.json();

    // Verify bundle structure and manifest
    expect(bundle.manifest).toBeDefined();
    expect(bundle.manifest.format_version).toBe('hire-steward-export-v1');
    expect(bundle.manifest.checksum_sha256).toBeDefined();
    expect(typeof bundle.manifest.checksum_sha256).toBe('string');
    expect(bundle.manifest.checksum_sha256.length).toBe(64);

    // Verify entities are represented in export bundle
    expect(bundle.candidate_profile).toBeDefined();
    expect(bundle.candidate_facts).toBeDefined();
    expect(Array.isArray(bundle.candidate_facts)).toBe(true);

    // Security invariant: Zero secrets, API keys, or credentials in exported bundle
    const rawExport = JSON.stringify(bundle);
    expect(rawExport).not.toContain('sk-');
    expect(rawExport).not.toContain('gsk_');
    expect(rawExport).not.toContain('AIzaSy');
    expect(rawExport).not.toContain('local_dev_only');
  });

  test('2. Dry-run preview validates bundle checksum and issues cryptographic preview token', async ({
    request,
  }) => {
    expect(exportBundle).toBeDefined();

    const previewRes = await request.post('/api/v1/data/import/preview', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: exportBundle,
    });
    expect(previewRes.status()).toBe(200);
    const preview = await previewRes.json();

    expect(preview.is_valid).toBe(true);
    expect(preview.checksum_verified).toBe(true);
    expect(preview.preview_token).toBeDefined();
    expect(typeof preview.preview_token).toBe('string');
    expect(preview.preview_token.length).toBeGreaterThan(16);
    previewToken = preview.preview_token;

    // Verify new entity counts and collision counts
    expect(preview.new_counts).toBeDefined();
    expect(preview.collision_counts).toBeDefined();
  });

  test('3. Tamper detection rejects modified bundle with checksum mismatch before commit', async ({
    request,
  }) => {
    expect(exportBundle).toBeDefined();

    // Create tampered copy of export bundle
    const tamperedBundle = JSON.parse(JSON.stringify(exportBundle));
    if (!tamperedBundle.candidate_facts) {
      tamperedBundle.candidate_facts = [];
    }
    // Tamper with facts without recomputing manifest checksum
    tamperedBundle.candidate_facts.push({
      id: 'tampered-fact-id-999',
      fact_type: 'SKILL',
      value_json: { name: 'Fabricated Quantum Skill' },
    });

    // 1. Dry-run preview reports invalid bundle and checksum failure
    const tamperedPreviewRes = await request.post('/api/v1/data/import/preview', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: tamperedBundle,
    });
    expect(tamperedPreviewRes.status()).toBe(200);
    const previewData = await tamperedPreviewRes.json();
    expect(previewData.is_valid).toBe(false);
    expect(previewData.checksum_verified).toBe(false);
    expect(previewData.warnings.some((w: string) => w.includes('checksum'))).toBe(true);

    // 2. Commit attempt with tampered bundle fails closed with 422 CHECKSUM_MISMATCH
    const tamperedCommitRes = await request.post('/api/v1/data/import/commit', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        bundle: tamperedBundle,
        preview_token: previewData.preview_token,
        overwrite_existing: true,
      },
    });
    expect(tamperedCommitRes.status()).toBe(422);
    const err = await tamperedCommitRes.json();
    expect(err.detail).toContain('IMPORT_VALIDATION_FAILED');
    expect(err.detail).toContain('checksum');
  });

  test('4. Atomic commit import successfully restores database entities', async ({
    request,
  }) => {
    expect(exportBundle).toBeDefined();
    expect(previewToken).toBeDefined();

    const commitRes = await request.post('/api/v1/data/import/commit', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        bundle: exportBundle,
        preview_token: previewToken,
        overwrite_existing: true,
      },
    });
    if (commitRes.status() !== 200) {
      console.error('COMMIT FAILED:', await commitRes.text());
    }
    expect(commitRes.status()).toBe(200);
    const commitBody = await commitRes.json();

    expect(commitBody.status).toBe('COMPLETED');
    expect(commitBody.restored_counts).toBeDefined();
  });

  test('5. Verify post-migration database integrity across core candidate entities', async ({
    request,
  }) => {
    // 1. Verify candidate profile exists
    const profileRes = await request.get('/api/v1/profile', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(profileRes.status()).toBe(200);
    const profile = await profileRes.json();
    expect(profile.id).toBeDefined();

    // 2. Verify candidate facts list is intact
    const factsRes = await request.get('/api/v1/facts', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(factsRes.status()).toBe(200);
    const facts = await factsRes.json();
    expect(Array.isArray(facts)).toBe(true);

    // 3. Verify user policy settings
    const policyRes = await request.get('/api/v1/settings/policies', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(policyRes.status()).toBe(200);
    const policy = await policyRes.json();
    expect(policy.minimum_compensation).toBeDefined();
  });

  test('6. Browser UI verification: Portability view triggers export and presents bundle', async ({
    page,
  }) => {
    await page.goto('/workbench');
    await expect(page).toHaveTitle(/Hire-Steward/i);

    // Open Portability view
    const portNavBtn = page.locator('#nav-portability-btn');
    await expect(portNavBtn).toBeVisible();
    await portNavBtn.click();

    // Verify Portability view elements
    const portView = page.locator('#portability-view');
    await expect(portView).toBeVisible();
    await expect(page.locator('text=Data Export & Backup')).toBeVisible();

    const exportBtn = page.locator('#portability-view button:has-text("Export Complete Backup")');
    await expect(exportBtn).toBeVisible();
    await exportBtn.click();

    // Verify exported JSON appears in textarea
    await expect(page.locator('#portability-view textarea').first()).toBeVisible();
  });
});
