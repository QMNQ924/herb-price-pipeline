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
