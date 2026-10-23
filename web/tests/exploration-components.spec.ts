import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { Herb, HerbFilters, MultiMarketTrendSeries, PriceSummary } from '../src/api/types'
import MultiMarketTrendChart from '../src/components/MultiMarketTrendChart.vue'
import PriceSummaryGrid from '../src/components/PriceSummaryGrid.vue'
import SeriesFilters from '../src/components/SeriesFilters.vue'

enableAutoUnmount(afterEach)

const chartMocks = vi.hoisted(() => {
  const setOption = vi.fn()
  const resize = vi.fn()
  const dispose = vi.fn()
  const initChart = vi.fn(() => ({ setOption, resize, dispose }))
  return { setOption, resize, dispose, initChart }
})

vi.mock('../src/lib/echarts', () => ({ initChart: chartMocks.initChart }))

beforeEach(() => {
  chartMocks.setOption.mockReset()
  chartMocks.resize.mockReset()
  chartMocks.dispose.mockReset()
  chartMocks.initChart.mockClear()
})

afterEach(() => {
  vi.unstubAllGlobals()
})

const herbs: Herb[] = [
  { id: 1, code: 'dangshen', name: '党参', primary_series_id: 101 },
  { id: 2, code: 'huangqi', name: '黄芪', primary_series_id: 201 },
]

const filters: HerbFilters = {
  markets: [
    { id: 10, code: 'bozhou', name: '亳州市场' },
    { id: 20, code: 'chengdu', name: '成都市场' },
  ],
  origins: [
    { id: 30, code: 'gansu', name: '甘肃' },
    { id: 40, code: 'shanxi', name: '山西' },
  ],
  specifications: [
    { id: 50, name: '统货' },
    { id: 60, name: '选货' },
  ],
  combinations: [
    {
      series_id: 101,
      market_id: 10,
      market_code: 'bozhou',
      market_name: '亳州市场',
      origin_id: 30,
      origin_code: 'gansu',
      origin_name: '甘肃',
      specification_id: 50,
      specification_name: '统货',
    },
    {
      series_id: 102,
      market_id: 10,
      market_code: 'bozhou',
      market_name: '亳州市场',
      origin_id: 40,
      origin_code: 'shanxi',
      origin_name: '山西',
      specification_id: 60,
      specification_name: '选货',
    },
    {
      series_id: 103,
      market_id: 20,
      market_code: 'chengdu',
      market_name: '成都市场',
      origin_id: 30,
      origin_code: 'gansu',
      origin_name: '甘肃',
      specification_id: 60,
      specification_name: '选货',
    },
  ],
}

describe('价格序列逐级筛选', () => {
  it('只从真实组合逐级收窄选项，并在上级变化时清空全部下级', async () => {
    const wrapper = mount(SeriesFilters, {
      props: {
        herbs,
        filters,
        herbId: 1,
        marketId: 10,
        originId: 30,
        specificationId: 50,
      },
    })

    expect(wrapper.get('select[name="市场"]').findAll('option').map((option) => option.text())).toEqual([
      '请选择市场',
      '亳州市场',
      '成都市场',
    ])
    expect(wrapper.get('select[name="产地"]').findAll('option').map((option) => option.text())).toEqual([
      '请选择产地',
      '甘肃',
      '山西',
    ])
    expect(wrapper.get('select[name="规格"]').findAll('option').map((option) => option.text())).toEqual([
      '请选择规格',
      '统货',
    ])

    await wrapper.get('select[name="市场"]').setValue('20')
    expect(wrapper.emitted('update:marketId')?.at(-1)).toEqual([20])
    expect(wrapper.emitted('update:originId')?.at(-1)).toEqual([null])
    expect(wrapper.emitted('update:specificationId')?.at(-1)).toEqual([null])

    await wrapper.get('select[name="药材"]').setValue('2')
    expect(wrapper.emitted('update:herbId')?.at(-1)).toEqual([2])
    expect(wrapper.emitted('update:marketId')?.at(-1)).toEqual([null])
    expect(wrapper.emitted('update:originId')?.at(-1)).toEqual([null])
    expect(wrapper.emitted('update:specificationId')?.at(-1)).toEqual([null])
  })

  it('市场对比模式只显示药材、产地和规格，不提供忽略规格', () => {
    const wrapper = mount(SeriesFilters, {
      props: {
        herbs,
        filters,
        herbId: 1,
        marketId: null,
        originId: 30,
        specificationId: null,
        showMarket: false,
      },
    })

    expect(wrapper.find('select[name="市场"]').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('忽略规格')
    expect(wrapper.get('select[name="规格"]').findAll('option').map((option) => option.text())).toEqual([
      '请选择规格',
      '统货',
      '选货',
    ])
  })

  it('加载、失败和重试状态均局部呈现且可访问', async () => {
    const loading = mount(SeriesFilters, {
      props: {
        herbs,
        filters: null,
        herbId: 1,
        marketId: null,
        originId: null,
        specificationId: null,
        loading: true,
      },
    })
    expect(loading.get('[role="status"]').text()).toContain('筛选条件加载中')

    const failed = mount(SeriesFilters, {
      props: {
        herbs,
        filters: null,
        herbId: 1,
        marketId: null,
        originId: null,
        specificationId: null,
        error: '服务暂时不可用，请稍后重试',
      },
    })
    expect(failed.get('[role="alert"]').text()).toContain('服务暂时不可用，请稍后重试')
    await failed.get('button[name="重新加载筛选条件"]').trigger('click')
    expect(failed.emitted('retry')).toHaveLength(1)
  })
})

describe('价格摘要', () => {
  it('展示四个用户指标，缺失值精确显示暂无足够历史数据', () => {
    const summary: PriceSummary = {
      latest_price: '90.00',
      latest_date: '2026-03-01',
      highest_price: '100.00',
      lowest_price: '80.00',
      average_price: null,
      range_change_percent: null,
      change_7d_percent: null,
      change_7d_baseline_date: null,
      change_30d_percent: null,
      change_30d_baseline_date: null,
      currency: 'CNY',
      display_unit: '元',
    }
    const wrapper = mount(PriceSummaryGrid, { props: { summary } })

    expect(wrapper.findAll('[data-testid="summary-metric"]')).toHaveLength(4)
    expect(wrapper.text()).toContain('最高价')
    expect(wrapper.text()).toContain('100.00 元')
    expect(wrapper.text()).toContain('最低价')
    expect(wrapper.text()).toContain('平均价')
    expect(wrapper.text()).toContain('区间涨跌')
    expect(wrapper.findAll('.summary-value').map((item) => item.text())).toEqual([
      '100.00 元',
      '80.00 元',
      '暂无足够历史数据',
      '暂无足够历史数据',
    ])
    expect(wrapper.text()).not.toMatch(/公斤|千克|市斤|kg/i)
  })
})

describe('多市场趋势图', () => {
  it('减弱动效、响应尺寸变化、提供读屏明细并在卸载时销毁', async () => {
    let observerCallback: ResizeObserverCallback | undefined
    const disconnect = vi.fn()
    vi.stubGlobal('matchMedia', vi.fn(() => ({ matches: true })))
    vi.stubGlobal('ResizeObserver', class {
      constructor(callback: ResizeObserverCallback) { observerCallback = callback }
      observe = vi.fn()
      disconnect = disconnect
    })
    const series: MultiMarketTrendSeries[] = [
      {
        series_id: 101,
        market_id: 10,
        market_name: '亳州市场',
        points: [{ date: '2026-03-01', price: '100.00', label: '价格' }],
      },
      {
        series_id: 102,
        market_id: 20,
        market_name: '成都市场',
        points: [{ date: '2026-03-01', price: '95.00', label: '价格' }],
      },
    ]
    const wrapper = mount(MultiMarketTrendChart, { props: { series } })
    await flushPromises()

    const option = chartMocks.setOption.mock.calls.at(-1)?.[0] as {
      animation: boolean
      tooltip: {
        renderMode: string
        formatter: (
          params: Array<{ axisValue: string; seriesName: string; data: number | null }>,
        ) => string
      }
    }
    expect(option.animation).toBe(false)
    expect(option.tooltip.renderMode).toBe('richText')
    expect(option.tooltip.formatter([
      { axisValue: '2026-03-01', seriesName: '<img src=x onerror=alert(1)>', data: 100 },
    ])).toBe('2026年3月1日\n<img src=x onerror=alert(1)>：100.00 元')
    expect(wrapper.get('[aria-label="多市场价格读屏明细"]').text()).toContain('成都市场 2026-03-01 95.00 元')
    window.dispatchEvent(new Event('resize'))
    observerCallback?.([], {} as ResizeObserver)
    expect(chartMocks.resize).toHaveBeenCalledTimes(2)
    wrapper.unmount()
    expect(disconnect).toHaveBeenCalledOnce()
    expect(chartMocks.dispose).toHaveBeenCalledOnce()
  })
})
