import { readFileSync } from 'node:fs'
import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, expect, it, vi } from 'vitest'
import ResearchView from '../src/views/ResearchView.vue'
import { apiClient } from '../src/api/client'

const plot = vi.hoisted(() => vi.fn())
vi.mock('../src/lib/echarts', () => ({ initChart: () => ({ setOption: plot, resize: vi.fn(), dispose: vi.fn() }) }))
const data = JSON.parse(readFileSync('../config/research_lab.json','utf8'))
data.series.forEach((s:Record<string,number>, i:number) => { s.series_id = i+1; s.herb_id = i+101 })

async function open(query:string) {
  const router = createRouter({history:createMemoryHistory(),routes:[{path:'/research',component:ResearchView}]})
  await router.push('/research'+query)
  vi.spyOn(apiClient,'get').mockResolvedValue({data})
  const view = mount(ResearchView,{global:{plugins:[router]}})
  await flushPromises()
  return view
}

afterEach(() => vi.restoreAllMocks())

it('switches gate variants for the exact specification and shows pending results', async()=>{
  const view = await open('?herb=101')
  expect(apiClient.get).toHaveBeenCalledWith('/research/lab')
  expect(view.text()).toContain('2027-01')
  expect(view.text()).toContain('待验证')
  expect(view.text()).not.toContain('变价概率为')
  await view.get('[aria-label="判别方案"]').setValue('daily')
  const forecast = data.series[0].forecasts.find((f:{model:string})=>f.model==='daily')
  expect(view.text()).toContain(forecast.score.toFixed(3))
  view.unmount()
})

it('does not silently substitute an unrelated series', async()=>{
  const view = await open('?series=9999')
  expect(view.text()).toContain('未纳入')
  expect(view.text()).not.toContain('2027-01')
  view.unmount()
})

it('keeps a selected held-out series in its own comparison group',async()=>{
  const view = await open('?series=1')
  await view.get('.forecast a').trigger('click')
  await flushPromises()
  expect(view.get<HTMLSelectElement>('[aria-label="样本组"]').element.value).toBe('transfer')
  expect(view.text()).toContain('180 条')
  view.unmount()
})

it('keeps classic results reachable and can retry a failed publication',async()=>{
  const router=createRouter({history:createMemoryHistory(),routes:[{path:'/research',component:ResearchView}]})
  await router.push('/research')
  vi.spyOn(apiClient,'get').mockRejectedValueOnce(new Error()).mockResolvedValueOnce({data})
  const view=mount(ResearchView,{global:{plugins:[router]}})
  await flushPromises()
  expect(view.get('[role="alert"]').text()).toContain('暂不可用')
  expect(view.get('a[href*="classic"]').text()).toBe('经典回测')
  await view.get('button').trigger('click')
  await flushPromises()
  expect(view.text()).toContain('2027-02')
  view.unmount()
})

it('shows the original industry report and leaves missing months empty',async()=>{
  const view = await open('?tab=index')
  expect(view.text()).toContain('2185.74')
  expect(view.text()).toContain('2026-12-10')
  await view.get('[aria-label="指数区间"]').setValue('0')
  const option = plot.mock.calls.at(-1)![0]
  expect(option.xAxis.data[8]).toBe('2020-09')
  expect(option.series[0].data[8]).toBeNull()
  view.unmount()
})

it('separates permutation effects from external factor experiments',async()=>{
  const view = await open('?tab=factors')
  expect(view.text()).toContain('+0.479')
  expect(view.text()).toContain('3.5489')
  view.unmount()
})

it('compares only the selected group, horizon and period',async()=>{
  const view = await open('?tab=compare')
  expect(view.text()).toContain('ARIMA')
  await view.get('[aria-label="样本组"]').setValue('transfer')
  expect(view.text()).not.toContain('ARIMA')
  expect(view.text()).toContain('70.00%')
  await view.get('[aria-label="预测步长"]').setValue('2')
  expect(view.text()).toContain('160')
  await view.get('[aria-label="评估区间"]').setValue('november')
  expect(view.text()).toContain('20 条')
  view.unmount()
})

it('shows the h2 baselines and same-target comparisons separately from frozen fits',async()=>{
  const view = await open('?tab=compare')
  await view.get('[aria-label="预测步长"]').setValue('2')
  expect(view.text()).toContain('5.93%')
  await view.get('[aria-label="评估区间"]').setValue('matched')
  expect(view.text()).toContain('56 条')
  expect(view.text()).toContain('6.69%')
  await view.get('[aria-label="评估区间"]').setValue('fixed')
  expect(view.text()).toContain('2025-12')
  expect(view.text()).toContain('5.90%')
  expect(view.text()).not.toContain('第一阶段识别出')
  await view.get('[aria-label="样本组"]').setValue('transfer')
  expect(view.text()).not.toContain('ARIMA')
  view.unmount()
})
