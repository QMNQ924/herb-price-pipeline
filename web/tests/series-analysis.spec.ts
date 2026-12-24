import { afterEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { apiClient, ApiFailure } from '../src/api/client'
import SeriesAnalysis from '../src/components/SeriesAnalysis.vue'

const report = {
  version:'first', as_of:'2026-12-24', db_day:'2026-12-24', model_enabled:true,
  identity:{herb:'川芎',series_id:47,herb_id:9,market:'安国',origin:'四川',specification:'统个',source:'zyctd',unit_status:'unknown'},
  latest:13.5, days:90, percentile:10, low:13, high:14, season:null,
  changes:[{days:7,date:'2026-12-17',base:null,change:null}],
  markets:[], peers:[], weekly:null, monthly:[], events:{count:0,evaluated:0,last:null},
}
enableAutoUnmount(afterEach)
afterEach(()=>{vi.restoreAllMocks()})

it('只在点击后加载，先展示数据，再显示与当前报告匹配的模型解读',async()=>{
  const get = vi.spyOn(apiClient,'get').mockResolvedValue({data:report})
  const post = vi.spyOn(apiClient,'post').mockResolvedValue({data:{
    version:report.version, mode:'local',text:'短期对照日缺报。',notice:'已生成',
  }})
  const view = mount(SeriesAnalysis,{props:{seriesId:47}})
  expect(get).not.toHaveBeenCalled()
  await view.get('button').trigger('click')
  await flushPromises()
  expect(post).toHaveBeenCalledWith('/profile/47/analysis',{version:'first'},expect.objectContaining({timeout:135000}))
  expect(view.text()).toContain('短期对照日缺报')
  expect(view.text()).toContain('暂无对照')
  expect(view.text()).toContain('未跨日比价')
  expect(view.text()).toContain('重量单位待核实')
  expect(view.text()).not.toContain('没有风险')
})

it('切换品规时丢弃迟到的解读',async()=>{
  vi.spyOn(apiClient,'get').mockResolvedValue({data:report})
  let finish!: (value:unknown)=>void
  vi.spyOn(apiClient,'post').mockReturnValue(new Promise(resolve=>{finish=resolve}) as ReturnType<typeof apiClient.post>)
  const view=mount(SeriesAnalysis,{props:{seriesId:47}})
  await view.get('button').trigger('click')
  await flushPromises()
  expect(view.text()).toContain('川芎')
  await view.setProps({seriesId:84})
  finish({data:{mode:'local',text:'旧品规的解释',version:'first'}})
  await flushPromises()
  expect(view.text()).not.toMatch(/川芎|旧品规/)
})

it('本地模型未启用时不请求推理',async()=>{
  vi.spyOn(apiClient,'get').mockResolvedValue({data:{...report,model_enabled:false}})
  const post=vi.spyOn(apiClient,'post')
  const view=mount(SeriesAnalysis,{props:{seriesId:47}})
  await view.get('button').trigger('click')
  await flushPromises()
  expect(post).not.toHaveBeenCalled()
  expect(view.text()).toContain('统计摘要')
})

it('行情批次发生变化后提示重新分析',async()=>{
  vi.spyOn(apiClient,'get').mockResolvedValue({data:report})
  vi.spyOn(apiClient,'post').mockRejectedValue(new ApiFailure('行情已更新',{status:409}))
  const view=mount(SeriesAnalysis,{props:{seriesId:47}})
  await view.get('button').trigger('click')
  await flushPromises()
  expect(view.get('[role=alert]').text()).toContain('重新分析')
  expect(view.text()).not.toContain('川芎')
})
