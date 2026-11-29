export const E2E_PORT = 8765;
export const LOOPBACK_BASE_URL = `http://127.0.0.1:${E2E_PORT}`;

export const LOOPBACK_AUTH_HEADERS: Record<string, string> = {
  'Host': `127.0.0.1:${E2E_PORT}`,
  'Origin': LOOPBACK_BASE_URL,
  'Referer': `${LOOPBACK_BASE_URL}/workbench`,
  'Content-Type': 'application/json',
};
