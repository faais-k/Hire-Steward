import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Feature 13: Local-First Request Guard (CSRF) Boundaries', () => {
  test('T2.13.1: Mutating POST with external Origin (https://evil.com) rejected with 403', async ({ request }) => {
    const res = await request.post('/api/v1/jobs/intake', {
      headers: {
        'Host': '127.0.0.1:8765',
        'Origin': 'https://evil.com',
        'Content-Type': 'application/json',
      },
      data: {
        title: 'Attack Title',
        description: 'Hostile external cross-origin attempt.',
      },
    });
    expect(res.status()).toBe(403);
    const body = await res.json();
    expect(['LOCAL_LOOPBACK_REQUIRED', 'LOCAL_SAME_ORIGIN_REQUIRED']).toContain(body.detail);
  });

  test('T2.13.2: Mutating POST with Origin: null rejected with 403', async ({ request }) => {
    const res = await request.post('/api/v1/jobs/intake', {
      headers: {
        'Host': '127.0.0.1:8765',
        'Origin': 'null',
        'Content-Type': 'application/json',
      },
      data: {
        title: 'Attack Title',
        description: 'Sandboxed iframe cross-origin attempt.',
      },
    });
    expect(res.status()).toBe(403);
    const body = await res.json();
    expect(['LOCAL_LOOPBACK_REQUIRED', 'LOCAL_SAME_ORIGIN_REQUIRED']).toContain(body.detail);
  });

  test('T2.13.3: Mutating POST with missing Origin and Referer rejected with 403', async ({ request }) => {
    const res = await request.post('/api/v1/jobs/intake', {
      headers: {
        'Host': '127.0.0.1:8765',
        'Content-Type': 'application/json',
      },
      data: {
        title: 'Missing Origin Title',
        description: 'Mutating request without origin.',
      },
    });
    expect(res.status()).toBe(403);
  });

  test('T2.13.4: Mutating POST with spoofed suffix origin rejected with 403', async ({ request }) => {
    const res = await request.post('/api/v1/jobs/intake', {
      headers: {
        'Host': '127.0.0.1:8765',
        'Origin': 'http://127.0.0.1:8765.evil.com',
        'Content-Type': 'application/json',
      },
      data: {
        title: 'Spoofed Suffix Title',
        description: 'Attempting to spoof loopback hostname.',
      },
    });
    expect(res.status()).toBe(403);
  });

  test('T2.13.5: Read-only GET request permitted with valid loopback origin', async ({ request }) => {
    const res = await request.get('/api/v1/jobs', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
  });
});
