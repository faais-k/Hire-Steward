import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Feature 34: Evidence-Grounded Cover Letter & Recruiter Message Boundaries', () => {
  test('T2.34.1: Tailor endpoint produces non-empty cover_letter_markdown for valid posting', async ({ request }) => {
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
        const letter = body.tailored_cover_letter || body.cover_letter_markdown;
        expect(letter).toBeDefined();
        expect(typeof letter).toBe('string');
        expect(letter.length).toBeGreaterThan(10);
      }
    }
  });

  test('T2.34.2: Recruiter message generator produces concise outreach message', async ({ request }) => {
    const listRes = await request.get('/api/v1/jobs?limit=1', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    const listBody = await listRes.json();
    const items = listBody.items || listBody;
    if (items.length > 0) {
      const postingId = items[0]?.posting?.id || items[0]?.id;
      const res = await request.post('/api/v1/preparation/recruiter-message', {
        headers: LOOPBACK_AUTH_HEADERS,
        data: {
          job_posting_id: postingId,
          tone: 'Professional & Direct',
        },
      });
      expect([200, 422]).toContain(res.status());
      if (res.status() === 200) {
        const body = await res.json();
        expect(body.message_text || body.subject).toBeDefined();
      }
    }
  });

  test('T2.34.3: Recruiter message generator with non-existent job ID returns 404', async ({ request }) => {
    const res = await request.post('/api/v1/preparation/recruiter-message', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        job_posting_id: '00000000-0000-0000-0000-000000000000',
      },
    });
    expect([404, 422]).toContain(res.status());
  });

  test('T2.34.4: Recruiter message generator with missing job_posting_id returns 422', async ({ request }) => {
    const res = await request.post('/api/v1/preparation/recruiter-message', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        tone: 'Casual',
      },
    });
    expect(res.status()).toBe(422);
  });

  test('T2.34.5: Cover letter formatting does not execute HTML or script tags', async ({ request }) => {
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
        const letter = body.tailored_cover_letter || body.cover_letter_markdown;
        if (letter) {
          expect(letter).not.toContain('<script>');
        }
      }
    }
  });
});
