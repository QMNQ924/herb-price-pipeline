import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import type { Herb } from '../src/api/types'
import EmptyPanel from '../src/components/EmptyPanel.vue'
import HerbSelector from '../src/components/HerbSelector.vue'
import LoadingPanel from '../src/components/LoadingPanel.vue'

const herbs: Herb[] = [
  { id: 1, code: 'huangqi', name: '黄芪', primary_series_id: 11 },
  { id: 2, code: 'danggui', name: '当归', primary_series_id: 22 },
]

describe('HerbSelector', () => {
  it('仅显示药材名称并发送数值选择', async () => {
    const wrapper = mount(HerbSelector, { props: { modelValue: 1, herbs } })
    const select = wrapper.get('select')

    expect(wrapper.get('label').text()).toBe('选择药材')
    expect(wrapper.get('label').attributes('for')).toBe(select.attributes('id'))
    expect(wrapper.findAll('option').map((option) => option.text())).toEqual(['黄芪', '当归'])
    expect(wrapper.text()).not.toContain('huangqi')
    expect(wrapper.text()).not.toContain('danggui')

    await select.setValue('2')
    expect(wrapper.emitted('update:modelValue')).toEqual([[2]])
  })

  it('加载时禁用选择并显示中文状态', () => {
    const wrapper = mount(HerbSelector, { props: { modelValue: null, herbs: [], loading: true } })

    expect(wrapper.get('select').attributes('disabled')).toBeDefined()
    expect(wrapper.get('option').text()).toBe('药材加载中')
  })

  it('无数据时禁用选择并显示中文空状态', () => {
    const wrapper = mount(HerbSelector, { props: { modelValue: null, herbs: [] } })

    expect(wrapper.get('select').attributes('disabled')).toBeDefined()
    expect(wrapper.get('option').text()).toBe('暂无可选药材')
  })

  it('显式禁用时保留名称并提供中文说明', () => {
    const wrapper = mount(HerbSelector, { props: { modelValue: 1, herbs, disabled: true } })

    expect(wrapper.get('select').attributes('disabled')).toBeDefined()
    expect(wrapper.text()).toContain('当前不可选择')
    expect(wrapper.text()).toContain('黄芪')
  })
})

describe('本地状态面板', () => {
  it('LoadingPanel 默认提供中文实时状态且允许替换文案', () => {
    const defaultPanel = mount(LoadingPanel)
    const customPanel = mount(LoadingPanel, { props: { message: '正在读取行情' } })

    expect(defaultPanel.get('[role="status"]').attributes('aria-live')).toBe('polite')
    expect(defaultPanel.text()).toContain('数据加载中，请稍候')
    expect(customPanel.text()).toContain('正在读取行情')
  })

  it('EmptyPanel 默认提供中文状态并允许加入安全操作内容', () => {
    const defaultPanel = mount(EmptyPanel)
    const customPanel = mount(EmptyPanel, {
      props: { message: '暂无价格记录' },
      slots: { default: '<button type="button">重新选择</button>' },
    })

    expect(defaultPanel.get('[role="status"]').attributes('aria-live')).toBe('polite')
    expect(defaultPanel.text()).toContain('暂无数据')
    expect(customPanel.text()).toContain('暂无价格记录')
    expect(customPanel.get('button').text()).toBe('重新选择')
  })
})
