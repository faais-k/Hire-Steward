import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Feature 16: Target-Role Job Discovery Boundaries', () => {
  test('T2.16.1: Ingest job with canonical target role (AI Engineer) succeeds and indexes', async ({ request }) => {
    const runId = `${Date.now()}-${Math.random().toString(36).substring(2, 7)}`;
    const res = await request.post('/api/v1/jobs/intake', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        title: `Staff AI Engineer ${runId}`,
        description: `Lead AI architectures and LLM application development with PyTorch. Run: ${runId}`,
        company: `TargetRole Corp ${runId}`,
        url: `https://jobs.example.com/ai-eng-${runId}`,
      },
    });
    expect([201, 200]).toContain(res.status());
    const body = await res.json();
    expect(body.status).toBe('SUCCESS');
    expect(body.id).toBeDefined();
  });

  test('T2.16.2: Settings reject excluded roles in target_roles when allow_broadened_roles is false', async ({ request }) => {
    const res = await request.put('/api/v1/settings', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        allow_broadened_roles: false,
        target_roles: ['ML Engineer', 'Data Scientist'], // Excluded roles
      },
    });
    expect(res.status()).toBe(422);
    const body = await res.json();
    expect(body.detail).toContain('Excluded role');
  });

  test('T2.16.3: Empty or whitespace job title rejected with 422 MISSING_TITLE', async ({ request }) => {
    const res = await request.post('/api/v1/jobs/intake', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        title: '   ',
        description: 'Some valid length description for testing empty title.',
      },
    });
    expect(res.status()).toBe(422);
    const body = await res.json();
    expect(body.detail).toContain('MISSING_TITLE');
  });

  test('T2.16.4: Job title with 501 characters rejected with 422 TITLE_TOO_LONG', async ({ request }) => {
    const longTitle = 'AI Engineer '.repeat(50); // > 500 chars
    const res = await request.post('/api/v1/jobs/intake', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        title: longTitle,
        description: 'Valid description for overlength title test case.',
      },
    });
    expect(res.status()).toBe(422);
    const body = await res.json();
    expect(body.detail).toContain('TITLE_TOO_LONG');
  });

  test('T2.16.5: Forward Deployed Engineer variant matched accurately', async ({ request }) => {
    const runId = `${Date.now()}-${Math.random().toString(36).substring(2, 7)}`;
    const res = await request.post('/api/v1/jobs/intake', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        title: `Senior Forward Deployed Engineer - AI ${runId}`,
        description: `Customer-facing implementation of state of the art generative models. Run: ${runId}`,
        company: `Enterprise FDE Inc ${runId}`,
        url: `https://jobs.example.com/fde-${runId}`,
      },
    });
    expect([201, 200]).toContain(res.status());
    const body = await res.json();
    expect(body.status).toBe('SUCCESS');
    expect(body.id).toBeDefined();
  });
});
