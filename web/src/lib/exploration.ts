import type { LocationQuery, LocationQueryRaw } from 'vue-router'

import type { PricePoint } from '../api/types'

export function queryText(query: LocationQuery, key: string): string | null {
  const value = query[key]
  return typeof value === 'string' ? value : null
}

export function queryDate(query: LocationQuery, key: string): string {
  const value = queryText(query, key)
  if (value === null || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return ''
  const [year, month, day] = value.split('-').map(Number)
  const parsed = new Date(Date.UTC(year, month - 1, day))
  return parsed.getUTCFullYear() === year
    && parsed.getUTCMonth() === month - 1
    && parsed.getUTCDate() === day
    ? value
    : ''
}

export function queryPage(query: LocationQuery, key: string, fallback: number): number {
  const value = queryText(query, key)
  if (value === null || !/^\d+$/.test(value)) return fallback
  const parsed = Number(value)
  return Number.isSafeInteger(parsed) && parsed > 0 ? parsed : fallback
}

export function compactQuery(values: Record<string, string | number | null | undefined>): LocationQueryRaw {
  return Object.fromEntries(
    Object.entries(values)
      .filter(([, value]) => value !== null && value !== undefined && value !== '')
      .map(([key, value]) => [key, String(value)]),
  )
}

export function dateRangeIsValid(startDate: string, endDate: string): boolean {
  return startDate === '' || endDate === '' || startDate <= endDate
}

export function formatChineseDate(value: string): string {
  const [year, month, day] = value.split('-').map(Number)
  return `${year}年${month}月${day}日`
}

function paddedDate(year: number, month: number, day: number): string {
  return [
    year.toString().padStart(4, '0'),
    month.toString().padStart(2, '0'),
    day.toString().padStart(2, '0'),
  ].join('-')
}

export function localIsoDate(value: Date): string {
  return paddedDate(value.getFullYear(), value.getMonth() + 1, value.getDate())
}

export function calendarRangeStart(endDate: string, range: '1m' | '3m' | '1y'): string {
  const [year, month, day] = endDate.split('-').map(Number)
  const monthsToSubtract = range === '1y' ? 12 : range === '3m' ? 3 : 1
  const targetMonthIndex = year * 12 + month - 1 - monthsToSubtract
  const targetYear = Math.floor(targetMonthIndex / 12)
  const targetMonth = targetMonthIndex - targetYear * 12 + 1
  const lastDay = new Date(Date.UTC(targetYear, targetMonth, 0)).getUTCDate()
  return paddedDate(targetYear, targetMonth, Math.min(day, lastDay))
}

export function fillMissingMonths(points: readonly PricePoint[]): Array<PricePoint | null> {
  if (points.length < 2) return [...points]
  const byMonth = new Map(points.map((point) => [point.date.slice(0, 7), point]))
  const [startYear, startMonth] = points[0].date.slice(0, 7).split('-').map(Number)
  const [endYear, endMonth] = points.at(-1)!.date.slice(0, 7).split('-').map(Number)
  const result: Array<PricePoint | null> = []
  let year = startYear
  let month = startMonth
  while (year < endYear || (year === endYear && month <= endMonth)) {
    const key = `${year.toString().padStart(4, '0')}-${month.toString().padStart(2, '0')}`
    result.push(byMonth.get(key) ?? null)
    month += 1
    if (month === 13) {
      year += 1
      month = 1
    }
  }
  return result
}

export function monthLabel(point: PricePoint | null, index: number, points: readonly PricePoint[]): string {
  if (point) return point.date
  const first = points[0]
  const [yearValue, monthValue] = first.date.slice(0, 7).split('-').map(Number)
  const offset = monthValue - 1 + index
  const year = yearValue + Math.floor(offset / 12)
  const month = (offset % 12) + 1
  return `${year.toString().padStart(4, '0')}-${month.toString().padStart(2, '0')}-01`
}
