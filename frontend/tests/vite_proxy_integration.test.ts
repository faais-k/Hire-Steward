/**
 * @vitest-environment node
 */
import { describe, it, expect, beforeAll, afterAll } from 'vitest';
import http from 'node:http';
import path from 'node:path';
import { createServer, ViteDevServer } from 'vite';

describe('Vite Dev Proxy Live HTTP Integration Tests (Adversarial Probes)', () => {
  let backendServer: http.Server;
  let backendPort: number;
  let viteServer: ViteDevServer;
  let vitePort: number;
  let lastReceivedHeaders: http.IncomingHttpHeaders | null = null;

  beforeAll(async () => {
    // 1. Start real backend HTTP listener simulating FastAPI's require_local_same_origin
    backendServer = http.createServer((req, res) => {
      lastReceivedHeaders = req.headers;
      const origin = req.headers['origin'];

      // Backend policy: Only exact backend local origins (or empty/safe on read) are valid
      const isAcceptedOrigin = origin === `http://127.0.0.1:${backendPort}` || origin === `http://localhost:${backendPort}`;

      if (req.method === 'POST') {
        if (isAcceptedOrigin) {
          res.writeHead(200, { 'Content-Type': 'application/json' });
          res.end(
            JSON.stringify({
              status: 'accepted',
              receivedOrigin: origin,
              receivedReferer: req.headers['referer'] || null,
            })
          );
        } else {
          res.writeHead(403, { 'Content-Type': 'application/json' });
          res.end(
            JSON.stringify({
              status: 'forbidden',
              detail: 'Cross-origin requests are forbidden',
              receivedOrigin: origin || null,
              receivedReferer: req.headers['referer'] || null,
            })
          );
        }
      } else {
        res.writeHead(200, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify({ status: 'ok', method: req.method }));
      }
    });

    await new Promise<void>((resolve) => backendServer.listen(0, '127.0.0.1', () => resolve()));
    const addr = backendServer.address() as { port: number };
    backendPort = addr.port;

    // Configure Vite dev proxy target to point to our live mock backend
    process.env.VITE_BACKEND_URL = `http://127.0.0.1:${backendPort}`;

    // 2. Start real Vite development server using actual vite.config.ts
    const frontendDir = path.resolve(__dirname, '..');
    viteServer = await createServer({
      root: frontendDir,
      configFile: path.resolve(frontendDir, 'vite.config.ts'),
      server: {
        port: 0,
        host: '127.0.0.1',
      },
      logLevel: 'silent',
    });

    await viteServer.listen();
    vitePort = viteServer.config.server.port || 5173;
  }, 15000);

  afterAll(async () => {
    if (viteServer) {
      await viteServer.close();
    }
    if (backendServer) {
      await new Promise<void>((resolve) => backendServer.close(() => resolve()));
    }
  });

  // Helper sending real HTTP requests to Vite dev proxy
  async function sendProxiedPost(headers: Record<string, string>): Promise<{
    statusCode: number;
    body: { status: string; receivedOrigin?: string | null; receivedReferer?: string | null };
    receivedHeaders: http.IncomingHttpHeaders;
  }> {
    return new Promise((resolve, reject) => {
      const req = http.request(
        `http://127.0.0.1:${vitePort}/api/test-action`,
        {
          method: 'POST',
          headers: {
            'content-type': 'application/json',
            ...headers,
          },
        },
        (res) => {
          let data = '';
          res.on('data', (chunk) => (data += chunk));
          res.on('end', () => {
            resolve({
              statusCode: res.statusCode || 0,
              body: data ? JSON.parse(data) : {},
              receivedHeaders: lastReceivedHeaders || {},
            });
          });
        }
      );
      req.on('error', reject);
      req.end(JSON.stringify({ action: 'submit' }));
    });
  }

  it('1. legitimate http://localhost:5173 is translated to backend origin and accepted with HTTP 200', async () => {
    const res = await sendProxiedPost({
      origin: 'http://localhost:5173',
      referer: 'http://localhost:5173/workbench',
    });

    expect(res.statusCode).toBe(200);
    expect(res.body.status).toBe('accepted');
    expect(res.receivedHeaders['origin']).toBe(`http://127.0.0.1:${backendPort}`);
    expect(res.receivedHeaders['referer']).toBe(`http://127.0.0.1:${backendPort}/`);
  });

  it('2. legitimate http://127.0.0.1:5173 is translated to backend origin and accepted with HTTP 200', async () => {
    const res = await sendProxiedPost({
      origin: 'http://127.0.0.1:5173',
      referer: 'http://127.0.0.1:5173/jobs',
    });

    expect(res.statusCode).toBe(200);
    expect(res.body.status).toBe('accepted');
    expect(res.receivedHeaders['origin']).toBe(`http://127.0.0.1:${backendPort}`);
    expect(res.receivedHeaders['referer']).toBe(`http://127.0.0.1:${backendPort}/`);
  });

  it('3. external origin http://evil.com is NOT rewritten and is rejected by backend with HTTP 403', async () => {
    const res = await sendProxiedPost({
      origin: 'http://evil.com',
      referer: 'http://evil.com/attack.html',
    });

    expect(res.statusCode).toBe(403);
    expect(res.body.status).toBe('forbidden');
    // Critical: Origin MUST NOT have been laundered/rewritten to backend origin!
    expect(res.receivedHeaders['origin']).toBe('http://evil.com');
    expect(res.receivedHeaders['origin']).not.toBe(`http://127.0.0.1:${backendPort}`);
  });

  it('4. unapproved local loopback port http://localhost:3000 is NOT rewritten and is rejected with HTTP 403', async () => {
    const res = await sendProxiedPost({
      origin: 'http://localhost:3000',
      referer: 'http://localhost:3000/app',
    });

    expect(res.statusCode).toBe(403);
    expect(res.body.status).toBe('forbidden');
    expect(res.receivedHeaders['origin']).toBe('http://localhost:3000');
    expect(res.receivedHeaders['origin']).not.toBe(`http://127.0.0.1:${backendPort}`);
  });

  it('5. unapproved local loopback port http://127.0.0.1:8080 is NOT rewritten and is rejected with HTTP 403', async () => {
    const res = await sendProxiedPost({
      origin: 'http://127.0.0.1:8080',
      referer: 'http://127.0.0.1:8080/dashboard',
    });

    expect(res.statusCode).toBe(403);
    expect(res.body.status).toBe('forbidden');
    expect(res.receivedHeaders['origin']).toBe('http://127.0.0.1:8080');
    expect(res.receivedHeaders['origin']).not.toBe(`http://127.0.0.1:${backendPort}`);
  });

  it('6. missing origin on mutating request is NOT rewritten and fails closed with HTTP 403', async () => {
    const res = await sendProxiedPost({});

    expect(res.statusCode).toBe(403);
    expect(res.body.status).toBe('forbidden');
    expect(res.receivedHeaders['origin']).toBeUndefined();
  });

  it('7. null origin is NOT rewritten and is rejected with HTTP 403', async () => {
    const res = await sendProxiedPost({
      origin: 'null',
    });

    expect(res.statusCode).toBe(403);
    expect(res.body.status).toBe('forbidden');
    expect(res.receivedHeaders['origin']).toBe('null');
    expect(res.receivedHeaders['origin']).not.toBe(`http://127.0.0.1:${backendPort}`);
  });

  it('8. malformed origin (http://localhost:5173.attacker.com) is NOT rewritten and rejected with HTTP 403', async () => {
    const res = await sendProxiedPost({
      origin: 'http://localhost:5173.attacker.com',
      referer: 'invalid-uri',
    });

    expect(res.statusCode).toBe(403);
    expect(res.body.status).toBe('forbidden');
    expect(res.receivedHeaders['origin']).toBe('http://localhost:5173.attacker.com');
  });

  it('9. hostile referer is NEVER rewritten into a trusted value', async () => {
    const res = await sendProxiedPost({
      origin: 'http://evil.com',
      referer: 'http://evil.com/phishing-page',
    });

    expect(res.statusCode).toBe(403);
    expect(res.body.status).toBe('forbidden');
    expect(res.receivedHeaders['referer']).toBe('http://evil.com/phishing-page');
    expect(res.receivedHeaders['referer']).not.toContain(`${backendPort}`);
  });
});
