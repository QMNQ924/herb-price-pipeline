import axios, { AxiosError } from 'axios'

export type ApiFailureDetails = Record<string, unknown>

interface ErrorPayload {
  error?: {
    code?: unknown
  }
}

const DEFAULT_FAILURE_MESSAGE = '请求失败，请稍后重试'
const NETWORK_FAILURE_MESSAGE = '网络连接失败，请检查网络后重试'
const SERVICE_FAILURE_MESSAGE = '服务暂时不可用，请稍后重试'
const TIMEOUT_FAILURE_MESSAGE = '请求超时，请稍后重试'
const CANCELED_MESSAGE = '请求已取消'
const PUBLIC_ERROR_MESSAGES = {
  HERB_NOT_FOUND: '未找到指定药材',
  PRICE_SERIES_NOT_FOUND: '未找到指定价格序列',
  PREDICTION_UNAVAILABLE: '预测服务暂时不可用，请稍后重试',
  INVALID_DATE_RANGE: '开始日期不能晚于结束日期',
  ANOMALY_RANGE_TOO_LARGE: '检测范围最多为 366 天',
  VALIDATION_ERROR: '请求参数格式不正确',
  DATABASE_UNAVAILABLE: '数据库暂时不可用，请稍后重试',
  SERVICE_BUSY: '查询繁忙，请稍后重试',
  INTERNAL_SERVER_ERROR: '服务器内部错误，请稍后重试',
} as const satisfies Record<string, string>

type PublicErrorCode = keyof typeof PUBLIC_ERROR_MESSAGES

export class ApiFailure extends Error {
  readonly code: string
  readonly status: number | null
  readonly details: ApiFailureDetails

  constructor(
    message: string,
    options: {
      code?: string
      status?: number | null
      details?: ApiFailureDetails
    } = {},
  ) {
    super(message)
    this.name = 'ApiFailure'
    this.code = options.code ?? 'REQUEST_FAILED'
    this.status = options.status ?? null
    this.details = options.details ?? {}
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function parseErrorPayload(data: unknown): {
  code: string
} {
  if (!isRecord(data)) {
    return { code: 'REQUEST_FAILED' }
  }
  const envelope = data as ErrorPayload
  if (!isRecord(envelope.error)) {
    return { code: 'REQUEST_FAILED' }
  }
  return {
    code: typeof envelope.error.code === 'string' ? envelope.error.code : 'REQUEST_FAILED',
  }
}

function isPublicErrorCode(code: string): code is PublicErrorCode {
  return Object.hasOwn(PUBLIC_ERROR_MESSAGES, code)
}

export function isRequestCanceled(error: unknown): boolean {
  if (error instanceof ApiFailure) {
    return error.code === 'REQUEST_CANCELED'
  }
  return (
    axios.isCancel(error) ||
    (axios.isAxiosError(error) && error.code === 'ERR_CANCELED')
  )
}

export function normalizeApiFailure(error: unknown): ApiFailure {
  if (error instanceof ApiFailure) {
    return error
  }
  if (!axios.isAxiosError(error)) {
    return new ApiFailure(DEFAULT_FAILURE_MESSAGE)
  }

  const axiosError = error as AxiosError<unknown>
  if (isRequestCanceled(axiosError)) {
    return new ApiFailure(CANCELED_MESSAGE, { code: 'REQUEST_CANCELED' })
  }
  if (axiosError.code === 'ECONNABORTED' || axiosError.code === 'ETIMEDOUT') {
    return new ApiFailure(TIMEOUT_FAILURE_MESSAGE, { code: 'REQUEST_TIMEOUT' })
  }
  if (axiosError.code === 'ERR_NETWORK' || axiosError.response === undefined) {
    return new ApiFailure(NETWORK_FAILURE_MESSAGE, { code: 'NETWORK_ERROR' })
  }

  const status = axiosError.response.status
  const payload = parseErrorPayload(axiosError.response.data)
  const knownCode = isPublicErrorCode(payload.code) ? payload.code : null
  const publicMessage =
    knownCode !== null
      ? PUBLIC_ERROR_MESSAGES[knownCode]
      : status >= 500
        ? SERVICE_FAILURE_MESSAGE
        : DEFAULT_FAILURE_MESSAGE
  return new ApiFailure(
    publicMessage,
    {
      code: knownCode ?? 'REQUEST_FAILED',
      status,
      details: {},
    },
  )
}

export const apiClient = axios.create({
  baseURL: '/api/v1',
  timeout: 10_000,
})

apiClient.interceptors.response.use(
  (response) => response,
  (error: unknown) => Promise.reject(normalizeApiFailure(error)),
)
