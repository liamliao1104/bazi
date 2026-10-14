/**
 * 解读页 —— 提交解读任务、轮询进度、渲染报告。
 *
 * 交互模型是「异步任务 + 轮询」，不是「发一个长请求等结果」：
 * 一份报告要 90～150 秒，而 `wx.request` 的超时上限就是 60 秒。
 * 进度条的数据来自服务端 `progress`，轮询间隔也用服务端给的 `pollAfterMs`。
 *
 * 页面状态机：
 *   ready(无命盘) → 引导去排盘
 *   ready(有命盘) → 展示命盘摘要 + 「生成解读报告」
 *   submitting    → 已提交，等待受理
 *   running       → 轮询中，展示进度
 *   done          → 渲染报告
 *   error         → 错误说明 + 可重试时给重试按钮
 */

import { useEffect, useRef, useState } from 'react'
import { Text, View } from '@tarojs/components'
import Taro, { useLoad, useUnload } from '@tarojs/taro'
import { describeTransport, ApiError } from '../../api/client'
import { DEBUG } from '../../config/env'
import {
  buildClientRequestId,
  deleteReading,
  describeJieduError,
  fetchJieduMeta,
  fetchJieduSections,
  hasReport,
  reportHasContent,
  submitAndWait,
} from '../../api/jiedu'
import type { JieduProgress, JieduReport, JieduTask } from '../../api/jiedu-types'
import type { ChartResponse } from '../../api/types'
import AppFooter from '../../components/AppFooter'
import ReadingReport from '../../components/ReadingReport'
import { forgetReading, peekChart, recallReading, rememberReading } from '../../lib/readingSession'
import './index.scss'

type Phase = 'ready' | 'submitting' | 'running' | 'done' | 'error'

/**
 * 报告档位，**写死不可选**：`beginner` 对应 `life` 章节集，恰好 **6 节**
 * （见 bazi-jiedu domain/constants.py 的 SECTION_SETS 与 AUDIENCE_SECTION_SET）。
 * standard ≈ 300～450 字/节，一份 1～2 分钟。
 *
 * ⚠️ 界面文案里的「6 个章节」依赖这个事实。将来若开放档位选择，
 *    注意 `fun` 集只有 4 节 —— 届时文案要跟着档位走，不能写死。
 */
const STYLE = { audience: 'beginner', length: 'standard' } as const

const EMPTY_PROGRESS: JieduProgress = {
  done: 0,
  total: 0,
  percent: 0,
  currentSection: null,
  completedSections: [],
}

export default function Reading() {
  const [phase, setPhase] = useState<Phase>('ready')
  const [progress, setProgress] = useState<JieduProgress>(EMPTY_PROGRESS)
  const [report, setReport] = useState<JieduReport | null>(null)
  const [errorMsg, setErrorMsg] = useState('')
  const [canRetry, setCanRetry] = useState(true)

  /** 命盘（模块级缓存取一次），null 表示用户是直接进来的、没带命盘 */
  const [ctx, setCtx] = useState<{ chart: ChartResponse; name: string } | null>(null)
  const chartRef = useRef<ReturnType<typeof peekChart>>(null)
  const chartKeyRef = useRef('')
  /** 章节 key → 标题，用于把「正在生成 xxx」显示成人话 */
  const sectionTitlesRef = useRef<Record<string, string>>({})

  const taskIdRef = useRef<string | null>(null)
  /** 轮询中止开关：用户取消或页面卸载时置 true */
  const abortedRef = useRef(false)
  /**
   * 「重新生成」的次数。
   *
   * 幂等键必须随强制重新生成而变，否则服务端会认出同一个 `clientRequestId`
   * 并把**原来那个任务**还给你 —— 用户点了「重新生成」却什么都没发生，
   * 这是最容易被忽略的交互 bug。同时要带 `options.cache = false` 绕过服务端缓存。
   */
  const regenRef = useRef(0)
  /** useUnload 里要读最新 phase，直接读 state 会拿到闭包里的旧值 */
  const phaseRef = useRef<Phase>('ready')
  phaseRef.current = phase

  const [degraded, setDegraded] = useState(false)

  useLoad(() => {
    const handoff = peekChart()
    chartRef.current = handoff
    setCtx(handoff ? { chart: handoff.chart, name: handoff.name } : null)
    if (!handoff) return

    // 命盘身份键：同时用作幂等键，保证同一份输入不会重复扣费
    const key = buildClientRequestId(handoff.chart, STYLE)
    chartKeyRef.current = key

    // 命中会话内缓存：直接展示上次结果，不重新生成（报告耗时且计费）
    const cached = recallReading(key)
    if (cached) {
      setReport(cached.report)
      setPhase('done')
    }
  })

  // 页面级副作用：取章节标题（含默认章节集）与服务端能力自检
  useEffect(() => {
    if (!ctx) return
    let alive = true

    fetchJieduSections(STYLE.audience)
      .then((res) => {
        if (!alive) return
        const map: Record<string, string> = {}
        res.sections?.forEach((s) => {
          map[s.key] = s.title
        })
        sectionTitlesRef.current = map
      })
      .catch(() => {
        // 拿不到标题不影响生成，进度里退化为显示「第 x/y 节」
      })

    // provider === 'mock' 是"接口通、报告有、内容假"的隐蔽故障，接入期必须显式提示
    fetchJieduMeta()
      .then((meta) => {
        if (!alive) return
        setDegraded(meta.models?.provider === 'mock')
      })
      .catch(() => {})

    return () => {
      alive = false
    }
  }, [ctx])

  // 离开页面：生成中的任务没人要了，主动清理，别占着服务端内存、白烧 token
  useUnload(() => {
    abortedRef.current = true
    const tid = taskIdRef.current
    const running = phaseRef.current === 'running' || phaseRef.current === 'submitting'
    if (tid && running) {
      deleteReading(tid)
      taskIdRef.current = null
    }
  })

  const start = async (force = false) => {
    const handoff = chartRef.current
    if (!handoff) return

    if (force) {
      forgetReading()
      regenRef.current += 1
    }
    abortedRef.current = false
    setPhase('submitting')
    setErrorMsg('')
    setReport(null)
    setProgress(EMPTY_PROGRESS)

    try {
      // submitAndWait 内部处理了三件事：缓存命中不轮询、沿用服务端给的 pollAfterMs、
      // 幂等键命中的旧任务已作废时自动换键重来一次
      const final = await submitAndWait(
        {
          chart: handoff.chart,
          style: { ...STYLE },
          // 强制重新生成时：换幂等键 + 显式绕过服务端缓存，两个都要
          clientRequestId: force
            ? `${chartKeyRef.current}-r${regenRef.current}`
            : chartKeyRef.current,
          options: force ? { cache: false } : undefined,
        },
        {
          shouldContinue: () => !abortedRef.current,
          onProgress: (t: JieduTask) => {
            if (t.progress) {
              setProgress(t.progress)
              // 首次拿到进度数据就切到"生成中"，让用户看到进度条而不是空白
              setPhase((prev) => (prev === 'submitting' ? 'running' : prev))
            }
            if (t.taskId) taskIdRef.current = t.taskId
          },
        },
      )

      if (hasReport(final.status) && final.report && reportHasContent(final.report)) {
        finish(final.report, final.taskId)
        return
      }

      // 生成完但没内容 / 失败：如实说明，不要假装成功
      setCanRetry(true)
      setErrorMsg(
        final.status === 'expired'
          ? '报告已过期，请重新生成。'
          : '报告未能生成出内容，请稍后重试。',
      )
      setPhase('error')
    } catch (err) {
      // 按错误码判断，不要去比中文提示串（文案改一个字就会失效）
      if (err instanceof ApiError && err.code === 'POLL_ABORTED') {
        setPhase('ready')
        return
      }
      const { message, canRetry: retryable } = describeJieduError(err)
      setCanRetry(retryable)
      setErrorMsg(message)
      setPhase('error')
    }
  }

  const finish = (rep: JieduReport, taskId: string) => {
    rememberReading(chartKeyRef.current, taskId, rep)
    setReport(rep)
    setPhase('done')
  }

  const cancel = () => {
    abortedRef.current = true
    const tid = taskIdRef.current
    if (tid) {
      deleteReading(tid)
      taskIdRef.current = null
    }
    setPhase('ready')
    setProgress(EMPTY_PROGRESS)
    Taro.showToast({ title: '已取消', icon: 'none' })
  }

  /* ------------------------------- 渲染分支 ------------------------------- */

  if (!ctx) {
    return (
      <View className='page reading'>
        <View className='pad'>
          <View className='card reading-empty'>
            <Text className='card-title'>还没有命盘</Text>
            <Text className='result-text'>
              解读需要以排盘结果为依据。请先到「排盘」页填写出生信息完成排盘，
              再从结果区点击「生成解读报告」。
            </Text>
            <View
              className='btn-pill btn-primary btn-block'
              hoverClass='btn-hover'
              onClick={() => Taro.switchTab({ url: '/pages/paipan/index' })}
            >
              <Text>去排盘</Text>
            </View>
          </View>
        </View>
        <AppFooter />
      </View>
    )
  }

  const chartInfo = ctx.chart.summary
  const title = `${ctx.name && ctx.name !== '本命' ? `${ctx.name} · ` : ''}命理解读`

  return (
    <View className='page reading'>
      <View className='reading-hero'>
        <Text className='reading-eyebrow'>解 读 · 报 告</Text>
        <Text className='reading-title'>命理解读</Text>
        <Text className='reading-sub'>
          依据命盘的确定结论，由大模型逐条给出「断语 + 理由」，每条都可回溯到命盘事实。
          一份报告共 6 个章节约需 1～2 分钟。
        </Text>
      </View>

      {/* 命盘摘要 + 操作区 */}
      <View className='pad'>
        <View className='card'>
          <View className='card-head'>
            <Text className='card-subtitle'>本次命盘</Text>
            {/* 只在对用户的正式界面之外暴露后端地址：联调时有用，上线时是噪音 */}
            {DEBUG ? <Text className='card-note'>{describeTransport('jiedu')}</Text> : null}
          </View>
          {chartInfo?.eightCharacters ? (
            <Text className='reading-chart-ganzhi'>{chartInfo.eightCharacters}</Text>
          ) : null}
          {chartInfo ? (
            <Text className='reading-head-line'>
              日主 {chartInfo.dayMaster}
              {chartInfo.dayMasterElement}
            </Text>
          ) : null}

          {/* mock 模型提示：结构真、内容假，最容易被误判为"已成功" */}
          {degraded ? (
            <Text className='reading-section-flag'>
              当前解读服务运行在 mock 模型上：报告结构完整，但正文是占位文本，不可作为真实解读。
            </Text>
          ) : null}

          {phase === 'running' ? (
            <View className='reading-progress'>
              <View className='reading-progress-track'>
                <View
                  className='reading-progress-fill'
                  style={{ width: `${Math.max(2, progress.percent || 0)}%` }}
                />
              </View>
              <View className='reading-progress-meta'>
                <Text className='reading-progress-text'>
                  {progress.currentSection
                    ? `正在生成：${sectionTitlesRef.current[progress.currentSection] || progress.currentSection}`
                    : '正在生成…'}
                </Text>
                <Text className='reading-progress-count'>
                  {progress.done}/{progress.total}
                </Text>
              </View>
              <Text className='reading-progress-hint'>
                生成过程中可以离开本页，但离开将放弃本次生成。
              </Text>
              <View className='btn-pill btn-ghost btn-block' hoverClass='btn-hover' onClick={cancel}>
                <Text>取消生成</Text>
              </View>
            </View>
          ) : (
            <View
              className={
                phase === 'submitting'
                  ? 'btn-pill btn-primary btn-block btn-disabled'
                  : 'btn-pill btn-primary btn-block'
              }
              hoverClass={phase === 'submitting' ? '' : 'btn-hover'}
              onClick={phase === 'submitting' ? undefined : () => start(phase === 'done' || phase === 'error')}
            >
              <Text>
                {phase === 'submitting'
                  ? '提交中…'
                  : phase === 'done'
                    ? '重新生成报告'
                    : phase === 'error'
                      ? '重新生成'
                      : '生成解读报告'}
              </Text>
            </View>
          )}
        </View>
      </View>

      {/* 错误态 */}
      {phase === 'error' ? (
        <View className='pad'>
          <View className='card reading-error'>
            <Text className='card-subtitle'>生成失败</Text>
            <Text className='result-text'>{errorMsg}</Text>
            {canRetry ? (
              <View className='btn-pill btn-ghost btn-block' hoverClass='btn-hover' onClick={() => start(true)}>
                <Text>重试</Text>
              </View>
            ) : null}
          </View>
        </View>
      ) : null}

      {/* 报告 */}
      {phase === 'done' && report ? (
        <View className='pad'>
          <ReadingReport report={report} title={title} />
        </View>
      ) : null}

      <AppFooter />
    </View>
  )
}
