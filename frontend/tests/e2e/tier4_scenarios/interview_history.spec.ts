import { expect, test } from '@playwright/test';

test('evaluated interview answer is available in practice history after reload', async ({ page }) => {
  const answer = 'I use durable task records, bounded retries, and an expiring lease.';
  await page.goto('/workbench');
  await page.getByRole('button', { name: 'Interview Prep' }).click();
  await page.locator('#interview-answer-textarea').fill(answer);
  await page.getByRole('button', { name: /evaluate answer/i }).click();
  await expect(page.getByRole('heading', { name: /practice session history/i })).toBeVisible();
  await page.reload();
  await page.getByRole('button', { name: 'Interview Prep' }).click();
  const row = page.locator('#interview-history-table tbody tr').filter({ hasText: answer }).first();
  await row.locator('summary').click();
  await expect(row.getByText(answer, { exact: true })).toBeVisible();
  await expect(row.getByText(/\d+\/100/)).toBeVisible();
});
