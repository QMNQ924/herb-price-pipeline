import { AxiosError, type AxiosAdapter, type AxiosResponse, type InternalAxiosRequestConfig } from 'axios'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter, type Router } from 'vue-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { apiClient } from '../src/api/client'
import type {
  Herb,
  HerbFilters,
  MarketComparison,
  PaginatedPriceDetails,
  PredictionSeries,
  PriceSummary,
  PriceTrend,
} from '../src/api/types'
import ComparisonView from '../src/views/ComparisonView.vue'
import DataView from '../src/views/DataView.vue'
import PredictionView from '../src/views/PredictionView.vue'
import PricesView from '../src/views/PricesView.vue'

enableAutoUnmount(afterEach)

const chartMocks = vi.hoisted(() => {
  const setOption = vi.fn()
  const resize = vi.fn()
  const dispose = vi.fn()
  const initChart = vi.fn(() => ({ setOption, resize, dispose }))
  return { setOption, resize, dispose, initChart }
})

vi.mock('../src/lib/echarts', () => ({ initChart: chartMocks.initChart }))

const originalAdapter = apiClient.defaults.adapter
const herbs: Herb[] = [
  { id: 1, code: 'dangshen', name: '党参', primary_series_id: 101 },
  { id: 2, code: 'huangqi', name: '黄芪', primary_series_id: 201 },
]
const filters: HerbFilters = {
  markets: [
    { id: 10, code: 'bozhou', name: '亳州市场' },
    { id: 20, code: 'chengdu', name: '成都市场' },
  ],
  origins: [{ id: 30, code: 'gansu', name: '甘肃' }],
  specifications: [{ id: 50, name: '统货' }],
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
      market_id: 20,
      market_code: 'chengdu',
      market_name: '成都市场',
      origin_id: 30,
      origin_code: 'gansu',
      origin_name: '甘肃',
      specification_id: 50,
      specification_name: '统货',
    },
  ],
}
const summary: PriceSummary = {
  latest_price: '100.00',
  latest_date: '2026-03-01',
  highest_price: '100.00',
  lowest_price: '80.00',
  average_price: '90.00',
  range_change_percent: '25.00',
  change_7d_percent: null,
  change_7d_baseline_date: null,
  change_30d_percent: null,
  change_30d_baseline_date: null,
  currency: 'CNY',
  display_unit: '元',
}
const trend: PriceTrend = {
  points: [
    { date: '2026-01-01', price: '80.00', label: '月均价格' },
    { date: '2026-03-01', price: '100.00', label: '月均价格' },
  ],
  currency: 'CNY',
  display_unit: '元',
}
const comparison: MarketComparison = {
  comparison_date: '2026-03-01',
  markets: [
    { market_id: 10, market_code: 'bozhou', market_name: '亳州市场', series_id: 101, price: '100.00' },
    { market_id: 20, market_code: 'chengdu', market_name: '成都市场', series_id: 102, price: '95.00' },
  ],
  highest_price: '100.00',
  lowest_price: '95.00',
  spread: '5.00',
  reason: null,
  currency: 'CNY',
  display_unit: '元',
}
const details: PaginatedPriceDetails = {
  items: [
    {
      date: '2026-03-01',
      herb: '党参',
      market: '亳州市场',
      origin: '甘肃',
      specification: '统货',
      price: '100.00',
      display_unit: '元',
    },
  ],
  page: 1,
  page_size: 50,
  has_previous: false,
  has_next: true,
}

function ok<T>(config: InternalAxiosRequestConfig, data: T): AxiosResponse<T> {
  return { data, status: 200, statusText: '正常', headers: {}, config }
}

function commonResponse(config: InternalAxiosRequestConfig): AxiosResponse<unknown> | null {
  if (config.url === '/herbs') return ok(config, herbs)
  if (config.url === '/herbs/1/filters') return ok(config, filters)
  if (config.url === '/herbs/2/filters') return ok(config, { ...filters, combinations: [] })
  return null
}

async function mountAt(component: object, path: string, adapter: AxiosAdapter) {
  apiClient.defaults.adapter = adapter
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/', component: { template: '<div>首页</div>' } },
      { path: '/prices', component: PricesView },
      { path: '/comparison', component: ComparisonView },
      { path: '/data', component: DataView },
      { path: '/prediction', component: PredictionView },
    ],
  })
  await router.push(path)
  await router.isReady()
  const wrapper = mount(component, {
    attachTo: document.body,
    global: { plugins: [createPinia(), router] },
  })
  await flushPromises()
  return { wrapper, router }
}

beforeEach(() => {
  chartMocks.setOption.mockReset()
  chartMocks.resize.mockReset()
  chartMocks.dispose.mockReset()
  chartMocks.initChart.mockClear()
})

afterEach(() => {
  apiClient.defaults.adapter = originalAdapter
  vi.unstubAllGlobals()
})

describe('历史价格页', () => {
  it('筛选首次失败后重试会恢复网址中的完整唯一序列', async () => {
    let filterAttempts = 0
    const requests: string[] = []
    const adapter: AxiosAdapter = async (config) => {
      requests.push(config.url ?? '')
      if (config.url === '/herbs') return ok(config, herbs)
      if (config.url === '/herbs/1/filters') {
        filterAttempts += 1
        if (filterAttempts === 1) throw new Error('临时筛选失败')
        return ok(config, filters)
      }
      if (config.url === '/prices/summary') return ok(config, summary)
      if (config.url === '/prices/trend') return ok(config, trend)
      throw new Error('未处理的测试请求')
    }
    const { wrapper } = await mountAt(
      PricesView,
      '/prices?herb=1&market=10&origin=30&specification=50',
      adapter,
    )

    expect(wrapper.get('[role="alert"]').text()).toContain('请求失败，请稍后重试')
    await wrapper.get('button[name="重新加载筛选条件"]').trigger('click')
    await flushPromises()

    expect(wrapper.get<HTMLSelectElement>('select[name="市场"]').element.value).toBe('10')
    expect(wrapper.get<HTMLSelectElement>('select[name="产地"]').element.value).toBe('30')
    expect(wrapper.get<HTMLSelectElement>('select[name="规格"]').element.value).toBe('50')
    expect(requests).toContain('/prices/summary')
    expect(requests).toContain('/prices/trend')
  })

  it('从有效网址恢复唯一序列、日期与月度口径，并保留空月缺口', async () => {
    const requests: InternalAxiosRequestConfig[] = []
    const adapter: AxiosAdapter = async (config) => {
      requests.push(config)
      const common = commonResponse(config)
      if (common) return common
      if (config.url === '/prices/summary') return ok(config, summary)
      if (config.url === '/prices/trend') return ok(config, trend)
      throw new Error('未处理的测试请求')
    }
    const { wrapper, router } = await mountAt(
      PricesView,
      '/prices?herb=1&market=10&origin=30&specification=50&granularity=month&start_date=2026-01-01&end_date=2026-03-31',
      adapter,
    )

    expect(wrapper.get('h1').text()).toBe('历史价格')
    expect(wrapper.get<HTMLSelectElement>('select[name="药材"]').element.value).toBe('1')
    expect(wrapper.get<HTMLSelectElement>('select[name="市场"]').element.value).toBe('10')
    expect(wrapper.get<HTMLSelectElement>('select[name="产地"]').element.value).toBe('30')
    expect(wrapper.get<HTMLSelectElement>('select[name="规格"]').element.value).toBe('50')
    expect(wrapper.get('button[name="月度"]').attributes('aria-pressed')).toBe('true')
    expect(wrapper.get<HTMLInputElement>('input[name="开始日期"]').element.value).toBe('2026-01-01')
    expect(wrapper.get<HTMLInputElement>('input[name="结束日期"]').element.value).toBe('2026-03-31')
    const summaryRequest = requests.find((request) => request.url === '/prices/summary')
    const trendRequest = requests.find((request) => request.url === '/prices/trend')
    expect(summaryRequest?.params).toEqual({ series_id: 101, start_date: '2026-01-01', end_date: '2026-03-31' })
    expect(trendRequest?.params).toEqual({
      series_id: 101,
      start_date: '2026-01-01',
      end_date: '2026-03-31',
      granularity: 'month',
    })
    expect(router.currentRoute.value.query).toMatchObject({
      herb: '1', market: '10', origin: '30', specification: '50', granularity: 'month',
    })
    const option = chartMocks.setOption.mock.calls.at(-1)?.[0] as {
      legend: { show: boolean; data: string[] }
      xAxis: { data: string[] }
      series: Array<{ data: Array<number | null> }>
      tooltip: { formatter: (params: Array<{ axisValue: string; data: number }>) => string }
    }
    expect(option.legend).toMatchObject({ show: false, data: ['月均价格'] })
    expect(option.xAxis.data).toEqual(['2026-01-01', '2026-02-01', '2026-03-01'])
    expect(option.series[0].data).toEqual([80, null, 100])
    expect(option.tooltip.formatter([{ axisValue: '2026-03-01', data: 100 }])).toContain('月均价格：100.00 元')
    expect(wrapper.text()).toContain('实际报价日期 2026年3月1日')
  })

  it('筛选未唯一确定序列时不请求摘要或趋势并显示精确引导', async () => {
    const requests: string[] = []
    const adapter: AxiosAdapter = async (config) => {
      requests.push(config.url ?? '')
      const common = commonResponse(config)
      if (common) return common
      throw new Error('不应请求价格')
    }
    const { wrapper } = await mountAt(PricesView, '/prices?herb=1&market=10', adapter)

    expect(wrapper.text()).toContain('请选择完整的市场、产地和规格')
    expect(requests).not.toContain('/prices/summary')
    expect(requests).not.toContain('/prices/trend')
  })

  it('日度与月度切换只发送受支持口径，空摘要使用规定文案', async () => {
    const granularities: string[] = []
    const emptySummary: PriceSummary = Object.fromEntries(
      Object.keys(summary).map((key) => [key, key === 'currency' ? 'CNY' : key === 'display_unit' ? '元' : null]),
    ) as unknown as PriceSummary
    const adapter: AxiosAdapter = async (config) => {
      const common = commonResponse(config)
      if (common) return common
      if (config.url === '/prices/summary') return ok(config, emptySummary)
      if (config.url === '/prices/trend') {
        granularities.push(String(config.params?.granularity))
        return ok(config, { ...trend, points: [] })
      }
      throw new Error('未处理的测试请求')
    }
    const { wrapper } = await mountAt(
      PricesView,
      '/prices?herb=1&market=10&origin=30&specification=50',
      adapter,
    )

    expect(wrapper.findAll('.summary-value').map((item) => item.text())).toEqual([
      '暂无足够历史数据',
      '暂无足够历史数据',
      '暂无足够历史数据',
      '暂无足够历史数据',
    ])
    expect(wrapper.text()).not.toContain('实际报价日期')
    await wrapper.get('button[name="月度"]').trigger('click')
    await flushPromises()
    expect(granularities).toEqual(['day', 'month'])
  })

  it('日度趋势显示中文价格图例与日度提示', async () => {
    const dayTrend: PriceTrend = {
      ...trend,
      points: [{ date: '2026-03-01', price: '100.00', label: '价格' }],
    }
    const adapter: AxiosAdapter = async (config) => {
      const common = commonResponse(config)
      if (common) return common
      if (config.url === '/prices/summary') return ok(config, summary)
      if (config.url === '/prices/trend') return ok(config, dayTrend)
      throw new Error('未处理的测试请求')
    }
    await mountAt(PricesView, '/prices?herb=1&market=10&origin=30&specification=50', adapter)

    const option = chartMocks.setOption.mock.calls.at(-1)?.[0] as {
      legend: { show: boolean; data: string[] }
      tooltip: { formatter: (params: Array<{ axisValue: string; data: number }>) => string }
    }
    expect(option.legend).toMatchObject({ show: false, data: ['价格'] })
    expect(option.tooltip.formatter([{ axisValue: '2026-03-01', data: 100 }])).toContain('价格：100.00 元')
    expect(option.tooltip.formatter([{ axisValue: '2026-03-01', data: 100 }])).not.toContain('月均价格')
  })

  it('切换唯一序列会中止旧价格请求且过期响应不得覆盖新结果', async () => {
    const signals: AbortSignal[] = []
    const adapter: AxiosAdapter = async (config) => {
      const common = commonResponse(config)
      if (common) return common
      if (config.url === '/prices/summary' || config.url === '/prices/trend') {
        const signal = config.signal as AbortSignal
        signals.push(signal)
        if (config.params?.series_id === 102) {
          return ok(config, config.url.endsWith('summary') ? { ...summary, latest_price: '95.00' } : trend)
        }
        return new Promise((_resolve, reject) => signal.addEventListener('abort', () => {
          reject(new AxiosError('已取消', 'ERR_CANCELED', config))
        }))
      }
      throw new Error('未处理的测试请求')
    }
    const { wrapper } = await mountAt(
      PricesView,
      '/prices?herb=1&market=10&origin=30&specification=50',
      adapter,
    )
    await wrapper.get('select[name="市场"]').setValue('20')
    await wrapper.setProps({})
    await wrapper.get('select[name="产地"]').setValue('30')
    await wrapper.get('select[name="规格"]').setValue('50')
    await flushPromises()

    expect(signals.slice(0, 2).every((signal) => signal.aborted)).toBe(true)
    expect(wrapper.text()).toContain('95.00')
  })

  it('同条件明细与导出链接使用正确编码参数，且页面不暴露内部信息或重量单位', async () => {
    const adapter: AxiosAdapter = async (config) => {
      const common = commonResponse(config)
      if (common) return common
      if (config.url === '/prices/summary') return ok(config, summary)
      if (config.url === '/prices/trend') return ok(config, trend)
      throw new Error('未处理的测试请求')
    }
    const { wrapper } = await mountAt(
      PricesView,
      '/prices?herb=1&market=10&origin=30&specification=50&start_date=2026-01-01&end_date=2026-03-31',
      adapter,
    )
    expect(wrapper.get('a[name="查看同条件数据明细"]').attributes('href')).toContain(
      '/data?herb=1&market=10&origin=30&specification=50&start_date=2026-01-01&end_date=2026-03-31',
    )
    expect(wrapper.get('a[name="导出当前价格数据"]').attributes('href')).toBe(
      '/api/v1/exports/prices.csv?series_id=101&start_date=2026-01-01&end_date=2026-03-31',
    )
    expect(wrapper.get('a[href*="prices.xlsx"]').attributes('href')).toBe(
      '/api/v1/exports/prices.xlsx?series_id=101&start_date=2026-01-01&end_date=2026-03-31',
    )
    expect(wrapper.text()).not.toMatch(/记录数|序列数|质量状态|采集细节|公斤|千克|市斤|\bkg\b/i)
    expect(wrapper.text()).not.toMatch(/\b[A-Za-z]+\b/)
  })

  it('摘要失败可局部重试且不清空已成功的趋势', async () => {
    let summaryAttempts = 0
    let trendAttempts = 0
    const adapter: AxiosAdapter = async (config) => {
      const common = commonResponse(config)
      if (common) return common
      if (config.url === '/prices/summary') {
        summaryAttempts += 1
        if (summaryAttempts === 1) throw new Error('不得展示的内部路径')
        return ok(config, summary)
      }
      if (config.url === '/prices/trend') {
        trendAttempts += 1
        return ok(config, trend)
      }
      throw new Error('未处理的测试请求')
    }
    const { wrapper } = await mountAt(
      PricesView,
      '/prices?herb=1&market=10&origin=30&specification=50',
      adapter,
    )

    expect(wrapper.get('[role="alert"]').text()).toContain('请求失败，请稍后重试')
    expect(wrapper.text()).not.toContain('暂无足够历史数据')
    expect(wrapper.get('[aria-label="历史价格读屏明细"]').text()).toContain('2026-01-01 80.00 元')
    await wrapper.get('button[name="重新加载价格摘要"]').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('[data-testid="summary-metric"]')).toHaveLength(4)
    expect(summaryAttempts).toBe(2)
    expect(trendAttempts).toBe(1)
  })

  it('摘要加载时显示加载状态而不是数据不足', async () => {
    let resolveSummary: ((value: AxiosResponse<PriceSummary>) => void) | undefined
    const adapter: AxiosAdapter = async (config) => {
      const common = commonResponse(config)
      if (common) return common
      if (config.url === '/prices/summary') {
        return new Promise<AxiosResponse<PriceSummary>>((resolve) => { resolveSummary = resolve })
      }
      if (config.url === '/prices/trend') return ok(config, trend)
      throw new Error('未处理的测试请求')
    }
    const mounted = mountAt(
      PricesView,
      '/prices?herb=1&market=10&origin=30&specification=50',
      adapter,
    )
    await flushPromises()
    const wrapper = document.body.textContent ?? ''
    expect(wrapper).toContain('价格摘要加载中')
    expect(wrapper).not.toContain('暂无足够历史数据')
    resolveSummary?.(ok({ url: '/prices/summary' } as InternalAxiosRequestConfig, summary))
    await mounted
  })

  it('无效网址参数安全回退且不发出不完整的价格请求', async () => {
    const requests: string[] = []
    const adapter: AxiosAdapter = async (config) => {
      requests.push(config.url ?? '')
      const common = commonResponse(config)
      if (common) return common
      throw new Error('不应请求价格')
    }
    const { wrapper } = await mountAt(
      PricesView,
      '/prices?herb=abc&market=-1&origin=错误&specification=50&granularity=week&start_date=错误&end_date=2026-99-99',
      adapter,
    )

    expect(wrapper.get<HTMLSelectElement>('select[name="药材"]').element.value).toBe('1')
    expect(wrapper.get<HTMLSelectElement>('select[name="市场"]').element.value).toBe('')
    expect(wrapper.get<HTMLInputElement>('input[name="开始日期"]').element.value).toBe('')
    expect(wrapper.get<HTMLInputElement>('input[name="结束日期"]').element.value).toBe('')
    expect(wrapper.get('button[name="日度"]').attributes('aria-pressed')).toBe('true')
    expect(wrapper.text()).toContain('请选择完整的市场、产地和规格')
    expect(requests).not.toContain('/prices/summary')
    expect(requests).not.toContain('/prices/trend')
  })

  it('历史图表响应尺寸变化、减弱动效并在卸载时销毁', async () => {
    let observerCallback: ResizeObserverCallback | undefined
    const disconnect = vi.fn()
    vi.stubGlobal('matchMedia', vi.fn(() => ({ matches: true })))
    vi.stubGlobal('ResizeObserver', class {
      constructor(callback: ResizeObserverCallback) { observerCallback = callback }
      observe = vi.fn()
      disconnect = disconnect
    })
    const adapter: AxiosAdapter = async (config) => {
      const common = commonResponse(config)
      if (common) return common
      if (config.url === '/prices/summary') return ok(config, summary)
      if (config.url === '/prices/trend') return ok(config, trend)
      throw new Error('未处理的测试请求')
    }
    const { wrapper } = await mountAt(
      PricesView,
      '/prices?herb=1&market=10&origin=30&specification=50&granularity=month',
      adapter,
    )

    const option = chartMocks.setOption.mock.calls.at(-1)?.[0] as { animation: boolean }
    expect(option.animation).toBe(false)
    window.dispatchEvent(new Event('resize'))
    observerCallback?.([], {} as ResizeObserver)
    expect(chartMocks.resize).toHaveBeenCalledTimes(2)
    wrapper.unmount()
    expect(disconnect).toHaveBeenCalledOnce()
    expect(chartMocks.dispose).toHaveBeenCalledOnce()
  })
})

describe('市场对比页', () => {
  it('只按药材、产地、规格请求共同日期快照并展示最高最低价差', async () => {
    let requestedParams: unknown
    const trendParams: unknown[] = []
    const adapter: AxiosAdapter = async (config) => {
      const common = commonResponse(config)
      if (common) return common
      if (config.url === '/prices/market-comparison') {
        requestedParams = config.params
        return ok(config, comparison)
      }
      if (config.url === '/prices/trend') {
        trendParams.push(config.params)
        return ok(config, {
          ...trend,
          points: config.params?.series_id === 101
            ? [
                { date: '2026-01-01', price: '80.00', label: '价格' },
                { date: '2026-03-01', price: '100.00', label: '价格' },
              ]
            : [
                { date: '2026-02-01', price: '92.00', label: '价格' },
                { date: '2026-03-01', price: '95.00', label: '价格' },
              ],
        })
      }
      throw new Error('未处理的测试请求')
    }
    const { wrapper } = await mountAt(
      ComparisonView,
      '/comparison?herb=1&origin=30&specification=50&start_date=2026-01-01&end_date=2026-03-31',
      adapter,
    )

    expect(wrapper.find('select[name="市场"]').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('忽略规格')
    expect(requestedParams).toEqual({
      herb_id: 1,
      origin_id: 30,
      specification_id: 50,
      start_date: '2026-01-01',
      end_date: '2026-03-31',
    })
    expect(wrapper.text()).toContain('共同日期 2026年3月1日')
    expect(wrapper.text()).toContain('最高价')
    expect(wrapper.text()).toContain('100.00 元')
    expect(wrapper.text()).toContain('最低价')
    expect(wrapper.text()).toContain('95.00 元')
    expect(wrapper.text()).toContain('价差')
    expect(wrapper.text()).toContain('5.00 元')
    expect(trendParams).toEqual([
      { series_id: 101, start_date: '2026-01-01', end_date: '2026-03-31', granularity: 'day' },
      { series_id: 102, start_date: '2026-01-01', end_date: '2026-03-31', granularity: 'day' },
    ])
    const trendOption = chartMocks.setOption.mock.calls
      .map((call) => call[0] as { legend?: { data: string[] }; xAxis?: { data: string[] }; series?: Array<{ name: string; data: Array<number | null> }>; tooltip?: { formatter: (params: Array<{ axisValue: string; seriesName: string; data: number }>) => string } })
      .find((option) => option.legend?.data.includes('亳州市场'))
    expect(trendOption?.legend?.data).toEqual(['亳州市场', '成都市场'])
    expect(trendOption?.xAxis?.data).toEqual(['2026-01-01', '2026-02-01', '2026-03-01'])
    expect(trendOption?.series?.map((series) => series.data)).toEqual([
      [80, null, 100],
      [null, 92, 95],
    ])
    const trendTooltip = trendOption?.tooltip?.formatter([
      { axisValue: '2026-03-01', seriesName: '亳州市场', data: 100 },
      { axisValue: '2026-03-01', seriesName: '成都市场', data: 95 },
    ])
    expect(trendTooltip).toContain('2026年3月1日')
    expect(trendTooltip).toContain('亳州市场：100.00 元')
    expect(wrapper.get('[aria-label="多市场价格读屏明细"]').text()).toContain('亳州市场 2026-01-01 80.00 元')
  })

  it('后端无共同日期时显示精确空态且不伪造图表', async () => {
    const adapter: AxiosAdapter = async (config) => {
      const common = commonResponse(config)
      if (common) return common
      if (config.url === '/prices/market-comparison') {
        return ok(config, { ...comparison, comparison_date: null, markets: [], highest_price: null, lowest_price: null, spread: null, reason: '暂无同规格跨市场数据' })
      }
      if (config.url === '/prices/trend') return ok(config, { ...trend, points: [] })
      throw new Error('未处理的测试请求')
    }
    const { wrapper } = await mountAt(
      ComparisonView,
      '/comparison?herb=1&origin=30&specification=50',
      adapter,
    )
    expect(wrapper.text()).toContain('暂无同规格跨市场数据')
    expect(chartMocks.initChart).not.toHaveBeenCalled()
  })

  it('日期变化中止全部旧趋势请求并以共享信号刷新每个市场', async () => {
    const signals: AbortSignal[] = []
    const params: Array<Record<string, unknown>> = []
    const adapter: AxiosAdapter = async (config) => {
      const common = commonResponse(config)
      if (common) return common
      if (config.url === '/prices/market-comparison') return ok(config, comparison)
      if (config.url === '/prices/trend') {
        const signal = config.signal as AbortSignal
        signals.push(signal)
        params.push(config.params as Record<string, unknown>)
        if (config.params?.start_date === '2026-02-01') return ok(config, trend)
        return new Promise((_resolve, reject) => signal.addEventListener('abort', () => {
          reject(new AxiosError('已取消', 'ERR_CANCELED', config))
        }))
      }
      throw new Error('未处理的测试请求')
    }
    const { wrapper } = await mountAt(
      ComparisonView,
      '/comparison?herb=1&origin=30&specification=50',
      adapter,
    )
    await wrapper.get('input[name="开始日期"]').setValue('2026-02-01')
    await flushPromises()

    expect(signals).toHaveLength(4)
    expect(signals[0]).toBe(signals[1])
    expect(signals[0].aborted).toBe(true)
    expect(signals[1].aborted).toBe(true)
    expect(signals[2]).toBe(signals[3])
    expect(signals[2].aborted).toBe(false)
    expect(params.slice(-2)).toEqual([
      { series_id: 101, start_date: '2026-02-01', granularity: 'day' },
      { series_id: 102, start_date: '2026-02-01', granularity: 'day' },
    ])
  })

  it('趋势失败可局部重试且不会清空共同日期快照', async () => {
    let failTrend = true
    const failedBatchSignals: AbortSignal[] = []
    const adapter: AxiosAdapter = async (config) => {
      const common = commonResponse(config)
      if (common) return common
      if (config.url === '/prices/market-comparison') return ok(config, comparison)
      if (config.url === '/prices/trend') {
        if (failTrend) {
          const signal = config.signal as AbortSignal
          failedBatchSignals.push(signal)
          if (config.params?.series_id === 101) throw new Error('内部趋势路径')
          return new Promise((_resolve, reject) => signal.addEventListener('abort', () => {
            reject(new AxiosError('已取消', 'ERR_CANCELED', config))
          }))
        }
        return ok(config, trend)
      }
      throw new Error('未处理的测试请求')
    }
    const { wrapper } = await mountAt(
      ComparisonView,
      '/comparison?herb=1&origin=30&specification=50',
      adapter,
    )

    expect(wrapper.text()).toContain('共同日期 2026年3月1日')
    expect(wrapper.get('[role="alert"]').text()).toContain('请求失败，请稍后重试')
    expect(failedBatchSignals).toHaveLength(2)
    expect(failedBatchSignals[0]).toBe(failedBatchSignals[1])
    expect(failedBatchSignals[0].aborted).toBe(true)
    failTrend = false
    await wrapper.get('button[name="重新加载多市场趋势"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[aria-label="多市场价格读屏明细"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('共同日期 2026年3月1日')
  })

  it('仅有一个匹配价格序列时显示多市场趋势空态且不请求趋势', async () => {
    const singleMarketFilters: HerbFilters = {
      ...filters,
      markets: filters.markets.slice(0, 1),
      combinations: filters.combinations.slice(0, 1),
    }
    const requests: string[] = []
    const adapter: AxiosAdapter = async (config) => {
      requests.push(config.url ?? '')
      if (config.url === '/herbs') return ok(config, herbs)
      if (config.url === '/herbs/1/filters') return ok(config, singleMarketFilters)
      if (config.url === '/prices/market-comparison') {
        return ok(config, { ...comparison, comparison_date: null, markets: [], highest_price: null, lowest_price: null, spread: null, reason: '暂无同规格跨市场数据' })
      }
      throw new Error('未处理的测试请求')
    }
    const { wrapper } = await mountAt(
      ComparisonView,
      '/comparison?herb=1&origin=30&specification=50',
      adapter,
    )

    expect(wrapper.text()).toContain('暂无同规格跨市场趋势数据')
    expect(requests).not.toContain('/prices/trend')
  })
})

describe('数据明细页', () => {
  it('仅展示六个公开字段、同步分页并导出当前筛选', async () => {
    const pageRequests: unknown[] = []
    const adapter: AxiosAdapter = async (config) => {
      const common = commonResponse(config)
      if (common) return common
      if (config.url === '/prices') {
        pageRequests.push(config.params)
        return ok(config, { ...details, page: Number(config.params?.page ?? 1), has_previous: Number(config.params?.page ?? 1) > 1 })
      }
      throw new Error('未处理的测试请求')
    }
    const { wrapper, router } = await mountAt(
      DataView,
      '/data?herb=1&market=10&origin=30&specification=50&page=1&page_size=50&start_date=2026-01-01&end_date=2026-03-31',
      adapter,
    )

    expect(wrapper.findAll('th').map((cell) => cell.text())).toEqual(['日期', '药材', '市场', '产地', '规格', '价格'])
    expect(wrapper.findAll('tbody td').map((cell) => cell.text())).toEqual([
      '2026-03-01', '党参', '亳州市场', '甘肃', '统货', '100.00 元',
    ])
    expect(wrapper.get('a[name="导出当前数据"]').attributes('href')).toBe(
      '/api/v1/exports/prices.csv?series_id=101&start_date=2026-01-01&end_date=2026-03-31',
    )
    expect(wrapper.get('a[href*="prices.xlsx"]').attributes('href')).toBe(
      '/api/v1/exports/prices.xlsx?series_id=101&start_date=2026-01-01&end_date=2026-03-31',
    )
    await wrapper.get('button[name="下一页"]').trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.query.page).toBe('2')
    expect(pageRequests.at(-1)).toEqual({
      series_id: 101,
      start_date: '2026-01-01',
      end_date: '2026-03-31',
      page: 2,
      page_size: 50,
    })
    expect(wrapper.text()).not.toMatch(/内部主键|来源参数|原始文件|哈希|采集批次|质量|记录数|序列数|公斤|千克|市斤|\bkg\b/i)
    expect(wrapper.text()).not.toMatch(/\b[A-Za-z]+\b/)
  })

  it('无明细与错误分别提供局部空态和可重试错误', async () => {
    let attempts = 0
    const adapter: AxiosAdapter = async (config) => {
      const common = commonResponse(config)
      if (common) return common
      attempts += 1
      if (attempts === 1) throw new Error('私有数据库路径')
      return ok(config, { ...details, items: [], has_next: false })
    }
    const { wrapper } = await mountAt(
      DataView,
      '/data?herb=1&market=10&origin=30&specification=50',
      adapter,
    )
    expect(wrapper.get('[role="alert"]').text()).toContain('请求失败，请稍后重试')
    await wrapper.get('button[name="重新加载数据明细"]').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('当前条件暂无价格记录')
    expect(wrapper.text()).not.toContain('私有数据库路径')
  })

  it('高页码为空时仍可返回上一页', async () => {
    const pageRequests: number[] = []
    const adapter: AxiosAdapter = async (config) => {
      const common = commonResponse(config)
      if (common) return common
      if (config.url === '/prices') {
        const requestedPage = Number(config.params?.page ?? 1)
        pageRequests.push(requestedPage)
        return ok(config, requestedPage === 9
          ? { ...details, page: 9, items: [], has_previous: true, has_next: false }
          : { ...details, page: requestedPage, has_previous: requestedPage > 1, has_next: false })
      }
      throw new Error('未处理的测试请求')
    }
    const { wrapper, router } = await mountAt(
      DataView,
      '/data?herb=1&market=10&origin=30&specification=50&page=9',
      adapter,
    )

    expect(wrapper.text()).toContain('当前条件暂无价格记录')
    await wrapper.get('button[name="上一页"]').trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.query.page).toBe('8')
    expect(pageRequests).toEqual([9, 8])
  })
})

describe('价格预测页', () => {
  function weeklyPrediction() {
    return {
      enabled: true, status: 'ready', model_name: 'lstm_price_weather', model_version: '2026.11.05',
      trained_at: '2026-11-04T00:00:00Z', generated_at: '2026-11-05T00:00:00Z',
      currency: 'CNY', display_unit: '元',
      points: [{ target_date: '2026-10-18', predicted_price: '102.7500', lower_price: null, upper_price: null }],
      forecast: {
        model_label: 'LSTM（价格+天气）', data_as_of: '2026-10-11', horizon_weeks: 1,
        is_stale: true, baseline_price: '100.0000', weather_complete: false,
        history: [{ date: '2026-10-04', price: '98.0000' }, { date: '2026-10-11', price: '100.0000' }],
        context: { source: '中药材天地网', herb: '党参', market: '亳州市场', origin: '甘肃', specification: '统货' },
        validation: { sample_count: 52, mae: 2.1, baseline_mae: 1.2, changed_mae: 4.2, baseline_changed_mae: 2.4 },
      },
    }
  }

  it('真实周预测显示模型、口径、过期状态和验证基线，不承诺区间', async () => {
    const adapter: AxiosAdapter = async config => commonResponse(config) ?? ok(config, weeklyPrediction())
    const { wrapper } = await mountAt(PredictionView, '/prediction?herb=1', adapter)
    const text = wrapper.text()
    for (const expected of ['LSTM（价格+天气）', '2026.11.05', '数据截止', '2026-10-11', '预测日期',
      '2026-10-18', '生成时间', '2026-11-05', '亳州市场', '甘肃', '统货', '已过期', '等待数据更新',
      '102.75 元', '100.00 元', '该模型暂未提供预测区间', '天气输入含缺失', '按模型缺失标记处理',
      '2025年验证集 MAE（元）', '52', '模型误差高于最近值基线', '基线为最近价格不变的预测']) {
      expect(text).toContain(expected)
    }
    expect(text).not.toContain('未来')
    expect(wrapper.get('[aria-label="预测数据明细"]').isVisible()).toBe(true)
  })

  it('点预测绘制历史实线、衔接预测与最近值虚线，缺失区间不变成零', async () => {
    const adapter: AxiosAdapter = async config => commonResponse(config) ?? ok(config, weeklyPrediction())
    await mountAt(PredictionView, '/prediction?herb=1', adapter)
    const option = chartMocks.setOption.mock.calls.at(-1)?.[0] as {
      xAxis: { data: string[] }; series: Array<{ name: string; data: Array<number | null>; lineStyle: { type?: string } }>
      tooltip: { formatter: (params: Array<{ axisValue: string; seriesName: string; data: number }>) => string }
    }
    expect(option.xAxis.data).toEqual(['2026-10-04', '2026-10-11', '2026-10-18'])
    expect(option.series.map(item => item.name)).toEqual(['历史价格', '预测价格', '最近值基线'])
    expect(option.series[0].data).toEqual([98, 100, null])
    expect(option.series[1].data).toEqual([null, 100, 102.75])
    expect(option.series[2].data).toEqual([null, 100, 100])
    expect(option.series[2].lineStyle.type).toBe('dashed')
    const tooltip = option.tooltip.formatter([{ axisValue: '2026-10-18', seriesName: '预测价格', data: 102.75 }])
    expect(tooltip).toContain('102.75')
    expect(tooltip).not.toContain('区间')
  })

  it('有效周预测与完整天气不显示过期或缺失提示', async () => {
    const payload = weeklyPrediction()
    payload.forecast.is_stale = false
    payload.forecast.weather_complete = true
    const adapter: AxiosAdapter = async config => commonResponse(config) ?? ok(config, payload)
    const { wrapper } = await mountAt(PredictionView, '/prediction?herb=1', adapter)
    expect(wrapper.text()).toContain('下一周预测价格')
    expect(wrapper.text()).not.toContain('已过期')
    expect(wrapper.text()).not.toContain('天气输入含缺失')
  })

  it('仅价格模型不会显示未使用的天气输入缺失提示', async () => {
    const payload = weeklyPrediction()
    payload.model_name = 'lstm_price'
    payload.forecast.model_label = 'LSTM（价格）'
    const adapter: AxiosAdapter = async config => commonResponse(config) ?? ok(config, payload)
    const { wrapper } = await mountAt(PredictionView, '/prediction?herb=1', adapter)
    expect(wrapper.text()).not.toContain('天气输入含缺失')
  })

  it('空药材目录显示可理解的空状态并不请求预测', async () => {
    const requests: string[] = []
    const { wrapper } = await mountAt(PredictionView, '/prediction', async config => {
      requests.push(config.url ?? '')
      return ok(config, [])
    })
    expect(wrapper.text()).toContain('暂无可查询药材')
    expect(requests).toEqual(['/herbs'])
  })

  it('目录加载过程显示加载状态', async () => {
    const { wrapper } = await mountAt(PredictionView, '/prediction', () => new Promise(() => {}))
    expect(wrapper.get('[role="status"]').text()).toContain('预测数据加载中')
  })

  it('预测服务错误码转为中文并提供重试', async () => {
    const adapter: AxiosAdapter = async config => {
      const common = commonResponse(config)
      if (common) return common
      throw new AxiosError('private failure', 'ERR_BAD_RESPONSE', config, undefined, {
        ...ok(config, { error: { code: 'PREDICTION_UNAVAILABLE' } }), status: 503,
      })
    }
    const { wrapper } = await mountAt(PredictionView, '/prediction?herb=1', adapter)
    expect(wrapper.get('[role="alert"]').text()).toContain('预测服务暂时不可用，请稍后重试')
    expect(wrapper.find('button[name="重新加载价格预测"]').exists()).toBe(true)
  })

  it('未启用时显示稳定准备状态和两个中文入口', async () => {
    const preparing: PredictionSeries = {
      enabled: false,
      status: 'preparing',
      message: '预测模型正在准备中',
      points: [],
    }
    const adapter: AxiosAdapter = async (config) => {
      const common = commonResponse(config)
      if (common) return common
      if (config.url === '/predictions/101') return ok(config, preparing)
      throw new Error('未处理的测试请求')
    }
    const { wrapper } = await mountAt(PredictionView, '/prediction?herb=1', adapter)

    expect(wrapper.text()).toContain('预测模型正在准备中')
    expect(wrapper.text()).toContain('结果发布后，可按日期查看该药材的预测价格；预测区间以模型实际提供为准。')
    expect(wrapper.get('a[name="返回行情总览"]').attributes('href')).toBe('/')
    expect(wrapper.get('a[name="查看历史价格"]').attributes('href')).toBe('/prices?herb=1&series=101')
    expect(chartMocks.initChart).not.toHaveBeenCalled()
  })

  it('启用时只用真实预测点绘制预测线和可信区间，隐藏模型内部英文元数据', async () => {
    const ready: PredictionSeries = {
      enabled: true,
      status: 'ready',
      model_name: 'secret-model',
      model_version: 'v1',
      trained_at: null,
      generated_at: '2026-03-01T00:00:00Z',
      points: [
        { target_date: '2026-04-01', predicted_price: '101.00', lower_price: '95.00', upper_price: '108.00' },
        { target_date: '2026-05-01', predicted_price: '103.00', lower_price: '96.00', upper_price: '110.00' },
      ],
      currency: 'CNY',
      display_unit: '元',
    }
    const adapter: AxiosAdapter = async (config) => {
      const common = commonResponse(config)
      if (common) return common
      return ok(config, ready)
    }
    const { wrapper } = await mountAt(PredictionView, '/prediction?herb=1', adapter)

    expect(wrapper.text()).toContain('未来价格预测')
    expect(wrapper.text()).not.toContain('secret-model')
    expect(wrapper.text()).not.toContain('v1')
    expect(wrapper.text()).not.toContain('CNY')
    expect(wrapper.get('[aria-label="预测价格读屏明细"]').text()).toContain('2026-04-01 预测价格 101.00 元 可信区间 95.00 至 108.00 元')
    const option = chartMocks.setOption.mock.calls.at(-1)?.[0] as { series: Array<{ name: string; data: number[] }> }
    expect(option.series.map((series) => series.name)).toEqual(['可信区间下界', '可信区间范围', '预测价格'])
    expect(option.series[2].data).toEqual([101, 103])
  })

  it('切换药材会中止旧预测请求并防止过期响应覆盖', async () => {
    const signals: AbortSignal[] = []
    const adapter: AxiosAdapter = async (config) => {
      const common = commonResponse(config)
      if (common) return common
      const signal = config.signal as AbortSignal
      signals.push(signal)
      if (config.url === '/predictions/201') {
        return ok(config, { enabled: false, status: 'preparing', message: '预测模型正在准备中', points: [] })
      }
      return new Promise((_resolve, reject) => signal.addEventListener('abort', () => {
        reject(new AxiosError('已取消', 'ERR_CANCELED', config))
      }))
    }
    const { wrapper } = await mountAt(PredictionView, '/prediction?herb=1', adapter)
    await wrapper.get('select').setValue('2')
    await flushPromises()

    expect(signals).toHaveLength(2)
    expect(signals[0].aborted).toBe(true)
    expect(signals[1].aborted).toBe(false)
    expect(wrapper.text()).toContain('预测模型正在准备中')
  })

  it('图表响应尺寸变化、减弱动效并在卸载时销毁', async () => {
    let observerCallback: ResizeObserverCallback | undefined
    const disconnect = vi.fn()
    vi.stubGlobal('matchMedia', vi.fn(() => ({ matches: true })))
    vi.stubGlobal('ResizeObserver', class {
      constructor(callback: ResizeObserverCallback) { observerCallback = callback }
      observe = vi.fn()
      disconnect = disconnect
    })
    const adapter: AxiosAdapter = async (config) => {
      const common = commonResponse(config)
      if (common) return common
      return ok(config, {
        enabled: true, status: 'ready', model_name: '内部模型', model_version: '一', trained_at: null,
        generated_at: '2026-03-01T00:00:00Z', currency: 'CNY', display_unit: '元',
        points: [{ target_date: '2026-04-01', predicted_price: '101.00', lower_price: '95.00', upper_price: '108.00' }],
      })
    }
    const { wrapper } = await mountAt(PredictionView, '/prediction?herb=1', adapter)
    const option = chartMocks.setOption.mock.calls.at(-1)?.[0] as { animation: boolean }
    expect(option.animation).toBe(false)
    window.dispatchEvent(new Event('resize'))
    observerCallback?.([], {} as ResizeObserver)
    expect(chartMocks.resize).toHaveBeenCalledTimes(2)
    wrapper.unmount()
    expect(disconnect).toHaveBeenCalledOnce()
    expect(chartMocks.dispose).toHaveBeenCalledOnce()
  })
})
