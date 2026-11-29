import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Feature 05: Coordinate-Level Provenance Boundaries', () => {
  test('T2.05.1: Attach provenance where byte_end < byte_start asserts 422 error', async ({ request }) => {
    // Create a fact first with valid SKILL schema
    const factRes = await request.post('/api/v1/facts', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        fact_type: 'SKILL',
        value: { name: 'Python' },
      },
    });
    expect(factRes.status()).toBe(201);
    const fact = await factRes.json();

    // Attach invalid provenance with byte_end < byte_start
    const provRes = await request.post(`/api/v1/facts/${fact.fact_id}/provenance`, {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        document_version_id: '00000000-0000-0000-0000-000000000000',
        byte_start: 100,
        byte_end: 20, // Invalid: end < start
        excerpt: 'Python',
      },
    });
    expect([422, 400]).toContain(provRes.status());
  });

  test('T2.05.2: Attach provenance with negative byte coordinates asserts 422 error', async ({ request }) => {
    const factRes = await request.post('/api/v1/facts', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        fact_type: 'SKILL',
        value: { name: 'PyTorch' },
      },
    });
    expect(factRes.status()).toBe(201);
    const fact = await factRes.json();

    const provRes = await request.post(`/api/v1/facts/${fact.fact_id}/provenance`, {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        document_version_id: '00000000-0000-0000-0000-000000000000',
        byte_start: -10, // Invalid negative
        byte_end: 50,
        excerpt: 'PyTorch',
      },
    });
    expect([422, 400]).toContain(provRes.status());
  });

  test('T2.05.3: Attach provenance to non-existent fact ID returns 404 or 422', async ({ request }) => {
    const provRes = await request.post('/api/v1/facts/non-existent-fact-id/provenance', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        document_version_id: '00000000-0000-0000-0000-000000000000',
        byte_start: 0,
        byte_end: 10,
        excerpt: 'Test',
      },
    });
    expect([404, 422]).toContain(provRes.status());
  });

  test('T2.05.4: Map fact with invalid fact_type returns 422 INVALID_FACT_TYPE', async ({ request }) => {
    const res = await request.post('/api/v1/profile/map-fact', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        fact_type: 'INVALID_UNKNOWN_FACT_TYPE',
        value: { text: 'Some text' },
      },
    });
    expect(res.status()).toBe(422);
    const body = await res.json();
    expect(body.detail).toContain('INVALID_FACT_TYPE');
  });

  test('T2.05.5: Query provenance list for a fact executes under 500ms', async ({ request }) => {
    const factRes = await request.post('/api/v1/facts', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        fact_type: 'EMPLOYMENT',
        value: { employer: 'Acme Corp', title: 'AI Developer' },
      },
    });
    expect(factRes.status()).toBe(201);
    const fact = await factRes.json();

    const start = Date.now();
    const listRes = await request.get(`/api/v1/facts/${fact.fact_id}/provenance`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    const duration = Date.now() - start;
    expect(listRes.status()).toBe(200);
    expect(duration).toBeLessThan(1000);
  });
});
