import vue from '@vitejs/plugin-vue'
import { defineConfig, loadEnv } from 'vite'

// El proxy solo afecta a `npm run dev`/`preview`. En producción Caddy sirve
// dist/ y enruta /api y /archivos al backend, así que no se usa este archivo.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  const proxyTarget = env.VITE_PROXY_TARGET || 'http://127.0.0.1:8000'
  const proxy = {
    '/api': { target: proxyTarget, changeOrigin: true },
    '/archivos': { target: proxyTarget, changeOrigin: true }
  }

  return {
    plugins: [vue()],
    server: {
      allowedHosts: ['dafang.felgve.com', 'localhost'],
      proxy,
      watch: {
        // Evita que Vite vigile temporales de editores y builds de verificación.
        ignored: ['**/.vite-check/**', '**/dist/**', '**/*.tmpdir/**', '**/*.tmp']
      }
    },
    preview: { proxy }
  }
})
