/// <reference types="vitest/config" />
import { fileURLToPath, URL } from 'node:url'

import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig, loadEnv } from 'vite'

import { SPA_SECURITY_HEADERS } from './src/lib/csp.ts'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, '..', 'VITE_')
  const apiUrl = env.VITE_API_URL ?? 'http://localhost:8000/api/v1'
  const apiOrigin = /^https?:/.test(apiUrl) ? new URL(apiUrl).origin : null
  const headers = SPA_SECURITY_HEADERS(apiOrigin)
  return {
    plugins: [react(), tailwindcss()],
    // One .env at the repo root; Vite only exposes VITE_* variables to the browser bundle.
    envDir: '..',
    resolve: {
      alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) },
    },
    // docs/ (one level up) is bundled into the About page.
    // Dev server: CSP omitted (Vite's HMR client injects inline script); preview = production.
    server: { port: 5173, strictPort: true, host: true, fs: { allow: ['..'] } },
    preview: { port: 4173, strictPort: true, headers },
    // Plotly (~4.6 MB) is its own lazily loaded chunk, fetched only when a chart is shown.
    build: { chunkSizeWarningLimit: 5000 },
    test: {
      environment: 'jsdom',
      globals: true,
      setupFiles: ['./src/test/setup.ts'],
      include: ['src/**/*.test.{ts,tsx}'],
      css: false,
      testTimeout: 20000,
    },
  }
})
