import { describe, expect, it } from 'vitest'

import { formatPrice } from '../src/lib/format-price'


describe('价格显示格式', () => {
  it.each([
    ['40.0000', '40.00'],
    ['51.2500', '51.25'],
    ['53.1235', '53.12'],
    [14, '14.00'],
  ])('把 %s 显示为两位小数', (value, expected) => {
    expect(formatPrice(value)).toBe(expected)
  })

  it('无效值保持原文本，避免误显示为价格', () => {
    expect(formatPrice('暂无数据')).toBe('暂无数据')
  })

  it('空价格显示占位符，不误显示为零', () => {
    expect(formatPrice(null)).toBe('—')
  })
})
