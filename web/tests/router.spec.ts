import type { AxiosAdapter } from 'axios'
import { enableAutoUnmount, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import type { Component } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { apiClient } from '../src/api/client'
import router, { routes } from '../src/router'

vi.mock('../src/lib/echarts', () => ({
  initChart: vi.fn(() => ({ setOption: vi.fn(), resize: vi.fn(), dispose: vi.fn() })),
}))

enableAutoUnmount(afterEach)

const originalAdapter = apiClient.defaults.adapter
const emptyHerbsAdapter: AxiosAdapter = async (config) => ({
  data: [],
  status: 200,
  statusText: 'OK',
  headers: {},
  config,
})

beforeEach(() => {
  apiClient.defaults.adapter = emptyHerbsAdapter
})

afterEach(() => {
  apiClient.defaults.adapter = originalAdapter
})

const expectedRoutes = [
  { path: '/', name: 'dashboard', title: '行情总览' },
  { path: '/prices', name: 'prices', title: '历史价格' },
  { path: '/comparison', name: 'comparison', title: '市场对比' },
  { path: '/source-comparison', name: 'source-comparison', title: '跨站报价对照' },
  { path: '/data', name: 'data', title: '数据明细' },
  { path: '/prediction', name: 'prediction', title: '价格预测' },
  { path: '/anomalies', name: 'anomalies', title: '异动检测' },
  { path: '/mining', name: 'mining', title: '关联分析' },
  { path: '/workspace', name: 'workspace', title: '个人工作台' },
  { path: '/research', name: 'research', title: '月度研究' },
  { path: '/assistant', name: 'assistant', title: 'AI 行情问答助手' },
] as const

describe('公开页面路由', () => {
  it('包含行情、研究和工作台路由及对应中文标题', () => {
    expect(
      routes.map((route) => ({
        path: route.path,
        name: route.name,
        title: route.meta?.title,
      })),
    ).toEqual(expectedRoutes)
  })

  it.each(expectedRoutes)('$path 页面显示对应中文标题', async ({ path, title }) => {
    const route = routes.find((candidate) => candidate.path === path)
    expect(route).toBeDefined()

    const loader = route?.component as () => Promise<{ default: Component }>
    const view = await loader()
    const testRouter = createRouter({
      history: createMemoryHistory(),
      routes: expectedRoutes.map((item) => ({
        path: item.path,
        component: item.path === path ? view.default : { template: '<div />' },
      })),
    })
    await testRouter.push(path)
    await testRouter.isReady()
    const wrapper = mount(view.default, { global: { plugins: [createPinia(), testRouter] } })

    expect(wrapper.get('h1').text()).toBe(path === '/' ? '中药材行情，一站看清。' : title)
  })

  it('被取消的首页跳转不会覆盖跨站报价页的标签标题', async () => {
    await router.push('/source-comparison')
    const remove = router.beforeEach(to => to.path !== '/')
    try {
      await router.push('/')
      expect(router.currentRoute.value.path).toBe('/source-comparison')
      expect(document.title).toBe('跨站报价对照 - 中药材价格行情')
    } finally {
      remove()
    }
  })

  it('导航后把中文页面标题写入文档标题', async () => {
    await router.push('/prices')
    await router.isReady()

    expect(document.title).toBe('历史价格 - 中药材价格行情')
  })
})
