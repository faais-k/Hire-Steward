import { expect, type APIRequestContext } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from './auth_headers';

export async function attachSyntheticFactSource(request: APIRequestContext, factId: string, source: string) {
  const upload = await request.post('/api/v1/profile/parse-document', {
    headers: { ...LOOPBACK_AUTH_HEADERS, 'Content-Type': 'text/plain', 'x-filename': 'synthetic-source.txt' },
    data: Buffer.from(source),
  });
  await expect(upload).toBeOK();
  const document = await upload.json();
  expect(document.document_version_id).toBeTruthy();
  const linked = await request.post(`/api/v1/facts/${factId}/provenance`, {
    headers: LOOPBACK_AUTH_HEADERS,
    data: { document_version_id: document.document_version_id, byte_start: 0, byte_end: Buffer.byteLength(source), excerpt: source },
  });
  expect(linked.status()).toBe(201);
}
