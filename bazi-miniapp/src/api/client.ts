/**
 * 后端 API 客户端。
 *
 * 与 web 版的差别只有一处：web 版用 fetch + Vite 代理，小程序侧没有 fetch，
 * 改用 Taro.request；对外暴露的函数签名（fetchChart / searchCities / ...）
 * 与 web 版一一对应，页面层代码因此可以几乎原样移植。
 *
 * 两种传输方式（见 src/config/env.ts）：
 *   http  —— Taro.request 直连 API_BASE（开发期可勾选「不校验合法域名」，
 *            上线前替换为 HTTPS 已备案域名，或云托管默认域名）
 *   cloud —— 微信云托管 callContainer（免域名免备案，需已部署服务并初始化云环境）
 */

import Taro from '@tarojs/taro'
import { API_BASE, CLOUD_ENV, CLOUD_SERVICE, TRANSPORT } from '../config/env'
import type {
  ApiErrorBody,
  CastRequest,
  ChartResponse,
  CitySearchResponse,
  HealthResponse,
  LunarConvertResponse,
  LunarMonthsResponse,
  MetaResponse,
} from './types'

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

type QueryValue = string | number | boolean | undefined

interface RequestOptions {
  method?: 'GET' | 'POST'
  query?: Record<string, QueryValue>
  body?: unknown
  /** 超时（毫秒），排盘计算略重，默认给足 15s */
  timeout?: number
}

const NETWORK_ERROR_MESSAGE =
  '无法连接到排盘服务。请确认后端已启动（python -m bazi serve --port 8000），' +
  '或在开发者工具中勾选「不校验合法域名」后重试。'

function buildQueryString(query?: Record<string, QueryValue>): string {
  if (!query) return ''
  const parts: string[] = []
  Object.keys(query).forEach((key) => {
    const value = query[key]
    if (value === undefined || value === null) return
    parts.push(`${encodeURIComponent(key)}=${encodeURIComponent(String(value))}`)
  })
  return parts.length > 0 ? `?${parts.join('&')}` : ''
}

function parsePayload(raw: unknown): unknown {
  if (typeof raw !== 'string') return raw
  const text = raw.trim()
  if (!text) return null
  try {
    return JSON.parse(text)
  } catch {
    throw new ApiError('服务端返回了非 JSON 内容', 'INVALID_RESPONSE', 0)
  }
}

/* ------------------------------ 传输层：HTTP ------------------------------ */

async function httpRequest<T>(path: string, options: RequestOptions): Promise<T> {
  const { method = 'GET', query, body, timeout = 15000 } = options
  const url = `${API_BASE}${path}${buildQueryString(query)}`

  let res: Taro.request.SuccessCallbackResult<unknown>
  try {
    res = await Taro.request({
      url,
      method,
      timeout,
      header: body === undefined ? {} : { 'content-type': 'application/json' },
      data: body as Record<string, unknown> | undefined,
    })
  } catch (err) {
    throw new ApiError(NETWORK_ERROR_MESSAGE, 'NETWORK_ERROR', 0, err)
  }

  const payload = parsePayload(res.data)
  const status = res.statusCode ?? 0

  if (status < 200 || status >= 300) {
    const errBody = (payload ?? {}) as ApiErrorBody
    throw new ApiError(
      errBody.error?.message ?? `请求失败（HTTP ${status}）`,
      errBody.error?.code ?? 'HTTP_ERROR',
      status,
      errBody.error?.detail ?? null,
    )
  }

  return payload as T
}

/* --------------------------- 传输层：微信云托管 --------------------------- */

interface CloudContainerResponse {
  statusCode?: number
  data?: unknown
  header?: Record<string, string>
}

interface CloudApi {
  init: (options: { env: string; traceUser?: boolean }) => void
  callContainer: (options: {
    config: { env: string }
    path: string
    method: string
    header?: Record<string, string>
    data?: unknown
    timeout?: number
  }) => Promise<CloudContainerResponse>
}

let cloudReady = false

/** 取 Taro 上的云能力句柄（weapp 端由 wx.cloud 提供） */
function getCloud(): CloudApi {
  const cloud = (Taro as unknown as { cloud?: CloudApi }).cloud
  if (!cloud) {
    throw new ApiError(
      '当前环境不支持微信云托管调用，请改用 TARO_APP_TRANSPORT=http 直连后端。',
      'CLOUD_UNAVAILABLE',
      0,
    )
  }
  if (!CLOUD_ENV) {
    throw new ApiError(
      '未配置云托管环境 ID，请在构建时传入 TARO_APP_CLOUD_ENV=你的环境ID。',
      'CLOUD_ENV_MISSING',
      0,
    )
  }
  if (!cloudReady) {
    cloud.init({ env: CLOUD_ENV, traceUser: true })
    cloudReady = true
  }
  return cloud
}

async function cloudRequest<T>(path: string, options: RequestOptions): Promise<T> {
  const { method = 'GET', query, body, timeout = 15000 } = options
  const cloud = getCloud()

  let res: CloudContainerResponse
  try {
    res = await cloud.callContainer({
      config: { env: CLOUD_ENV },
      path: `${path}${buildQueryString(query)}`,
      method,
      header: {
        'X-WX-SERVICE': CLOUD_SERVICE,
        'content-type': 'application/json',
      },
      data: body,
      timeout,
    })
  } catch (err) {
    throw new ApiError('云托管调用失败，请检查服务是否已部署并运行。', 'NETWORK_ERROR', 0, err)
  }

  const payload = parsePayload(res.data)
  const status = res.statusCode ?? 0

  if (status < 200 || status >= 300) {
    const errBody = (payload ?? {}) as ApiErrorBody
    throw new ApiError(
      errBody.error?.message ?? `请求失败（HTTP ${status}）`,
      errBody.error?.code ?? 'HTTP_ERROR',
      status,
      errBody.error?.detail ?? null,
    )
  }

  return payload as T
}

/* --------------------------------- 统一入口 -------------------------------- */

function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  return TRANSPORT === 'cloud' ? cloudRequest<T>(path, options) : httpRequest<T>(path, options)
}

/* ---------------------------------- 接口 ---------------------------------- */

/** 排盘（主接口） */
export function fetchChart(payload: CastRequest): Promise<ChartResponse> {
  return request<ChartResponse>('/v1/charts', { method: 'POST', body: payload })
}

/** 出生地联想查询 */
export function searchCities(keyword: string): Promise<CitySearchResponse> {
  return request<CitySearchResponse>('/v1/cities', { query: { q: keyword } })
}

/**
 * 某农历年的月份表：月长有大小月、且可能插入闰月，
 * 无法像公历那样用固定规则推出来，必须由历法引擎给出，供日期选择器渲染。
 */
export function fetchLunarMonths(year: number): Promise<LunarMonthsResponse> {
  return request<LunarMonthsResponse>('/v1/lunar/months', { query: { year } })
}

/** 农历 → 公历（用于在选择日期时即时回显换算结果） */
export function lunarToSolar(input: {
  year: number
  month: number
  day: number
  leap?: boolean
}): Promise<LunarConvertResponse> {
  return request<LunarConvertResponse>('/v1/lunar/convert', {
    query: {
      year: input.year,
      month: input.month,
      day: input.day,
      leap: input.leap ? 'true' : 'false',
    },
  })
}

/** 公历 → 农历（用于从公历切到农历时预选同一天） */
export function solarToLunar(solarDate: string): Promise<LunarConvertResponse> {
  return request<LunarConvertResponse>('/v1/lunar/convert', { query: { solarDate } })
}

/** 能力与选项说明 */
export function fetchMeta(): Promise<MetaResponse> {
  return request<MetaResponse>('/v1/meta')
}

/** 健康检查 */
export function checkHealth(): Promise<HealthResponse> {
  return request<HealthResponse>('/health', { timeout: 5000 })
}
