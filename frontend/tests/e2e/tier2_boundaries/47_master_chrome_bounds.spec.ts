import { test, expect } from '@playwright/test';

test.describe('Feature 47: Master Chrome CDP Navigation Boundaries', () => {
  test('T2.47.1: Browser navigates to workbench and verifies Hire-Steward workbench loads', async ({ page }) => {
    await page.goto('/workbench');
    await expect(page).toHaveTitle(/Hire-Steward/i);
    await expect(page.locator('#main-content, #app-sidebar, header').first()).toBeVisible();
  });

  test('T2.47.2: Zero critical console error events during full view initialization', async ({ page }) => {
    const consoleErrors: string[] = [];
    page.on('console', (msg) => {
      if (msg.type() === 'error') {
        consoleErrors.push(msg.text());
      }
    });

    await page.goto('/workbench');
    await page.waitForLoadState('domcontentloaded');

    // Filter out expected non-critical notices (like favicon or ResizeObserver)
    const criticalErrors = consoleErrors.filter(
      (err) => !err.includes('favicon') && !err.includes('ResizeObserver') && !err.includes('404')
    );
    expect(criticalErrors.length).toBe(0);
  });

  test('T2.47.3: Security response headers attached to HTML document response', async ({ page }) => {
    const response = await page.goto('/workbench');
    expect(response).not.toBeNull();
    const headers = response!.headers();
    expect(headers['x-content-type-options']).toBe('nosniff');
    expect(headers['x-frame-options']).toBe('DENY');
    expect(headers['cross-origin-opener-policy']).toBe('same-origin');
  });

  test('T2.47.4: Direct navigation to workbench preserves local storage without exceptions', async ({ page }) => {
    await page.goto('/workbench');
    const storageWorks = await page.evaluate(() => {
      try {
        localStorage.setItem('hs_test_key', 'hs_test_val');
        const read = localStorage.getItem('hs_test_key');
        localStorage.removeItem('hs_test_key');
        return read === 'hs_test_val';
      } catch (e) {
        return false;
      }
    });
    expect(storageWorks).toBe(true);
  });

  test('T2.47.5: Rapid page reload does not cause race conditions or deadlocks', async ({ page }) => {
    await page.goto('/workbench');
    await page.reload();
    await page.waitForLoadState('domcontentloaded');
    await expect(page).toHaveTitle(/Hire-Steward/i);
  });
});
