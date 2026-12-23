import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
// Defensive: force every react import to the root React 19 copy so a nested
// react (e.g. from a linked @omega-os/ui dev tree) can never cause
// "React Element from an older version of React" runtime errors.
const reactRoot = path.resolve(__dirname, 'node_modules/react')
const reactDomRoot = path.resolve(__dirname, 'node_modules/react-dom')

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  resolve: {
    dedupe: ['react', 'react-dom'],
    alias: [
      { find: /^react-dom$/, replacement: reactDomRoot },
      { find: /^react-dom\//, replacement: `${reactDomRoot}/` },
      { find: /^react$/, replacement: reactRoot },
      { find: /^react\//, replacement: `${reactRoot}/` },
    ],
  },
  server: {
    // @omega-os/ui is vendored as a tarball (vendor/) and installed into node_modules,
    // so its self-hosted @fontsource files are served from node_modules.
    fs: {
      allow: [path.resolve(__dirname, '..')],
    },
    proxy: {
      '/simulate': 'http://localhost:8000',
      '/scenarios': 'http://localhost:8000',
      '/health': 'http://localhost:8000',
      '/ws': { target: 'ws://localhost:8000', ws: true },
    },
  },
})
