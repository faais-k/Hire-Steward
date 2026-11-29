import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from './helpers/auth_headers';

test.describe('E2E Infrastructure Smoke Tests', () => {
  test('backend /health endpoint returns 200 with status ok', async ({ request }) => {
    const response = await request.get('/health', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(response.status()).toBe(200);
    const body = await response.json();
    expect(body).toEqual({ status: 'ok' });
  });

  test('backend /ready endpoint returns 200 with status ready', async ({ request }) => {
    const response = await request.get('/ready', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(response.status()).toBe(200);
    const body = await response.json();
    expect(body).toEqual({ status: 'ready' });
  });

  test('navigation to /workbench loads page, title contains Hire-Steward, and sidebar renders', async ({ page }) => {
    await page.goto('/workbench');
    await expect(page).toHaveTitle(/Hire-Steward/i);

    const sidebar = page.locator('#app-sidebar');
    await expect(sidebar).toBeVisible();

    const brandName = page.locator('#app-sidebar .brand-name');
    await expect(brandName).toBeVisible();
    await expect(brandName).toHaveText('Hire-Steward');

    const overviewBtn = page.locator('#nav-overview-btn');
    await expect(overviewBtn).toBeVisible();
    await expect(page.getByRole('button', { name: 'Load Demo Fixtures' })).toBeVisible();
  });
});
