import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Feature 17: User Manual Job Intake Boundaries', () => {
  test('T2.17.1: Job description shorter than 20 characters rejected with 422 MISSING_DESCRIPTION', async ({ request }) => {
    const res = await request.post('/api/v1/jobs/intake', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        title: 'AI Developer',
        description: 'Too short', // < 20 chars
      },
    });
    expect(res.status()).toBe(422);
    const body = await res.json();
    expect(body.detail).toContain('MISSING_DESCRIPTION');
  });

  test('T2.17.2: Job description exceeding 50,000 characters rejected with 422 DESCRIPTION_TOO_LARGE', async ({ request }) => {
    const hugeDesc = 'A'.repeat(50001);
    const res = await request.post('/api/v1/jobs/intake', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        title: 'AI Developer',
        description: hugeDesc,
      },
    });
    expect(res.status()).toBe(422);
    const body = await res.json();
    expect(body.detail).toContain('DESCRIPTION_TOO_LARGE');
  });

  test('T2.17.3: Invalid workplace_type value rejected with 422 INVALID_WORKPLACE_TYPE', async ({ request }) => {
    const res = await request.post('/api/v1/jobs/intake', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        title: 'AI Developer',
        description: 'Valid job description with sufficient length for testing.',
        workplace_type: 'metaverse_teleportation',
      },
    });
    expect(res.status()).toBe(422);
    const body = await res.json();
    expect(body.detail).toContain('INVALID_WORKPLACE_TYPE');
  });

  test('T2.17.4: Malformed or malicious URL scheme rejected safely', async ({ request }) => {
    const res = await request.post('/api/v1/jobs/intake', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        title: 'AI Developer',
        description: 'Valid job description with sufficient length for testing.',
        url: 'javascript:alert(1)',
      },
    });
    expect([422, 400]).toContain(res.status());
  });

  test('T2.17.5: Valid manual intake succeeds and returns structured assessment', async ({ request }) => {
    const runId = `${Date.now()}-${Math.random().toString(36).substring(2, 7)}`;
    const res = await request.post('/api/v1/jobs/intake', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        title: `AI Solutions Engineer ${runId}`,
        description: `Developing multi-agent orchestration workflows with LangGraph and FastAPI. Run: ${runId}`,
        company: `Agentic Systems ${runId}`,
        workplace_type: 'remote',
        url: `https://example.com/intake-${runId}`,
      },
    });
    expect([201, 200]).toContain(res.status());
    const body = await res.json();
    expect(body.status).toBe('SUCCESS');
    expect(body.id).toBeDefined();
  });

  test('T2.17.6: Reject a reference to a local address before saving a posting', async ({ request }) => {
    const response = await request.post('/api/v1/jobs/intake', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        title: 'Reliability Engineer',
        company: 'Synthetic Job Board',
        description: 'Maintain database availability and monitor reliability.',
        url: 'http://127.0.0.1/example-job',
      },
    });
    expect(response.status()).toBe(422);
    expect((await response.json()).detail).toContain('LOCAL_REFERENCE_URL');
  });
});
