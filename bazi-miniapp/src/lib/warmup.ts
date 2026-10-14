/**
 * 后端预唤醒（cold-start warmup）。
 *
 * ## 为什么需要
 *
 * 两个后端都改成**按需启动**（`minNum: 0`）：半小时无请求即缩容到 0，
 * 下次请求要等实例重新调度、拉镜像、起进程。这段冷启动发生在**平台侧** ——
 * 应用自身启动只需 0.40 / 0.67 秒（2026-10-14 本机实测），慢的不是代码。
 *
 * 小程序的真实路径是「启动 → 首页 → 排盘页 → 填生辰 → 点排盘」，
 * 从冷启动到第一次真正调用后端，中间隔着几十秒到几分钟。这段用户注意力
 * 全在填表上的时间，正好可以用来把实例叫醒 —— 这就是本模块要做的事。
 *
 * 最需要它的其实是**解读服务**：`submitReading` 的超时上限是 15 秒
 * （`callContainer` 的平台硬约束），冷启动若没在窗口内完成，用户点了
 * 「生成解读」会直接拿到 `NETWORK_ERROR`。而排盘页自带的 `checkHealth`
 * 只覆盖排盘服务，**解读服务此前完全没有预热**。
 *
 * ## 为什么用 `/health`
 *
 * - 最轻的端点，两个后端都把它**刻意留在鉴权之外**（运维自检入口）；
 * - 不调用模型 → **零 token 成本**，也不计入解读的限流与日预算；
 * - 预热只关心「请求有没有到达平台」（到达即触发扩容），不关心响应内容。
 *
 * ## 取舍（知情项）
 *
 * 预热会在用户根本没打算用解读时也把 `bazi-jiedu` 叫醒：实例起来后
 * 30 分钟无请求会自行缩容，期间按秒计费。这是「用极小的闲置成本换掉
 * 用户可见的等待」的取舍。若更在意成本，把下面 `SERVICES` 里的
 * `'jiedu'` 去掉即可 —— 代价是解读首次调用可能撞上冷启动窗口而失败。
 *
 * ## 语义
 *
 * **尽力而为**：不阻塞启动、不弹提示、不重试。客户端 15 秒超时后请求会
 * 失败，但实例**仍在启动中**（平台调度不会因客户端断开而回滚），
 * 用户填完表时它通常已经热了。
 */

import { apiRequest } from '../api/client'
import type { BackendService } from '../config/env'

/** 需要预热的服务。去掉 `'jiedu'` 可省掉解读服务的一次冷启动（见模块头「取舍」） */
const SERVICES: BackendService[] = ['chart', 'jiedu']

/**
 * 与 `callContainer` 的平台上限对齐。
 *
 * 官方规定小程序中 `callContainer` 超时**不得超过 15 秒**，写更大的值不会生效。
 * 这个值同时也是冷启动的容忍窗口 —— 所以预热请求并非「一定成功」，
 * 它只需要**送达**。
 */
const WARMUP_TIMEOUT_MS = 15000

/** 一次启动只预热一次（`onLaunch` 本身只触发一次，这是防御性写法） */
let warmed = false

async function warm(service: BackendService): Promise<void> {
  try {
    await apiRequest<unknown>('/health', { service, timeout: WARMUP_TIMEOUT_MS })
  } catch {
    // 静默：冷启动超时属预期（实例仍在启动中），预热失败不该打扰用户
  }
}

/**
 * 并行唤醒两个后端。在 `app.tsx` 的 `useLaunch` 里调用。
 *
 * 刻意返回 `void` 而非 Promise：预热是后台动作，绝不能让启动流程等它。
 */
export function warmupBackends(): void {
  if (warmed) return
  warmed = true
  void Promise.allSettled(SERVICES.map(warm))
}
