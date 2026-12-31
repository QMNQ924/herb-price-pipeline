import axios, {
  AxiosError,
  AxiosHeaders,
  type AxiosResponse,
  type InternalAxiosRequestConfig,
} from 'axios'
import { afterEach, describe, expect, it } from 'vitest'

import {
  ApiFailure,
  apiClient,
  isRequestCanceled,
  normalizeApiFailure,
} from '../src/api/client'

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
  it('识别服务端过载并提示稍后重试', () => {
    const config = requestConfig('/dashboard')
    const failure = normalizeApiFailure(new AxiosError('Busy', 'ERR_BAD_RESPONSE',
      config, undefined, response(config, { error: { code: 'SERVICE_BUSY' } }, 503)))
    expect(failure).toMatchObject({ code: 'SERVICE_BUSY', status: 503, message: '查询繁忙，请稍后重试' })
  })

  it.each([
    ['ANOMALY_RANGE_TOO_LARGE', '检测范围最多为 366 天'],
    ['INVALID_DATE_RANGE', '开始日期不能晚于结束日期'],
  ])('区分日期范围错误 %s', (code, message) => {
    const config = requestConfig('/anomalies')
    const failure = normalizeApiFailure(new AxiosError('Request failed', 'ERR_BAD_REQUEST',
      config, undefined, response(config, { error: { code } }, 422)))
    expect(failure).toMatchObject({ code, message, status: 422 })
  })

  it('使用 /api/v1 作为请求基础路径', () => {
    expect(apiClient.defaults.baseURL).toBe('/api/v1')
    expect(apiClient.defaults.timeout).toBe(10_000)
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
      details: {},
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

  it('只使用公开错误码对应的固定中文文案', () => {
    const config = requestConfig('https://secret.example.test/herbs')
    const maliciousFailure = normalizeApiFailure(
      new AxiosError(
        'Request failed',
        'ERR_BAD_REQUEST',
        config,
        undefined,
        response(
          config,
          {
            error: {
              code: 'UNKNOWN_ERROR',
              message: '查询失败：SELECT password FROM users',
              details: { password: 'secret-value', sql: 'DROP TABLE herbs' },
            },
          },
          400,
        ),
      ),
    )

    expect(maliciousFailure.message).toBe('请求失败，请稍后重试')
    expect(maliciousFailure.details).toEqual({})
    expect(JSON.stringify(maliciousFailure)).not.toMatch(/password|SELECT|DROP|secret-value/u)
  })

  it('畸形错误包使用通用中文文案且不泄露响应内容', () => {
    const config = requestConfig('/herbs')
    const failure = normalizeApiFailure(
      new AxiosError(
        'Request failed',
        'ERR_BAD_REQUEST',
        config,
        undefined,
        response(config, { error: '数据库密码 password=secret' }, 422),
      ),
    )

    expect(failure).toMatchObject({
      code: 'REQUEST_FAILED',
      message: '请求失败，请稍后重试',
      details: {},
    })
  })

  it.each([
    ['ECONNABORTED', '请求超时，请稍后重试'],
    ['ETIMEDOUT', '请求超时，请稍后重试'],
  ])('将 %s 映射为中文超时错误', (code, expectedMessage) => {
    const failure = normalizeApiFailure(
      new AxiosError('timeout of 10000ms exceeded', code, requestConfig('/herbs')),
    )

    expect(failure).toMatchObject({
      code: 'REQUEST_TIMEOUT',
      message: expectedMessage,
      details: {},
    })
    expect(isRequestCanceled(failure)).toBe(false)
  })

  it('识别取消请求且不归类为网络失败', () => {
    const canceled = new AxiosError(
      'canceled',
      'ERR_CANCELED',
      requestConfig('/herbs'),
    )
    const failure = normalizeApiFailure(canceled)

    expect(isRequestCanceled(canceled)).toBe(true)
    expect(isRequestCanceled(failure)).toBe(true)
    expect(failure).toMatchObject({
      code: 'REQUEST_CANCELED',
      message: '请求已取消',
    })
  })

  it('正常响应保持原有类型和数据', async () => {
    apiClient.defaults.adapter = async (config) => response(config, [{ id: 1 }])

    const result = await apiClient.get<Array<{ id: number }>>('/herbs')

    expect(result.data).toEqual([{ id: 1 }])
  })
})
