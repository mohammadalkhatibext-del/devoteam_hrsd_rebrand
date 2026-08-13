import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import path from 'path'
import { fileURLToPath } from 'url'

const __dirname = path.dirname(fileURLToPath(import.meta.url))

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
    extensions: ['.jsx', '.js', '.tsx', '.ts'],
  },
  build: {
    rollupOptions: {
      output: {
        // Split heavy third-party libraries into their own chunks so the
        // initial bundle delivered over 3G stays small and the cache hit
        // rate stays high across deploys that don't touch these deps.
        manualChunks: {
          react: ['react', 'react-dom', 'react-router-dom'],
          markdown: ['marked', 'dompurify'],
        },
      },
    },
  },
  server: {
    host: true,
    port: 3000,
    proxy: backendProxy(),
  },
  preview: {
    host: true,
    port: 3000,
    proxy: backendProxy(),
  },
})

function backendProxy() {
  return {
    '/api': {
      target: 'http://localhost:8000',
      changeOrigin: true,
      rewrite: (path) => path.replace(/^\/api/, ''),
      // Extend timeout so long SSE streams aren't killed mid-generation
      proxyTimeout: 300_000,
      timeout: 300_000,
    },
    '/schedulingagent': {
      target: 'http://localhost:8000',
      changeOrigin: true,
      // no rewrite — path already matches the backend route prefix
    },
    '/tasks-manager': {
      target: 'http://localhost:8000',
      changeOrigin: true,
    },
  }
}

