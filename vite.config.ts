import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import tailwind from '@tailwindcss/vite'
import { readFile, writeFile } from 'node:fs/promises'

function backendOrigin(value: string) {
  const url = new URL(value)
  const local = ['localhost', '127.0.0.1', '[::1]'].includes(url.hostname)
  if ((url.protocol !== 'https:' && !(local && url.protocol === 'http:')) ||
      url.username || url.password || url.search || url.hash ||
      !['/', '/api', '/api/'].includes(url.pathname) || !/^[a-z0-9.\-:\[\]]+$/i.test(url.host)) {
    throw new Error('VITE_API_URL debe ser el origen HTTPS del backend, con /api opcional.')
  }
  return url.origin
}

export default defineConfig(({ mode, command }) => {
  const env = loadEnv(mode, process.cwd(), 'VITE_')
  const raw = (process.env.VITE_API_URL ?? env.VITE_API_URL ?? '').trim()
  if (command === 'build' && !raw) {
    throw new Error('Falta VITE_API_URL. En Coolify configurala como variable de compilación.')
  }
  const origin = raw ? backendOrigin(raw) : ''
  return {
    plugins: [react(), tailwind(), {
      name: 'stul-server',
      async writeBundle() {
        const source = await readFile('nginx.conf', 'utf8')
        await writeFile('dist/nginx.conf', source.replaceAll('__API__', origin))
      },
    }],
    define: { __API_ORIGIN__: JSON.stringify(origin) },
    server: {
      proxy: {
        '/api': 'http://127.0.0.1:8182',
        '/admin': 'http://127.0.0.1:8182',
      },
    },
    build: {
      rollupOptions: {
        output: {
          manualChunks(id: string) {
            if (id.includes('/node_modules/three/build/')) return 'three'
          },
        },
      },
    },
  }
})
