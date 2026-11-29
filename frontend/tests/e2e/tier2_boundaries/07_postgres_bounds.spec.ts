import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Feature 07: PostgreSQL Boundaries', () => {
  test('T2.07.1: Duplicate job intake submission triggers 409 conflict or duplicate prevention', async ({ request }) => {
    const runId = `${Date.now()}-${Math.random()}`;
    const jobPayload = {
      title: `AI Systems Engineer ${runId}`,
      description: `Building large scale neural architectures with Python and Ray framework. Unique run: ${runId}`,
      company: `PostgresBounds Inc ${runId}`,
      url: `https://careers.example.com/ai-engineer-${runId}`,
    };

    // First insertion
    const res1 = await request.post('/api/v1/jobs/intake', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: jobPayload,
    });
    expect([201, 200]).toContain(res1.status());

    // Duplicate insertion
    const res2 = await request.post('/api/v1/jobs/intake', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: jobPayload,
    });
    expect([409, 422]).toContain(res2.status());
  });

  test('T2.07.2: Query application with non-existent UUID returns 404', async ({ request }) => {
    const res = await request.get('/api/v1/applications/00000000-0000-0000-0000-000000000000', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect([404, 422]).toContain(res.status());
  });

  test('T2.07.3: SQL injection payload inside search query is safely parameterized', async ({ request }) => {
    const injectionQuery = "' OR '1'='1' UNION SELECT * FROM users --";
    const res = await request.get('/api/v1/jobs', {
      headers: LOOPBACK_AUTH_HEADERS,
      params: { q: injectionQuery },
    });
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body).toHaveProperty('items');
    // Injection must not dump unauthorized data or cause SQL syntax error
  });

  test('T2.07.4: Pagination with extreme offset handles safely without crash', async ({ request }) => {
    const res = await request.get('/api/v1/system/tasks', {
      headers: LOOPBACK_AUTH_HEADERS,
      params: { limit: '50', offset: '1000000' },
    });
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body.tasks).toEqual([]);
  });

  test('T2.07.5: Applications endpoint with invalid sort_by returns 422 INVALID_SORT_BY', async ({ request }) => {
    const res = await request.get('/api/v1/applications', {
      headers: LOOPBACK_AUTH_HEADERS,
      params: { sort_by: 'malicious_column_drop_table' },
    });
    expect(res.status()).toBe(422);
    const body = await res.json();
    expect(body.detail).toContain('INVALID_SORT_BY');
  });
});
