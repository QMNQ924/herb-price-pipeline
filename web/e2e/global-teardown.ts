import type { FullConfig } from '@playwright/test'

export default async function stopLocalVite(config: FullConfig): Promise<void> {
  const configuredBase = config.projects[0]?.use.baseURL
  const baseURL = typeof configuredBase === 'string' ? configuredBase : 'http://127.0.0.1:4173'
  try {
    await fetch(new URL('/__playwright_shutdown__', baseURL), {
      method: 'POST',
      signal: AbortSignal.timeout(1_500),
    })
  } catch {
    // 配置或测试失败时，本地服务可能已经自行停止。
  }
}
