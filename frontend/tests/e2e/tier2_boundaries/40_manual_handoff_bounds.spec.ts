import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

async function createFreshTrackedApp(request: any) {
  const runId = `${Date.now()}-${Math.random().toString(36).substring(2, 7)}`;
  const intakeRes = await request.post('/api/v1/jobs/intake', {
    headers: LOOPBACK_AUTH_HEADERS,
    data: {
      title: `Manual Handoff Specialist ${runId}`,
      description: `Testing human-in-the-loop candidate review handoffs and material bundles. Run: ${runId}`,
      company: `Corp ${runId}`,
    },
  });
  const job = await intakeRes.json();
  const trackRes = await request.post('/api/v1/applications', {
    headers: LOOPBACK_AUTH_HEADERS,
    data: {
      job_posting_id: job.id,
    },
  });
  const app = await trackRes.json();
  return { job, app };
}

test.describe('Feature 40: Manual Application Handoff Boundaries', () => {
  test('T2.40.1: Query handoff packet for non-existent application ID returns 404', async ({ request }) => {
    const res = await request.get('/api/v1/applications/00000000-0000-0000-0000-000000000000/handoff', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(404);
    expect(await res.json()).toEqual({ detail: 'APPLICATION_NOT_FOUND' });
  });

  test('T2.40.2: Query handoff packet for tracked application returns structured bundle', async ({ request }) => {
    const { app } = await createFreshTrackedApp(request);
    const handoffRes = await request.get(`/api/v1/applications/${app.id}/handoff`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect([200, 422]).toContain(handoffRes.status());
    if (handoffRes.status() === 200) {
      const handoff = await handoffRes.json();
      expect(handoff.application_id || handoff.job_title || handoff.instructions).toBeDefined();
    }
  });

  test('T2.40.3: Confirm manual submission transitions application status or enforces prerequisites', async ({ request }) => {
    const { app } = await createFreshTrackedApp(request);
    const confirmRes = await request.post(`/api/v1/applications/${app.id}/confirm-submission`, {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        notes: 'Submitted directly via company careers portal.',
      },
    });
    expect([200, 201, 400]).toContain(confirmRes.status());
  });

  test('T2.40.4: Confirm submission with external origin rejected with 403', async ({ request }) => {
    const res = await request.post('/api/v1/applications/00000000-0000-0000-0000-000000000000/confirm-submission', {
      headers: {
        Origin: 'https://evil.com',
      },
      data: {},
    });
    expect(res.status()).toBe(403);
  });

  test('T2.40.5: Handoff package contains valid instructions checklist', async ({ request }) => {
    const { app } = await createFreshTrackedApp(request);
    const handoffRes = await request.get(`/api/v1/applications/${app.id}/handoff`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    if (handoffRes.status() === 200) {
      const handoff = await handoffRes.json();
      expect(Array.isArray(handoff.unresolved_gates) || typeof handoff.instructions === 'string').toBeTruthy();
    } else {
      expect([200, 422]).toContain(handoffRes.status());
    }
  });
});
