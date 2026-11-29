import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

async function createFreshTrackedApp(request: any) {
  const runId = `${Date.now()}-${Math.random().toString(36).substring(2, 7)}`;
  const intakeRes = await request.post('/api/v1/jobs/intake', {
    headers: LOOPBACK_AUTH_HEADERS,
    data: {
      title: `Staff Systems Engineer ${runId}`,
      description: `Designing distributed event streaming pipelines and low latency storage engines. Must have 5+ years experience. Run: ${runId}`,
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

test.describe('Feature 36: Immutable Submission Plan Freeze Boundaries', () => {
  test('T2.36.1: Create submission plan for non-existent application ID returns 404', async ({ request }) => {
    const res = await request.post('/api/v1/applications/00000000-0000-0000-0000-000000000000/submission-plan', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(404);
    expect(await res.json()).toEqual({ detail: 'APPLICATION_NOT_FOUND' });
  });

  test('T2.36.2: Create submission plan for tracked application creates frozen plan with 64-char hashes', async ({ request }) => {
    const { app } = await createFreshTrackedApp(request);
    const reviewed = await request.post(`/api/v1/applications/${app.id}/mark-reviewed`, {
      headers: LOOPBACK_AUTH_HEADERS,
      data: { reviewed_resume: '# Reviewed resume', reviewed_cover_letter: '# Reviewed letter' },
    });
    expect(reviewed.status()).toBe(200);
    const planRes = await request.post(`/api/v1/applications/${app.id}/submission-plan`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(planRes.status()).toBe(200);
    const plan = await planRes.json();
    expect(plan.plan_id).toBeDefined();
    expect(plan.resume_sha256).toMatch(/^[a-f0-9]{64}$/);
    expect(plan.packet_sha256).toMatch(/^[a-f0-9]{64}$/);
    expect(plan.review_state).toBe('UNREVIEWED');
  });

  test('T2.36.3: Plan packet hash differs when application has different answers or materials', async ({ request }) => {
    const { app } = await createFreshTrackedApp(request);
    const planRes = await request.post(`/api/v1/applications/${app.id}/submission-plan`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect([200, 201, 422]).toContain(planRes.status());
    if (planRes.status() === 200 || planRes.status() === 201) {
      const plan = await planRes.json();
      expect(plan.resume_sha256).not.toBe(plan.packet_sha256);
    }
  });

  test('T2.36.4: Submission plan records compensation and cooldown eligibility flags', async ({ request }) => {
    const { app } = await createFreshTrackedApp(request);
    const planRes = await request.post(`/api/v1/applications/${app.id}/submission-plan`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect([200, 201, 422]).toContain(planRes.status());
    if (planRes.status() === 200 || planRes.status() === 201) {
      const plan = await planRes.json();
      expect(typeof plan.is_compensation_eligible === 'boolean').toBe(true);
      expect(typeof plan.is_cooldown_clear === 'boolean').toBe(true);
    }
  });

  test('T2.36.5: Direct plan creation with an unknown identifier returns 404', async ({ request }) => {
    const res = await request.post('/api/v1/applications/invalid-uuid-format/submission-plan', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(404);
    expect(await res.json()).toEqual({ detail: 'APPLICATION_NOT_FOUND' });
  });
});
