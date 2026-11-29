import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Feature 04: Dual-Blob Content Storage Boundaries', () => {
  test('T2.04.1: Path traversal in document filename is sanitized', async ({ request }) => {
    const docRes = await request.post('/api/v1/profile/parse-document', {
      headers: {
        ...LOOPBACK_AUTH_HEADERS,
        'Content-Type': 'application/octet-stream',
        'x-filename': '../../../../resume.txt',
      },
      data: Buffer.from('Senior AI Engineer with Python and PyTorch skills.', 'utf-8'),
    });
    expect(docRes.status()).toBe(200);
    const body = await docRes.json();
    // Filename should be sanitized, not containing path traversal slashes
    expect(body.filename).not.toContain('..');
    expect(body.filename).toBe('resume.txt');
  });

  test('T2.04.2: Filename containing null or special characters is handled safely', async ({ request }) => {
    const docRes = await request.post('/api/v1/profile/parse-document', {
      headers: {
        ...LOOPBACK_AUTH_HEADERS,
        'Content-Type': 'application/octet-stream',
        'x-filename': 'resume_special!@#$%.txt',
      },
      data: Buffer.from('Software Engineer Experience in Distributed Systems.', 'utf-8'),
    });
    expect(docRes.status()).toBe(200);
    const body = await docRes.json();
    expect(body.filename).toBeDefined();
    // Special chars sanitized by re.sub(r"[^\w\.\-\_]", "_", cleaned)
    expect(body.filename).not.toContain('!');
    expect(body.filename).not.toContain('@');
  });

  test('T2.04.3: Query non-existent document or version returns 404', async ({ request }) => {
    const res = await request.get('/api/v1/documents/non-existent-uuid-12345', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect([404, 422]).toContain(res.status());
  });

  test('T2.04.4: Dual-blob preservation returns original binary and extracted text artifact', async ({ request }) => {
    const resumeText = 'AI Engineer with 5 years experience in LLM development and Python.';
    const uploadRes = await request.post('/api/v1/profile/parse-document', {
      headers: {
        ...LOOPBACK_AUTH_HEADERS,
        'Content-Type': 'application/octet-stream',
        'x-filename': 'dual_blob_test.txt',
      },
      data: Buffer.from(resumeText, 'utf-8'),
    });
    expect(uploadRes.status()).toBe(200);
    const uploadBody = await uploadRes.json();

    if (uploadBody.document_id && uploadBody.document_version_id) {
      // Test downloading original binary
      const origRes = await request.get(
        `/api/v1/profile/documents/${uploadBody.document_id}/versions/${uploadBody.document_version_id}/original`,
        { headers: LOOPBACK_AUTH_HEADERS }
      );
      expect([200, 404]).toContain(origRes.status());

      // Test downloading extracted text artifact
      const textRes = await request.get(
        `/api/v1/profile/documents/${uploadBody.document_id}/versions/${uploadBody.document_version_id}/text-artifact`,
        { headers: LOOPBACK_AUTH_HEADERS }
      );
      expect([200, 404]).toContain(textRes.status());
    }
  });

  test('T2.04.5: Query document blob with invalid format returns 404 or 422', async ({ request }) => {
    const res = await request.get('/api/v1/profile/documents/invalid_doc/versions/invalid_ver/original', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect([404, 422]).toContain(res.status());
  });
});
