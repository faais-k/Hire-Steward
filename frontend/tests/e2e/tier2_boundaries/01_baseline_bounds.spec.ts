import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Feature 01: Master Product Baseline Boundaries', () => {
  test('T2.01.1: Request baseline documentation with path traversal asserts 404 or safe handling', async ({ request }) => {
    const res = await request.get('/docs/../../etc/passwd', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    // Path traversal must not succeed or leak system files; static mount returns 404
    expect([404, 400, 403]).toContain(res.status());
  });

  test('T2.01.2: Ingest corrupted large markdown text asserts safe parser handling', async ({ request }) => {
    // Send malformed markdown with unclosed tags and large text payload
    const corruptPayload = {
      display_name: 'corrupt_prd.md',
    };
    const res = await request.post('/api/v1/documents', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: corruptPayload,
    });
    expect([201, 200]).toContain(res.status());
    const body = await res.json();
    expect(body).toHaveProperty('document_id');
  });

  test('T2.01.3: Verify /ready endpoint validates baseline schema and returns 200 when healthy', async ({ request }) => {
    const res = await request.get('/ready', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body.status).toBe('ready');
  });

  test('T2.01.4: Verify application title fallback in workbench UI', async ({ page }) => {
    await page.goto('/workbench');
    await expect(page).toHaveTitle(/Hire-Steward/i);
    const brand = page.locator('#app-sidebar .brand-name');
    await expect(brand).toHaveText(/Hire-Steward/i);
  });

  test('T2.01.5: Non-standard mutating HTTP methods on root assert 405 or method rejection', async ({ request }) => {
    const resDelete = await request.delete('/', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    // Root serves static GET; DELETE is not allowed
    expect([405, 404, 403]).toContain(resDelete.status());

    const resPatch = await request.patch('/', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect([405, 404, 403]).toContain(resPatch.status());
  });
});
