import { randomUUID } from 'node:crypto';
import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Feature 19: Source Registry & Terms Freshness Boundaries', () => {
  test('T2.19.1: Query source registry returns 200 with structured source catalog', async ({ request }) => {
    const res = await request.get('/api/v1/sources', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const sources = await res.json();
    expect(Array.isArray(sources)).toBe(true);
    expect(sources.length).toBeGreaterThanOrEqual(5);
  });

  test('T2.19.2: Patching non-existent source returns 404 or safe error', async ({ request }) => {
    const res = await request.patch('/api/v1/sources/non-existent-source-12345', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: { is_enabled: false },
    });
    expect([404, 422, 405]).toContain(res.status());
  });

  test('T2.19.3: Terms review reference and status fields are present in source objects', async ({ request }) => {
    const res = await request.get('/api/v1/sources', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const sources = await res.json();
    for (const s of sources) {
      expect(s).toHaveProperty('capability_status');
      expect(s).toHaveProperty('terms_reviewed_at');
      expect(s).toHaveProperty('terms_review_reference');
    }
  });

  test('T2.19.4: Capability status values conform to valid defined states', async ({ request }) => {
    const validStates = new Set(['NEEDS_REVIEW', 'MANUAL_ONLY', 'VERIFIED_READ_ONLY', 'DISABLED', 'ACTIVE']);
    const res = await request.get('/api/v1/sources', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const sources = await res.json();
    for (const s of sources) {
      expect(validStates.has(s.capability_status)).toBe(true);
    }
  });

  test('T2.19.5: Source list renders cleanly in Sources workbench view', async ({ page }) => {
    await page.goto('/workbench');
    const sourcesNav = page.locator('#nav-sources-btn');
    if (await sourcesNav.isVisible()) {
      await sourcesNav.click();
      await expect(page.locator('.view-wrapper:visible').first()).toBeVisible();
    }
  });

  test('Sources and Preparation explain permissions and unverified manual references', async ({ page, request }) => {
    const created = await request.post('/api/v1/jobs/intake', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        title: 'Backend Engineer', company: 'Stage 1 fixture',
        description: 'Build FastAPI and PostgreSQL services for internal synthetic workflows.',
        url: `https://jobs.lever.co/synthetic-board/${randomUUID()}`,
      },
    });
    expect(created.status()).toBe(201);
    const { id: postingId } = await created.json();
    expect(postingId).toBeTruthy();

    await page.goto('/workbench');
    await page.locator('#nav-sources-btn').click();
    await expect(page.getByText('Public posting discovery', { exact: true }).first()).toBeVisible();
    await expect(page.getByText('Requires an employer credential and separate approval for the exact posting.')).toBeVisible();

    await page.locator('#nav-preparation-btn').click();
    await page.locator('#prep-job-select').selectOption(postingId);
    await page.getByRole('button', { name: 'Show source and channel details' }).click();
    await expect(page.getByText('Possible duplicate — review the original posting.')).toBeVisible();
    const details = page.getByRole('region', { name: 'Source and channel details' });
    await expect(details.getByText('The candidate completes the application.')).toBeVisible();
  });
});
