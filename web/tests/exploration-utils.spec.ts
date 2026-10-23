import { describe, expect, it } from 'vitest'

import { calendarRangeStart, localIsoDate } from '../src/lib/exploration'

describe('价格查询日历日期', () => {
  it('月末回退时钳制到目标月最后一天', () => {
    expect(calendarRangeStart('2026-03-31', '1m')).toBe('2026-02-28')
    expect(calendarRangeStart('2026-05-31', '3m')).toBe('2026-02-28')
  })

  it('闰日回退一年时钳制到非闰年二月末', () => {
    expect(calendarRangeStart('2024-02-29', '1y')).toBe('2023-02-28')
  })

  it('使用本地日历日期而不是协调世界时日期', () => {
    expect(localIsoDate(new Date(2026, 0, 2, 0, 30))).toBe('2026-01-02')
  })
})
