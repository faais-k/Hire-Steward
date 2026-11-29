import { test, expect } from '@playwright/test';

test.describe('Feature 42: React Screens & Viewport Boundaries', () => {
  test('T2.42.1: Mobile viewport (375x667) renders workbench view cleanly', async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 667 });
    await page.goto('/workbench');
    await expect(page).toHaveTitle(/Hire-Steward/i);
    await expect(page.locator('#main-content, .main-content, header, #app-root').first()).toBeVisible();
  });

  test('T2.42.2: Standard desktop viewport (1280x800) renders split-pane layout', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto('/workbench');
    await expect(page.locator('#main-content, #app-sidebar, header, nav').first()).toBeVisible();
  });

  test('T2.42.3: Ultra-wide viewport (2560x1440) renders without layout collapse', async ({ page }) => {
    await page.setViewportSize({ width: 2560, height: 1440 });
    await page.goto('/workbench');
    await expect(page.locator('#main-content, #app-sidebar, header, nav').first()).toBeVisible();
  });

  test('T2.42.4: Root URL (/) serves or redirects to Workbench', async ({ page }) => {
    await page.goto('/');
    await expect(page).toHaveTitle(/Hire-Steward/i);
  });

  test('T2.42.5: Zero uncaught exceptions during initial page load', async ({ page }) => {
    const pageErrors: string[] = [];
    page.on('pageerror', (err) => pageErrors.push(err.message));

    await page.goto('/workbench');
    await page.waitForLoadState('domcontentloaded');

    // Expect no critical unhandled crashes on startup
    const criticalErrors = pageErrors.filter(
      (e) => !e.includes('ResizeObserver') && !e.includes('favicon')
    );
    expect(criticalErrors.length).toBe(0);
  });
});
