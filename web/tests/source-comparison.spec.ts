import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import { apiClient } from '../src/api/client'
import SourceComparisonView from '../src/views/SourceComparisonView.vue'
import { spread, type Group } from '../src/lib/source-comparison'

const report = {
  generated: '2026-12-28 04:17',
  groups: [
    { herb:'当归', market:'亳州市场', origin:'甘肃', spec:'散把',
      units:{zyctd:null, kmzyw:'元/千克', yt1998:null},
      quotes:{'2026-12-26':{zyctd:30, kmzyw:33, yt1998:35}, '2026-12-27':{kmzyw:33}} },
    { herb:'丹参', market:'安国市场', origin:'山东', spec:'统',
      units:{zyctd:null, kmzyw:'元/千克'}, quotes:{'2026-12-26':{zyctd:12, kmzyw:13}} },
  ],
  origins:[{date:'2026-12-27', product:'党参', place:'甘肃定西市岷县', price:'20.19', unit:'元/斤', url:'https://www.cnhnb.com/hangqing/dangshen/'}],
  originCollected:'2026-12-28',
  weekly:{periods:[{start:'2026-12-14',end:'2026-12-18',url:'https://www.cnfin.com/a'},
    {start:'2026-12-21',end:'2026-12-25',url:'https://www.cnfin.com/b'}],
    items:[{herb:'党参',spec:'中条',prices:[25.69,27.04]}]},
}

afterEach(() => vi.restoreAllMocks())

it('按共同报价日显示并区分缺报与未匹配，保留三类价格的原始单位',async()=>{
  vi.spyOn(apiClient,'get').mockResolvedValue({data:report})
  const view=mount(SourceComparisonView)
  await flushPromises()
  expect(view.findAll('tbody tr')).toHaveLength(2)
  expect(view.text()).toContain('35.00')
  expect(view.text()).toContain('重量待核')
  await view.get('select[aria-label="品规覆盖"]').setValue('3')
  expect(view.findAll('tbody tr')).toHaveLength(1)
  await view.get('select[aria-label="报价日"]').setValue('2026-12-27')
  expect(view.findAll('tbody tr')).toHaveLength(0)
  await view.get('select[aria-label="品规覆盖"]').setValue('')
  expect(view.text()).toContain('缺报')
  expect(view.text()).not.toContain('35.00')
  await view.get('#originTab').trigger('click')
  expect(view.text()).toContain('元/斤')
  await view.get('#weeklyTab').trigger('click')
  expect(view.text()).toContain('+5.25%')
  expect(view.text()).toContain('元/公斤')
  view.unmount()
})

it('读取失败可重试', async()=>{
  vi.spyOn(apiClient,'get').mockRejectedValueOnce(new Error()).mockResolvedValueOnce({data:report})
  const view=mount(SourceComparisonView)
  await flushPromises()
  await view.get('[role="alert"] button').trigger('click')
  await flushPromises()
  expect(view.text()).toContain('散把')
  view.unmount()
})

it('只用所选日的同单位原报计算最高最低价差及相对价差', async () => {
  const group: Group = { ...report.groups[0], units: { zyctd:'元/千克', kmzyw:'元/千克', yt1998:'元/千克' },
    quotes: { '2026-12-26': { zyctd:30, kmzyw:33, yt1998:35 }, '2026-12-27':{kmzyw:33} } }
  expect(spread(group,'2026-12-26')).toEqual({gap:5,percent:16.67})
  expect(spread(group,'2026-12-27')).toBeNull()
  expect(spread({...group, units:{ ...group.units, yt1998:null }},'2026-12-26')).toBeNull()
  expect(spread({...group, units:{ ...group.units, yt1998:'元/斤' }},'2026-12-26')).toBeNull()
  expect(spread({...group, quotes:{ d:{zyctd:6.1,kmzyw:6.1} }},'d')).toEqual({gap:0,percent:0})
  vi.spyOn(apiClient,'get').mockResolvedValue({data:{...report,groups:[group]}})
  const view=mount(SourceComparisonView)
  await flushPromises()
  expect(view.get('.spread').text()).toContain('5.00')
  expect(view.get('.spread').text()).toContain('16.67%')
  view.unmount()
})
