import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Feature 35: Reusable Answer Bank & Consent Boundaries', () => {
  test('T2.35.1: Create answer item with empty question rejected with 422', async ({ request }) => {
    const res = await request.post('/api/v1/answers', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        question: '',
        answer: 'Valid answer text for testing.',
      },
    });
    expect(res.status()).toBe(422);
  });

  test('T2.35.2: Create answer item with empty answer text rejected with 422', async ({ request }) => {
    const res = await request.post('/api/v1/answers', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        question: 'Why do you want to work at Hire-Steward?',
        answer: '',
      },
    });
    expect(res.status()).toBe(422);
  });

  test('T2.35.3: Long question and answer text (2,000 characters) persists and retrieves cleanly', async ({ request }) => {
    const longQ = 'Describe your comprehensive engineering philosophy: ' + 'detailed philosophy '.repeat(100);
    const longA = 'My philosophy is grounded in test-driven development, deterministic architecture, and local privacy: ' + 'clean code '.repeat(100);

    const createRes = await request.post('/api/v1/answers', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        question: longQ,
        answer: longA,
        category: 'behavioral',
        reuse_consent: true,
      },
    });
    expect(createRes.status()).toBe(201);
    const item = await createRes.json();
    expect(item.id).toBeDefined();

    const getRes = await request.get(`/api/v1/answers/${item.id}`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(getRes.status()).toBe(200);
    const fetched = await getRes.json();
    expect(fetched.question).toBe(longQ);
  });

  test('T2.35.4: New answer defaults to reuse_consent=false (opt-in consent model)', async ({ request }) => {
    const res = await request.post('/api/v1/answers', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        question: `What are your salary expectations? ${Date.now()}`,
        answer: 'Market competitive for Staff AI Systems Engineer.',
      },
    });
    expect(res.status()).toBe(201);
    const item = await res.json();
    expect(item.reuse_consent).toBe(false);
  });

  test('T2.35.5: Revoke consent or mark answer revoked via patch endpoint', async ({ request }) => {
    const createRes = await request.post('/api/v1/answers', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        question: `Consent test question ${Date.now()}`,
        answer: 'Initial consented response.',
        reuse_consent: true,
      },
    });
    expect(createRes.status()).toBe(201);
    const item = await createRes.json();
    expect(item.reuse_consent).toBe(true);

    // Revoke consent
    const patchRes = await request.patch(`/api/v1/answers/${item.id}`, {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        reuse_consent: false,
        is_revoked: true,
      },
    });
    expect(patchRes.status()).toBe(200);
    const patched = await patchRes.json();
    expect(patched.reuse_consent).toBe(false);
    expect(patched.is_revoked).toBe(true);
  });
});
