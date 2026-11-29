/// <reference types="vitest" />
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import { configDefaults } from 'vitest/config';
import type { IncomingMessage } from 'node:http';
import { validateAndRewriteDevProxyHeaders, ALLOWED_DEV_ORIGINS } from './src/devProxy';

export { ALLOWED_DEV_ORIGINS, validateAndRewriteDevProxyHeaders };

const backendUrl = process.env.VITE_BACKEND_URL || 'http://127.0.0.1:8000';
const backendOrigin = new URL(backendUrl).origin;

export default defineConfig({
  plugins: [react()],
  build: {
    outDir: 'dist',
    emptyOutDir: true,
  },
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: backendUrl,
        changeOrigin: true,
        configure: (proxy) => {
          proxy.on('proxyReq', (proxyReq, req: IncomingMessage) => {
            validateAndRewriteDevProxyHeaders(
              req.headers,
              (name, value) => proxyReq.setHeader(name, value),
              backendOrigin
            );
          });
        },
      },
    },
  },
  test: {
    globals: true,
    environment: 'jsdom',
    setupFiles: './src/setupTests.ts',
    exclude: [...configDefaults.exclude, 'tests/e2e/**', '**/e2e/**'],
  },
});
