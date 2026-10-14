/**
 * 解读服务（bazi-jiedu）接口层。
 *
 * 与排盘接口（client.ts 里的 fetchChart 等）的关键差别：解读是**异步任务模型**。
 *
 *   POST /v1/readings      → 202 + taskId（命中缓存时直接 200 + report）
 *   GET  /v1/readings/{id} → 轮询直到终态；**终态才有 report 字段**
 *   DELETE /v1/readings/{id} → 收工，别占着内存
 *
 * 为什么不能"发一个长请求等结果"：一份报告要 90～150 秒，而
 * `wx.request` 的超时上限就是 60 秒。这是硬约束，不是实现选择。
 *
 * 为什么用轮询而不是 SSE：小程序没有 EventSource，要靠
 * `enableChunked` + ArrayBuffer 自己拼 SSE（跨块 UTF-8 多字节字符、Nginx 缓冲、
 * 工具与真机行为不一致等一堆坑），换来的只是"第几节生成好了"的进度条。
 * 服务端文档也明确要求小程序走轮询。
 *
 * 页面层只需要调 `submitReading` + `pollReading`，不要自己写 setInterval。
 */

import { ApiError, apiRequest } from './client'
import type { ChartResponse } from './types'
import type {
  JieduAudience,
  JieduLength,
  JieduMetaResponse,
  JieduReport,
  JieduSectionKey,
  JieduSectionsResponse,
  JieduSubmitRequest,
  JieduTask,
  JieduTaskStatus,
} from './jiedu-types'

/** 本模块所有请求都打向解读服务 */
const SERVICE = 'jiedu' as const

/** 终态：到这几个状态就不该再轮询了 */
const TERMINAL_STATUSES: JieduTaskStatus[] = ['succeeded', 'partial', 'failed', 'expired']

export function isTerminal(status: JieduTaskStatus): boolean {
  return TERMINAL_STATUSES.indexOf(status) >= 0
}

/** 终态里「拿到了可用报告」的那两个 */
export function hasReport(status: JieduTaskStatus): boolean {
  return status === 'succeeded' || status === 'partial'
}

/* --------------------------------- 基础接口 ------------------------------- */

/**
 * 能力自检。接入期先调它，确认 `models.provider` 不是 `mock`
 * ——那是"接口通、报告有、内容假"的最隐蔽故障。
 */
export function fetchJieduMeta(): Promise<JieduMetaResponse> {
  return apiRequest<JieduMetaResponse>('/v1/meta', { service: SERVICE, timeout: 8000 })
}

/**
 * 章节目录。**不要在前端写死章节 key**：三套章节集会随 audience 变。
 */
export function fetchJieduSections(audience: JieduAudience = 'beginner'): Promise<JieduSectionsResponse> {
  return apiRequest<JieduSectionsResponse>('/v1/sections', {
    service: SERVICE,
    query: { audience },
    timeout: 8000,
  })
}

/**
 * 提交解读任务。
 *
 * 受理很快（服务端只是把任务排进队列），真正耗时的生成由轮询等待；
 * 返回 202 时带 `pollAfterMs`，命中缓存时直接 200 + `report`（此时不必轮询）。
 *
 * 超时给 **15 秒**（原为 30 秒）：官方规定小程序/公众号中 `callContainer` 的
 * 超时**不得超过 15 s**，写更大的值不会生效，只会让代码意图与平台约束脱节。
 *
 * 这 15 秒同时是**冷启动的容忍窗口**：两个后端都已改为按需启动
 * （`minNum: 0`，见 bazi-api / bazi-jiedu 的 deploy/cloudrun/README.md），
 * 服务缩容到 0 后首次调用要等实例起来。若在窗口内没起来，客户端会以
 * `NETWORK_ERROR` 失败（`retryable`，可由调用方或用户重试）。
 */
export function submitReading(payload: JieduSubmitRequest): Promise<JieduTask> {
  return apiRequest<JieduTask>('/v1/readings', {
    service: SERVICE,
    method: 'POST',
    body: payload,
    timeout: 15000,
  })
}

/** 查询任务状态与结果。生成中的响应里**没有** `report` 字段 */
export function getReading(taskId: string): Promise<JieduTask> {
  return apiRequest<JieduTask>(`/v1/readings/${encodeURIComponent(taskId)}`, {
    service: SERVICE,
    timeout: 10000,
  })
}

/**
 * 主动清理任务。
 *
 * 页面卸载时调，别让服务端内存一直占着（结果本来也只留 30 分钟）。
 * 清理失败不值得打扰用户——任务到期自己也会消失，故这里吞掉错误。
 */
export async function deleteReading(taskId: string): Promise<void> {
  try {
    await apiRequest<unknown>(`/v1/readings/${encodeURIComponent(taskId)}`, {
      service: SERVICE,
      method: 'DELETE',
      timeout: 8000,
    })
  } catch {
    // 静默：缓存清理是尽力而为的收尾动作
  }
}

/* ---------------------------------- 轮询 --------------------------------- */

export interface PollReadingOptions {
  /**
   * 首次轮询间隔（毫秒），**必须传受理响应里的 `pollAfterMs`**。
   *
   * `GET /v1/readings/{taskId}` 不返回这个字段，所以只能沿用受理时拿到的值；
   * 自己写死间隔会让服务端「按篇幅档位调整间隔」的设计落空。
   */
  initialDelayMs?: number
  /** 每次拿到最新状态回调一次，用于驱动进度条 */
  onProgress?: (task: JieduTask) => void
  /** 返回 false 则中止轮询（页面卸载时用） */
  shouldContinue?: () => boolean
  /** 兜底最长等待，默认 10 分钟；超时抛 TASK_TIMEOUT */
  maxWaitMs?: number
  /** 生成类错误（502/500）的最大自动重试次数，默认 3 */
  maxRetries?: number
}

const sleep = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms))

/**
 * 轮询直到终态。
 *
 * 三类情况分开处理，因为处置方式完全不同：
 *   - 429（限流）：按服务端给的 `Retry-After` 退避，**不能立刻重试**；
 *   - 502/500（模型不可用 / 生成失败）：少量自动重试，"别把重试次数烧完"；
 *   - 404/410（任务没了）：直接抛出——本地 taskId 已失效，调用方应重新提交。
 */
export async function pollReading(
  taskId: string,
  options: PollReadingOptions = {},
): Promise<JieduTask> {
  const {
    initialDelayMs = 1500,
    onProgress,
    shouldContinue,
    maxWaitMs = 10 * 60 * 1000,
    maxRetries = 3,
  } = options

  const startedAt = Date.now()
  let delay = Math.max(500, initialDelayMs)
  let retries = 0

  const cancelled = () => Boolean(shouldContinue && !shouldContinue())
  const abortError = () => new ApiError('已取消等待', 'POLL_ABORTED', 0, { taskId })

  for (;;) {
    if (cancelled()) throw abortError()
    await sleep(delay)
    // 睡醒后再查一次：用户可能正是在这段等待里点的取消
    if (cancelled()) throw abortError()

    if (Date.now() - startedAt > maxWaitMs) {
      throw new ApiError('生成时间过长，已停止等待', 'TASK_TIMEOUT', 0, { taskId })
    }

    let task: JieduTask
    try {
      task = await getReading(taskId)
    } catch (err) {
      // 取消时任务会被 DELETE 掉，随后的请求可能拿到 404 ——
      // 那种情况下真正的原因是"用户取消了"，不是"任务丢了"，
      // 必须优先按取消处理，否则调用方会把它当成可恢复错误而重新生成
      if (cancelled()) throw abortError()

      const apiErr = err instanceof ApiError ? err : null
      // 任务不存在 / 已过期：重试没有意义
      if (apiErr && (apiErr.code === 'TASK_NOT_FOUND' || apiErr.code === 'TASK_EXPIRED')) {
        throw apiErr
      }
      // 限流：按 Retry-After 退避
      if (apiErr && apiErr.code === 'RATE_LIMITED') {
        if (apiErr.retryAfterSeconds > 0) {
          delay = apiErr.retryAfterSeconds * 1000
        } else {
          delay = Math.min(delay * 2, 15000)
        }
        continue
      }
      // 模型不可用 / 生成失败 / 网络抖动：有限次重试后放弃
      if (retries < maxRetries && (!apiErr || apiErr.retryable || apiErr.code === 'NETWORK_ERROR')) {
        retries += 1
        delay = Math.min(delay * 2, 15000)
        continue
      }
      throw err
    }

    // 轮询本身成功，重置重试计数
    retries = 0
    onProgress?.(task)

    if (isTerminal(task.status)) return task

    // 正常间隔：沿用服务端建议值
    delay = Math.max(500, initialDelayMs)
  }
}

/* ------------------------------ 便捷入口 / 文案 ---------------------------- */

export interface SubmitAndWaitOptions {
  /** 每次拿到最新状态回调一次，用于驱动进度条 */
  onProgress?: (task: JieduTask) => void
  /** 返回 false 则中止等待（页面卸载 / 用户取消时用） */
  shouldContinue?: () => boolean
  /**
   * 幂等键命中的旧任务已失效时，是否自动换键重来一次。默认 true。
   *
   * 为什么需要：幂等键是"同一份输入"的标识，服务端会把**旧任务**还给你。
   * 而旧任务可能已经消失 —— 典型场景是用户上次生成到一半离开了页面，
   * 前端按约定 `DELETE` 清理了任务；这次再进来提交，服务端返回的就是
   * 那条已作废的记录（`expired`），于是用户点了「生成」却直接看到失败。
   * 让用户去理解"幂等"是不合理的，这里替他重来一次。
   *
   * **只对「任务记录已失效」重来，不对「生成失败」重来** ——
   * 后者重试要重新烧 token，按服务端约定应由用户主动触发。
   */
  recoverStaleTask?: boolean
}

/** 终态里属于「记录已作废、重试有意义」的那两个 */
function isStaleTerminal(status: JieduTaskStatus): boolean {
  return status === 'expired' || status === 'failed'
}

function isStaleTaskError(err: unknown): boolean {
  return err instanceof ApiError && (err.code === 'TASK_EXPIRED' || err.code === 'TASK_NOT_FOUND')
}

/**
 * 一步完成「提交 → （缓存命中则直接返回） → 轮询到终态」。
 *
 * 页面层只需要调这个函数，不必自己拼 submit / poll，也不会漏掉
 * 「沿用 pollAfterMs」「缓存命中不轮询」这两件事。
 */
export async function submitAndWait(
  payload: JieduSubmitRequest,
  options: SubmitAndWaitOptions = {},
): Promise<JieduTask> {
  const { onProgress, shouldContinue, recoverStaleTask = true } = options
  const requestId = payload.clientRequestId ?? ''

  const run = async (rid: string, bypassCache: boolean): Promise<JieduTask> => {
    const task = await submitReading({
      ...payload,
      clientRequestId: rid || undefined,
      options: bypassCache ? { ...(payload.options ?? {}), cache: false } : payload.options,
    })
    // 命中缓存时受理响应直接带完整报告，不必轮询
    if (task.report) return task
    onProgress?.(task)
    return pollReading(task.taskId, {
      // 必须沿用受理时给的间隔（GET 不返回这个字段）
      initialDelayMs: task.pollAfterMs ?? 1500,
      onProgress,
      shouldContinue,
    })
  }

  const freshRequestId = () => `${requestId}-r${Date.now().toString(36)}`
  /** 用户是否已经取消。取消后的任何"自动重来"都等于白烧 token，必须一律挡住 */
  const isCancelled = () => Boolean(shouldContinue && !shouldContinue())

  try {
    const first = await run(requestId, false)
    // 受理时就把一条作废的旧任务还回来了（expired / failed 且无报告）
    if (recoverStaleTask && !isCancelled() && isStaleTerminal(first.status) && !first.report) {
      return await run(freshRequestId(), false)
    }
    return first
  } catch (err) {
    // 用户已经取消：绝不能自作主张换键重来 —— 那等于用户点了取消却仍在扣费
    if (isCancelled()) throw err
    if (recoverStaleTask && isStaleTaskError(err)) {
      return await run(freshRequestId(), false)
    }
    throw err
  }
}

/**
 * 幂等键：同一份输入用同一个值，网络抖动导致的重复提交会返回同一个任务，
 * 而不是扣两次钱。
 *
 * 用输入的身份字段做确定性哈希 —— 关键在于「同一份输入必须得到同一个值」，
 * 所以不能用随机数或时间戳。
 */
export function buildClientRequestId(
  chart: ChartResponse,
  opts: { sections?: JieduSectionKey[]; audience?: JieduAudience; length?: JieduLength } = {},
): string {
  const identity = [
    chart?.summary?.eightCharacters ?? '',
    chart?.profile?.localTime ?? '',
    chart?.profile?.gender ?? '',
    (opts.sections ?? []).join(','),
    opts.audience ?? '',
    opts.length ?? '',
  ].join('|')
  // djb2：短、确定、无依赖。这里只需要"同样的输入得到同样的值"，不需要抗碰撞
  let hash = 5381
  for (let i = 0; i < identity.length; i += 1) {
    hash = ((hash << 5) + hash + identity.charCodeAt(i)) | 0
  }
  return `mp-${(hash >>> 0).toString(16)}`
}

/**
 * 把解读侧错误码翻成给用户看的人话。
 *
 * 原则：**可恢复的不要说成"系统错误"**。`TASK_NOT_FOUND` 只是本地记录失效，
 * 重新生成即可；说成内部错误用户会直接放弃。
 */
export function describeJieduError(err: unknown): { message: string; canRetry: boolean } {
  if (!(err instanceof ApiError)) {
    return { message: '解读失败，请稍后重试。', canRetry: true }
  }
  switch (err.code) {
    case 'CONTENT_BLOCKED':
      return { message: '本次内容未通过安全校验，可换个解读方式再试。', canRetry: true }
    case 'RATE_LIMITED':
      return { message: '当前使用人数较多，请稍候片刻再试。', canRetry: true }
    case 'LLM_UNAVAILABLE':
      return { message: '解读服务暂时不可用，请稍后重试。', canRetry: true }
    case 'GENERATION_FAILED':
      return { message: '报告生成失败，可重新生成。', canRetry: true }
    case 'INVALID_CHART':
      return { message: '排盘数据不完整，无法解读。请重新排盘后再试。', canRetry: false }
    case 'INVALID_OPTION':
    case 'UNSUPPORTED_SECTION':
      return { message: '解读参数有误（开发期问题）。', canRetry: false }
    case 'TASK_NOT_FOUND':
    case 'TASK_EXPIRED':
      return { message: '这次解读的结果已过期，请重新生成。', canRetry: true }
    case 'TASK_TIMEOUT':
      return { message: '等待超时，报告可能仍在生成，请稍后重试。', canRetry: true }
    case 'POLL_ABORTED':
      return { message: '已取消。', canRetry: true }
    case 'NETWORK_ERROR':
      return { message: '连接不上解读服务，请确认网络或后端已启动。', canRetry: true }
    case 'CLOUD_UNAVAILABLE':
    case 'CLOUD_ENV_MISSING':
      return { message: err.message, canRetry: false }
    default:
      // 未知 code 一律按「服务端问题 + 可重试」处理，
      // 而不是掉进"未知错误"这种等于没提示的文案
      return { message: err.message || '解读服务返回了异常，请稍后重试。', canRetry: true }
  }
}

/** 报告里是否含可用内容（用于判断要不要展示"报告为空"） */
export function reportHasContent(report?: JieduReport | null): boolean {
  if (!report || !Array.isArray(report.sections)) return false
  return report.sections.some((s) => (s.verdicts?.length ?? 0) > 0 || Boolean(s.summary))
}
