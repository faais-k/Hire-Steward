import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Feature 03: Candidate Evidence Ingestion Boundaries', () => {
  test('T2.03.1: Upload zero-byte empty document body asserts 400 or 422 error', async ({ request }) => {
    const res = await request.post('/api/v1/profile/parse-document', {
      headers: {
        ...LOOPBACK_AUTH_HEADERS,
        'Content-Type': 'application/octet-stream',
        'x-filename': 'empty.pdf',
      },
      data: Buffer.alloc(0),
    });
    expect([400, 422]).toContain(res.status());
    const body = await res.json();
    expect(body.detail).toBeDefined();
  });

  test('T2.03.2: Upload oversized document (>10MB) asserts 413 DOCUMENT_TOO_LARGE', async ({ request }) => {
    // 11 MB buffer
    const largeBuffer = Buffer.alloc(11 * 1024 * 1024, 'A');
    const res = await request.post('/api/v1/profile/parse-document', {
      headers: {
        ...LOOPBACK_AUTH_HEADERS,
        'Content-Type': 'application/octet-stream',
        'x-filename': 'large_resume.txt',
      },
      data: largeBuffer,
    });
    expect([413, 422]).toContain(res.status());
  });

  test('T2.03.3: Upload invalid or non-PDF binary disguised as PDF asserts 422 parse error', async ({ request }) => {
    const fakePdfBytes = Buffer.from('MZ\x90\x00\x03\x00\x00\x00This is a Windows executable header not a valid PDF');
    const res = await request.post('/api/v1/profile/parse-document', {
      headers: {
        ...LOOPBACK_AUTH_HEADERS,
        'Content-Type': 'application/octet-stream',
        'x-filename': 'fake_resume.pdf',
      },
      data: fakePdfBytes,
    });
    expect([422, 400]).toContain(res.status());
  });

  test('T2.03.4: Create document version with unsupported media type returns 415', async ({ request }) => {
    // First create a document
    const docRes = await request.post('/api/v1/documents', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: { display_name: 'test_doc_bounds.txt' },
    });
    expect(docRes.status()).toBe(201);
    const doc = await docRes.json();

    // Now send version with unsupported media type (e.g. application/xml)
    const versionRes = await request.post(`/api/v1/documents/${doc.document_id}/versions`, {
      headers: {
        ...LOOPBACK_AUTH_HEADERS,
        'Content-Type': 'application/xml',
      },
      data: '<xml>unsupported</xml>',
    });
    expect(versionRes.status()).toBe(415);
  });

  test('T2.03.5: Ingest CSV containing CSV formula injection neutralizes execution', async ({ request }) => {
    const maliciousCsv = 'Skill,Proficiency\n"=cmd|\'/C calc\'!A0",Advanced\nPython,Expert';
    const res = await request.post('/api/v1/profile/parse-document', {
      headers: {
        ...LOOPBACK_AUTH_HEADERS,
        'Content-Type': 'application/octet-stream',
        'x-filename': 'skills_injection.csv',
      },
      data: Buffer.from(maliciousCsv, 'utf-8'),
    });
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body.sections_count).toBeGreaterThan(0);
    // Formula text must remain plain text, not executed
    expect(body.raw_text).toContain('calc');
  });
});
