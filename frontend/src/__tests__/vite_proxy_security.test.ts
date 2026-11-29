/**
 * @vitest-environment node
 */
import { describe, it, expect, vi } from 'vitest';
import { ALLOWED_DEV_ORIGINS, validateAndRewriteDevProxyHeaders } from '../devProxy';

describe('Vite Dev Proxy Origin Laundering Prevention (P0 Security Audit)', () => {
  const backendOrigin = 'http://127.0.0.1:8000';

  it('1. translates legitimate http://localhost:5173 to backend origin', () => {
    const setHeader = vi.fn();
    const reqHeaders = {
      origin: 'http://localhost:5173',
      referer: 'http://localhost:5173/applications',
    };

    const result = validateAndRewriteDevProxyHeaders(reqHeaders, setHeader, backendOrigin);

    expect(result.originRewritten).toBe(true);
    expect(result.refererRewritten).toBe(true);
    expect(setHeader).toHaveBeenCalledWith('origin', backendOrigin);
    expect(setHeader).toHaveBeenCalledWith('referer', `${backendOrigin}/`);
  });

  it('2. translates legitimate http://127.0.0.1:5173 to backend origin', () => {
    const setHeader = vi.fn();
    const reqHeaders = {
      origin: 'http://127.0.0.1:5173',
      referer: 'http://127.0.0.1:5173/jobs',
    };

    const result = validateAndRewriteDevProxyHeaders(reqHeaders, setHeader, backendOrigin);

    expect(result.originRewritten).toBe(true);
    expect(result.refererRewritten).toBe(true);
    expect(setHeader).toHaveBeenCalledWith('origin', backendOrigin);
    expect(setHeader).toHaveBeenCalledWith('referer', `${backendOrigin}/`);
  });

  it('3. does NOT rewrite external hostile origin (http://evil.com)', () => {
    const setHeader = vi.fn();
    const reqHeaders = {
      origin: 'http://evil.com',
      referer: 'http://evil.com/attack.html',
    };

    const result = validateAndRewriteDevProxyHeaders(reqHeaders, setHeader, backendOrigin);

    expect(result.originRewritten).toBe(false);
    expect(result.refererRewritten).toBe(false);
    expect(setHeader).not.toHaveBeenCalled();
  });

  it('4. does NOT rewrite unapproved local ports (http://localhost:3000, http://127.0.0.1:8080)', () => {
    const setHeader3000 = vi.fn();
    const result3000 = validateAndRewriteDevProxyHeaders(
      { origin: 'http://localhost:3000', referer: 'http://localhost:3000/' },
      setHeader3000,
      backendOrigin
    );
    expect(result3000.originRewritten).toBe(false);
    expect(setHeader3000).not.toHaveBeenCalled();

    const setHeader8080 = vi.fn();
    const result8080 = validateAndRewriteDevProxyHeaders(
      { origin: 'http://127.0.0.1:8080', referer: 'http://127.0.0.1:8080/dashboard' },
      setHeader8080,
      backendOrigin
    );
    expect(result8080.originRewritten).toBe(false);
    expect(setHeader8080).not.toHaveBeenCalled();
  });

  it('5. does NOT rewrite missing origin', () => {
    const setHeader = vi.fn();
    const reqHeaders = {};

    const result = validateAndRewriteDevProxyHeaders(reqHeaders, setHeader, backendOrigin);

    expect(result.originRewritten).toBe(false);
    expect(result.refererRewritten).toBe(false);
    expect(setHeader).not.toHaveBeenCalled();
  });

  it('6. does NOT rewrite null origin', () => {
    const setHeader = vi.fn();
    const reqHeaders = { origin: 'null' };

    const result = validateAndRewriteDevProxyHeaders(reqHeaders, setHeader, backendOrigin);

    expect(result.originRewritten).toBe(false);
    expect(setHeader).not.toHaveBeenCalled();
  });

  it('7. does NOT rewrite hostile/malformed origin', () => {
    const setHeader = vi.fn();
    const reqHeaders = {
      origin: 'http://localhost:5173.attacker.com',
      referer: 'not-a-valid-url',
    };

    const result = validateAndRewriteDevProxyHeaders(reqHeaders, setHeader, backendOrigin);

    expect(result.originRewritten).toBe(false);
    expect(result.refererRewritten).toBe(false);
    expect(setHeader).not.toHaveBeenCalled();
  });

  it('8. untrusted referer is NEVER rewritten into a trusted value', () => {
    const setHeader = vi.fn();
    const reqHeaders = {
      origin: 'http://localhost:5173', // legitimate origin
      referer: 'http://attacker.com/phish?target=5173', // hostile referer
    };

    const result = validateAndRewriteDevProxyHeaders(reqHeaders, setHeader, backendOrigin);

    expect(result.originRewritten).toBe(true);
    expect(result.refererRewritten).toBe(false);
    expect(setHeader).toHaveBeenCalledTimes(1);
    expect(setHeader).toHaveBeenCalledWith('origin', backendOrigin);
    expect(setHeader).not.toHaveBeenCalledWith('referer', expect.anything());
  });

  it('verifies ALLOWED_DEV_ORIGINS contains exactly the approved dev origins', () => {
    expect(Array.from(ALLOWED_DEV_ORIGINS).sort()).toEqual([
      'http://127.0.0.1:5173',
      'http://localhost:5173',
    ]);
  });
});
