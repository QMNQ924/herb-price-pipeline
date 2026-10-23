import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

interface PackageManifest {
  scripts: Record<string, string>
  engines?: Record<string, string>
  packageManager?: string
}

interface TypeScriptConfig {
  compilerOptions?: {
    types?: string[]
  }
  include?: string[]
}

function readText(path: string): string {
  return readFileSync(new URL(path, import.meta.url), 'utf8')
}

function readJson<T>(path: string): T {
  return JSON.parse(readText(path)) as T
}

describe('前端工程边界', () => {
  it('生产入口不全量注册或加载 Element Plus', () => {
    const mainSource = readText('../src/main.ts')

    expect(mainSource).not.toContain("from 'element-plus'")
    expect(mainSource).not.toContain('element-plus/dist/index.css')
    expect(mainSource).not.toContain('.use(ElementPlus)')
  })

  it('生产、Node 与测试 TypeScript 配置相互隔离', () => {
    const application = readJson<TypeScriptConfig>('../tsconfig.json')
    const node = readJson<TypeScriptConfig>('../tsconfig.node.json')
    const test = readJson<TypeScriptConfig>('../tsconfig.test.json')

    expect(application.compilerOptions?.types).toEqual(['vite/client'])
    expect(application.include).toEqual(['src/**/*.ts', 'src/**/*.vue'])
    expect(node.compilerOptions?.types).toEqual(['node'])
    expect(node.include).toEqual(['vite.config.ts'])
    expect(test.compilerOptions?.types).toEqual(['vite/client', 'vitest/globals', 'node'])
    expect(test.include).toEqual([
      'tests/**/*.ts',
      'e2e/**/*.ts',
      'playwright.config.ts',
      'src/**/*.ts',
      'src/**/*.vue',
    ])
  })

  it('脚本检查三类 TypeScript 项目并声明运行环境', () => {
    const manifest = readJson<PackageManifest>('../package.json')

    expect(manifest.scripts.typecheck).toContain('tsconfig.json')
    expect(manifest.scripts.typecheck).toContain('tsconfig.node.json')
    expect(manifest.scripts.typecheck).toContain('tsconfig.test.json')
    expect(manifest.scripts.build).toBe('npm run typecheck && vite build')
    expect(manifest.engines?.node).toBe('>=22.12.0')
    expect(manifest.packageManager).toMatch(/^npm@\d+\.\d+\.\d+$/u)
  })

  it('单元测试加载统一环境且端到端测试由项目本地服务独立启动', () => {
    const viteSource = readText('../vite.config.ts')
    const playwrightSource = readText('../playwright.config.ts')
    const globalTeardownSource = readText('../e2e/global-teardown.ts')
    const manifest = readJson<PackageManifest>('../package.json')
    const test = readJson<TypeScriptConfig>('../tsconfig.test.json')

    expect(viteSource).toContain("setupFiles: './tests/setup.ts'")
    const viteLauncher = readText('../e2e/start-vite.mjs')

    expect(playwrightSource).toContain("command: 'node ./e2e/start-vite.mjs'")
    expect(playwrightSource).toContain("globalTeardown: './e2e/global-teardown.ts'")
    expect(viteLauncher).toContain("from 'vite'")
    expect(globalTeardownSource).toContain('AbortSignal.timeout(')
    expect(playwrightSource).toContain('reuseExistingServer: false')
    expect(manifest.scripts['test:e2e']).toBe('playwright test')
    expect(test.include).toEqual([
      'tests/**/*.ts',
      'e2e/**/*.ts',
      'playwright.config.ts',
      'src/**/*.ts',
      'src/**/*.vue',
    ])
  })

  it('本地开发时把接口请求转发到后端而不是回退为页面文档', () => {
    const viteSource = readText('../vite.config.ts')

    expect(viteSource).toContain("'/api/v1':")
    expect(viteSource).not.toMatch(/^\s*['"]\/api['"]\s*:/mu)
    expect(viteSource).toContain("target: 'http://127.0.0.1:8000'")
  })

  it('忽略本地环境、日志、覆盖率和端到端测试产物', () => {
    const webIgnore = readText('../.gitignore')
    const dockerIgnore = readText('../../.dockerignore')

    for (const entry of [
      '.env*.local',
      '*.log',
      'coverage/',
      'playwright-report/',
      'test-results/',
    ]) {
      expect(webIgnore).toContain(entry)
    }
    for (const entry of [
      'web/node_modules',
      'web/dist',
      'web/.tmp',
      'web/coverage',
      'web/playwright-report',
      'web/test-results',
    ]) {
      expect(dockerIgnore).toContain(entry)
    }
  })
})
