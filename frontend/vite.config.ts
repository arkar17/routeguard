import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The browser only ever talks to /api on its own origin. In development Vite
// proxies it to Django; provider credentials never reach the frontend.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  // MapLibre GL alone is ~1 MB minified (~280 KB gzip); the default 500 KB warning is noise here.
  build: { chunkSizeWarningLimit: 1600 },
  server: {
    proxy: {
      '/api': {
        target: process.env.ROUTEGUARD_API_URL ?? 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
})
