import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { defineComponent } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import AppHeader from '../src/components/AppHeader.vue'

const navItems = [
  { label: '行情总览', path: '/' },
  { label: '行情问答', path: '/assistant' },
  { label: '历史价格', path: '/prices' },
  { label: '市场对比', path: '/comparison' },
  { label: '跨站报价对照', path: '/source-comparison' },
  { label: '价格预测', path: '/prediction' },
  { label: '异动检测', path: '/anomalies' },
  { label: '关联分析', path: '/mining' },
  { label: '数据明细', path: '/data' },
] as const

class MediaQueryMock {
  matches = true
  readonly media = '(max-width: 767px)'
  private readonly listeners = new Set<(event: MediaQueryListEvent) => void>()

  addEventListener(_type: 'change', listener: (event: MediaQueryListEvent) => void) {
    this.listeners.add(listener)
  }

  removeEventListener(_type: 'change', listener: (event: MediaQueryListEvent) => void) {
    this.listeners.delete(listener)
  }

  setMatches(matches: boolean) {
    this.matches = matches
    const event = { matches, media: this.media } as MediaQueryListEvent
    this.listeners.forEach((listener) => listener(event))
  }

  listenerCount() {
    return this.listeners.size
  }
}

let mediaQuery: MediaQueryMock

enableAutoUnmount(afterEach)

beforeEach(() => {
  mediaQuery = new MediaQueryMock()
  vi.stubGlobal('matchMedia', vi.fn(() => mediaQuery as unknown as MediaQueryList))
})

afterEach(() => {
  document.body.style.overflow = ''
  document.querySelectorAll('[data-test-main]').forEach((element) => element.remove())
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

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
  it('按产品顺序显示品牌与主站菜单', async () => {
    const router = await createTestRouter()
    const wrapper = mount(AppHeader, { global: { plugins: [router], stubs: { teleport: true } } })
    const links = wrapper.findAll('[data-nav-link]')

    expect(wrapper.find('[data-brand-mark] svg').exists()).toBe(true)
    expect(wrapper.get('[data-brand-mark]').attributes('aria-hidden')).toBe('true')
    expect(wrapper.get('[data-brand-name]').text()).toBe('本草行情')
    expect(links.map((link) => link.text())).toEqual(navItems.map(({ label }) => label))
    expect(links.map((link) => link.attributes('href'))).toEqual(navItems.map(({ path }) => path))
    expect(wrapper.get('button[aria-label="搜索药材"]').attributes('aria-haspopup')).toBe('dialog')
    expect(wrapper.get('[data-nav-link][href="/data"]').attributes('href')).toBe('/data')
    expect(wrapper.get('a[aria-label="个人工作台"]').attributes('href')).toBe('/workspace')
    expect(wrapper.text()).not.toContain('实时行情')
    expect(wrapper.text()).not.toMatch(/[A-Za-z]{2,}/u)
  })

  it('为当前入口提供可感知的激活状态', async () => {
    const router = await createTestRouter('/prices')
    const wrapper = mount(AppHeader, { global: { plugins: [router], stubs: { teleport: true } } })
    const activeLink = wrapper.get('[data-nav-link][aria-current="page"]')

    expect(activeLink.text()).toBe('历史价格')
    expect(activeLink.classes()).toContain('nav-link--active')
  })

  it('通过中文标注的按钮开关移动导航并支持 Escape 关闭', async () => {
    const router = await createTestRouter()
    const wrapper = mount(AppHeader, { attachTo: document.body, global: { plugins: [router], stubs: { teleport: true } } })
    const toggle = wrapper.get<HTMLButtonElement>('button[aria-controls="mobile-navigation"]')

    expect(toggle.attributes('aria-label')).toBe('打开导航菜单')
    expect(toggle.attributes('aria-expanded')).toBe('false')
    expect(wrapper.get('#mobile-navigation').isVisible()).toBe(false)

    await toggle.trigger('click')
    expect(toggle.attributes('aria-label')).toBe('关闭导航菜单')
    expect(toggle.attributes('aria-expanded')).toBe('true')
    expect(wrapper.get('#mobile-navigation').attributes('aria-label')).toBe('移动导航')
    expect(wrapper.find('header #mobile-navigation').exists()).toBe(false)
    expect(wrapper.get('.mobile-layer').attributes('role')).toBeUndefined()
    expect(wrapper.get('.mobile-layer').attributes('aria-modal')).toBeUndefined()
    expect(wrapper.get('#mobile-navigation').attributes('aria-label')).toBe('移动导航')
    expect(wrapper.get('.mobile-backdrop').attributes('tabindex')).toBe('-1')
    expect(document.activeElement).toBe(wrapper.get('#mobile-navigation a').element)

    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
    await wrapper.vm.$nextTick()
    expect(wrapper.get('#mobile-navigation').isVisible()).toBe(false)
    expect(document.activeElement).toBe(toggle.element)

    wrapper.unmount()
  })

  it('在菜单按钮和移动链接之间循环 Tab 焦点', async () => {
    const router = await createTestRouter()
    const wrapper = mount(AppHeader, { attachTo: document.body, global: { plugins: [router], stubs: { teleport: true } } })
    const toggle = wrapper.get<HTMLButtonElement>('button[aria-controls="mobile-navigation"]')

    await toggle.trigger('click')
    await flushPromises()
    const links = wrapper.findAll<HTMLAnchorElement>('#mobile-navigation a')
    const lastLink = links.at(-1)
    expect(lastLink).toBeDefined()

    lastLink?.element.focus()
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', bubbles: true }))
    expect(document.activeElement).toBe(toggle.element)

    toggle.element.focus()
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', shiftKey: true, bubbles: true }))
    expect(document.activeElement).toBe(lastLink?.element)
  })

  it('点击遮罩关闭后恢复菜单按钮焦点', async () => {
    const router = await createTestRouter()
    const wrapper = mount(AppHeader, { attachTo: document.body, global: { plugins: [router], stubs: { teleport: true } } })
    const toggle = wrapper.get('button[aria-controls="mobile-navigation"]')

    await toggle.trigger('click')
    await wrapper.get('.mobile-backdrop').trigger('click')
    await flushPromises()

    expect(toggle.attributes('aria-expanded')).toBe('false')
    expect(document.activeElement).toBe(toggle.element)
  })

  it('打开时锁定背景，关闭时恢复滚动和主内容交互', async () => {
    const main = document.createElement('main')
    main.className = 'app-main'
    main.dataset.testMain = ''
    document.body.append(main)
    document.body.style.overflow = 'auto'
    const router = await createTestRouter()
    const wrapper = mount(AppHeader, { attachTo: document.body, global: { plugins: [router], stubs: { teleport: true } } })

    await wrapper.get('button[aria-controls="mobile-navigation"]').trigger('click')
    await flushPromises()
    expect(document.body.style.overflow).toBe('hidden')
    expect(main.hasAttribute('inert')).toBe(true)

    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
    await flushPromises()
    expect(document.body.style.overflow).toBe('auto')
    expect(main.hasAttribute('inert')).toBe(false)
  })

  it('卸载时恢复既有页面状态并移除断点监听', async () => {
    const main = document.createElement('main')
    main.className = 'app-main'
    main.dataset.testMain = ''
    main.setAttribute('inert', '')
    document.body.append(main)
    document.body.style.overflow = 'clip'
    const removeListener = vi.spyOn(document, 'removeEventListener')
    const router = await createTestRouter()
    const wrapper = mount(AppHeader, { attachTo: document.body, global: { plugins: [router], stubs: { teleport: true } } })

    await wrapper.get('button[aria-controls="mobile-navigation"]').trigger('click')
    await flushPromises()
    expect(mediaQuery.listenerCount()).toBe(1)

    wrapper.unmount()
    expect(document.body.style.overflow).toBe('clip')
    expect(main.hasAttribute('inert')).toBe(true)
    expect(mediaQuery.listenerCount()).toBe(0)
    expect(removeListener).toHaveBeenCalledWith('keydown', expect.any(Function))
  })

  it('离开移动断点立即关闭，返回移动宽度不会重开', async () => {
    const router = await createTestRouter()
    const wrapper = mount(AppHeader, { attachTo: document.body, global: { plugins: [router], stubs: { teleport: true } } })
    const toggle = wrapper.get('button[aria-controls="mobile-navigation"]')

    await toggle.trigger('click')
    await flushPromises()
    mediaQuery.setMatches(false)
    await flushPromises()

    expect(toggle.attributes('aria-expanded')).toBe('false')
    expect(wrapper.get('#mobile-navigation').isVisible()).toBe(false)
    expect(document.activeElement).not.toBe(toggle.element)
    expect(document.body.style.overflow).toBe('')

    mediaQuery.setMatches(true)
    await flushPromises()
    expect(toggle.attributes('aria-expanded')).toBe('false')
  })

  it('选择移动导航入口后关闭菜单', async () => {
    const router = await createTestRouter()
    const wrapper = mount(AppHeader, { attachTo: document.body, global: { plugins: [router], stubs: { teleport: true } } })
    const toggle = wrapper.get('button[aria-controls="mobile-navigation"]')

    await toggle.trigger('click')
    await wrapper.get('#mobile-navigation a[href="/prediction"]').trigger('click')
    await flushPromises()

    expect(router.currentRoute.value.path).toBe('/prediction')
    expect(wrapper.get('#mobile-navigation').isVisible()).toBe(false)
    expect(document.activeElement).toBe(toggle.element)
  })

  it('程序化路由变化后关闭移动导航', async () => {
    const router = await createTestRouter()
    const wrapper = mount(AppHeader, { attachTo: document.body, global: { plugins: [router], stubs: { teleport: true } } })
    const toggle = wrapper.get('button[aria-controls="mobile-navigation"]')

    await toggle.trigger('click')
    await router.push('/comparison')
    await flushPromises()

    expect(toggle.attributes('aria-expanded')).toBe('false')
    expect(wrapper.get('#mobile-navigation').isVisible()).toBe(false)
    expect(document.activeElement).toBe(toggle.element)
  })
})
