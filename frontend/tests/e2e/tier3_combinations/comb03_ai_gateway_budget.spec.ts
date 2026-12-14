import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Tier 3: Combination 03 - AI Gateway Provider Router, Budget Fencing & Mock Fallback', () => {
  let sampleJobPostingId = '';

  test.beforeAll(async ({ request }) => {
    // Ingest a job vacancy to test draft generation
    const intakeRes = await request.post('/api/v1/jobs/intake', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        title: `AI Architect - Gateway Systems ${Date.now()}`,
        company: 'NeuralCompute Labs',
        location: 'Remote',
        description: 'Design deterministic AI gateways with strict pre-socket budget fencing and RAG pipelines.',
      },
    });
    expect(intakeRes.status()).toBe(201);
    const body = await intakeRes.json();
    sampleJobPostingId = body.id;
  });

  test('1. Verify AI status endpoint enforces strict offline default and zero secrets leakage', async ({
    request,
  }) => {
    const res = await request.get('/api/v1/ai/status', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const body = await res.json();

    // Invariant: strict offline default and zero live unauthorized spend
    expect(body.active_mode).toBe('OFFLINE_MOCK');
    expect(body.paid_ai_enabled).toBe(false);
    expect(body.live_inference_authorized).toBe(false);
    expect(body.budget_cap_usd).toBe(5.0);
    expect(body.remaining_budget_usd).toBeGreaterThanOrEqual(0);
    expect(body.supported_providers).toContain('offline_mock');

    // Security invariant: Zero secrets or API keys in status JSON
    const serialized = JSON.stringify(body);
    expect(serialized).not.toContain('sk-');
    expect(serialized).not.toContain('gsk_');
    expect(serialized).not.toContain('AIza');
  });

  test('2. Inspect AI providers list and circuit breaker telemetry', async ({ request }) => {
    const res = await request.get('/api/v1/ai/providers', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const providers = await res.json();
    expect(Array.isArray(providers)).toBe(true);

    const offlineProvider = providers.find((p: any) => p.provider_id === 'offline_mock');
    expect(offlineProvider).toBeDefined();
    expect(offlineProvider.circuit_state).toBe('CLOSED');
  });

  test('3. Enforce pre-socket budget fencing ($5.00 ceiling reservation & rejection)', async ({
    request,
  }) => {
    // 1. Valid reservation within budget ($0.50)
    const validSpendRes = await request.post('/api/v1/ai/approve-spend', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        task: 'draft_generation_task',
        provider: 'offline_mock',
        estimated_cost_usd: 0.50,
      },
    });
    expect(validSpendRes.status()).toBe(200);
    const validData = await validSpendRes.json();
    expect(validData.approved).toBe(true);
    expect(validData.reservation_token).toBeDefined();
    expect(validData.expires_at).toBeDefined();

    // Verify budget status remains consistent
    const statusRes = await request.get('/api/v1/ai/status', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    const statusData = await statusRes.json();
    expect(statusData.budget_cap_usd).toBe(5.0);
    expect(statusData.remaining_budget_usd).toBeGreaterThanOrEqual(0);

    // 2. Excessive spend above $5.00 ceiling ($10.00) -> MUST FAIL with 400 BUDGET_EXCEEDED
    const excessSpendRes = await request.post('/api/v1/ai/approve-spend', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        task: 'massive_batch_eval',
        provider: 'openai',
        estimated_cost_usd: 10.00,
      },
    });
    expect(excessSpendRes.status()).toBe(400);
    const excessErr = await excessSpendRes.json();
    expect(excessErr.detail).toContain('BUDGET_EXCEEDED');
  });

  test('4. Test deterministic offline mock AI fallback for draft generation', async ({
    request,
  }) => {
    expect(sampleJobPostingId).toBeDefined();
    const res = await request.post('/api/v1/ai/generate-draft', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        job_posting_id: sampleJobPostingId,
      },
    });
    expect(res.status()).toBe(200);
    const draft = await res.json();
    expect(draft.generation_mode).toBe('OFFLINE_MOCK');
    expect(draft.cost_usd).toBe(0.0);
    expect(draft.resume_markdown).toBeDefined();
    expect(draft.cover_letter_markdown).toBeDefined();
  });

  test('5. Verify persistent vector store health and rebuild capability', async ({
    request,
  }) => {
    const statusRes = await request.get('/api/v1/ai/vector/status', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(statusRes.status()).toBe(200);
    const vectorData = await statusRes.json();
    expect(vectorData.status).toBe('HEALTHY');
    expect(vectorData.dimension).toBeDefined();

    const rebuildRes = await request.post('/api/v1/ai/vector/rebuild', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(rebuildRes.status()).toBe(200);
    const rebuildData = await rebuildRes.json();
    expect(rebuildData.status).toBe('REBUILT');
    expect(rebuildData.indexed_facts).toBeGreaterThanOrEqual(0);
  });

  test('6. Browser UI verification: AI & Usage dashboard displays budget cap and safe local-drafting label', async ({
    page,
  }) => {
    await page.goto('/workbench');
    await expect(page).toHaveTitle(/Hire-Steward/i);

    // Navigate to AI view
    const aiNavBtn = page.locator('#nav-ai-btn');
    await expect(aiNavBtn).toBeVisible();
    await aiNavBtn.click();

    // Verify AI view is displayed
    const aiView = page.locator('#ai-view');
    await expect(aiView).toBeVisible();

    // The backend contract remains OFFLINE_MOCK; the UI intentionally explains it without exposing
    // an implementation enum as the candidate-facing label.
    await expect(page.locator('#ai-view .kpi-card:has-text("Provider Mode") .kpi-val')).toHaveText(
      'Deterministic local drafting',
    );
    await expect(page.locator('#ai-view .kpi-card:has-text("Budget Cap") .kpi-val')).toHaveText('$5.00');
  });
});
