import { fileURLToPath } from 'node:url'
import { preview } from 'vite'

function localPort(value, fallback) {
  const port = value === undefined ? fallback : Number(value)
  if (!Number.isInteger(port) || port < 1024 || port > 65535) throw new Error('Invalid local preview port')
  return port
}
const port = localPort(process.env.HERB_PREVIEW_PORT, 5185)
const apiPort = localPort(process.env.HERB_PREVIEW_API_PORT, 8002)

// Preview the built site against the separately started, read-only local API.
const server = await preview({
  configFile: false,
  root: fileURLToPath(new URL('../', import.meta.url)),
  preview: {
    host: '127.0.0.1',
    port,
    strictPort: true,
    proxy: { '/api/v1': { target: `http://127.0.0.1:${apiPort}`, changeOrigin: true } },
  },
})
server.printUrls()
