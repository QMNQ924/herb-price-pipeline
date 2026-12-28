import { enableAutoUnmount, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import SourceOriginReference from '../src/components/SourceOriginReference.vue'
import * as comparison from '../src/lib/source-comparison'
import type { Basket, Source } from '../src/lib/source-comparison'

enableAutoUnmount(afterEach)
afterEach(() => vi.restoreAllMocks())

const day = '2026-12-27'
const previous = '2026-12-26'
const dates = [day, previous]

function offer(source: Source, spec: string, current: number, older?: number): Basket['offers'][number] {
  const quotes: Record<string, number> = { [day]: current }
  if (older != null) quotes[previous] = older
  return { source, spec, unit: source === 'yt1998' ? null : '元/千克', quotes }
}

const danggui: Basket = {
  herb: '当归', market: '亳州市场', origin: '甘肃',
  offers: [
    offer('zyctd', '全归片', 43, 42), offer('zyctd', '散把', 30),
    offer('kmzyw', '草把', 28, 27), offer('kmzyw', '散把', 34),
    offer('yt1998', '散把', 31, 29),
  ],
}
const baishao: Basket = {
  herb: '白芍', market: '亳州市场', origin: '安徽',
  offers: [offer('zyctd', '三四级', 18), offer('kmzyw', '统', 13), offer('yt1998', '选', 20)],
}

it('按当日三站共同规格预选，允许独立更换并标出异规和待核单位', async () => {
  const view = mount(SourceOriginReference, { props: { baskets: [danggui], day, dates } })
  const choices = view.findAll<HTMLSelectElement>('tbody select')
  expect(choices.map(s => s.element.value)).toEqual(['散把', '散把', '散把'])
  expect(choices[0].text()).toContain('全归片')
  expect(choices[0].text()).toContain('43.00')
  expect(choices[1].text()).toContain('28.00')
  expect(view.get('tbody').text()).toContain('规格一致')
  expect(view.get('tbody').text()).toContain('重量待核')
  await choices[0].setValue('全归片')
  expect(choices.map(s => s.element.value)).toEqual(['全归片', '散把', '散把'])
  expect(view.get('tbody').text()).toContain('规格不同')
  expect(view.text()).not.toContain('价差')
  await view.get('button.reset').trigger('click')
  expect(view.get<HTMLSelectElement>('tbody select').element.value).toBe('散把')
})

it('共享报价日，仅展示同日三站都有报价的组合，缺站或无效数据时禁用空表导出', async () => {
  const incomplete = { ...danggui, origin: '四川', offers: danggui.offers.slice(0, 4) }
  const invalid = { ...baishao, origin: '浙江', offers: [...baishao.offers.slice(0, 2), offer('yt1998', '选', 0)] }
  const baskets = [danggui, baishao, incomplete, invalid]
  const view = mount(SourceOriginReference, { props: { baskets, day, dates } })
  expect(view.findAll('tbody tr')).toHaveLength(2)
  await view.get('select[aria-label="报价日"]').setValue(previous)
  expect(view.emitted('update:day')).toEqual([[previous]])
  await view.setProps({ day: previous })
  expect(view.findAll('tbody tr')).toHaveLength(1)
  expect(view.findAll<HTMLSelectElement>('tbody select').map(s => s.element.value)).toEqual(['全归片', '草把', '散把'])
  expect(view.get('tbody').text()).toContain('42.00')
  expect(view.get('tbody').text()).not.toContain('43.00')
  await view.setProps({ baskets: [baishao] })
  expect(view.find('tbody tr').exists()).toBe(false)
  expect(view.get('button.primary').attributes('disabled')).toBeDefined()
  expect(view.text()).toContain('暂无')
})

it('按药材筛选后仅导出当前三站选规、当日价格和单位', async () => {
  const download = vi.spyOn(comparison, 'downloadCsv').mockImplementation(() => {})
  const view = mount(SourceOriginReference, { props: { baskets: [baishao, danggui], day, dates } })
  await view.get('select[aria-label="药材"]').setValue('当归')
  expect(view.findAll('tbody tr')).toHaveLength(1)
  await view.findAll('tbody select')[1].setValue('草把')
  await view.get('button.primary').trigger('click')
  const [filename, rows] = download.mock.calls[0]
  expect(filename).toContain(day)
  expect(rows).toHaveLength(2)
  expect(rows[0].join()).toContain('康美中药网')
  expect(rows[1]).toEqual([day, '当归', '亳州市场', '甘肃', '规格不同',
    '散把', 30, '元/千克', '草把', 28, '元/千克', '散把', 31, '元 · 重量待核'])
})
