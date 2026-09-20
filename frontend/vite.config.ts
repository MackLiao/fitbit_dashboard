import { defineConfig } from 'vitest/config'
import { loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

export function apiProxyTarget(variables: Record<string, string | undefined>): string {
  return variables.VITE_API_PROXY_TARGET?.trim() || 'http://127.0.0.1:8000'
}

export default defineConfig(({ mode }) => {
  const variables = loadEnv(mode, '.', 'VITE_')

  return {
    plugins: [react()],
    server: {
      host: '127.0.0.1',
      port: 5173,
      strictPort: true,
      proxy: {
        '/api': {
          target: apiProxyTarget(variables),
          changeOrigin: true,
        },
      },
    },
    test: {
      environment: 'jsdom',
      setupFiles: './src/test/setup.ts',
      css: true,
    },
  }
})
