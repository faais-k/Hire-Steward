import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Feature 43: Interview Simulator & Rubrics Boundaries', () => {
  test('T2.43.1: Answer question with empty question text rejected with 422', async ({ request }) => {
    const res = await request.post('/api/v1/ai/answer-question', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        question: 'a', // Below min_length: 3
      },
    });
    expect(res.status()).toBe(422);
  });

  test('T2.43.2: Answer behavioral interview question with STAR category hint', async ({ request }) => {
    const res = await request.post('/api/v1/ai/answer-question', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        question: 'Tell me about a challenging distributed systems debugging incident you resolved.',
        category: 'behavioral',
      },
    });
    expect([200, 422]).toContain(res.status());
    if (res.status() === 200) {
      const body = await res.json();
      expect(body.answer).toBeDefined();
    }
  });

  test('T2.43.3: Add interview question and high-scoring response to Answer Bank', async ({ request }) => {
    const runId = `${Date.now()}`;
    const res = await request.post('/api/v1/answers', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        question: `How do you handle model hallucinations in production RAG systems? ${runId}`,
        answer: 'We enforce strict grounding via candidate facts with document byte-span citations, verify evidence bounds, and fall back to local models.',
        category: 'technical',
        reuse_consent: true,
      },
    });
    expect(res.status()).toBe(201);
    const item = await res.json();
    expect(item.id).toBeDefined();
    expect(item.category).toBe('technical');
  });

  test('T2.43.4: Query saved answers filtered by technical category', async ({ request }) => {
    const res = await request.get('/api/v1/answers?category=technical', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(Array.isArray(body)).toBe(true);
  });

  test('T2.43.5: Answer question endpoint requires loopback same-origin protection', async ({ request }) => {
    const res = await request.post('/api/v1/ai/answer-question', {
      headers: {
        Origin: 'https://malicious-external-site.com',
      },
      data: {
        question: 'What is your background?',
      },
    });
    expect(res.status()).toBe(403);
  });
});
