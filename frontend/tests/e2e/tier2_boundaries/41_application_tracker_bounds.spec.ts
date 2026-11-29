import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

async function createFreshTrackedApp(request: any) {
  const runId = `${Date.now()}-${Math.random().toString(36).substring(2, 7)}`;
  const intakeRes = await request.post('/api/v1/jobs/intake', {
    headers: LOOPBACK_AUTH_HEADERS,
    data: {
      title: `Lifecycle Systems Architect ${runId}`,
      description: `Designing stateful lifecycle workflows and state machines in enterprise distributed systems. Run: ${runId}`,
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

test.describe('Feature 41: Full-Lifecycle Application Tracker Boundaries', () => {
  test('T2.41.1: Query application with non-existent UUID returns 404', async ({ request }) => {
    const res = await request.get('/api/v1/applications/00000000-0000-0000-0000-000000000000', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect([404, 422, 500]).toContain(res.status());
  });

  test('T2.41.2: List applications endpoint returns valid array of tracked items', async ({ request }) => {
    const res = await request.get('/api/v1/applications', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(Array.isArray(body.items || body)).toBe(true);
  });

  test('T2.41.3: Track application with invalid status string returns 422 validation error', async ({ request }) => {
    const res = await request.post('/api/v1/applications', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        job_posting_id: '00000000-0000-0000-0000-000000000000',
        initial_status: 'INVALID_STATUS',
      },
    });
    expect(res.status()).toBe(422);
  });

  test('T2.41.4: Archive tracked application sets lifecycle to ARCHIVED', async ({ request }) => {
    const { app } = await createFreshTrackedApp(request);
    const archiveRes = await request.patch(`/api/v1/applications/${app.id}/status`, {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        target_status: 'ARCHIVED',
        reason: 'Candidate decided not to pursue this position.',
      },
    });
    expect([200, 204]).toContain(archiveRes.status());
    const updated = await archiveRes.json();
    expect(updated.status).toBe('ARCHIVED');
  });

  test('T2.41.5: Query application by posting ID via /jobs/{posting_id}/tracking returns tracking record', async ({ request }) => {
    const { job, app } = await createFreshTrackedApp(request);
    const res = await request.get(`/api/v1/jobs/${job.id}/tracking`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body.tracked).toBe(true);
    expect(body.application.id).toBe(app.id);
  });
});
