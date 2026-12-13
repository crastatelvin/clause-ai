import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import { fileURLToPath, URL } from 'node:url';

// The API is a separate local process. In development the Vite server proxies
// /api and /ws to it, so the app never needs an absolute origin and there is no
// CORS surface. Production builds are served by the API from web/dist.
const API_TARGET = process.env.CLAUSE_API_URL ?? 'http://127.0.0.1:8000';
const WEB_HOST = process.env.CLAUSE_WEB_HOST ?? '127.0.0.1';
const WEB_PORT = Number(process.env.CLAUSE_WEB_PORT ?? 5173);

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  server: {
    host: WEB_HOST,
    port: WEB_PORT,
    strictPort: true,
    proxy: {
      '/api': { target: API_TARGET, changeOrigin: false },
      '/ws': { target: API_TARGET, ws: true, changeOrigin: false },
    },
  },
  preview: {
    host: WEB_HOST,
    port: WEB_PORT,
    strictPort: true,
  },
  build: {
    outDir: 'dist',
    sourcemap: false,
    // Every asset is bundled: the app must run with no external fetches.
    assetsInlineLimit: 0,
  },
});
