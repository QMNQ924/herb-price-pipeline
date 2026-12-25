import { enableAutoUnmount, flushPromises, mount, RouterLinkStub } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import { apiClient } from '../src/api/client'
import AssistantView from '../src/views/AssistantView.vue'

const setOption = vi.hoisted(() => vi.fn())
vi.mock('../src/lib/echarts', () => ({
  initChart: () => ({ setOption, resize: vi.fn(), dispose: vi.fn() }),
}))
enableAutoUnmount(afterEach)
afterEach(() => { vi.restoreAllMocks(); setOption.mockClear() })

const data = {
  intent: 'trend', mode: 'local', notice: 'qwen2.5:3b',
  as_of: '2026-01-03', start: '2026-01-01', answer: '川芎下跌 10.00%。', note: '对照首末报价',
  rows: [{ herb: '川芎', herb_id: 9, series_id: 47, market: '安国药市', origin: '四川',
    specification: '炕统个', base: 15, price: 13.5, change: -10, points: [15, null, 13.5] }],
}
function openView() {
  vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
  vi.spyOn(apiClient, 'get').mockResolvedValue({ data: {
    herbs: ['川芎', '白术'], markets: 4, series: 9, as_of: data.as_of,
  } })
  return mount(AssistantView, { global: { stubs: { RouterLink: RouterLinkStub } } })
}

it('示例一键提问，展示来源、可追溯表格和图表，切换问题清除旧结果', async () => {
  const post = vi.spyOn(apiClient, 'post').mockResolvedValueOnce({ data })
    .mockResolvedValueOnce({ data: { intent: 'help', answer: '请核对药名', rows: [] } })
  const view = openView()
  await flushPromises()
  expect(view.text()).toContain('2026-01-03')
  expect(post).not.toHaveBeenCalled()
  const examples = view.findAll('[data-example]')
  expect(examples).toHaveLength(4)
  await examples[1]!.trigger('click')
  await flushPromises()
  expect(post).toHaveBeenCalledWith('/assistant', { question: '川芎和白术最近三个月的价格走势有什么不同？' },
    expect.objectContaining({ headers: { 'X-Herb-Client': 'web' } }))
  expect(view.text()).toContain(data.answer)
  expect(view.text()).toContain('qwen2.5:3b')
  expect(view.get('tbody').text()).toContain('炕统个')
  expect(view.getComponent(RouterLinkStub).props('to')).toMatchObject({
    query: { series: 47, herb: 9, start_date: data.start, end_date: data.as_of },
  })
  expect(setOption.mock.calls[0]![0].series[0].data).toEqual([15, null, 13.5])
  await view.get('textarea').setValue('哪种好')
  await view.get('form').trigger('submit')
  await flushPromises()
  expect(view.text()).toContain('请核对药名')
  expect(view.find('table').exists()).toBe(false)
})

it('空输入不请求，失败后可以重试并标明规则识别', async () => {
  const post = vi.spyOn(apiClient, 'post').mockRejectedValueOnce(new Error('private'))
    .mockResolvedValueOnce({ data: { ...data, intent: 'down', mode: 'rules', notice: '模型未启用' } })
  const view = openView()
  await view.get('form').trigger('submit')
  expect(post).not.toHaveBeenCalled()
  await view.get('textarea').setValue('近两天哪些药材跌了')
  await view.get('form').trigger('submit')
  await flushPromises()
  expect(view.get('[role="alert"]').text()).not.toContain('private')
  await view.get('form').trigger('submit')
  await flushPromises()
  expect(view.text()).toContain('模型未启用')
  expect(setOption.mock.calls[0]![0].series[0].type).toBe('bar')
})

it('可取消请求，忽略过期回复，也能从药材目录选药', async () => {
  let finish!: (value: unknown) => void
  vi.spyOn(apiClient, 'post').mockReturnValue(new Promise(resolve => { finish = resolve }) as ReturnType<typeof apiClient.post>)
  const view = openView()
  await flushPromises()
  await view.get('.catalog').trigger('click')
  await view.get('.herbs button').trigger('click')
  expect(view.get('textarea').element.value).toBe('川芎')
  await view.get('form').trigger('submit')
  await view.get('.send').trigger('click')
  finish({ data })
  await flushPromises()
  expect(view.find('.result').exists()).toBe(false)
})
