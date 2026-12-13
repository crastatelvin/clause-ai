import { defineConfig } from 'vitest/config';

// The API client tests run in Node with a stubbed `fetch`; they exercise pure
// request/response handling and never touch a browser or a real server.
export default defineConfig({
  test: {
    environment: 'node',
    include: ['src/**/*.test.ts', 'src/**/*.test.tsx'],
    globals: false,
  },
});
