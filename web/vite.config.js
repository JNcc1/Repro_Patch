import { defineConfig } from 'vite'

export default defineConfig({
  server: { proxy: { '/api': process.env.REPRO_API || 'http://127.0.0.1:8000' } },
  esbuild: { jsx: 'automatic' },
})
