import axios, {
  AxiosError,
  AxiosHeaders,
  type AxiosResponse,
  type InternalAxiosRequestConfig,
} from 'axios'
import { afterEach, describe, expect, it } from 'vitest'

import { ApiFailure, apiClient, normalizeApiFailure } from '../src/api/client'

const originalAdapter = apiClient.defaults.adapter

function requestConfig(url: string): InternalAxiosRequestConfig {
  return { headers: new AxiosHeaders(), url }
}

function response<T>(
  config: InternalAxiosRequestConfig,
  data: T,
  status = 200,
): AxiosResponse<T> {
  return {
    data,
    status,
    statusText: status === 200 ? 'OK' : 'Error',
    headers: {},
    config,
  }
}

afterEach(() => {
  apiClient.defaults.adapter = originalAdapter
})

describe('API 客户端', () => {
  it('使用 /api/v1 作为请求基础路径', () => {
    expect(apiClient.defaults.baseURL).toBe('/api/v1')
  })

  it('将后端错误包转换为可安全显示的中文错误', async () => {
    apiClient.defaults.adapter = async (config) => {
      const failedResponse = response(
        config,
        {
          error: {
            code: 'HERB_NOT_FOUND',
            message: '未找到指定药材',
            details: { herb_id: 99 },
          },
        },
        404,
      )
      throw new AxiosError(
        'Request failed with status code 404',
        'ERR_BAD_REQUEST',
        config,
        undefined,
        failedResponse,
      )
    }

    await expect(apiClient.get('/herbs/99')).rejects.toMatchObject({
      name: 'ApiFailure',
      code: 'HERB_NOT_FOUND',
      message: '未找到指定药材',
      status: 404,
      details: { herb_id: 99 },
    })
  })

  it('不把网络库错误、URL 或英文后端消息暴露给界面', () => {
    const config = requestConfig('https://secret.example.test/herbs')
    const failedResponse = response(
      config,
      {
        error: {
          code: 'UPSTREAM_FAILURE',
          message: 'Internal Server Error at https://secret.example.test',
          details: {},
        },
      },
      500,
    )
    const backendFailure = normalizeApiFailure(
      new AxiosError('Request failed', 'ERR_BAD_RESPONSE', config, undefined, failedResponse),
    )
    const networkFailure = normalizeApiFailure(
      new AxiosError('Network Error for https://secret.example.test', 'ERR_NETWORK', config),
    )
    const unknownFailure = normalizeApiFailure(new Error('Unexpected failure'))

    expect(backendFailure).toBeInstanceOf(ApiFailure)
    expect(backendFailure.message).toBe('服务暂时不可用，请稍后重试')
    expect(networkFailure.message).toBe('网络连接失败，请检查网络后重试')
    expect(unknownFailure.message).toBe('请求失败，请稍后重试')
    expect([backendFailure, networkFailure, unknownFailure].join(' ')).not.toContain(
      'secret.example.test',
    )
  })

  it('正常响应保持原有类型和数据', async () => {
    apiClient.defaults.adapter = async (config) => response(config, [{ id: 1 }])

    const result = await apiClient.get<Array<{ id: number }>>('/herbs')

    expect(result.data).toEqual([{ id: 1 }])
  })
})
