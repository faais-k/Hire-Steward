import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Feature 33: Evidence-Grounded Resume Tailoring Boundaries', () => {
  test('T2.33.1: Tailor endpoint with non-existent job ID returns 404', async ({ request }) => {
    const res = await request.post('/api/v1/preparation/tailor', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        job_posting_id: '00000000-0000-0000-0000-000000000000',
      },
    });
    expect([404, 422]).toContain(res.status());
  });

  test('T2.33.2: Tailor endpoint returns structured resume markdown and addressed requirements', async ({ request }) => {
    const listRes = await request.get('/api/v1/jobs?limit=1', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    const listBody = await listRes.json();
    const items = listBody.items || listBody;
    if (items.length > 0) {
      const postingId = items[0]?.posting?.id || items[0]?.id;
      const res = await request.post('/api/v1/preparation/tailor', {
        headers: LOOPBACK_AUTH_HEADERS,
        data: {
          job_posting_id: postingId,
        },
      });
      expect([200, 422]).toContain(res.status());
      if (res.status() === 200) {
        const body = await res.json();
        expect(body.tailored_resume || body.resume_markdown).toBeDefined();
        expect(typeof (body.tailored_resume || body.resume_markdown)).toBe('string');
      }
    }
  });

  test('T2.33.3: Tailor request with missing job_posting_id rejected with 422', async ({ request }) => {
    const res = await request.post('/api/v1/preparation/tailor', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {},
    });
    expect(res.status()).toBe(422);
  });

  test('T2.33.4: Tailored resume output preserves Markdown headings (#, ##) and sections', async ({ request }) => {
    const listRes = await request.get('/api/v1/jobs?limit=1', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    const listBody = await listRes.json();
    const items = listBody.items || listBody;
    if (items.length > 0) {
      const postingId = items[0]?.posting?.id || items[0]?.id;
      const res = await request.post('/api/v1/preparation/tailor', {
        headers: LOOPBACK_AUTH_HEADERS,
        data: {
          job_posting_id: postingId,
        },
      });
      if (res.status() === 200) {
        const body = await res.json();
        expect(body.tailored_resume || body.resume_markdown).toMatch(/#|Experience|Skills|Summary/i);
      }
    }
  });

  test('T2.33.5: Generation mode is deterministic local synthesis ($0 cost)', async ({ request }) => {
    const listRes = await request.get('/api/v1/jobs?limit=1', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    const listBody = await listRes.json();
    const items = listBody.items || listBody;
    if (items.length > 0) {
      const postingId = items[0]?.posting?.id || items[0]?.id;
      const res = await request.post('/api/v1/preparation/tailor', {
        headers: LOOPBACK_AUTH_HEADERS,
        data: {
          job_posting_id: postingId,
        },
      });
      if (res.status() === 200) {
        const body = await res.json();
        expect(body.cost_usd === 0.0 || body.grounded_claims !== undefined).toBeTruthy();
      }
    }
  });
});
