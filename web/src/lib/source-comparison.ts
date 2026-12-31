export const sources = [
  { key: 'zyctd', name: '中药材天地网', color: '#1f684b', style: 'solid' },
  { key: 'kmzyw', name: '康美中药网', color: '#b5651d', style: 'dashed' },
  { key: 'yt1998', name: '药通网', color: '#3459a0', style: 'dotted' },
] as const

export type Source = typeof sources[number]['key']
export interface Group {
  herb: string
  market: string
  origin: string
  spec: string
  units: Partial<Record<Source, string | null>>
  quotes: Record<string, Partial<Record<Source, number>>>
}
export interface Basket {
  herb: string
  market: string
  origin: string
  offers: { source: Source; spec: string; unit: string | null; quotes: Record<string, number> }[]
}
export interface ComparisonReport {
  generated: string
  unitVerifiedOn?: string
  groups: Group[]
  baskets?: Basket[]
  origins: { product: string; date: string; place: string; price: string; unit: string; url: string }[]
  originCollected: string | null
  weekly?: {
    periods: { start: string; end: string; url: string }[]
    items: { herb: string; spec: string; prices: number[] }[]
  } | null
}

export const weeklySource = '新华·中国（定西）中药材指数'
export const prices = new Intl.NumberFormat('zh-CN', {
  useGrouping: false, minimumFractionDigits: 2, maximumFractionDigits: 4,
})
export const unitText = (unit?: string | null) => unit || '元 · 重量待核'
export const sortText = (a: string, b: string) => a.localeCompare(b, 'zh-CN')
export const distinct = (items: string[]) => [...new Set(items)].sort(sortText)

export function quoteCount(group: Group, day: string) {
  return Object.keys(group.quotes[day] ?? {}).length
}

// Resolve up to four decimal places in integer ticks before subtracting.
export function spread(group: Group, day: string) {
  const values: number[] = []
  for (const { key } of sources) {
    const price = group.quotes[day]?.[key]
    if (price == null) continue
    if (group.units[key] !== '元/千克' || !Number.isFinite(price) || price <= 0) return null
    values.push(Math.round(price * 10000))
  }
  const low = Math.min(...values)
  if (values.length < 2 || low === 0) return null
  const diff = Math.max(...values) - low
  return { gap: diff / 10000, percent: Math.round(diff * 10000 / low) / 100 }
}

// Choose the latest date with the widest same-spec coverage, even if a site has a newer quote.
export function calendar(groups: Group[]) {
  const coverage = new Map<string, number>()
  for (const group of groups) {
    for (const day of Object.keys(group.quotes)) {
      coverage.set(day, Math.max(coverage.get(day) ?? 0, quoteCount(group, day)))
    }
  }
  const dates = [...coverage.keys()].sort().reverse()
  const best = Math.max(...coverage.values())
  return { dates, defaultDay: dates.find(day => coverage.get(day) === best) ?? '' }
}

type Cell = string | number | null

export function downloadCsv(name: string, rows: Cell[][]) {
  function escapeCell(value: Cell) {
    if (typeof value === 'number') return String(value)
    const text = (value ?? '').replace(/^\s*[=+@-]/, "'$&")
    return '"' + text.replaceAll('"', '""') + '"'
  }
  const csv = rows.map(row => row.map(escapeCell).join(',')).join('\r\n')
  const link = document.createElement('a')
  const url = URL.createObjectURL(new Blob(['\ufeff', csv], { type: 'text/csv;charset=utf-8' }))
  link.href = url
  link.download = name + '.csv'
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1500)
}

export function exportQuotes(name: string, entries: { group: Group; date: string }[]) {
  const headers = sources.flatMap(s => [s.name, s.name + '单位', s.name + '状态'])
  const rows = entries.map(({ group, date }) => {
    const columns = sources.flatMap(({ key }) => {
      if (!Object.hasOwn(group.units, key)) return ['', '', '未匹配']
      const price = group.quotes[date]?.[key]
      return [price ?? '', unitText(group.units[key]), price == null ? '缺报' : '有报价']
    })
    const delta = spread(group, date)
    return [date, group.herb, group.market, group.origin, group.spec, ...columns, delta?.gap ?? '', delta?.percent ?? '']
  })
  downloadCsv(name, [['日期', '药材', '市场', '产地', '规格', ...headers, '价差（元/千克）', '相对价差（%）'], ...rows])
}
