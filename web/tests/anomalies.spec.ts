import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, expect, it, vi } from 'vitest'
import { apiClient } from '../src/api/client'
import AnomaliesView from '../src/views/AnomaliesView.vue'

enableAutoUnmount(afterEach)
afterEach(() => vi.restoreAllMocks())
const combination = { series_id: 101, market_id: 10, market_code: 'bozhou', market_name: '亳州',
  origin_id: 20, origin_code: 'gansu', origin_name: '甘肃', specification_id: 30, specification_name: '统货' }
const event = { date: '2026-10-02', price: '110', previous_price: '100', change_percent: '10.00',
  reference_count: 60, rules: ['3sigma', 'iqr'], sigma_lower: 0, sigma_upper: 0, iqr_lower: 0, iqr_upper: 0 }
const payload = { series_id: 101, context: { herb: '党参', market: '亳州', origin: '甘肃', specification: '统货' },
  start_date: '2026-10-01', end_date: '2026-10-03', data_as_of: '2026-10-03', rule_version: 'daily-returns-v1',
  reference_days: 60, min_reference_count: 30, min_change_percent: 5, evaluated_days: 3,
  skipped_gap_days: 0, skipped_reference_days: 0,
  points: [{ date: '2026-10-01', price: '100' }, { date: '2026-10-02', price: '110' }], items: [event] }

async function page(data = payload, fail = false) {
  vi.spyOn(apiClient, 'get').mockImplementation(async (url) => {
    if (url === '/herbs') return { data: [{ id: 1, code: 'dangshen', name: '党参', primary_series_id: 101 }] }
    if (url === '/herbs/1/filters') return { data: { markets: [], origins: [], specifications: [], combinations: [combination] } }
    if (fail) throw new Error('failed')
    return { data }
  })
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/anomalies', component: AnomaliesView }] })
  await router.push('/anomalies?herb=1&series=101')
  await router.isReady()
  const wrapper = mount(AnomaliesView, { global: { plugins: [router] } })
  await flushPromises()
  return wrapper
}

it('shows source identity and selects a real anomaly point with its thresholds', async () => {
  const wrapper = await page()
  expect(wrapper.text()).toContain('党参 · 亳州 · 甘肃 · 统货')
  expect(wrapper.text()).toContain('10.00%')
  await wrapper.get('button[data-event="2026-10-02"]').trigger('click')
  expect(wrapper.get('[data-selected-event]').text()).toContain('60 个有效日涨跌幅')
  expect(wrapper.findAll('circle[data-anomaly]')).toHaveLength(1)
})

it('distinguishes no rule hits from insufficient reference coverage', async () => {
  const wrapper = await page({ ...payload, items: [], evaluated_days: 0, skipped_reference_days: 2 })
  expect(wrapper.text()).toContain('参考样本不足')
  expect(wrapper.text()).not.toContain('未发现符合当前规则的异动')
})

it('clears stale results immediately when selection becomes incomplete', async () => {
  const wrapper = await page()
  await wrapper.get('select[name="市场"]').setValue('')
  await flushPromises()
  expect(wrapper.findAll('circle[data-anomaly]')).toHaveLength(0)
  expect(wrapper.text()).toContain('请选择完整的市场、产地和规格')
})

it('shows a retry when the endpoint fails', async () => {
  const wrapper = await page(payload, true)
  expect(wrapper.get('[role="alert"]').text()).toContain('请求失败')
  expect(wrapper.text()).toContain('重新加载')
})
