import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import WorkspaceView from '../src/views/WorkspaceView.vue'

afterEach(() => vi.unstubAllGlobals())

it('分析人员先核对模型预览，发布时只提交草稿编号', async () => {
  const dashboard = {
    user: { id: 2, name: '分析人员', role: 'analyst' },
    catalog: [], alerts: [], watch: {}, brief: null,
  }
  const draft = { draft_id:'abc', text:'请区分当日报价与历史异动。', mode:'local', notice:'请核对' }
  const request = vi.fn()
    .mockResolvedValueOnce(Response.json(dashboard))
    .mockResolvedValueOnce(Response.json(draft))
    .mockResolvedValueOnce(Response.json(draft))
    .mockResolvedValueOnce(Response.json({...dashboard, brief:draft}))
  vi.stubGlobal('fetch', request)
  const wrapper = mount(WorkspaceView)
  await flushPromises()
  const click = async (text:string) => {
    await wrapper.findAll('button').find(b => b.text() === text)!.trigger('click')
    await flushPromises()
  }
  await click('生成简报预览')
  expect(request.mock.calls[1][0]).toBe('/api/v1/workspace/brief/preview')
  expect(wrapper.text()).toContain('尚未发布')
  expect(wrapper.text()).toContain('暂无已发布简报')
  expect(wrapper.text()).toContain(draft.text)
  await click('确认发布')
  expect(request.mock.calls[2][0]).toBe('/api/v1/workspace/brief')
  expect(JSON.parse(request.mock.calls[2][1].body)).toEqual({draft_id:'abc'})
  expect(wrapper.text()).not.toContain('尚未发布')
  expect(wrapper.text()).toContain('已发布 · 本地模型辅助生成')
  wrapper.unmount()
})

it('按风险筛选复核记录，未定性的记录不计入确认率，导出排除个人反馈', async () => {
  const create = vi.fn(()=>'blob:test')
  vi.stubGlobal('URL', class extends URL {static createObjectURL=create; static revokeObjectURL=vi.fn()})
  const click = vi.spyOn(HTMLAnchorElement.prototype,'click').mockImplementation(()=>{})
  const rows = ['confirmed','false_positive','ignored','processing','pending'].map((status,i)=>({
    key:String(i),series_id:1,herb_id:1,herb:'=危险<script>',market:'亳州',origin:'甘肃',specification:'统货',
    date:'2026-10-02',previous_price:'100',price:'120',change_percent:'20.00',rules:['3sigma','iqr'],
    reference_count:60,sigma_lower:0,sigma_upper:0,iqr_lower:0,iqr_upper:0,
    risk:{level:i===1?'low':'high',summary:'涨幅超出区间',action:'核查',changes:[]},
    follow_up:{state:['retained','faded','pending','missing','pending'][i],date:'2026-10-09',price:i===0?'120.0000':null},
    status,feedback:['私有内容'],note:'审核备注',
  }))
  vi.stubGlobal('fetch',vi.fn().mockResolvedValue(Response.json({
    user:{role:'reader',id:1,name:'读者'},catalog:[],watch:{},alerts:rows,alert_end:'2026-10-10'
  })))
  const wrapper=mount(WorkspaceView)
  await flushPromises()
  const panel=wrapper.get('[aria-label="异动效果评价"]')
  expect(panel.text()).toContain('50.0%')
  expect(panel.text()).toContain('40.0%')
  expect(panel.text()).toContain('1 条与异动日同价')
  expect(wrapper.get('article a').attributes('href')).toContain('end_date=2026-10-10&event=2026-10-02')
  await panel.get('[data-export="html"]').trigger('click')
  await panel.get('[data-export="csv"]').trigger('click')
  const blobs=vi.mocked(URL.createObjectURL).mock.calls
  const read=(blob:Blob)=>new Promise<string>(resolve=>{
    const reader=new FileReader()
    reader.onload=()=>resolve(String(reader.result))
    reader.readAsText(blob)
  })
  const html=await read(blobs[0][0] as Blob)
  expect(html).toContain('&lt;script&gt;')
  expect(html).not.toContain('私有内容')
  expect(html).toContain('50.0%')
  const csv=await read(blobs[1][0] as Blob)
  expect(csv).toContain("'=危险")
  expect(csv).not.toContain('私有内容')
  await wrapper.get('select[aria-label="风险筛选"]').setValue('low')
  expect(wrapper.findAll('article')).toHaveLength(1)
  expect(panel.text()).toContain('0.0%')
  await wrapper.get('select[aria-label="预警筛选"]').setValue('pending')
  expect(panel.text()).toContain('暂无定性复核')
  click.mockRestore()
  wrapper.unmount()
})
