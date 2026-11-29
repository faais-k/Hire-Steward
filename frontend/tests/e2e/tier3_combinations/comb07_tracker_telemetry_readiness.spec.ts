import { test, expect } from '@playwright/test';
import { randomUUID } from 'node:crypto';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';
import { runDbQuery } from '../helpers/db';

test.describe('Tier 3: Combination 07 - Application Tracker Lifecycle, Structured Correlation Logging & System Readiness', () => {
  let sampleJobPostingId = '';
  let trackedAppId = '';

  test.beforeAll(async ({ request }) => {
    // 1. Ingest a job vacancy to track
    const intakeRes = await request.post('/api/v1/jobs/intake', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        title: `Principal Platform Engineer - Telemetry & Readiness ${Date.now()}`,
        company: 'CloudCore Observability Labs',
        location: 'Remote',
        description: 'Lead observability infrastructure, distributed trace correlation, and deep readiness gates.',
      },
    });
    expect(intakeRes.status()).toBe(201);
    const body = await intakeRes.json();
    sampleJobPostingId = body.id;
  });

  test('1. Application tracker lifecycle enforces valid state transitions and rejects illegal jumps', async ({
    request,
  }) => {
    expect(sampleJobPostingId).toBeDefined();

    // 1. Initial tracking -> SAVED state
    const trackRes = await request.post('/api/v1/applications/track', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        job_posting_id: sampleJobPostingId,
        notes: 'Initial evaluation of platform engineering role',
      },
    });
    expect(trackRes.status()).toBe(201);
    const app = await trackRes.json();
    expect(app.status).toBe('SAVED');
    trackedAppId = app.id;

    // 2. Illegal jump: SAVED -> APPLIED directly without preparation or review -> MUST FAIL with 400
    const illegalJumpRes = await request.patch(`/api/v1/applications/${trackedAppId}/status`, {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        target_status: 'APPLIED',
        reason: 'Illegal direct leap attempt',
      },
    });
    expect(illegalJumpRes.status()).toBe(400);
    const err = await illegalJumpRes.json();
    expect(err.detail).toContain('DIRECT_APPLIED_TRANSITION_NOT_ALLOWED');

    const offerConflict = await request.patch(`/api/v1/applications/${trackedAppId}/status`, {
      headers: LOOPBACK_AUTH_HEADERS,
      data: { target_status: 'OFFER_RECEIVED' },
    });
    expect(offerConflict.status()).toBe(409);
    expect(await offerConflict.json()).toEqual({ detail: 'INVALID_STATUS_TRANSITION' });

    const unchanged = await request.get(`/api/v1/applications/${trackedAppId}`);
    expect(unchanged.status()).toBe(200);
    expect(await unchanged.json()).toMatchObject({ status: 'SAVED', version: app.version });

    // 3. Valid transition sequence: SAVED -> PREPARING -> READY_FOR_REVIEW
    const prepRes = await request.patch(`/api/v1/applications/${trackedAppId}/status`, {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        target_status: 'PREPARING',
        reason: 'Now preparing tailored resume and cover letter',
      },
    });
    expect(prepRes.status()).toBe(200);
    const prepBody = await prepRes.json();
    expect(prepBody.status).toBe('PREPARING');

    const reviewRes = await request.patch(`/api/v1/applications/${trackedAppId}/status`, {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        target_status: 'READY_FOR_REVIEW',
        reason: 'Materials drafted; ready for candidate verification',
      },
    });
    expect(reviewRes.status()).toBe(200);
    const reviewBody = await reviewRes.json();
    expect(reviewBody.status).toBe('READY_FOR_REVIEW');

    // 4. Update application notes / details
    const patchRes = await request.patch(`/api/v1/applications/${trackedAppId}`, {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        notes: 'Updated notes with recruiter referral details.',
      },
    });
    expect(patchRes.status()).toBe(200);
    const patchedApp = await patchRes.json();
    expect(patchedApp.notes).toContain('recruiter referral');
  });

  test('2. Structured correlation logging middleware propagates and assigns X-Correlation-ID', async ({
    request,
  }) => {
    // 1. Client supplies specific correlation ID -> backend MUST echo it back
    const customCorrelationId = `e2e-trace-comb07-${Date.now()}`;
    const customRes = await request.get('/health', {
      headers: {
        ...LOOPBACK_AUTH_HEADERS,
        'X-Correlation-ID': customCorrelationId,
      },
    });
    expect(customRes.status()).toBe(200);
    const echoedCid = customRes.headers()['x-correlation-id'];
    expect(echoedCid).toBe(customCorrelationId);

    // 2. Client omits correlation ID -> backend MUST generate and assign one
    const autoRes = await request.get('/health', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(autoRes.status()).toBe(200);
    const generatedCid = autoRes.headers()['x-correlation-id'];
    expect(generatedCid).toBeDefined();
    expect(typeof generatedCid).toBe('string');
    expect(generatedCid.length).toBeGreaterThan(10);
  });

  test('3. Deep readiness audit reports policy checks, blocking issues and warnings', async ({
    request,
  }) => {
    expect(sampleJobPostingId).toBeDefined();

    const readinessRes = await request.get(`/api/v1/preparation/readiness/${sampleJobPostingId}`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(readinessRes.status()).toBe(200);
    const report = await readinessRes.json();

    expect(report.id).toBeDefined();
    expect(typeof report.ready_for_submission).toBe('boolean');
    expect(Array.isArray(report.blocking_issues)).toBe(true);
    expect(Array.isArray(report.warnings)).toBe(true);
    expect(Array.isArray(report.checks)).toBe(true);

    // Verify presence of required safety checks in readiness audit
    const checkNames = report.checks.map((c: any) => c.name.toLowerCase());
    expect(checkNames.some((n: string) => n.includes('compensation') || n.includes('floor'))).toBe(true);
    expect(checkNames.some((n: string) => n.includes('cooldown'))).toBe(true);
  });

  test('4. System health probe confirms database connection and schema integrity', async ({
    request,
  }) => {
    // 1. Basic liveness probe
    const healthRes = await request.get('/health', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(healthRes.status()).toBe(200);
    const healthBody = await healthRes.json();
    expect(healthBody.status).toBe('ok');

    // 2. Deep readiness probe (checks Alembic head & table columns)
    const readyRes = await request.get('/ready', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(readyRes.status()).toBe(200);
    const readyBody = await readyRes.json();
    expect(readyBody.status).toBe('ready');

    // 3. Operational telemetry status endpoint
    const statusRes = await request.get('/api/v1/system/status', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(statusRes.status()).toBe(200);
    const statusBody = await statusRes.json();
    expect(statusBody.database).toBeDefined();
    expect(statusBody.database.connected).toBe(true);
    expect(statusBody.storage).toBeDefined();
    expect(statusBody.metrics).toBeDefined();
  });

  test('5. System diagnostics displays actual queue settlement and a failed discovery outcome', async ({
    page,
  }) => {
    const taskId = randomUUID();
    runDbQuery(`
      INSERT INTO background_tasks (id, task_type, status, payload_json, result_json, attempts_count)
      VALUES ('${taskId}', 'DISCOVERY_POLL', 'COMPLETED', '{}',
              '{"status":"FAILED","boards_completed":0,"boards_failed":2,"boards_skipped":1}', 1)
    `);
    await page.goto('/workbench');
    await expect(page).toHaveTitle(/Hire-Steward/i);

    // Open System view
    const systemNavBtn = page.locator('#nav-system-btn');
    await expect(systemNavBtn).toBeVisible();
    await systemNavBtn.click();

    // Verify System view elements
    const systemView = page.locator('#system-view');
    await expect(systemView).toBeVisible();
    await expect(page.locator('text=System Diagnostics & Operational Health')).toBeVisible();
    await expect(page.locator('#system-view').getByText('System Health', { exact: true })).toBeVisible();
    await expect(page.locator('text=Healthy').first()).toBeVisible();
    const discoveryRow = systemView.getByRole('row').filter({ hasText: 'Discovery failed' });
    await expect(discoveryRow.getByText('COMPLETED', { exact: true })).toBeVisible();
    await expect(discoveryRow.getByText('0 completed, 2 failed, 1 skipped')).toBeVisible();
  });
});
