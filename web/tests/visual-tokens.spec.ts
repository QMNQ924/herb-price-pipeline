import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

function readText(path: string): string {
  return readFileSync(new URL(path, import.meta.url), 'utf8')
}

describe('全局视觉令牌', () => {
  it('固定暖象牙、炭黑、朱砂与金色核心值', () => {
    const css = readText('../src/styles/tokens.css')

    for (const token of [
      '--color-canvas: #f8f6f1;',
      '--color-surface: #fff;',
      '--color-ink: #242321;',
      '--color-muted: #8a8378;',
      '--color-line: #e4ded5;',
      '--color-primary: #a94438;',
      '--color-primary-dark: #8f382f;',
      '--color-gold: #c69857;',
      '--color-down: #41706d;',
      '--radius-card: 12px;',
      '--shadow-card: 0 8px 24px rgba(35,31,26,.08);',
    ]) {
      expect(css).toContain(token)
    }
  })

  it('设置系统中文字体、内容宽度、键盘焦点与减弱动效', () => {
    const css = readText('../src/styles/tokens.css')
    const mainSource = readText('../src/main.ts')

    expect(css).toContain('Microsoft YaHei')
    expect(css).toContain('max-width: var(--content-max);')
    expect(css).toContain(':focus-visible')
    expect(css).toContain('@media (prefers-reduced-motion: reduce)')
    expect(mainSource).toContain("import './styles/tokens.css'")
  })
})
