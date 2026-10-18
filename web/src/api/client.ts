import axios, { AxiosError } from 'axios'

export type ApiFailureDetails = Record<string, unknown>

interface ErrorPayload {
  error?: {
    code?: unknown
    message?: unknown
    details?: unknown
  }
}

const DEFAULT_FAILURE_MESSAGE = '请求失败，请稍后重试'
const NETWORK_FAILURE_MESSAGE = '网络连接失败，请检查网络后重试'
const SERVICE_FAILURE_MESSAGE = '服务暂时不可用，请稍后重试'
const CHINESE_TEXT = /[\u3400-\u9fff]/u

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
  message: string | null
  details: ApiFailureDetails
} {
  if (!isRecord(data)) {
    return { code: 'REQUEST_FAILED', message: null, details: {} }
  }
  const envelope = data as ErrorPayload
  if (!isRecord(envelope.error)) {
    return { code: 'REQUEST_FAILED', message: null, details: {} }
  }
  return {
    code: typeof envelope.error.code === 'string' ? envelope.error.code : 'REQUEST_FAILED',
    message: typeof envelope.error.message === 'string' ? envelope.error.message : null,
    details: isRecord(envelope.error.details) ? envelope.error.details : {},
  }
}

export function normalizeApiFailure(error: unknown): ApiFailure {
  if (error instanceof ApiFailure) {
    return error
  }
  if (!axios.isAxiosError(error)) {
    return new ApiFailure(DEFAULT_FAILURE_MESSAGE)
  }

  const axiosError = error as AxiosError<unknown>
  if (axiosError.code === 'ERR_NETWORK' || axiosError.response === undefined) {
    return new ApiFailure(NETWORK_FAILURE_MESSAGE, { code: 'NETWORK_ERROR' })
  }

  const status = axiosError.response.status
  const payload = parseErrorPayload(axiosError.response.data)
  const backendMessage = payload.message
  const publicMessage =
    status >= 500
      ? SERVICE_FAILURE_MESSAGE
      : backendMessage !== null && CHINESE_TEXT.test(backendMessage)
        ? backendMessage
        : DEFAULT_FAILURE_MESSAGE
  return new ApiFailure(
    publicMessage,
    {
      code: payload.code,
      status,
      details: status < 500 ? payload.details : {},
    },
  )
}

export const apiClient = axios.create({
  baseURL: '/api/v1',
})

apiClient.interceptors.response.use(
  (response) => response,
  (error: unknown) => Promise.reject(normalizeApiFailure(error)),
)
