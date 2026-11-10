import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { DashboardTrend, PredictionForecast } from '../src/api/types'
import PriceTrendChart from '../src/components/PriceTrendChart.vue'
import PriceHistoryChart from '../src/components/PriceHistoryChart.vue'
import PredictionChart from '../src/components/PredictionChart.vue'

enableAutoUnmount(afterEach)

const chartMocks = vi.hoisted(() => ({ setOption: vi.fn(), resize: vi.fn(), dispose: vi.fn() }))
vi.mock('../src/lib/echarts', () => ({ initChart: () => chartMocks }))

interface ChartOption {
  yAxis: { min: number; max: number; scale: boolean }
  xAxis: { data: string[] }
  series: Array<{ data: Array<number | null>; smooth?: boolean }>
  tooltip: { formatter: (params: Array<{ axisValue: string; data: number }>) => string }
}

function latestOption(): ChartOption {
  return chartMocks.setOption.mock.calls.at(-1)![0] as ChartOption
}

function trend(prices = ['100.00', '100.00', '101.00', '100.50']): DashboardTrend {
  return {
    range: '1y', currency: 'CNY', display_unit: '元',
    points: prices.map((price, index) => ({ date: `2026-03-0${index + 1}`, price, label: price })),
  }
}

beforeEach(() => { vi.clearAllMocks() })

describe('真实行情与模拟演示的边界', () => {
  it('默认展示原始价格与非平滑折线，并说明可见范围和真实振幅', async () => {
    const source = trend()
    const wrapper = mount(PriceTrendChart, { props: { trend: source, range: '1y' } })
    await flushPromises()

    expect(wrapper.get('button[name="真实行情"]').attributes('aria-pressed')).toBe('true')
    expect(wrapper.get('button[name="模拟演示"]').attributes('aria-pressed')).toBe('false')
    expect(latestOption().series[0].data).toEqual([100, 100, 101, 100.5])
    expect(latestOption().series[0].smooth).toBe(false)
    expect(latestOption().yAxis.scale).toBe(true)
    expect(latestOption().yAxis.min).toBeGreaterThan(90)
    expect(latestOption().yAxis.min).toBeLessThan(100)
    expect(latestOption().yAxis.max).toBeGreaterThan(101)
    expect(wrapper.text()).toContain('纵轴按当前范围缩放')
    expect(wrapper.text()).toContain('真实价格范围 100.00–101.00 元')
    expect(wrapper.text()).toContain('真实波动幅度 1.00 元')
    expect(wrapper.find('[data-testid="simulation-banner"]').exists()).toBe(false)
  })

  it('恒定报价保持水平并直说范围内无价格变化', async () => {
    const wrapper = mount(PriceTrendChart, { props: { trend: trend(['100', '100', '100']), range: '1y' } })
    await flushPromises()

    expect(latestOption().series[0].data).toEqual([100, 100, 100])
    expect(latestOption().yAxis.min).toBeLessThan(100)
    expect(latestOption().yAxis.max).toBeGreaterThan(100)
    expect(wrapper.text()).toContain('当前范围报价未变化')
    expect(wrapper.text()).toContain('真实波动幅度 0.00 元')
  })

  it('模拟必须显式开启，并在状态、图内、提示和读屏明细持续标注', async () => {
    const source = trend()
    const original = JSON.stringify(source)
    const wrapper = mount(PriceTrendChart, { props: { trend: source, range: '1y' } })
    await flushPromises()
    await wrapper.get('button[name="模拟演示"]').trigger('click')
    await flushPromises()

    expect(wrapper.get('button[name="模拟演示"]').attributes('aria-pressed')).toBe('true')
    expect(wrapper.get('[data-testid="simulation-banner"]').text()).toContain('模拟演示 · 非真实行情')
    expect(wrapper.get('[data-testid="simulation-watermark"]').text()).toContain('模拟演示 · 非真实行情')
    expect(wrapper.get('[role="img"]').attributes('aria-label')).toContain('模拟演示')
    expect(wrapper.find('[aria-label="历史价格明细"]').exists()).toBe(false)
    const details = wrapper.get('[aria-label="模拟演示价格明细，非真实行情"]')
    expect(details.findAll('li').length).toBeGreaterThan(12)
    expect(details.findAll('li').every(item => item.text().includes('模拟价格'))).toBe(true)
    const option = latestOption()
    expect(option.series[0].data).not.toEqual(source.points.map(point => Number(point.price)))
    expect(new Set(option.series[0].data).size).toBeGreaterThan(10)
    expect(option.xAxis.data.every(label => label.startsWith('演示第'))).toBe(true)
    expect(option.tooltip.formatter([{ axisValue: option.xAxis.data[0], data: option.series[0].data[0]! }]))
      .toContain('模拟演示 · 非真实行情')
    expect(wrapper.text()).toContain('不参与预测或导出')
    expect(JSON.stringify(source)).toBe(original)
    expect(wrapper.emitted()).not.toHaveProperty('update:trend')

    await wrapper.get('button[name="真实行情"]').trigger('click')
    await flushPromises()
    expect(latestOption().series[0].data).toEqual([100, 100, 101, 100.5])
    expect(wrapper.find('[data-testid="simulation-banner"]').exists()).toBe(false)
  })

  it('模拟数据固定可复现，重新进入时不改变真实数据', async () => {
    const wrapper = mount(PriceTrendChart, { props: { trend: trend(), range: '1y' } })
    await flushPromises()
    await wrapper.get('button[name="模拟演示"]').trigger('click')
    await flushPromises()
    const first = latestOption().series[0].data.slice()
    await wrapper.get('button[name="真实行情"]').trigger('click')
    await wrapper.get('button[name="模拟演示"]').trigger('click')
    await flushPromises()
    expect(latestOption().series[0].data).toEqual(first)
  })

  it('加载刷新和更换药材数据后都恢复真实行情', async () => {
    const wrapper = mount(PriceTrendChart, { props: { trend: trend(), range: '1y' } })
    await flushPromises()
    await wrapper.get('button[name="模拟演示"]').trigger('click')
    await wrapper.setProps({ loading: true })
    expect(wrapper.get('button[name="真实行情"]').attributes('aria-pressed')).toBe('true')
    expect(wrapper.get('button[name="模拟演示"]').attributes('disabled')).toBeDefined()
    await wrapper.setProps({ loading: false })
    await wrapper.get('button[name="模拟演示"]').trigger('click')
    await wrapper.setProps({ trend: trend(['45', '46']) })
    await flushPromises()
    expect(wrapper.get('button[name="真实行情"]').attributes('aria-pressed')).toBe('true')
    expect(latestOption().series[0].data).toEqual([45, 46])
  })

  it('切换时间范围立即离开模拟，并等待真实响应', async () => {
    const wrapper = mount(PriceTrendChart, { props: { trend: trend(), range: '1y' } })
    await flushPromises()
    await wrapper.get('button[name="模拟演示"]').trigger('click')
    await wrapper.get('button[name="1月"]').trigger('click')
    expect(wrapper.emitted('update:range')).toEqual([['1m']])
    expect(wrapper.get('button[name="真实行情"]').attributes('aria-pressed')).toBe('true')
    await wrapper.setProps({ range: '1m' })
    expect(wrapper.get('.chart-wrap').classes()).toContain('is-hidden')
  })

  it('错误或空数据不能用模拟掩盖，错误后仍提供真实重试', async () => {
    const wrapper = mount(PriceTrendChart, { props: { trend: trend(), range: '1y' } })
    await flushPromises()
    await wrapper.get('button[name="模拟演示"]').trigger('click')
    await wrapper.setProps({ error: '请求失败，请稍后重试' })
    expect(wrapper.get('[role="alert"]').text()).toContain('请求失败')
    expect(wrapper.get('button[name="模拟演示"]').attributes('disabled')).toBeDefined()
    expect(wrapper.find('[data-testid="simulation-banner"]').exists()).toBe(false)
    expect(wrapper.find('[aria-label="模拟演示价格明细，非真实行情"]').exists()).toBe(false)
    expect(wrapper.get('.chart-wrap').classes()).toContain('is-hidden')
    await wrapper.get('button[name="重新加载趋势"]').trigger('click')
    expect(wrapper.emitted('retry')).toHaveLength(1)
    await wrapper.setProps({ error: null, trend: trend([]) })
    expect(wrapper.get('button[name="模拟演示"]').attributes('disabled')).toBeDefined()
    expect(wrapper.text()).toContain('当前范围暂无历史价格数据')
  })
})

describe('其它价格图保持真实量级', () => {
  it('历史价格图缩放纵轴并保留重复报价与缺月断线', async () => {
    const wrapper = mount(PriceHistoryChart, { props: {
      trend: { points: [
        { date: '2026-01-01', price: '100', label: '100' },
        { date: '2026-03-01', price: '101', label: '101' },
      ], currency: 'CNY', display_unit: '元' }, granularity: 'month',
    } })
    await flushPromises()
    expect(latestOption().series[0].data).toEqual([100, null, 101])
    expect(latestOption().series[0].smooth).toBe(false)
    expect(latestOption().yAxis.min).toBeGreaterThan(90)
    expect(wrapper.text()).toContain('纵轴按当前范围缩放')
  })

  it('预测图缩放时覆盖历史、预测、最近值基线及区间的全部绝对价格', async () => {
    const forecast: PredictionForecast = {
      model_label: '周预测', data_as_of: '2026-03-01', horizon_weeks: 1, is_stale: false,
      baseline_price: '98', weather_complete: true, history: [{ date: '2026-03-01', price: '100' }],
      context: { source: '天地网', herb: '党参', market: '亳州', origin: '甘肃', specification: '统货' },
      validation: { sample_count: 20, mae: 1, baseline_mae: 1, changed_mae: 1, baseline_changed_mae: 1 },
    }
    const wrapper = mount(PredictionChart, { props: { forecast, points: [
      { target_date: '2026-03-08', predicted_price: '101', lower_price: '99', upper_price: '105' },
    ] } })
    await flushPromises()
    expect(latestOption().yAxis.min).toBeLessThan(98)
    expect(latestOption().yAxis.min).toBeGreaterThan(90)
    expect(latestOption().yAxis.max).toBeGreaterThan(105)
    expect(wrapper.text()).toContain('纵轴按当前范围缩放')
    expect(wrapper.text()).not.toContain('模拟')
  })
})
