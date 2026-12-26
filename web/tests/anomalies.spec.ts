import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, expect, it, vi } from 'vitest'
import type { Router } from 'vue-router'
import { apiClient } from '../src/api/client'
import AnomaliesView from '../src/views/AnomaliesView.vue'

enableAutoUnmount(afterEach)
afterEach(() => vi.restoreAllMocks())
const combination = { series_id: 101, market_id: 10, market_code: 'bozhou', market_name: '亳州',
  origin_id: 20, origin_code: 'gansu', origin_name: '甘肃', specification_id: 30, specification_name: '统货' }
const event = { date: '2026-10-02', price: '110', previous_price: '100', change_percent: '10.00',
  risk: {level:'medium', summary:'单日上涨 10.00%，超出双规则区间。', action:'核对相邻报价',
    changes:[{days:7,change:10}]}, follow_up:{state:'pending',date:'2026-10-09',price:null},
  reference_count: 60, rules: ['3sigma', 'iqr'], sigma_lower: 0, sigma_upper: 0, iqr_lower: 0, iqr_upper: 0 }
const payload = { series_id: 101, context: { herb: '党参', market: '亳州', origin: '甘肃', specification: '统货' },
  start_date: '2026-10-01', end_date: '2026-10-03', data_as_of: '2026-10-03', rule_version: 'daily-returns-v1',
  reference_days: 60, min_reference_count: 30, min_change_percent: 5, evaluated_days: 3,
  skipped_gap_days: 0, skipped_reference_days: 0,
  points: [{ date: '2026-10-01', price: '100' }, { date: '2026-10-02', price: '110' }], items: [event] }

function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>((done) => { resolve = done })
  return { promise, resolve }
}

async function mountAt(url: string) {
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/anomalies', component: AnomaliesView }] })
  await router.push(url)
  await router.isReady()
  const wrapper = mount(AnomaliesView, { global: { plugins: [router] } })
  await flushPromises()
  return wrapper
}

async function page(data = payload, fail = false) {
  vi.spyOn(apiClient, 'get').mockImplementation(async (url) => {
    if (url === '/herbs') return { data: [{ id: 1, code: 'dangshen', name: '党参', primary_series_id: 101 }] }
    if (url === '/herbs/1/filters') return { data: { markets: [], origins: [], specifications: [], combinations: [combination] } }
    if (fail) throw new Error('failed')
    return { data }
  })
  return mountAt('/anomalies?herb=1&series=101')
}

function pageRouter(wrapper: Awaited<ReturnType<typeof page>>): Router {
  return wrapper.vm.$router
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
  expect(pageRouter(wrapper).currentRoute.value.query).toEqual({ herb: '1' })
})

it('keeps partial selections in the URL so refreshing can restore them', async () => {
  const wrapper = await page()
  await wrapper.get('select[name="市场"]').setValue('')
  await wrapper.get('select[name="市场"]').setValue('10')
  await flushPromises()
  expect(pageRouter(wrapper).currentRoute.value.query).toEqual({ herb: '1', market: '10' })
  await wrapper.get('select[name="产地"]').setValue('20')
  await flushPromises()
  expect(pageRouter(wrapper).currentRoute.value.query).toEqual({ herb: '1', market: '10', origin: '20' })
})

it('restores dates when navigating to another query on the same route', async () => {
  const wrapper = await page()
  await pageRouter(wrapper).push('/anomalies?herb=1&series=101&start_date=2026-09-01&end_date=2026-09-30')
  await flushPromises()
  expect((wrapper.get('input[name="开始日期"]').element as HTMLInputElement).value).toBe('2026-09-01')
  expect((wrapper.get('input[name="结束日期"]').element as HTMLInputElement).value).toBe('2026-09-30')
  expect(apiClient.get).toHaveBeenLastCalledWith('/anomalies/report', expect.objectContaining({
    params: { series_id: 101, start_date: '2026-09-01', end_date: '2026-09-30' },
  }))
})

it('reflects invalid dates in the URL without sending a detection request', async () => {
  const wrapper = await page()
  const before = vi.mocked(apiClient.get).mock.calls.filter(([url]) => url === '/anomalies/report').length
  await wrapper.get('input[name="开始日期"]').setValue('2026-10-03')
  await wrapper.get('input[name="结束日期"]').setValue('2026-10-01')
  await flushPromises()
  expect(pageRouter(wrapper).currentRoute.value.query).toMatchObject({ start_date: '2026-10-03', end_date: '2026-10-01' })
  expect(wrapper.get('[role="alert"]').text()).toContain('开始日期不能晚于结束日期')
  expect(vi.mocked(apiClient.get).mock.calls.filter(([url]) => url === '/anomalies/report')).toHaveLength(before + 1)
})

it('preserves a complete incoming link while initial filters are loading', async () => {
  const pending = deferred<{ data: { combinations: typeof combination[] } }>()
  vi.spyOn(apiClient, 'get').mockImplementation(async (url) => {
    if (url === '/herbs') return { data: [{ id: 1, name: '党参', primary_series_id: 101 }] }
    if (url === '/herbs/1/filters') return pending.promise
    return { data: payload }
  })
  const url = '/anomalies?herb=1&series=101&start_date=2026-10-01&end_date=2026-10-03'
  const wrapper = await mountAt(url)
  expect(pageRouter(wrapper).currentRoute.value.fullPath).toBe(url)
  expect(vi.mocked(apiClient.get).mock.calls.some(([path]) => path === '/anomalies/report')).toBe(false)
  pending.resolve({ data: { combinations: [combination] } })
  await flushPromises()
  expect(pageRouter(wrapper).currentRoute.value.fullPath).toBe(url)
  expect(wrapper.text()).toContain('党参 · 亳州 · 甘肃 · 统货')
})

it('switches identity on same-route navigation and ignores an older late response', async () => {
  const older = deferred<{ data: typeof payload }>()
  const nextCombination = { ...combination, series_id: 202, market_id: 11, market_name: '安国' }
  const nextPayload = { ...payload, series_id: 202, context: { ...payload.context, herb: '黄芪', market: '安国' } }
  const signals: AbortSignal[] = []
  vi.spyOn(apiClient, 'get').mockImplementation(async (url, config) => {
    if (url === '/herbs') return { data: [
      { id: 1, name: '党参', primary_series_id: 101 }, { id: 2, name: '黄芪', primary_series_id: 202 },
    ] }
    if (url === '/herbs/1/filters') return { data: { combinations: [combination] } }
    if (url === '/herbs/2/filters') return { data: { combinations: [nextCombination] } }
    if ((config?.params as { series_id?: number } | undefined)?.series_id === 101) {
      signals.push(config?.signal as AbortSignal)
      return older.promise
    }
    return { data: nextPayload }
  })
  const wrapper = await mountAt('/anomalies?herb=1&series=101')
  await pageRouter(wrapper).push('/anomalies?herb=2&series=202')
  await flushPromises()
  expect(signals[0].aborted).toBe(true)
  expect((wrapper.get('select[name="药材"]').element as HTMLSelectElement).value).toBe('2')
  expect(wrapper.text()).toContain('黄芪 · 安国 · 甘肃 · 统货')
  older.resolve({ data: payload })
  await flushPromises()
  expect(wrapper.text()).not.toContain('党参 · 亳州 · 甘肃 · 统货')
  expect(pageRouter(wrapper).currentRoute.value.query).toEqual({ herb: '2', series: '202' })
})

it('updates the herb URL immediately while its new filters are still loading', async () => {
  const filters = deferred<{ data: { combinations: typeof combination[] } }>()
  vi.spyOn(apiClient, 'get').mockImplementation(async (url) => {
    if (url === '/herbs') return { data: [
      { id: 1, name: '党参', primary_series_id: 101 }, { id: 2, name: '黄芪', primary_series_id: 202 },
    ] }
    if (url === '/herbs/1/filters') return { data: { combinations: [combination] } }
    if (url === '/herbs/2/filters') return filters.promise
    return { data: payload }
  })
  const wrapper = await mountAt('/anomalies?herb=1&series=101')
  await wrapper.get('select[name="药材"]').setValue('2')
  await flushPromises()
  expect(pageRouter(wrapper).currentRoute.value.query).toEqual({ herb: '2' })
  expect(wrapper.text()).not.toContain('党参 · 亳州 · 甘肃 · 统货')
  filters.resolve({ data: { combinations: [] } })
  await flushPromises()
})

it('shows a retry when the endpoint fails', async () => {
  const wrapper = await page(payload, true)
  expect(wrapper.get('[role="alert"]').text()).toContain('请求失败')
  expect(wrapper.text()).toContain('重新加载')
})

it('shows statistical risk and exports without local model or account routes', async ()=>{
  const wrapper = await page()
  expect(wrapper.text()).toContain('中风险')
  expect(wrapper.text()).toContain('效果评价')
  expect(wrapper.text()).toContain('核对相邻报价')
  expect(wrapper.text()).toContain('导出报告')
  expect(wrapper.find('[data-interpret]').exists()).toBe(false)
})

it('keeps the original detector usable when the running API predates reports', async ()=>{
  const {risk,follow_up,...hit}=event
  const legacy={...payload,items:[hit]}
  const {ApiFailure}=await import('../src/api/client')
  vi.spyOn(apiClient,'get').mockImplementation(async url=>{
    if(url==='/herbs') return {data:[{id:1,name:'党参',primary_series_id:101}]}
    if(url==='/herbs/1/filters') return {data:{combinations:[combination]}}
    if(url==='/anomalies/report') throw new ApiFailure('missing',{status:404})
    return {data:legacy}
  })
  const wrapper=await mountAt('/anomalies?herb=1&series=101')
  expect(wrapper.text()).toContain('重新启动')
  expect(wrapper.text()).toContain('10.00%')
  expect(wrapper.find('[data-export]').exists()).toBe(false)
})

it('opens a linked historical event without cutting off the follow-up window', async ()=>{
  const wrapper=await page({...payload,items:[{...event,date:'2026-10-03'},event]})
  await pageRouter(wrapper).push('/anomalies?herb=1&series=101&end_date=2026-10-10&event=2026-10-02')
  await flushPromises()
  expect(wrapper.get('[data-selected-event]').text()).toContain('2026-10-02')
  expect(pageRouter(wrapper).currentRoute.value.query.end_date).toBe('2026-10-10')
})

it('loads the public overview on demand and filters reports by risk level',async()=>{
  const wrapper=await page()
  expect(wrapper.find('a[href^="/workspace"]').exists()).toBe(false)
  const row={...payload.context,...event,series_id:101,herb_id:1}
  vi.mocked(apiClient.get).mockResolvedValueOnce({data:{series_count:2,start_date:'2026-10-01',
    end_date:'2026-10-10',items:[row,{...row,series_id:102,herb:'黄芪',risk:{...event.risk,level:'high'}}]}})
  await wrapper.get('[data-overview]').trigger('click')
  await flushPromises()
  expect(wrapper.findAll('[data-risk-link]')).toHaveLength(2)
  await wrapper.get('[aria-label="风险筛选"]').setValue('high')
  expect(wrapper.findAll('[data-risk-link]')).toHaveLength(1)
  expect(wrapper.get('[data-risk-link]').text()).toContain('黄芪')
  expect(wrapper.get('[data-risk-link]').attributes('href')).toContain('event=2026-10-02')
  expect(wrapper.get('[aria-label="异动效果评价"]').text()).toContain('高风险')
  await wrapper.get('[data-overview]').trigger('click')
  expect(wrapper.find('[data-selected-event]').exists()).toBe(true)
})

it('escapes report markup and spreadsheet formulas in downloaded files', async () => {
  const wrapper=await page({...payload,context:{...payload.context,herb:'=危险<script>'}})
  const blobs:Blob[]=[]
  vi.stubGlobal('URL',class extends URL{
    static createObjectURL(value:Blob){ blobs.push(value); return 'blob:test' }
    static revokeObjectURL(){}
  })
  vi.spyOn(HTMLAnchorElement.prototype,'click').mockImplementation(()=>{})
  try {
    await wrapper.get('[data-export="html"]').trigger('click')
    await wrapper.get('[data-export="csv"]').trigger('click')
    const read=(blob:Blob)=>new Promise<string>(resolve=>{
      const reader=new FileReader()
      reader.onload=()=>resolve(String(reader.result))
      reader.readAsText(blob)
    })
    const html=await read(blobs[0])
    expect(html).toContain('&lt;script&gt;')
    expect(html).not.toContain('<script>')
    expect(html).not.toContain('复核确认率')
    const csv=await read(blobs[1])
    expect(csv).toContain("'=危险")
    expect(csv).not.toContain('本地模型')
  } finally {vi.unstubAllGlobals()}
})
