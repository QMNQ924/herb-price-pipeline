import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import type { Component } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, expect, it, vi } from 'vitest'
import { apiClient } from '../src/api/client'
import { routes } from '../src/router'

enableAutoUnmount(afterEach)
afterEach(() => vi.restoreAllMocks())

const identities = ['党参', '黄芪', '当归', '甘草'].map((herb, index) => ({
  series_id: `zyctd-herb-${index}`, source: 'ZYCTD', herb, market: '安国药市', origin: '甘肃',
  specification: '统货', unit: null, unit_status: 'unknown', api_series_id: 101 + index, herb_id: index + 1,
}))
const features = { n: 57, mean_return_pct: 0.24, volatility_pct: 3.2, large_change_fraction: 0.12 }
const stats = { n: 57, antecedent_n: 10, consequent_n: 12, joint_n: 8, support: 8 / 57, confidence: 0.8, lift: 3.8 }
const rule = (left: number, right: number) => ({
  antecedent: { series_id: identities[left].series_id, herb: identities[left].herb, direction: 'up' },
  consequent: { series_id: identities[right].series_id, herb: identities[right].herb, direction: 'down' },
  discovery: stats,
  later: { n: 22, antecedent_n: 0, consequent_n: 5, joint_n: 0, support: 0, confidence: null, lift: null },
  later_meets_thresholds: false,
})
const analysis = {
  schema_version: 'price-mining-v1', batch_id: '20261112-fixture', as_of: '2026-11-12', data_as_of: '2026-11-11',
  discovery_period: { start: '2020-01', end: '2024-12', common_months: Array.from({ length: 60 }, (_, index) => `${2020 + Math.floor(index / 12)}-${String(index % 12 + 1).padStart(2, '0')}`).filter(month => !['2020-01', '2023-01', '2023-02'].includes(month)) },
  later_period: { start: '2025-01', end: '2026-10', common_months: Array.from({ length: 22 }, (_, index) => `${2025 + Math.floor(index / 12)}-${String(index % 12 + 1).padStart(2, '0')}`) },
  method: { returns: '100 * (price_mean / previous_price_mean - 1)',
    features: ['mean_return_pct', 'volatility_pct', 'large_change_fraction'], discovery_min_returns: 48, later_min_common_months: 12,
    kmeans: { k_candidates: [2, 3, 4, 5], random_state: 20261112, n_init: 20, algorithm: 'lloyd', min_cluster_size: 2 },
    association: { algorithm: 'FP-Growth', min_support: 0.1, min_confidence: 0.6, min_lift: 1.2, max_len: 2, change_threshold_pct: 5, threshold_atol_pct: Number.EPSILON * 800 }, correlation: 'Pearson' },
  coverage: identities.map((identity, index) => ({ ...identity, discovery_n: index === 3 ? 0 : 57,
    later_n: 22, included: index !== 3, reason: index === 3 ? '发现期有效收益月份不足48个' : '' })),
  clusters: { status: 'ready', selected_k: 2, silhouette: 0.56, stability_fraction: 1 / 3,
    candidates: [{ k: 2, silhouette: 0.56, min_size: 2, status: 'valid', reason: '' },
      { k: 3, silhouette: null, min_size: 1, status: 'invalid', reason: '最小分组人数不足2' }],
    profiles: [{ cluster: 1, size: 2, mean_return_pct: 0.24, volatility_pct: 3.2, large_change_fraction: 0.12 },
      { cluster: 2, size: 1, mean_return_pct: 0.8, volatility_pct: 5.2, large_change_fraction: 0.24 }],
    members: identities.slice(0, 3).map((identity, index) => ({ ...identity, cluster: index === 2 ? 2 : 1,
      later_cluster: 1, discovery: features, later: { ...features, n: 22 } })) },
  rules: [rule(0, 1), rule(1, 2)],
  correlations: [{ left_series_id: identities[0].series_id, right_series_id: identities[1].series_id,
    discovery_r: 0.3, later_r: 0.8, discovery_n: 57, later_n: 22 },
  { left_series_id: identities[1].series_id, right_series_id: identities[2].series_id,
    discovery_r: -0.9, later_r: 0.1, discovery_n: 57, later_n: 22 },
  { left_series_id: identities[0].series_id, right_series_id: identities[2].series_id,
    discovery_r: null, later_r: null, discovery_n: 57, later_n: 22 }],
  notices: ['当前修订快照的探索性描述'],
}
const ready = { status: 'ready', analysis }

async function page(data: unknown = ready) {
  if (!vi.isMockFunction(apiClient.get)) vi.spyOn(apiClient, 'get').mockResolvedValue({ data })
  const route = routes.find(item => item.path === '/mining')
  expect(route, '关联分析路由应已注册').toBeDefined()
  const view = await (route!.component as () => Promise<{ default: Component }>)()
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/mining', component: view.default }, { path: '/prices', component: { template: '<div />' } },
  ] })
  await router.push('/mining')
  await router.isReady()
  const wrapper = mount(view.default, { global: { plugins: [router] } })
  await flushPromises()
  return wrapper
}

it('displays frozen periods, exclusions, cluster candidates and matched history links', async () => {
  const wrapper = await page()
  expect(wrapper.get('h1').text()).toBe('关联分析')
  expect(apiClient.get).toHaveBeenCalledWith('/mining', expect.objectContaining({ signal: expect.any(AbortSignal) }))
  expect(wrapper.text()).toContain('2026-11-11')
  expect(wrapper.text()).toContain('2020-01 至 2024-12')
  expect(wrapper.text()).toContain('57 个共同月份')
  expect(wrapper.get('[data-exclusions]').text()).toContain('甘草')
  expect(wrapper.get('[data-exclusions]').text()).toContain('发现期有效收益月份不足48个')
  expect(wrapper.get('[data-clusters]').text()).toContain('0.560')
  expect(wrapper.get('[data-clusters]').text()).toContain('最小分组人数不足2')
  expect(wrapper.get('[data-clusters]').text()).toContain('33.3%')
  expect(wrapper.text()).toContain('分组变化比例')
  expect(wrapper.text()).toContain('不是预测准确率')
  expect(wrapper.get('[data-member="zyctd-herb-0"] a').attributes('href')).toBe('/prices?herb=1&series=101')
  expect(wrapper.get('[data-member="zyctd-herb-0"]').text()).toContain('ZYCTD · 安国药市 · 甘肃 · 统货')
})

it('filters rules and correlations by either side and keeps discovery correlation ranking', async () => {
  const wrapper = await page()
  expect(wrapper.findAll('[data-rule]')).toHaveLength(2)
  const correlations = wrapper.findAll('[data-correlation]')
  expect(correlations).toHaveLength(3)
  expect(correlations[0].text()).toContain('-0.900')
  expect(correlations.at(-1)!.text()).toContain('不可计算')
  await wrapper.get('select[aria-label="筛选药材"]').setValue(identities[0].series_id)
  expect(wrapper.findAll('[data-rule]')).toHaveLength(1)
  expect(wrapper.findAll('[data-correlation]')).toHaveLength(2)
  expect(wrapper.get('[data-rule]').text()).toContain('党参 上涨')
  expect(wrapper.get('[data-rule]').text()).toContain('黄芪 下跌')
})

it('shows both rule periods with actual counts and null denominators', async () => {
  const wrapper = await page()
  const firstRule = wrapper.findAll('[data-rule]')[0]
  expect(firstRule.text()).toContain('14.0%')
  expect(firstRule.text()).toContain('80.0%')
  expect(firstRule.text()).toContain('3.800')
  expect(firstRule.text()).toContain('8 / 57')
  expect(firstRule.text()).toContain('10')
  expect(firstRule.text()).toContain('12')
  expect(firstRule.text()).toContain('0 / 22')
  expect(firstRule.text()).toContain('不可计算')
  expect(wrapper.text()).toContain('FP-Growth')
  expect(wrapper.text()).toContain('初始阈值')
  expect(wrapper.text()).toContain('同月')
  expect(wrapper.text()).toContain('不表示因果关系')
  expect(wrapper.text()).toContain('不能用于领先预测')
})

it.each(['preparing', 'unavailable'])('shows %s without fabricating results', async status => {
  const wrapper = await page({ status, message: status === 'preparing' ? '分析结果正在准备中' : '分析结果暂时不可用' })
  expect(wrapper.get('[role="status"]').text()).toContain(status === 'preparing' ? '正在准备中' : '暂时不可用')
  expect(wrapper.find('[data-clusters]').exists()).toBe(false)
  expect(wrapper.findAll('[data-rule]')).toHaveLength(0)
})

it('distinguishes no discovered rules and insufficient clustering', async () => {
  const wrapper = await page({ status: 'ready', analysis: { ...analysis, rules: [],
    clusters: { ...analysis.clusters, status: 'insufficient', selected_k: null, silhouette: null,
      stability_fraction: null, profiles: [], members: [] } } })
  expect(wrapper.text()).toContain('未发现达到初始阈值的同期规则')
  expect(wrapper.text()).toContain('当前样本不足以形成合格分组')
  expect(wrapper.find('[data-member]').exists()).toBe(false)
})

it('retries a failed request without exposing the original exception', async () => {
  vi.spyOn(apiClient, 'get').mockRejectedValueOnce(new Error('D:/private/bundle.json')).mockResolvedValueOnce({ data: ready })
  const wrapper = await page()
  expect(wrapper.get('[role="alert"]').text()).toContain('请求失败')
  expect(wrapper.text()).not.toContain('private')
  await wrapper.get('button[data-retry]').trigger('click')
  await flushPromises()
  expect(wrapper.find('[role="alert"]').exists()).toBe(false)
  expect(wrapper.findAll('[data-rule]')).toHaveLength(2)
})

it('cancels an unfinished request on unmount', async () => {
  let signal: AbortSignal | undefined
  vi.spyOn(apiClient, 'get').mockImplementation((_url, config) => {
    signal = config?.signal as AbortSignal
    return new Promise(() => undefined)
  })
  const wrapper = await page()
  expect(wrapper.get('[role="status"]').text()).toContain('正在加载')
  wrapper.unmount()
  expect(signal?.aborted).toBe(true)
})
