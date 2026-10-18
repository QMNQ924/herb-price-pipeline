import { enableAutoUnmount, mount } from '@vue/test-utils'
import type { Component } from 'vue'
import { afterEach, describe, expect, it } from 'vitest'

import router, { routes } from '../src/router'

enableAutoUnmount(afterEach)

const expectedRoutes = [
  { path: '/', name: 'dashboard', title: '行情总览' },
  { path: '/prices', name: 'prices', title: '历史价格' },
  { path: '/comparison', name: 'comparison', title: '市场对比' },
  { path: '/data', name: 'data', title: '数据明细' },
  { path: '/prediction', name: 'prediction', title: '价格预测' },
] as const

describe('公开页面路由', () => {
  it('只包含五条指定路由及对应中文标题', () => {
    expect(
      routes.map((route) => ({
        path: route.path,
        name: route.name,
        title: route.meta?.title,
      })),
    ).toEqual(expectedRoutes)
  })

  it.each(expectedRoutes)('$path 页面显示“$title”', async ({ path, title }) => {
    const route = routes.find((candidate) => candidate.path === path)
    expect(route).toBeDefined()

    const loader = route?.component as () => Promise<{ default: Component }>
    const view = await loader()
    const wrapper = mount(view.default)

    expect(wrapper.get('h1').text()).toBe(title)
  })

  it('导航后把中文页面标题写入文档标题', async () => {
    await router.push('/prices')
    await router.isReady()

    expect(document.title).toBe('历史价格 - 中药材价格行情')
  })
})
