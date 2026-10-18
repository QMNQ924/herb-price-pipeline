import { readFileSync } from 'node:fs'
import { afterAll, beforeAll, describe, expect, it } from 'vitest'

function readText(path: string): string {
  return readFileSync(new URL(path, import.meta.url), 'utf8')
}

const tokenCss = readText('../src/styles/tokens.css')
let styleElement: HTMLStyleElement

function token(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim()
}

function rule(selector: string): CSSStyleRule | undefined {
  return Array.from(styleElement.sheet?.cssRules ?? [])
    .filter((candidate): candidate is CSSStyleRule => candidate instanceof CSSStyleRule)
    .find((candidate) => candidate.selectorText === selector)
}

function rgb(hex: string): [number, number, number] {
  const digits = hex.slice(1)
  const normalized = digits.length === 3 ? digits.split('').map((digit) => digit.repeat(2)).join('') : digits
  return [0, 2, 4].map((offset) => Number.parseInt(normalized.slice(offset, offset + 2), 16)) as [
    number,
    number,
    number,
  ]
}

function luminance(hex: string): number {
  const channels = rgb(hex).map((channel) => {
    const value = channel / 255
    return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4
  })
  return channels[0] * 0.2126 + channels[1] * 0.7152 + channels[2] * 0.0722
}

function contrast(foreground: string, background: string): number {
  const [lighter, darker] = [luminance(foreground), luminance(background)].sort((a, b) => b - a)
  return (lighter + 0.05) / (darker + 0.05)
}

beforeAll(() => {
  styleElement = document.createElement('style')
  styleElement.textContent = tokenCss
  document.head.append(styleElement)
})

afterAll(() => styleElement.remove())

describe('全局视觉令牌', () => {
  it('固定暖象牙、炭黑、朱砂与金色核心值', () => {
    expect(token('--color-canvas')).toBe('#f8f6f1')
    expect(token('--color-surface')).toBe('#fff')
    expect(token('--color-ink')).toBe('#242321')
    expect(token('--color-muted')).toBe('#8a8378')
    expect(token('--color-line')).toBe('#e4ded5')
    expect(token('--color-primary')).toBe('#a94438')
    expect(token('--color-primary-dark')).toBe('#8f382f')
    expect(token('--color-gold')).toBe('#c69857')
    expect(token('--color-down')).toBe('#41706d')
    expect(token('--radius-card')).toBe('12px')
    expect(token('--shadow-card')).toBe('0 8px 24px rgba(35,31,26,.08)')
  })

  it('设置系统中文字体、内容宽度和减弱动效', () => {
    const mainSource = readText('../src/main.ts')

    expect(token('--font-sans')).toContain('Microsoft YaHei')
    expect(token('--content-max')).toBe('1200px')
    expect(tokenCss).toContain('@media (prefers-reduced-motion: reduce)')
    expect(mainSource).toContain("import './styles/tokens.css'")
  })

  it('使用高对比度焦点环和分层令牌', () => {
    expect(rule(':focus-visible')?.style.getPropertyValue('outline')).toBe(
      '3px solid var(--color-primary-dark)',
    )
    expect(Number(token('--z-page'))).toBeLessThan(Number(token('--z-drawer')))
    expect(Number(token('--z-drawer'))).toBeLessThan(Number(token('--z-header')))
    expect(rule('.app-main')?.style.getPropertyValue('z-index')).toBe('var(--z-page)')
    expect(contrast(token('--color-primary-dark'), token('--color-surface'))).toBeGreaterThanOrEqual(3)
    expect(contrast(token('--color-primary-dark'), token('--color-canvas'))).toBeGreaterThanOrEqual(3)

    const headerSource = readText('../src/components/AppHeader.vue')
    expect(headerSource).toMatch(/\.app-header\s*\{[^}]*z-index:\s*var\(--z-header\)/su)
    expect(headerSource).toMatch(/\.mobile-layer\s*\{[^}]*z-index:\s*var\(--z-drawer\)/su)
  })

  it('14px 禁用与说明文字使用增强对比度', () => {
    const selectorSource = readText('../src/components/HerbSelector.vue')

    expect(selectorSource).toMatch(/select:disabled\s*\{[^}]*color:\s*var\(--color-muted-strong\)/su)
    expect(selectorSource).toMatch(/\.selector-status\s*\{[^}]*color:\s*var\(--color-muted-strong\)/su)
    expect(Number.parseFloat(token('--text-sm')) * 16).toBe(14)
    expect(contrast(token('--color-muted-strong'), token('--color-canvas'))).toBeGreaterThanOrEqual(4.5)
    expect(contrast(token('--color-muted-strong'), token('--color-surface'))).toBeGreaterThanOrEqual(4.5)
  })
})
