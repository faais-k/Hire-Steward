import { test, expect } from '@playwright/test';
import { randomUUID } from 'node:crypto';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Feature 30: Hybrid Lexical & Semantic Matching Boundaries', () => {
  test('T2.30.1: Search jobs with empty query string returns valid opportunities list', async ({ request }) => {
    const res = await request.get('/api/v1/jobs?search=', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(Array.isArray(body.items || body)).toBe(true);
  });

  test('T2.30.2: Search jobs with punctuation and stop words handles safely without 500', async ({ request }) => {
    const res = await request.get('/api/v1/jobs', {
      headers: LOOPBACK_AUTH_HEADERS,
      params: { search: 'and the of in !@#$%^&*()' },
    });
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(Array.isArray(body.items || body)).toBe(true);
  });

  test('T2.30.3: Filter jobs by non-existent fit tier returns a validation error', async ({ request }) => {
    const res = await request.get('/api/v1/jobs?tier=NON_EXISTENT_TIER', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(422);
    expect((await res.json()).detail).toContain('INVALID_TIER');
  });

  test('T2.30.4: Search jobs rejects a query over the supported length', async ({ request }) => {
    const res = await request.get('/api/v1/jobs', {
      headers: LOOPBACK_AUTH_HEADERS,
      params: { search: 'engineer '.repeat(120) },
    });
    expect(res.status()).toBe(422);
  });

  test('T2.30.5: Opportunities display ranked search results and the selected posting description', async ({ page, request }) => {
    const uniqueTerm = `queueprobe${randomUUID().replaceAll('-', '')}`;
    const exactTitle = `${uniqueTerm} Latency Engineer`;
    const partialTitle = `${uniqueTerm} Safety Engineer`;
    const partialDescription = 'Maintain worker leases and measure queue latency under load.';
    const requirement = 'Experience testing worker leases';
    for (const [title, description] of [
      [exactTitle, 'Improve task delivery and worker reliability.'],
      [partialTitle, partialDescription],
    ]) {
      const created = await request.post('/api/v1/jobs/intake', {
        headers: LOOPBACK_AUTH_HEADERS,
        data: {
          title,
          description,
          workplace_type: 'remote',
          lists_json: title === partialTitle ? [{ title: 'Required Qualifications', items: [requirement] }] : undefined,
        },
      });
      expect(created.status()).toBe(201);
    }

    await page.goto('/');
    await page.locator('#nav-opportunities-btn').click();
    const query = `${uniqueTerm} latency`;
    const response = page.waitForResponse((res) => {
      const url = new URL(res.url());
      return url.pathname === '/api/v1/jobs' && url.searchParams.get('search') === query;
    });
    await page.getByRole('searchbox', { name: 'Search job opportunities' }).fill(query);
    const items = (await (await response).json()).items;
    expect(items.slice(0, 2).map((item: { title: string }) => item.title)).toEqual([exactTitle, partialTitle]);
    expect(items[1].search_scores).toEqual(expect.objectContaining({
      bm25_score: expect.any(Number), dense_score: expect.any(Number), rrf_score: expect.any(Number),
    }));

    const options = page.getByRole('listbox').getByRole('option');
    await expect(options.nth(0)).toContainText(exactTitle);
    await expect(options.nth(1)).toContainText(partialTitle);
    await options.nth(1).click();
    await page.getByRole('button', { name: 'Requirements & Facts' }).click();
    await expect(page.getByText(requirement, { exact: true })).toBeVisible();
    await page.getByRole('button', { name: 'Full Job Description' }).click();
    await expect(page.getByText(partialDescription)).toBeVisible();
  });
});
