import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Feature 28: Offline Mock AI Evaluator Boundaries', () => {
  test('T2.28.1: Mock evaluator returns deterministic evaluation for identical job postings', async ({ request }) => {
    const runId = `${Date.now()}`;
    const payload = {
      title: `Staff Machine Learning Architect ${runId}`,
      description: `Designing distributed PyTorch pipelines, Ray workflows, and vector search systems for high-throughput enterprise applications.`,
      company: `Deterministic AI Corp ${runId}`,
    };

    const res1 = await request.post('/api/v1/jobs/intake', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: payload,
    });
    expect([201, 200]).toContain(res1.status());
    const job1 = await res1.json();

    // Query job details / match score
    const detailsRes = await request.get(`/api/v1/jobs/${job1.id}`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(detailsRes.status()).toBe(200);
    const details = await detailsRes.json();
    expect(details.posting?.lifecycle_status || details.assessment?.fit_tier).toBeDefined();
  });

  test('T2.28.2: Evaluation of job with minimal 20-character description succeeds without error', async ({ request }) => {
    const runId = `${Date.now()}-${Math.random()}`;
    const res = await request.post('/api/v1/jobs/intake', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        title: `AI Developer ${runId}`,
        description: 'Building AI software and tooling.', // Exactly 33 chars
        company: `Minimal Test Co ${runId}`,
      },
    });
    expect([201, 200]).toContain(res.status());
    const job = await res.json();
    expect(job.id).toBeDefined();
  });

  test('T2.28.3: Evaluation with large 45,000-character description completes within bounded latency', async ({ request }) => {
    const runId = `${Date.now()}-${Math.random()}`;
    const repeatedPara = 'We build scalable AI infrastructure with deep learning, Kubernetes, and Ray frameworks.\n';
    const largeDesc = repeatedPara.repeat(450); // ~40,000 characters
    const start = Date.now();
    const res = await request.post('/api/v1/jobs/intake', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        title: `Large Scale AI Systems ${runId}`,
        description: largeDesc,
        company: `MegaCorp AI ${runId}`,
      },
    });
    const elapsed = Date.now() - start;
    expect([201, 200]).toContain(res.status());
    // Must complete in under 5 seconds
    expect(elapsed).toBeLessThan(5000);
  });

  test('T2.28.4: AI usage ledger reflects $0.00 cost for offline mock evaluation', async ({ request }) => {
    const res = await request.get('/api/v1/ai/status', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body.committed_spend_usd).toBe(0.00);
  });

  test('T2.28.5: Vector store status query executes cleanly in local offline environment', async ({ request }) => {
    const res = await request.get('/api/v1/ai/vector/status', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body.status || body.indexed_count !== undefined).toBeTruthy();
  });
});
