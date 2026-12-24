import { mount,flushPromises } from '@vue/test-utils'
import { it,expect,vi } from 'vitest'
import { apiClient } from '../src/api/client'
import MarketBreadth from '../src/components/MarketBreadth.vue'

it('按主品规展示自编指数、市场宽度与品规链接',async()=>{
  const request=vi.spyOn(apiClient,'get').mockResolvedValue({data:{summary:{
    up:1,flat:0,down:0,day:'2026-12-23',n:1,index:101.111,missing:0,
    items:[{herb:'川芎',herb_id:3,series_id:9,price:13,change:1.8}]
  }}})
  const wrapper=mount(MarketBreadth)
  await flushPromises()
  expect(wrapper.text()).toContain('101.11')
  expect(wrapper.get('a[href*="series=9"]').text()).toContain('川芎')
  request.mockRestore()
})
