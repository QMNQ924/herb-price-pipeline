import { createServer } from 'vite'

const host = '127.0.0.1'
const port = 4173
let closing = false
let server

async function shutdown() {
  if (closing) return
  closing = true
  await server?.close()
  process.exit(0)
}

server = await createServer({
  configFile: './vite.config.ts',
  server: { host, port, strictPort: true },
  plugins: [
    {
      name: '端到端测试服务关闭入口',
      configureServer(viteServer) {
        viteServer.middlewares.use('/__playwright_shutdown__', (request, response, next) => {
          if (request.method !== 'POST') {
            next()
            return
          }
          response.statusCode = 204
          response.end()
          setTimeout(() => void shutdown(), 0)
        })
      },
    },
  ],
})

process.once('SIGINT', () => void shutdown())
process.once('SIGTERM', () => void shutdown())
await server.listen()
server.printUrls()
