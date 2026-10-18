import {
  AxiosError,
  AxiosHeaders,
  type AxiosAdapter,
  type AxiosResponse,
} from 'axios'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'

import { apiClient } from '../src/api/client'
import type { Herb } from '../src/api/types'
import { useMarketStore } from '../src/stores/market'

const originalAdapter = apiClient.defaults.adapter
const herbs: Herb[] = [
  { id: 1, code: 'dangshen', name: '党参', primary_series_id: 101 },
  { id: 2, code: 'huangqi', name: '黄芪', primary_series_id: 202 },
]

function useAdapter(adapter: AxiosAdapter): void {
  apiClient.defaults.adapter = adapter
}

function ok<T>(config: Parameters<AxiosAdapter>[0], data: T): AxiosResponse<T> {
  return {
    data,
    status: 200,
    statusText: 'OK',
    headers: {},
    config,
  }
}

function requestConfig(url: string): Parameters<AxiosAdapter>[0] {
  return { headers: new AxiosHeaders(), url }
}

beforeEach(() => {
  setActivePinia(createPinia())
})

afterEach(() => {
  apiClient.defaults.adapter = originalAdapter
})

describe('药材市场状态', () => {
  it('首次加载默认选择第一种公开药材', async () => {
    useAdapter(async (config) => ok(config, herbs))
    const store = useMarketStore()

    await store.loadHerbs()

    expect(store.herbs).toEqual(herbs)
    expect(store.currentHerbId).toBe(1)
    expect(store.currentHerb).toEqual(herbs[0])
    expect(store.loading).toBe(false)
    expect(store.error).toBeNull()
  })

  it('优先恢复有效的 URL 药材编号', async () => {
    useAdapter(async (config) => ok(config, herbs))
    const store = useMarketStore()

    await store.loadHerbs('2')

    expect(store.currentHerbId).toBe(2)
  })

  it('偏好编号无效时保留已有的有效选择', async () => {
    useAdapter(async (config) => ok(config, herbs))
    const store = useMarketStore()
    store.herbs = herbs
    store.currentHerbId = 2

    await store.loadHerbs('999')

    expect(store.currentHerbId).toBe(2)
  })

  it('空列表清空当前选择', async () => {
    useAdapter(async (config) => ok(config, []))
    const store = useMarketStore()
    store.currentHerbId = 2

    await store.loadHerbs()

    expect(store.currentHerbId).toBeNull()
    expect(store.currentHerb).toBeNull()
  })

  it('拒绝选择不在公开列表中的药材', () => {
    const store = useMarketStore()
    store.herbs = herbs

    expect(store.setCurrentHerb(2)).toBe(true)
    expect(store.setCurrentHerb('999')).toBe(false)
    expect(store.currentHerbId).toBe(2)
  })

  it('加载失败时只显示中文安全错误并结束加载状态', async () => {
    useAdapter(async () => {
      throw new Error('Network Error: https://secret.example.test/herbs')
    })
    const store = useMarketStore()

    await store.loadHerbs()

    expect(store.loading).toBe(false)
    expect(store.error).toBe('请求失败，请稍后重试')
    expect(store.error).not.toContain('secret.example.test')
  })

  it('较早请求晚到时不覆盖最新结果', async () => {
    const resolvers: Array<(value: AxiosResponse<Herb[]>) => void> = []
    useAdapter(
      (config) =>
        new Promise((resolve) => {
          resolvers.push((value) => resolve(value))
        }),
    )
    const store = useMarketStore()

    const older = store.loadHerbs(1)
    const newer = store.loadHerbs(2)
    resolvers[1](ok(requestConfig('/herbs'), herbs))
    await newer
    resolvers[0](
      ok(
        requestConfig('/herbs'),
        [{ id: 3, code: 'gouqi', name: '枸杞', primary_series_id: 303 }],
      ),
    )
    await older

    expect(store.herbs).toEqual(herbs)
    expect(store.currentHerbId).toBe(2)
    expect(store.loading).toBe(false)
  })

  it('新加载会真实中止旧请求信号', async () => {
    const signals: AbortSignal[] = []
    let markFirstStarted: () => void = () => undefined
    const firstStarted = new Promise<void>((resolve) => {
      markFirstStarted = resolve
    })
    useAdapter((config) => {
      const signal = config.signal
      if (!(signal instanceof AbortSignal)) {
        throw new Error('缺少请求取消信号')
      }
      signals.push(signal)
      if (signals.length === 1) {
        markFirstStarted()
      }
      return new Promise((resolve, reject) => {
        signal.addEventListener('abort', () => {
          reject(new AxiosError('canceled', 'ERR_CANCELED', config))
        })
        if (signals.length === 2) {
          resolve(ok(config, herbs))
        }
      })
    })
    const store = useMarketStore()

    const older = store.loadHerbs(1)
    await firstStarted
    const newer = store.loadHerbs(2)
    await Promise.all([older, newer])

    expect(signals).toHaveLength(2)
    expect(signals[0].aborted).toBe(true)
    expect(signals[1].aborted).toBe(false)
    expect(store.currentHerbId).toBe(2)
    expect(store.error).toBeNull()
  })

  it('主动取消不显示错误并立即结束加载状态', async () => {
    useAdapter(
      (config) =>
        new Promise((_resolve, reject) => {
          config.signal?.addEventListener?.('abort', () => {
            reject(new AxiosError('canceled', 'ERR_CANCELED', config))
          })
        }),
    )
    const store = useMarketStore()

    const loading = store.loadHerbs()
    store.cancelHerbLoad()
    await loading

    expect(store.loading).toBe(false)
    expect(store.error).toBeNull()
  })

  it('请求超时显示固定中文错误并结束加载状态', async () => {
    useAdapter(async (config) => {
      throw new AxiosError('timeout at https://secret.example.test', 'ETIMEDOUT', config)
    })
    const store = useMarketStore()

    await store.loadHerbs()

    expect(store.loading).toBe(false)
    expect(store.error).toBe('请求超时，请稍后重试')
    expect(store.error).not.toContain('secret.example.test')
  })
})
