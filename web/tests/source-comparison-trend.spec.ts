import { enableAutoUnmount, mount } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import SourceComparisonTrend from '../src/components/SourceComparisonTrend.vue'

enableAutoUnmount(afterEach)
const chart = vi.hoisted(() => ({ setOption: vi.fn(), resize: vi.fn(), dispose: vi.fn() }))
vi.mock('../src/lib/echarts', () => ({ initChart: () => chart }))

const group = {
  herb: '当归', origin: '甘肃', market: '亳州市场', spec: '散把',
  units: { zyctd: null, kmzyw: '元/千克' },
  quotes: {
    '2026-12-01': { zyctd: 50 },
    '2026-12-02': { zyctd: 40, kmzyw: 20 },
    '2026-12-03': { kmzyw: 25 },
    '2026-12-05': { zyctd: 30, kmzyw: 20 },
    '2026-12-06': { zyctd: 100, kmzyw: 200 },
  },
}

beforeEach(() => {
  vi.clearAllMocks()
  HTMLDialogElement.prototype.showModal = vi.fn()
  HTMLDialogElement.prototype.close = vi.fn()
})

it('按首个共同报价日计算各自涨跌幅，缺报断开且原报仅到所选日期', () => {
  const view = mount(SourceComparisonTrend, { props: { group, day: '2026-12-05' } })
  const option = chart.setOption.mock.calls.at(-1)![0]
  expect(option.xAxis.data).toEqual(['2026-12-02','2026-12-03','2026-12-04','2026-12-05'])
  expect(option.series).toMatchObject([
    { name: '中药材天地网', connectNulls: false, data: [0, null, null, -25] },
    { name: '康美中药网', connectNulls: false, data: [0, 25, null, 0] },
  ])
  expect(view.get('table').text()).toContain('重量待核')
  expect(view.get('table').text()).toContain('元/千克')
  expect(view.get('table').text()).not.toContain('药通网')
  expect(view.get('table').text()).not.toContain('2026-12-06')
  expect(view.get('tbody tr').text()).toContain('2026-12-05')
  expect(view.get('table').text()).toContain('缺报')
  expect(view.get('table').text()).toContain('50.00')
  expect(view.find('[aria-label="走势指标"]').exists()).toBe(false)
  expect(view.get('table').text()).not.toContain('价差')
  view.unmount()
  expect(chart.dispose).toHaveBeenCalledOnce()
})

it('共同记录不足时仍可查阅原报和导出，支持退出弹窗', async () => {
  const view = mount(SourceComparisonTrend, { props: { group, day: '2026-12-02' } })
  expect(chart.setOption).not.toHaveBeenCalled()
  expect(view.text()).toContain('共同报价日期不足')
  expect(view.findAll('tbody tr')).toHaveLength(2)
  await view.get('button.export').trigger('click')
  expect(view.emitted('export')).toHaveLength(1)
  await view.get('dialog').trigger('cancel')
  expect(view.emitted('close')).toHaveLength(1)
})

it('统一单位时从最早原报绘制单价，可切换相对涨跌幅，逐日表仅在同日报价足够时给出价差', async () => {
  const verified = { ...group, units: { zyctd: '元/千克', kmzyw: '元/千克' } }
  const view = mount(SourceComparisonTrend, { props: { group: verified, day: '2026-12-05' } })
  const mode = view.get('[aria-label="走势指标"]')
  const [price, change] = mode.findAll('button')
  expect(price.attributes('aria-pressed')).toBe('true')
  const raw = chart.setOption.mock.calls.at(-1)![0]
  expect(raw.xAxis.data).toEqual(['2026-12-01', '2026-12-02', '2026-12-03', '2026-12-04', '2026-12-05'])
  expect(raw.series).toMatchObject([
    { name: '中药材天地网', connectNulls: false, data: [50, 40, null, null, 30] },
    { name: '康美中药网', connectNulls: false, data: [null, 20, 25, null, 20] },
  ])
  expect(raw.yAxis.name).toBe('元/千克')
  const point = { axisValue: '2026-12-03', seriesName: '康美中药网', data: 25 }
  expect(raw.tooltip.formatter([point])).toContain('25.00 元/千克')
  expect(raw.tooltip.formatter([{ ...point, data: null }])).toContain('缺报')
  expect(view.get('thead th:last-child').text()).toContain('价差')
  expect(view.findAll('tbody tr td:last-child').map(cell => cell.text())).toEqual(['10.00', '—', '20.00', '—'])
  await change.trigger('click')
  expect(change.attributes('aria-pressed')).toBe('true')
  const relative = chart.setOption.mock.calls.at(-1)![0]
  expect(relative.series[0].data).toEqual([0, null, null, -25])
  expect(relative.tooltip.formatter([point])).toContain('+25.00%')
  expect(view.get('tbody tr td:last-child').text()).toBe('10.00')
  await price.trigger('click')
  expect(chart.setOption.mock.calls.at(-1)![0].series[0].data).toEqual([50, 40, null, null, 30])
  await view.setProps({ group })
  expect(view.find('[aria-label="走势指标"]').exists()).toBe(false)
  expect(view.get('table').text()).not.toContain('价差')
  expect(chart.setOption.mock.calls.at(-1)![0].series[0].data).toEqual([0, null, null, -25])
})

it('三站中仅一站计价单位不同也只显示相对走势', () => {
  const mixed = { ...group, units: { zyctd: '元/千克', kmzyw: '元/千克', yt1998: '元/斤' } }
  const view = mount(SourceComparisonTrend, { props: { group: mixed, day: '2026-12-05' } })
  expect(view.find('[aria-label="走势指标"]').exists()).toBe(false)
  expect(view.get('table').text()).not.toContain('价差')
  expect(view.text()).toContain('共同报价日期不足')
})

it('空范围禁用导出，更新范围时重绘', async () => {
  const view = mount(SourceComparisonTrend, { props:{ group, day:'2026-11-30' } })
  expect(view.get('button.export').attributes('disabled')).toBeDefined()
  await view.setProps({ day:'2026-12-05' })
  expect(chart.setOption).toHaveBeenCalledOnce()
  await view.get('button[aria-label="关闭走势"]').trigger('click')
  expect(view.emitted('close')).toHaveLength(1)
})
