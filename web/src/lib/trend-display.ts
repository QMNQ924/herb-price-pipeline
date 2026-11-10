import { formatPrice } from './format-price'

export interface DisplayTrendPoint {
  date: string
  price: number
}

function finitePrices(prices: readonly (number | null)[]): number[] {
  return prices.filter((price): price is number => price !== null && Number.isFinite(price))
}

export function priceAxisBounds(prices: readonly (number | null)[]): { min: number; max: number } | undefined {
  const values = finitePrices(prices)
  if (!values.length) return undefined
  const minimum = Math.min(...values)
  const maximum = Math.max(...values)
  const span = maximum - minimum
  const magnitude = Math.max(Math.abs(minimum), Math.abs(maximum))
  const padding = span > 0 ? Math.max(span * 0.15, magnitude * 0.0005, 0.01) : Math.max(magnitude * 0.02, 0.5)
  return {
    min: minimum >= 0 ? Math.max(0, minimum - padding) : minimum - padding,
    max: maximum + padding,
  }
}

export function priceRangeNote(prices: readonly (number | null)[], label = '真实'): string {
  const values = finitePrices(prices)
  if (!values.length) return ''
  if (values.length === 1) return `${label}价格 ${formatPrice(values[0])} 元。当前范围仅一个报价，无法判断变化。`
  const minimum = Math.min(...values)
  const maximum = Math.max(...values)
  const amplitude = maximum - minimum
  const percentage = minimum > 0 ? `（相对最低价 ${formatPrice(amplitude / minimum * 100)}%）` : ''
  return `${label}价格范围 ${formatPrice(minimum)}–${formatPrice(maximum)} 元；${label}波动幅度 ${formatPrice(amplitude)} 元${percentage}。`
    + (amplitude === 0 ? '当前范围报价未变化。' : '')
}

// A standalone teaching scenario: no market dates, source prices, or random values.
export function createSeasonalDemoPoints(): DisplayTrendPoint[] {
  return Array.from({ length: 24 }, (_, index) => ({
    date: `演示第${index + 1}期`,
    price: Number((100 + 14 * Math.sin(index * Math.PI / 6) + 4 * Math.sin(index * Math.PI / 3 + 0.6)).toFixed(2)),
  }))
}
