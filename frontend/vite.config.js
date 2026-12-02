import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
    },
  },
  test: {
    globals: true,
    environment: 'jsdom',
    exclude: ['node_modules/**', 'e2e/**'],
    // One jsdom per worker instead of one per test file (faster; each file
    // still runs in its own context)
    pool: 'vmThreads',
    setupFiles: './src/tests/setup.js',
    // Fixed settings for tests, so they never depend on your own .env file.
    // Page tests use the pretend backend (mock mode); API tests switch to live mode.
    env: {
      VITE_API_BASE_URL: 'http://backend.test',
      VITE_API_PREFIX: '/api',
      VITE_USE_MOCK_DATA: 'true',
    },
  },
})
