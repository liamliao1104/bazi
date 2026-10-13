/**
 * 后端 API 客户端。
 *
 * 所有请求统一走 `/api` 前缀：
 *   - 开发：Vite dev server 代理到 127.0.0.1:8000 并剥掉前缀
 *   - 生产：bazi-web/serve.py 在同一端口托管前端 + API，同样剥掉前缀
 * 因此只需一份配置，两种运行方式行为一致。
 */

import type {
  ApiErrorBody,
  CastRequest,
  ChartResponse,
  CitySearchResponse,
  LunarConvertResponse,
  LunarMonthsResponse,
  MetaResponse,
} from './types'

const API_BASE = import.meta.env.VITE_API_BASE ?? '/api'

/** 后端返回的业务错误（对应 bazi-api 的 error 结构） */
export class ApiError extends Error {
  readonly code: string
  readonly status: number
  readonly detail: unknown

  constructor(message: string, code: string, status: number, detail: unknown = null) {
    super(message)
    this.name = 'ApiError'
    this.code = code
    this.status = status
    this.detail = detail
  }
}

interface RequestOptions {
  method?: 'GET' | 'POST'
  body?: unknown
  signal?: AbortSignal
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = 'GET', body, signal } = options
  const init: RequestInit = { method, signal, headers: {} }

  if (body !== undefined) {
    init.headers = { 'content-type': 'application/json' }
    init.body = JSON.stringify(body)
  }

  let response: Response
  try {
    response = await fetch(`${API_BASE}${path}`, init)
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') throw err
    throw new ApiError(
      '无法连接到排盘服务，请确认后端已启动（python -m bazi serve --port 8000）。',
      'NETWORK_ERROR',
      0,
    )
  }

  const text = await response.text()
  let payload: unknown = null
  if (text) {
    try {
      payload = JSON.parse(text)
    } catch {
      throw new ApiError('服务端返回了非 JSON 内容', 'INVALID_RESPONSE', response.status)
    }
  }

  if (!response.ok) {
    const errBody = (payload ?? {}) as ApiErrorBody
    throw new ApiError(
      errBody.error?.message ?? `请求失败（HTTP ${response.status}）`,
      errBody.error?.code ?? 'HTTP_ERROR',
      response.status,
      errBody.error?.detail ?? null,
    )
  }

  return payload as T
}

/** 排盘（主接口） */
export function fetchChart(payload: CastRequest, signal?: AbortSignal): Promise<ChartResponse> {
  return request<ChartResponse>('/v1/charts', { method: 'POST', body: payload, signal })
}

/** 出生地联想查询 */
export function searchCities(keyword: string, signal?: AbortSignal): Promise<CitySearchResponse> {
  const query = new URLSearchParams({ q: keyword })
  return request<CitySearchResponse>(`/v1/cities?${query.toString()}`, { signal })
}

/**
 * 某农历年的月份表：月长有大小月、且可能插入闰月，
 * 无法像公历那样用固定规则推出来，必须由历法引擎给出，供日期选择器渲染。
 */
export function fetchLunarMonths(
  year: number,
  signal?: AbortSignal,
): Promise<LunarMonthsResponse> {
  const query = new URLSearchParams({ year: String(year) })
  return request<LunarMonthsResponse>(`/v1/lunar/months?${query.toString()}`, { signal })
}

/** 农历 → 公历（用于在选择日期时即时回显换算结果） */
export function lunarToSolar(
  input: { year: number; month: number; day: number; leap?: boolean },
  signal?: AbortSignal,
): Promise<LunarConvertResponse> {
  const query = new URLSearchParams({
    year: String(input.year),
    month: String(input.month),
    day: String(input.day),
    leap: input.leap ? 'true' : 'false',
  })
  return request<LunarConvertResponse>(`/v1/lunar/convert?${query.toString()}`, { signal })
}

/** 公历 → 农历（用于从公历切到农历时预选同一天） */
export function solarToLunar(
  solarDate: string,
  signal?: AbortSignal,
): Promise<LunarConvertResponse> {
  const query = new URLSearchParams({ solarDate })
  return request<LunarConvertResponse>(`/v1/lunar/convert?${query.toString()}`, { signal })
}

/** 能力与选项说明 */
export function fetchMeta(signal?: AbortSignal): Promise<MetaResponse> {
  return request<MetaResponse>('/v1/meta', { signal })
}

/** 健康检查 */
export function checkHealth(signal?: AbortSignal): Promise<{ status: string; version: string }> {
  return request<{ status: string; version: string }>('/health', { signal })
}
