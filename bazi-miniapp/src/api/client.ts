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
 *
 * 两个后端服务（排盘 chart / 解读 jiedu）：
 *   两者是独立部署单元，地址与云托管服务名都不同，故所有请求都要声明目标服务。
 *   http  模式靠 baseUrl 区分，cloud 模式靠 `X-WX-SERVICE` 头区分。
 *   缺省为 chart，因此原有调用（fetchChart 等）行为完全不变。
 */

import Taro from '@tarojs/taro'
import {
  API_BASE,
  CLOUD_ENV,
  CLOUD_SERVICE,
  JIEDU_BASE,
  JIEDU_SERVICE,
  TRANSPORT,
  type BackendService,
} from '../config/env'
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

/** 后端返回的业务错误（对应 bazi-api / bazi-jiedu 的 error 结构） */
export class ApiError extends Error {
  readonly code: string
  readonly status: number
  readonly detail: unknown
  /**
   * 服务端是否声明「可重试」。
   *
   * 两个后端的错误体里都有 `retryable`（网络层失败一律视为可重试）。
   * 解读是耗时且**按 token 计费**的操作，盲目重试既费钱又可能撞限流，
   * 所以调用方要据此决定「自动重试」还是「让用户点一下」。
   */
  readonly retryable: boolean
  /** 429 时服务端给的 `Retry-After`，单位秒；缺省为 0（无退避指示） */
  readonly retryAfterSeconds: number

  constructor(
    message: string,
    code: string,
    status: number,
    detail: unknown = null,
    options: { retryable?: boolean; retryAfterSeconds?: number } = {},
  ) {
    super(message)
    this.name = 'ApiError'
    this.code = code
    this.status = status
    this.detail = detail
    this.retryable = options.retryable ?? false
    this.retryAfterSeconds = options.retryAfterSeconds ?? 0
  }
}

type QueryValue = string | number | boolean | undefined

/** 底层请求参数（其他接口模块如 jiedu.ts 也复用它） */
export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PATCH' | 'DELETE'
  query?: Record<string, QueryValue>
  body?: unknown
  /** 超时（毫秒），排盘计算略重，默认给足 15s */
  timeout?: number
  /** 目标服务，缺省为排盘（chart）——保持既有调用行为不变 */
  service?: BackendService
}

/** 取该服务的 http 根地址 */
function baseUrlFor(service: BackendService): string {
  return service === 'jiedu' ? JIEDU_BASE : API_BASE
}

/** 取该服务在云托管里的服务名（即 `X-WX-SERVICE` 头） */
function cloudServiceFor(service: BackendService): string {
  return service === 'jiedu' ? JIEDU_SERVICE : CLOUD_SERVICE
}

/** 从响应头里读 Retry-After（秒）。大小写两种写法都兼容 */
function readRetryAfter(header?: Record<string, string>): number {
  if (!header) return 0
  const raw = header['Retry-After'] ?? header['retry-after'] ?? '0'
  const seconds = Number(raw)
  return Number.isFinite(seconds) && seconds > 0 ? seconds : 0
}

/** 把服务端错误体翻成 ApiError（两个后端共用同一套 error 结构） */
function toApiError(
  payload: unknown,
  status: number,
  header?: Record<string, string>,
): ApiError {
  const errBody = (payload ?? {}) as ApiErrorBody
  const err = errBody.error
  return new ApiError(
    err?.message ?? `请求失败（HTTP ${status}）`,
    err?.code ?? `HTTP_ERROR`,
    status,
    err?.detail ?? null,
    { retryable: Boolean(errBody.error?.retryable), retryAfterSeconds: readRetryAfter(header) },
  )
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
  const { method = 'GET', query, body, timeout = 15000, service = 'chart' } = options
  const url = `${baseUrlFor(service)}${path}${buildQueryString(query)}`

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
    throw new ApiError(NETWORK_ERROR_MESSAGE, 'NETWORK_ERROR', 0, err, { retryable: true })
  }

  const payload = parsePayload(res.data)
  const status = res.statusCode ?? 0

  if (status < 200 || status >= 300) {
    throw toApiError(payload, status, res.header as Record<string, string> | undefined)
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
  const { method = 'GET', query, body, timeout = 15000, service = 'chart' } = options
  const cloud = getCloud()

  let res: CloudContainerResponse
  try {
    res = await cloud.callContainer({
      config: { env: CLOUD_ENV },
      path: `${path}${buildQueryString(query)}`,
      method,
      header: {
        // 云托管据此把请求路由到对应服务的容器；两个后端服务名不同
        'X-WX-SERVICE': cloudServiceFor(service),
        'content-type': 'application/json',
      },
      data: body,
      timeout,
    })
  } catch (err) {
    throw new ApiError('云托管调用失败，请检查服务是否已部署并运行。', 'NETWORK_ERROR', 0, err, {
      retryable: true,
    })
  }

  const payload = parsePayload(res.data)
  const status = res.statusCode ?? 0

  if (status < 200 || status >= 300) {
    throw toApiError(payload, status, res.header)
  }

  return payload as T
}

/* --------------------------------- 统一入口 -------------------------------- */

function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  return TRANSPORT === 'cloud' ? cloudRequest<T>(path, options) : httpRequest<T>(path, options)
}

/**
 * 供其他接口模块复用的底层请求入口（解读接口层 src/api/jiedu.ts 用它）。
 *
 * 页面层不要直接用它 —— 页面只调语义化的接口函数，这样传输通道、错误翻码、
 * 服务路由的改动都收在本目录内。
 */
export function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  return request<T>(path, options)
}

/**
 * 供页面层做「服务可达性」提示用：当前连的是哪条通道、连的哪个地址。
 *
 * 不暴露任何凭据，只用于把「为什么连不上」讲清楚（联调时最常问的问题就是
 * "我到底连的是本机还是线上"）。
 */
export function describeTransport(service: BackendService = 'chart'): string {
  return TRANSPORT === 'cloud'
    ? `云托管 ${cloudServiceFor(service)}`
    : baseUrlFor(service)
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
