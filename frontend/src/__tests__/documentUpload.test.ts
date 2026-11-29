import { afterEach, expect, it, vi } from 'vitest';
import { api } from '../api/client';

afterEach(() => vi.unstubAllGlobals());

it('uses an ASCII-compatible header to transmit the Unicode upload filename', async () => {
  const bytes = new Uint8Array([1, 2, 3]);
  const fetcher = vi.fn(async (_url: string, _options: RequestInit) => Response.json({ filename: '履歴書.txt' }));
  vi.stubGlobal('fetch', fetcher);
  await expect(api.parseDocument(bytes, '履歴書.txt')).resolves.toMatchObject({ filename: '履歴書.txt' });
  const [url, request] = fetcher.mock.calls[0];
  expect(url).toBe('/api/v1/profile/parse-document');
  expect(request.headers).toBeInstanceOf(Headers);
  expect((request.headers as Headers).get('x-filename')).toMatch(/^[\x20-\x7E]+\.txt$/u);
  expect((request.headers as Headers).get('x-filename-utf8')).toBe("UTF-8''%E5%B1%A5%E6%AD%B4%E6%9B%B8.txt");
  expect(request.body).toBe(bytes);
});

it('keeps the legacy ASCII upload header', async () => {
  const fetcher = vi.fn(async (_url: string, _options: RequestInit) => Response.json({ filename: 'resume.txt' }));
  vi.stubGlobal('fetch', fetcher);
  await api.parseDocument(new Uint8Array([1]), 'resume.txt');
  const headers = fetcher.mock.calls[0][1].headers as Headers;
  expect(headers.get('x-filename')).toBe('resume.txt');
  expect(headers.get('x-filename-utf8')).toBeNull();
});
