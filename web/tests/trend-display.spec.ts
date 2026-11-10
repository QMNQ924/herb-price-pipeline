import { describe, expect, it } from 'vitest'

import { createSeasonalDemoPoints, priceAxisBounds, priceRangeNote } from '../src/lib/trend-display'

describe('价格范围与独立演示数据', () => {
  it('忽略缺失和非有限价格，不把缺失月当成零', () => {
    expect(priceAxisBounds([null, Number.NaN, Infinity])).toBeUndefined()
    expect(priceRangeNote([null, Number.NaN])).toBe('')
    expect(priceAxisBounds([100, null, 101])?.min).toBeGreaterThan(99)
  })

  it('零值与单点有可用纵轴，但单个报价不声称走势未变化', () => {
    const zero = priceAxisBounds([0, 0])!
    expect(zero.min).toBe(0)
    expect(zero.max).toBeGreaterThan(0)
    expect(priceRangeNote([100])).toContain('仅一个报价，无法判断变化')
    expect(priceRangeNote([100])).not.toContain('报价未变化')
    expect(priceRangeNote([0, 0])).not.toContain('NaN')
    expect(priceRangeNote([0, 0])).not.toContain('Infinity')
  })

  it('只变纵轴边界，不修改真实数值；负值也保留在范围内', () => {
    const original = Object.freeze([-2, 0, 1])
    const bounds = priceAxisBounds(original)!
    expect(bounds.min).toBeLessThan(-2)
    expect(bounds.max).toBeGreaterThan(1)
    expect(original).toEqual([-2, 0, 1])
  })

  it('每次提供独立且确定的合成数据，不接受真实行情作为输入', () => {
    const first = createSeasonalDemoPoints()
    const second = createSeasonalDemoPoints()
    expect(first).toEqual(second)
    expect(first).not.toBe(second)
    first[0].price = 0
    expect(second[0].price).toBeGreaterThan(0)
    expect(second).toHaveLength(24)
    expect(second.every(point => point.date.startsWith('演示第'))).toBe(true)
  })
})
