/**
 * 排盘页 → 解读页的命盘传递，以及解读结果的会话内缓存。
 *
 * 为什么不用页面参数：命盘 JSON 有几十 KB，塞进 URL 会被小程序参数长度限制
 * 直接截断（还附带编码膨胀）。模块级内存缓存是这个体量下唯一可靠的做法。
 *
 * 为什么还要缓存「上次的解读结果」：一份报告要 90～150 秒、且按 token 计费。
 * 用户在解读页与排盘页之间来回切换时，绝不能因为页面被销毁就重新生成一次。
 * 服务端本身有 6 小时缓存，但让用户"先等一次网络往返再看到内容"也没有必要。
 *
 * 内存里只有一份，不做持久化：报告含出生时间等个人信息，
 * 不落本地存储是刻意的选择。
 */

import type { JieduReport } from '../api/jiedu-types'
import type { ChartResponse } from '../api/types'

interface ChartHandoff {
  chart: ChartResponse
  /** 用户填的姓名，仅用于展示 */
  name: string
}

let handoff: ChartHandoff | null = null

interface ReadingCache {
  /** 命盘身份键（见 jiedu.buildClientRequestId），用于判断缓存是否对得上当前命盘 */
  chartKey: string
  taskId: string
  report: JieduReport
}

let lastReading: ReadingCache | null = null

/** 排盘页在跳转前写入命盘 */
export function putChart(chart: ChartResponse, name: string): void {
  handoff = { chart, name }
}

/** 解读页读取命盘（不清空：返回再进应拿到同一份） */
export function peekChart(): ChartHandoff | null {
  return handoff
}

/** 记下本次解读结果，供再次进入时直接展示 */
export function rememberReading(chartKey: string, taskId: string, report: JieduReport): void {
  lastReading = { chartKey, taskId, report }
}

/** 取与给定命盘匹配的缓存结果；命盘不同则返回 null */
export function recallReading(chartKey: string): ReadingCache | null {
  return lastReading && lastReading.chartKey === chartKey ? lastReading : null
}

/** 用户主动「重新生成」时清掉缓存，避免又读到旧结果 */
export function forgetReading(): void {
  lastReading = null
}
