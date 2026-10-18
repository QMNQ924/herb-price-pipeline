import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { defineComponent } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, describe, expect, it } from 'vitest'

import App from '../src/App.vue'
import { routes } from '../src/router'

enableAutoUnmount(afterEach)

describe('应用外壳', () => {
  it('只提供全局头部、语义主内容区与路由出口', async () => {
    const page = defineComponent({ template: '<p data-page>页面内容</p>' })
    const router = createRouter({
      history: createMemoryHistory(),
      routes: routes.map(({ path }) => ({ path, component: page })),
    })
    await router.push('/')
    await router.isReady()

    const wrapper = mount(App, { global: { plugins: [router] } })

    expect(wrapper.findComponent({ name: 'AppHeader' }).exists()).toBe(true)
    expect(wrapper.get('main.app-main').get('[data-page]').text()).toBe('页面内容')
    for (const internalLabel of ['记录数', '序列数', '质量状态', '采集状态']) {
      expect(wrapper.text()).not.toContain(internalLabel)
    }
  })

  it.each(routes)('$path 真实页面不产生嵌套主地标', async ({ path }) => {
    const router = createRouter({
      history: createMemoryHistory(),
      routes,
    })
    await router.push(path)
    await router.isReady()

    const wrapper = mount(App, { global: { plugins: [router] } })
    await flushPromises()

    expect(wrapper.find('main.app-main > main').exists()).toBe(false)
  })
})
