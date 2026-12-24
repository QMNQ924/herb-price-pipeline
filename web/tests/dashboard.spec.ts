import type { AxiosAdapter, AxiosResponse, InternalAxiosRequestConfig } from 'axios'
import { AxiosError } from 'axios'
import { createPinia } from 'pinia'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { apiClient } from '../src/api/client'
import type {
  DashboardPayload,
  DashboardTrend,
  Herb,
  MarketComparison as MarketComparisonData,
  PredictionSeries,
  TrendRange,
} from '../src/api/types'
import MarketComparison from '../src/components/MarketComparison.vue'
import PriceTrendChart from '../src/components/PriceTrendChart.vue'
import DashboardView from '../src/views/DashboardView.vue'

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
  { id: 2, code: 'huangqi', name: '黄芪', primary_series_id: 102 },
  { id: 3, code: 'danggui', name: '当归', primary_series_id: 103 },
  { id: 4, code: 'gancao', name: '甘草', primary_series_id: 104 },
  { id: 5, code: 'baizhu', name: '白术', primary_series_id: 105 },
  { id: 6, code: 'fuling', name: '茯苓', primary_series_id: 106 },
]

const trendPoints = [
  { date: '2026-02-01', price: '100.00', label: '100' },
  { date: '2026-03-01', price: '120.00', label: '120' },
]

function dashboardFixture(overrides: Partial<DashboardPayload> = {}): DashboardPayload {
  return {
    herb: herbs[0],
    summary: {
      latest_price: '120.00',
      latest_date: '2026-03-01',
      highest_price: '125.00',
      lowest_price: '80.00',
      average_price: '105.50',
      range_change_percent: '20.00',
      change_7d_percent: '20.00',
      change_7d_baseline_date: '2026-02-22',
      change_30d_percent: '50.00',
      change_30d_baseline_date: '2026-02-01',
      currency: 'CNY',
      display_unit: '元',
    },
    trend: {
      range: 'all',
      points: trendPoints,
      currency: 'CNY',
      display_unit: '元',
    },
    market_comparison: {
      comparison_date: '2026-03-01',
      markets: [
        {
          market_id: 1,
          market_code: 'bozhou',
          market_name: '亳州市场',
          series_id: 101,
          price: '120.00',
        },
        {
          market_id: 2,
          market_code: 'chengdu',
          market_name: '成都市场',
          series_id: 201,
          price: '116.00',
        },
      ],
      highest_price: '120.00',
      lowest_price: '116.00',
      spread: '4.00',
      reason: null,
      currency: 'CNY',
      display_unit: '元',
    },
    ranking: {
      period: '30d',
      items: [
        {
          herb_id: 2,
          herb_code: 'huangqi',
          herb_name: '黄芪',
          series_id: 102,
          latest_price: '36.00',
          latest_date: '2026-03-01',
          baseline_date: '2026-02-01',
          change_percent: '12.50',
          currency: 'CNY',
          display_unit: '元',
        },
        {
          herb_id: 3,
          herb_code: 'danggui',
          herb_name: '当归',
          series_id: 103,
          latest_price: '48.00',
          latest_date: '2026-03-01',
          baseline_date: '2026-02-01',
          change_percent: '-6.25',
          currency: 'CNY',
          display_unit: '元',
        },
      ],
      missing_count: 0,
      currency: 'CNY',
      display_unit: '元',
    },
    herb_overview: herbs.map((herb, index) => ({
      herb_id: herb.id,
      herb_code: herb.code,
      herb_name: herb.name,
      series_id: herb.primary_series_id,
      latest_price: `${30 + index}.00`,
      latest_date: '2026-03-01',
      change_30d_percent: index % 2 === 0 ? '5.00' : '-2.00',
      change_30d_baseline_date: '2026-02-01',
      currency: 'CNY',
      display_unit: '元',
    })),
    prediction: {
      enabled: false,
      status: 'preparing',
      message: '预测模型正在准备中',
      points: [],
    },
    data_as_of: '2026-03-01',
    ...overrides,
  }
}

function ok<T>(config: InternalAxiosRequestConfig, data: T): AxiosResponse<T> {
  return { data, status: 200, statusText: 'OK', headers: {}, config }
}

function dashboardAdapter(payload = dashboardFixture()): AxiosAdapter {
  return async (config) => {
    if (config.url === '/herbs') return ok(config, herbs)
    if (config.url === '/dashboard') return ok(config, payload)
    throw new Error('未处理的测试请求')
  }
}

async function mountDashboard(adapter: AxiosAdapter) {
  apiClient.defaults.adapter = config => config.url === '/research'
    ? Promise.resolve(ok(config,{summary:{items:[]}}))
    : adapter(config)
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/', component: DashboardView },
      { path: '/prices', component: { template: '<div>历史价格页面</div>' } },
      { path: '/comparison', component: { template: '<div>市场对比页面</div>' } },
      { path: '/data', component: { template: '<div>数据明细页面</div>' } },
      { path: '/prediction', component: { template: '<div>预测页面</div>' } },
    ],
  })
  await router.push('/')
  await router.isReady()
  const wrapper = mount(DashboardView, {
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
})

describe('首页仪表盘', () => {
  it('首次请求完成前显示中文加载状态，完成后再展示行情内容', async () => {
    let resolveHerbs: ((response: AxiosResponse<Herb[]>) => void) | undefined
    const adapter: AxiosAdapter = async (config) => {
      if (config.url === '/herbs') {
        return new Promise((resolve) => { resolveHerbs = resolve })
      }
      if (config.url === '/dashboard') return ok(config, dashboardFixture())
      throw new Error('未处理的测试请求')
    }
    const { wrapper } = await mountDashboard(adapter)

    expect(wrapper.get('[role="status"]').text()).toContain('行情数据加载中')
    resolveHerbs?.(ok({} as InternalAxiosRequestConfig, herbs))
    await flushPromises()

    expect(wrapper.text()).not.toContain('行情数据加载中')
    expect(wrapper.text()).toContain('党参 · 核心指标')
  })

  it('展示预测入口、四项指标、趋势、市场、排行、六种药材与数据截止日期', async () => {
    const { wrapper } = await mountDashboard(dashboardAdapter())

    expect(wrapper.get('h1').text()).toBe('中药材行情，一站看清。')
    expect(wrapper.text()).toContain('价格预测')
    expect(wrapper.find('.showcase-footnote').exists()).toBe(false)
    expect(wrapper.get('button[name="模型准备中"]').attributes('disabled')).toBeDefined()
    expect(wrapper.findAll('[data-testid="price-metric"]')).toHaveLength(4)
    expect(wrapper.text()).toContain('最新参考价格')
    expect(wrapper.text()).toContain('近7日涨跌')
    expect(wrapper.text()).toContain('近30日涨跌')
    expect(wrapper.text()).toContain('市场最高价差')
    expect(wrapper.text()).toContain('历史价格趋势')
    expect(wrapper.text()).toContain('亳州市场')
    expect(wrapper.text()).toContain('成都市场')
    expect(wrapper.text()).toContain('近期涨跌排名')
    expect(wrapper.text()).toContain('药材行情概览')
    expect(wrapper.get('.herb-pass.current').text()).toContain('党参')
    expect(wrapper.get('.dock-item[aria-pressed="true"]').text()).toBe('党参')
    expect(wrapper.text()).toContain('数据截至 2026年3月1日')
  })

  it('按接口显示实际市场、产地、规格及元报价', async () => {
    const payload = dashboardFixture()
    payload.herb_overview[0].series_context = {
      market_name: '安国药市', origin_name: '甘肃', specification_name: '中条',
    }
    const { wrapper } = await mountDashboard(dashboardAdapter(payload))
    const card = wrapper.get('.herb-pass.current')
    expect(card.get('.pass-context').text()).toBe('安国药市 · 甘肃 · 中条')
    expect(card.get('.pass-price').text()).toBe('30.00 元')
    expect(wrapper.get('.source').text()).toContain('单位为元')
    expect(wrapper.text()).not.toMatch(/元\/kg|统货/)
  })

  it('卡片只展示当前品规的报价日期，页脚显示数据截止日期', async () => {
    const payload = dashboardFixture()
    payload.herb_overview[1].latest_date = '2026-03-05'
    payload.herb_overview[2].latest_date = null
    const { wrapper } = await mountDashboard(dashboardAdapter(payload))

    expect(wrapper.get('.card-stage').text()).toContain('2026-03-01')
    expect(wrapper.get('.card-stage').text()).not.toContain('2026-03-05')
    expect(wrapper.get('.market-details').text()).toContain('数据截至 2026年3月1日')
  })

  it('合并零涨跌品种且不隐藏跌幅榜', async () => {
    const payload = dashboardFixture()
    payload.ranking.items.splice(1, 0, { ...payload.ranking.items[0], herb_id: 1, herb_name: '党参', change_percent: '0.00' })
    const { wrapper } = await mountDashboard(dashboardAdapter(payload))
    expect(wrapper.findAll('.rank-name').map(node => node.text())).toEqual(['黄芪', '当归'])
    expect(wrapper.get('.flat-count').text()).toContain('1 味持平')
    expect(wrapper.get('.market-pulse').text()).toContain('-6.25%')
  })

  it('涨跌排名只展示接口顺序中的前十五味药材', async () => {
    const payload = dashboardFixture()
    payload.ranking.items = Array.from({ length: 31 }, (_, index) => ({
      ...payload.ranking.items[0],
      herb_id: index + 1,
      herb_name: `排名药材${index + 1}`,
      change_percent: `${31 - index}.00`,
    }))
    const { wrapper } = await mountDashboard(dashboardAdapter(payload))
    const ranking = wrapper.get('[aria-labelledby="ranking-title"]')

    expect(ranking.findAll('.ranking-item')).toHaveLength(15)
    expect(ranking.findAll('.rank-name').map((item) => item.text())).toEqual(
      payload.ranking.items.slice(0, 15).map((item) => item.herb_name),
    )
    expect(ranking.text()).toContain('近30日')
    expect(ranking.find('.flat-count').exists()).toBe(false)
  })

  it('行情概览展示八味主打药材并保留对应序列和全部行情入口', async () => {
    const payload = dashboardFixture()
    const featuredNames = ['党参', '黄芪', '当归', '甘草', '白术', '茯苓', '麦冬', '金银花']
    payload.herb_overview = [...featuredNames, '川贝母', '大黄'].map((name, index) => ({
      ...payload.herb_overview[0],
      herb_id: index + 1,
      herb_name: name,
      series_id: 101 + index,
    })).reverse()
    const { wrapper } = await mountDashboard(dashboardAdapter(payload))
    const overview = wrapper.get('[aria-labelledby="overview-title"]')

    expect(overview.findAll('.overview-name').map((item) => item.text())).toEqual(featuredNames)
    expect(overview.get('.overview-item').attributes('href')).toBe('/prices?herb=1&series=101')
    expect(overview.text()).toContain('主打药材')
    expect(overview.get('a.overview-all').attributes('href')).toBe('/prices')
    expect(wrapper.find('select').exists()).toBe(true)
    expect(wrapper.find('[aria-labelledby="market-news-title"]').exists()).toBe(true)
  })

  it('主打药材缺少报价时不补入其他药材凑数', async () => {
    const payload = dashboardFixture()
    payload.herb_overview = [
      { ...payload.herb_overview[0], latest_price: null },
      payload.herb_overview[1],
      { ...payload.herb_overview[2], herb_name: '川贝母' },
    ]
    const { wrapper } = await mountDashboard(dashboardAdapter(payload))

    expect(wrapper.findAll('.overview-name').map((item) => item.text())).toEqual(['黄芪'])
  })

  it('首页默认请求全部历史，切换药材后恢复全部历史', async () => {
    const requestedRanges: TrendRange[] = []
    const adapter: AxiosAdapter = async (config) => {
      if (config.url === '/herbs') return ok(config, herbs)
      const range = config.params?.trend_range as TrendRange
      requestedRanges.push(range)
      return ok(config, dashboardFixture({
        trend: { range, points: trendPoints, currency: 'CNY', display_unit: '元' },
      }))
    }
    const { wrapper } = await mountDashboard(adapter)
    expect(wrapper.get('button[name="全部"]').attributes('aria-pressed')).toBe('true')
    await wrapper.get('button[name="3月"]').trigger('click')
    await flushPromises()
    await wrapper.get('select').setValue('2')
    await flushPromises()

    expect(requestedRanges).toEqual(['all', '3m', 'all'])
    expect(wrapper.get('button[name="全部"]').attributes('aria-pressed')).toBe('true')
  })

  it('趋势范围切换即使响应携带其他新值也只替换趋势', async () => {
    const requestedRanges: TrendRange[] = []
    const initial = dashboardFixture()
    const changedTrend: DashboardTrend = {
      range: '3m',
      points: [{ date: '2026-03-02', price: '777.00', label: '777' }],
      currency: 'CNY',
      display_unit: '元',
    }
    const changed = dashboardFixture({
      summary: { ...initial.summary, latest_price: '999.00', change_7d_percent: '-99.00' },
      trend: changedTrend,
      market_comparison: {
        ...initial.market_comparison,
        markets: [
          {
            market_id: 9,
            market_code: 'changed',
            market_name: '变更市场',
            series_id: 999,
            price: '888.00',
          },
        ],
        spread: '888.00',
      },
      ranking: {
        ...initial.ranking,
        items: [{ ...initial.ranking.items[0], herb_name: '变更排行', change_percent: '88.00' }],
      },
      herb_overview: [{ ...initial.herb_overview[0], herb_name: '变更药材', latest_price: '666.00' }],
      prediction: {
        enabled: true,
        status: 'ready',
        model_name: 'changed-model',
        model_version: '2',
        trained_at: null,
        generated_at: '2026-03-02T00:00:00Z',
        points: [],
        currency: 'CNY',
        display_unit: '元',
      },
    })
    const adapter: AxiosAdapter = async (config) => {
      if (config.url === '/herbs') return ok(config, herbs)
      if (config.url === '/dashboard') {
        const range = (config.params?.trend_range ?? '1y') as TrendRange
        requestedRanges.push(range)
        return ok(config, requestedRanges.length === 1 ? initial : changed)
      }
      throw new Error('未处理的测试请求')
    }
    const { wrapper } = await mountDashboard(adapter)
    const preservedSections = {
      prediction: wrapper.get('.prediction-card').text(),
      metrics: wrapper.get('[data-testid="metrics"]').text(),
      comparison: wrapper.get('[aria-labelledby="comparison-title"]').text(),
      ranking: wrapper.get('[aria-labelledby="ranking-title"]').text(),
      overview: wrapper.get('[aria-labelledby="overview-title"]').text(),
    }

    await wrapper.get('button[name="3月"]').trigger('click')
    await flushPromises()

    expect(requestedRanges).toEqual(['all', '3m'])
    expect(wrapper.get('.prediction-card').text()).toBe(preservedSections.prediction)
    expect(wrapper.get('[data-testid="metrics"]').text()).toBe(preservedSections.metrics)
    expect(wrapper.get('[aria-labelledby="comparison-title"]').text()).toBe(preservedSections.comparison)
    expect(wrapper.get('[aria-labelledby="ranking-title"]').text()).toBe(preservedSections.ranking)
    expect(wrapper.get('[aria-labelledby="overview-title"]').text()).toBe(preservedSections.overview)
    expect(wrapper.text()).not.toMatch(/变更市场|变更排行|变更药材|查看预测|999\.00|888\.00|666\.00/)
    expect(wrapper.get('button[name="3月"]').attributes('aria-pressed')).toBe('true')
    const latestOption = chartMocks.setOption.mock.calls.at(-1)?.[0] as {
      series: Array<{ data: number[] }>
    }
    expect(latestOption.series[0].data).toEqual([777])
  })

  it('切换药材会中止前一个首页请求并加载新药材', async () => {
    const dashboardSignals: AbortSignal[] = []
    const adapter: AxiosAdapter = async (config) => {
      if (config.url === '/herbs') return ok(config, herbs)
      if (config.url !== '/dashboard') throw new Error('未处理的测试请求')
      const signal = config.signal as AbortSignal
      dashboardSignals.push(signal)
      if (config.params?.herb_id === 2) {
        return ok(config, dashboardFixture({ herb: herbs[1] }))
      }
      return new Promise((_resolve, reject) => {
        signal.addEventListener('abort', () => reject(new AxiosError('canceled', 'ERR_CANCELED', config)))
      })
    }
    const { wrapper } = await mountDashboard(adapter)

    await wrapper.get('select').setValue('2')
    await flushPromises()

    expect(dashboardSignals).toHaveLength(2)
    expect(dashboardSignals[0].aborted).toBe(true)
    expect(dashboardSignals[1].aborted).toBe(false)
    expect(wrapper.text()).toContain('黄芪 · 核心指标')
  })

  it('趋势请求失败时保留新范围但隐藏旧图，重试成功后才展示新数据', async () => {
    let dashboardCalls = 0
    const retryPoints = [{ date: '2026-03-15', price: '131.00', label: '131' }]
    const adapter: AxiosAdapter = async (config) => {
      if (config.url === '/herbs') return ok(config, herbs)
      dashboardCalls += 1
      if (dashboardCalls === 2) throw new Error('private host failure')
      const range = (config.params?.trend_range ?? '1y') as TrendRange
      const points = dashboardCalls === 3 ? retryPoints : trendPoints
      return ok(config, dashboardFixture({ trend: { range, points, currency: 'CNY', display_unit: '元' } }))
    }
    const { wrapper } = await mountDashboard(adapter)

    await wrapper.get('button[name="1月"]').trigger('click')
    await flushPromises()

    const trendCard = wrapper.get('[aria-labelledby="trend-title"]')
    expect(wrapper.get('button[name="1月"]').attributes('aria-pressed')).toBe('true')
    expect(wrapper.text()).toContain('请求失败，请稍后重试')
    expect(trendCard.get('.chart-wrap').classes()).toContain('is-hidden')
    expect(trendCard.get('[aria-label="历史价格趋势图"]').attributes('aria-hidden')).toBe('true')
    expect(trendCard.find('[aria-label="历史价格明细"]').exists()).toBe(false)
    expect(trendCard.text()).not.toContain('2026-02-01')
    expect(trendCard.text()).not.toContain('100.00 元')
    expect(wrapper.findAll('[data-testid="price-metric"]')).toHaveLength(4)
    expect(wrapper.text()).toContain('近期涨跌排名')
    expect(wrapper.text()).toContain('药材行情概览')

    await wrapper.get('button[name="重新加载趋势"]').trigger('click')
    await flushPromises()
    expect(dashboardCalls).toBe(3)
    expect(wrapper.get('button[name="1月"]').attributes('aria-pressed')).toBe('true')
    expect(wrapper.text()).not.toContain('请求失败，请稍后重试')
    expect(trendCard.get('.chart-wrap').classes()).not.toContain('is-hidden')
    expect(trendCard.get('[aria-label="历史价格趋势图"]').attributes('aria-hidden')).toBe('false')
    expect(trendCard.get('[aria-label="历史价格明细"]').text()).toContain('2026-03-15 131.00 元')
    expect(trendCard.text()).not.toContain('2026-02-01 100.00 元')
  })

  it('首次聚合请求失败时保留各区块结构，重试后恢复真实内容', async () => {
    let dashboardAttempts = 0
    const adapter: AxiosAdapter = async (config) => {
      if (config.url === '/herbs') return ok(config, herbs)
      dashboardAttempts += 1
      if (dashboardAttempts === 1) throw new Error('private host failure')
      return ok(config, dashboardFixture())
    }
    const { wrapper } = await mountDashboard(adapter)

    expect(wrapper.text()).toContain('请求失败，请稍后重试')
    expect(wrapper.find('button[name="重新加载首页"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('价格预测')
    expect(wrapper.findAll('[data-testid="price-metric"]')).toHaveLength(4)
    expect(wrapper.text()).toContain('历史价格趋势')
    expect(wrapper.text()).toContain('市场对比')
    expect(wrapper.text()).toContain('近期涨跌排名')
    expect(wrapper.text()).toContain('药材行情概览')

    await wrapper.get('button[name="重新加载首页"]').trigger('click')
    await flushPromises()

    expect(dashboardAttempts).toBe(2)
    expect(wrapper.text()).not.toContain('请求失败，请稍后重试')
    expect(wrapper.text()).toContain('党参 · 核心指标')
  })

  it('涨跌值缺失时显示中文空态而不渲染空值字样', async () => {
    const base = dashboardFixture()
    const payload = dashboardFixture({
      summary: {
        ...base.summary,
        change_7d_percent: null,
        change_7d_baseline_date: null,
        change_30d_percent: null,
        change_30d_baseline_date: null,
      },
    })
    const { wrapper } = await mountDashboard(dashboardAdapter(payload))
    const metrics = wrapper.findAll('[data-testid="price-metric"]')

    expect(metrics.find((metric) => metric.text().includes('近7日涨跌'))?.text()).toContain('暂无数据')
    expect(metrics.find((metric) => metric.text().includes('近30日涨跌'))?.text()).toContain('暂无数据')
    expect(wrapper.text()).not.toMatch(/\bnull\b|\bundefined\b/iu)
  })

  it('公众首页不显示内部字段、英文标注或重量单位', async () => {
    const { wrapper } = await mountDashboard(dashboardAdapter())
    const visible = wrapper.text()

    expect(visible).not.toMatch(/记录数|序列数|质量状态|采集状态|采集细节/)
    expect(visible).not.toMatch(/\b[A-Za-z]+\b/)
    expect(visible).not.toMatch(/公斤|千克|市斤|\bkg\b/i)
  })
})

describe('首页卡片', () => {
  it('预测单独不可用时保留行情内容并显示暂不可用', async () => {
    const { wrapper } = await mountDashboard(dashboardAdapter(dashboardFixture({ prediction: null })))
    expect(wrapper.text()).toContain('120.00')
    expect(wrapper.text()).toContain('暂不可用')
    expect(wrapper.find('.price-trend-chart').exists() || chartMocks.initChart.mock.calls.length > 0).toBe(true)
  })

  it('预测可用时提供中文入口并进入预测页', async () => {
    const ready: PredictionSeries = {
      enabled: true,
      status: 'ready',
      model_name: 'local-model',
      model_version: '1',
      trained_at: null,
      generated_at: '2026-03-01T00:00:00Z',
      points: [],
      currency: 'CNY',
      display_unit: '元',
    }
    const { wrapper, router } = await mountDashboard(dashboardAdapter(dashboardFixture({ prediction: ready })))
    const link = wrapper.get('.showcase-actions a[href^="/prediction"]')

    expect(link.text()).toContain('价格预测')
    expect(link.text()).not.toContain('准备中')
    expect(wrapper.get('a.prediction-action').text()).toBe('查看预测')
    expect(wrapper.get('a.prediction-action').attributes('href')).toBe('/prediction?herb=1')
    await link.trigger('click')
    await flushPromises()

    expect(router.currentRoute.value.fullPath).toBe('/prediction?herb=1')
    expect(wrapper.text()).not.toContain('local-model')
  })

  it('没有共同日期市场数据时不初始化图表，并可在数据就绪后复用容器', async () => {
    const comparison: MarketComparisonData = {
      comparison_date: null,
      markets: [],
      highest_price: null,
      lowest_price: null,
      spread: null,
      reason: 'NO_COMMON_DATE',
      currency: 'CNY',
      display_unit: '元',
    }
    const wrapper = mount(MarketComparison, { props: { comparison } })
    await flushPromises()
    const chartElement = wrapper.get('[aria-label="同规格不同市场价格横向条形图"]').element

    expect(wrapper.text()).toContain('暂无同规格跨市场数据')
    expect(wrapper.text()).toContain('当前筛选下暂无法形成可比市场')
    expect(wrapper.text()).not.toContain('NO_COMMON_DATE')
    expect(chartMocks.initChart).not.toHaveBeenCalled()

    await wrapper.setProps({ comparison: dashboardFixture().market_comparison })
    await flushPromises()
    expect(wrapper.get('[aria-label="同规格不同市场价格横向条形图"]').element).toBe(chartElement)
    expect(chartMocks.initChart).toHaveBeenCalledOnce()
    expect(chartMocks.setOption).toHaveBeenCalledOnce()
  })
})

describe('趋势图生命周期', () => {
  it('仅在当前范围成功显示时提供带价格单位的读屏明细', async () => {
    const trend: DashboardTrend = {
      range: '1y',
      points: trendPoints,
      currency: 'CNY',
      display_unit: '元',
    }
    const wrapper = mount(PriceTrendChart, { props: { trend, range: '1y' } })
    await flushPromises()

    expect(wrapper.get('[aria-label="历史价格明细"]').findAll('li').map((item) => item.text())).toEqual([
      '2026-02-01 100.00 元',
      '2026-03-01 120.00 元',
    ])

    await wrapper.setProps({ error: '请求失败，请稍后重试' })
    expect(wrapper.find('[aria-label="历史价格明细"]').exists()).toBe(false)
    expect(wrapper.get('.chart-wrap').classes()).toContain('is-hidden')
    expect(wrapper.get('[aria-label="历史价格趋势图"]').attributes('aria-hidden')).toBe('true')
  })

  it('提供四个中文范围并在容器或窗口变化时调整尺寸，卸载时销毁实例', async () => {
    let observerCallback: ResizeObserverCallback | undefined
    const disconnect = vi.fn()
    vi.stubGlobal(
      'ResizeObserver',
      class {
        constructor(callback: ResizeObserverCallback) {
          observerCallback = callback
        }
        observe = vi.fn()
        disconnect = disconnect
      },
    )
    const trend: DashboardTrend = {
      range: '1y',
      points: trendPoints,
      currency: 'CNY',
      display_unit: '元',
    }
    const wrapper = mount(PriceTrendChart, { props: { trend, range: '1y' } })
    await flushPromises()

    expect(wrapper.get('.range-group').attributes('role')).toBe('group')
    expect(wrapper.findAll('[data-testid="trend-range"]')).toHaveLength(4)
    expect(wrapper.text()).toContain('1月')
    expect(wrapper.text()).toContain('3月')
    expect(wrapper.text()).toContain('1年')
    expect(wrapper.text()).toContain('全部')
    window.dispatchEvent(new Event('resize'))
    observerCallback?.([], {} as ResizeObserver)
    expect(chartMocks.resize).toHaveBeenCalledTimes(2)

    const option = chartMocks.setOption.mock.calls.at(-1)?.[0] as {
      tooltip: { formatter: (params: Array<{ axisValue: string; data: number }>) => string }
    }
    expect(option.tooltip.formatter([{ axisValue: '2026-03-01', data: 120 }])).toContain('120.00 元')
    expect(option.tooltip.formatter([{ axisValue: '2026-03-01', data: 120 }])).not.toMatch(/公斤|千克|kg/i)

    wrapper.unmount()
    expect(disconnect).toHaveBeenCalledOnce()
    expect(chartMocks.dispose).toHaveBeenCalledOnce()
  })

  it('错误与空态不移除已绑定的图表容器，恢复后复用实例更新', async () => {
    const trend: DashboardTrend = {
      range: '1y',
      points: trendPoints,
      currency: 'CNY',
      display_unit: '元',
    }
    const wrapper = mount(PriceTrendChart, { props: { trend, range: '1y' } })
    await flushPromises()
    const chartElement = wrapper.get('[aria-label="历史价格趋势图"]').element

    await wrapper.setProps({ error: '请求失败，请稍后重试' })
    expect(wrapper.get('[aria-label="历史价格趋势图"]').element).toBe(chartElement)

    await wrapper.setProps({ error: null, trend: { ...trend, points: [] } })
    expect(wrapper.get('[aria-label="历史价格趋势图"]').element).toBe(chartElement)

    await wrapper.setProps({ trend: { ...trend, points: trendPoints.slice(1) } })
    await flushPromises()
    expect(chartMocks.initChart).toHaveBeenCalledOnce()
    expect(chartMocks.setOption).toHaveBeenCalledTimes(2)
  })
})

describe('市场对比图生命周期', () => {
  it('按共同日期渲染横向价格条形图，并响应尺寸、数据与卸载变化', async () => {
    let observerCallback: ResizeObserverCallback | undefined
    const disconnect = vi.fn()
    vi.stubGlobal(
      'ResizeObserver',
      class {
        constructor(callback: ResizeObserverCallback) {
          observerCallback = callback
        }
        observe = vi.fn()
        disconnect = disconnect
      },
    )
    const comparison = dashboardFixture().market_comparison
    const wrapper = mount(MarketComparison, { props: { comparison } })
    await flushPromises()

    expect(chartMocks.initChart).toHaveBeenCalledOnce()
    expect(chartMocks.setOption).toHaveBeenCalledOnce()
    const option = chartMocks.setOption.mock.calls[0][0] as {
      animation: boolean
      tooltip: {
        renderMode: string
        formatter: (params: { name: string; value: number }) => string
      }
      xAxis: { type: string }
      yAxis: { type: string; data: string[] }
      series: Array<{
        type: string
        data: number[]
        itemStyle: { color: (params: { value: number }) => string }
      }>
    }
    expect(option.xAxis.type).toBe('value')
    expect(option.yAxis).toMatchObject({ type: 'category', data: ['亳州市场', '成都市场'] })
    expect(option.series[0]).toMatchObject({ type: 'bar', data: [120, 116] })
    const color = option.series[0].itemStyle.color
    expect(color({ value: 120 })).toBe('#1f4d3a')
    expect(color({ value: 116 })).toBe('#95603b')
    expect(color({ value: 118 })).toBe('#b9c9c1')
    expect(option.tooltip.renderMode).toBe('richText')
    expect(option.tooltip.formatter({ name: '亳州市场', value: 120 })).toBe(
      '2026年3月1日\n亳州市场：120.00 元',
    )

    window.dispatchEvent(new Event('resize'))
    observerCallback?.([], {} as ResizeObserver)
    expect(chartMocks.resize).toHaveBeenCalledTimes(2)

    await wrapper.setProps({
      comparison: {
        ...comparison,
        markets: comparison.markets.slice(0, 1),
        spread: '0.00',
      },
    })
    await flushPromises()
    expect(chartMocks.initChart).toHaveBeenCalledOnce()
    expect(chartMocks.setOption).toHaveBeenCalledTimes(2)

    wrapper.unmount()
    expect(disconnect).toHaveBeenCalledOnce()
    expect(chartMocks.dispose).toHaveBeenCalledOnce()
  })

  it('系统要求减少动态效果时关闭趋势图和市场图动画', async () => {
    vi.stubGlobal(
      'matchMedia',
      vi.fn(() => ({
        matches: true,
        media: '(prefers-reduced-motion: reduce)',
        onchange: null,
        addListener: vi.fn(),
        removeListener: vi.fn(),
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
        dispatchEvent: vi.fn(),
      })),
    )
    const fixture = dashboardFixture()
    mount(PriceTrendChart, { props: { trend: fixture.trend, range: 'all' } })
    mount(MarketComparison, { props: { comparison: fixture.market_comparison } })
    await flushPromises()

    expect(chartMocks.setOption).toHaveBeenCalledTimes(2)
    for (const [option] of chartMocks.setOption.mock.calls) {
      expect((option as { animation: boolean }).animation).toBe(false)
    }
  })
})
