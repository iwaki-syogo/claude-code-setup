import { defineConfig } from 'vitest/config';

// Scoped vitest config for tests/ only (the root vitest.config.ts runs the same
// files). Run with: `npx vitest run -c tests/vitest.config.ts`.
export default defineConfig({
  test: {
    include: ['tests/**/*.test.ts'],
    environment: 'node',
  },
});
