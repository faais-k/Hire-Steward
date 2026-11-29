/**
 * Dev proxy security configuration and request header validation.
 *
 * Enforces explicit dev origin allowlist to prevent cross-origin Origin
 * laundering through the Vite development proxy.
 */

export const ALLOWED_DEV_ORIGINS: ReadonlySet<string> = new Set([
  'http://localhost:5173',
  'http://127.0.0.1:5173',
]);

export interface ProxyHeaderRewriteResult {
  originRewritten: boolean;
  refererRewritten: boolean;
}

export function validateAndRewriteDevProxyHeaders(
  reqHeaders: Record<string, string | string[] | undefined>,
  setHeader: (name: string, value: string) => void,
  backendOrigin: string
): ProxyHeaderRewriteResult {
  let originRewritten = false;
  let refererRewritten = false;

  const rawOrigin = reqHeaders['origin'];
  const incomingOrigin = Array.isArray(rawOrigin) ? rawOrigin[0] : rawOrigin;

  if (incomingOrigin && ALLOWED_DEV_ORIGINS.has(incomingOrigin)) {
    setHeader('origin', backendOrigin);
    originRewritten = true;
  }

  const rawReferer = reqHeaders['referer'];
  const incomingReferer = Array.isArray(rawReferer) ? rawReferer[0] : rawReferer;

  if (incomingReferer) {
    try {
      const parsedRefererOrigin = new URL(incomingReferer).origin;
      if (ALLOWED_DEV_ORIGINS.has(parsedRefererOrigin)) {
        setHeader('referer', `${backendOrigin}/`);
        refererRewritten = true;
      }
    } catch {
      // Malformed referer is never rewritten
    }
  }

  return { originRewritten, refererRewritten };
}
