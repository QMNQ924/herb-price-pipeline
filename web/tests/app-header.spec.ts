import { flushPromises, mount } from '@vue/test-utils'
import { defineComponent } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { describe, expect, it } from 'vitest'

import AppHeader from '../src/components/AppHeader.vue'

const navItems = [
  { label: '行情总览', path: '/' },
  { label: '历史价格', path: '/prices' },
  { label: '市场对比', path: '/comparison' },
  { label: '价格预测', path: '/prediction' },
  { label: '数据明细', path: '/data' },
] as const

function createTestRouter(initialPath = '/') {
  const page = defineComponent({ template: '<p>页面</p>' })
  const router = createRouter({
    history: createMemoryHistory(),
    routes: navItems.map(({ label, path }) => ({ path, component: page, meta: { title: label } })),
  })
  return router.push(initialPath).then(async () => {
    await router.isReady()
    return router
  })
}

describe('AppHeader', () => {
  it('按产品顺序显示品牌与五个中文入口', async () => {
    const router = await createTestRouter()
    const wrapper = mount(AppHeader, { global: { plugins: [router] } })
    const links = wrapper.findAll('[data-nav-link]')

    expect(wrapper.get('[data-brand-mark]').text()).toBe('药')
    expect(wrapper.get('[data-brand-name]').text()).toBe('本草行情')
    expect(links.map((link) => link.text())).toEqual(navItems.map(({ label }) => label))
    expect(links.map((link) => link.attributes('href'))).toEqual(navItems.map(({ path }) => path))
    expect(wrapper.text()).not.toMatch(/[A-Za-z]{2,}/u)
  })

  it('为当前入口提供可感知的激活状态', async () => {
    const router = await createTestRouter('/prices')
    const wrapper = mount(AppHeader, { global: { plugins: [router] } })
    const activeLink = wrapper.get('[data-nav-link][aria-current="page"]')

    expect(activeLink.text()).toBe('历史价格')
    expect(activeLink.classes()).toContain('nav-link--active')
  })

  it('通过中文标注的按钮开关移动导航并支持 Escape 关闭', async () => {
    const router = await createTestRouter()
    const wrapper = mount(AppHeader, { attachTo: document.body, global: { plugins: [router] } })
    const toggle = wrapper.get('button[aria-controls="mobile-navigation"]')

    expect(toggle.attributes('aria-label')).toBe('打开导航菜单')
    expect(toggle.attributes('aria-expanded')).toBe('false')
    expect(wrapper.get('#mobile-navigation').isVisible()).toBe(false)

    await toggle.trigger('click')
    expect(toggle.attributes('aria-label')).toBe('关闭导航菜单')
    expect(toggle.attributes('aria-expanded')).toBe('true')
    expect(wrapper.get('#mobile-navigation').attributes('aria-label')).toBe('移动导航')
    expect(wrapper.find('header #mobile-navigation').exists()).toBe(false)

    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
    await wrapper.vm.$nextTick()
    expect(wrapper.get('#mobile-navigation').isVisible()).toBe(false)

    wrapper.unmount()
  })

  it('选择移动导航入口后关闭菜单', async () => {
    const router = await createTestRouter()
    const wrapper = mount(AppHeader, { global: { plugins: [router] } })

    await wrapper.get('button[aria-controls="mobile-navigation"]').trigger('click')
    await wrapper.get('#mobile-navigation a[href="/prediction"]').trigger('click')
    await flushPromises()

    expect(router.currentRoute.value.path).toBe('/prediction')
    expect(wrapper.get('#mobile-navigation').isVisible()).toBe(false)
  })

  it('程序化路由变化后关闭移动导航', async () => {
    const router = await createTestRouter()
    const wrapper = mount(AppHeader, { global: { plugins: [router] } })
    const toggle = wrapper.get('button[aria-controls="mobile-navigation"]')

    await toggle.trigger('click')
    await router.push('/comparison')
    await flushPromises()

    expect(toggle.attributes('aria-expanded')).toBe('false')
    expect(wrapper.get('#mobile-navigation').isVisible()).toBe(false)
  })
})
