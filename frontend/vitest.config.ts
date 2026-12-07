import { defineConfig } from 'vitest/config'

// Kept apart from vite.config.ts so unit tests do not load the PWA and
// alphaTab build plugins, which only matter for the browser bundle.
export default defineConfig({
  // Lets tests import Guitar Pro fixtures with `?inline` to get their bytes.
  assetsInclude: ['**/*.gp'],
  test: {
    include: ['src/**/*.test.ts'],
    environment: 'node',
  },
})
