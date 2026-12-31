import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { expect, it, vi } from 'vitest'
import SourceQuotes from '../src/components/SourceQuotes.vue'
import { apiClient } from '../src/api/client'

it('keeps daily, monthly, and provider selections separate', async () => {
  const router=createRouter({history:createMemoryHistory(),routes:[{path:'/data',component:SourceQuotes},{path:'/source-comparison',component:SourceQuotes}]})
  await router.push('/data')
  const get=vi.spyOn(apiClient,'get').mockImplementation(async url=>{
    const source=url.split('/')[2]
    const row={ herb:'川贝母', origin:'四川', specification:'松', unit:source==='kmzyw'?'元/千克':null }
    return {data:url.endsWith('/catalog') ? [
      {...row,code:source+'-1',market:'亳州市场',frequency:'daily'},
      ...(source==='kmzyw'?[{...row,code:source+'-2',market:null,frequency:'monthly'}]:[]),
    ] : {points:[{date:url.endsWith('-2')?'2026-10':'2026-10-29',price:source==='kmzyw'?'35':'45',partial:url.endsWith('-2')}]}}
  })
  const view=mount(SourceQuotes,{global:{plugins:[router]},slots:{default:'原行情'}})
  try {
    const picker=view.get('select')
    expect(view.get('a[href="/source-comparison"]').text()).toContain('跨站报价对照')
    await picker.setValue('kmzyw'); await flushPromises()
    expect(view.text()).toContain('35.00 元/千克')
    await view.findAll('select')[2].setValue('monthly'); await flushPromises()
    expect(view.text()).toContain('当月暂报')
    expect(view.text()).not.toContain('亳州市场')
    await picker.setValue('yt1998'); await flushPromises()
    expect(view.text()).toContain('45.00 元')
    expect(view.text()).toContain('重量单位未核实')
    expect(view.text()).not.toContain('月度原报')
    await picker.setValue('zyctd'); await flushPromises()
    expect(view.text()).toContain('原行情')
    expect(view.text()).not.toContain('45.00 元')
  } finally {
    view.unmount()
    get.mockRestore()
  }
})
