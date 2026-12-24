import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
// Preserve the browser's Host for the API's same-origin check.
const proxy = { '/api': { target: process.env.API_TARGET || 'http://127.0.0.1:8000', changeOrigin: false } }
export default defineConfig({
  plugins: [react()],
  server: { host: '127.0.0.1', port: 15173, strictPort: true, proxy },
  preview: { host: '127.0.0.1', port: 15174, strictPort: true, proxy },
})
