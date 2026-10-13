/**
 * 解读服务（bazi-jiedu）的接口类型。
 *
 * 权威契约是 `bazi-jiedu/docs/api-contract.md`，本文件与它逐字段对应；
 * 但**已按实测响应校正过**——有几处实际返回的字段文档里没写全：
 *   - `chartSummary` 实际还带 `dayMasterStrength` / `elementCounts` / `genderLabel`
 *   - `disclaimer.generatedBy` 实际还带 `fallbackModel` / `strategy`
 *   - 章节级 `warnings`（字符串数组）只在降级章节出现
 * 这些按「可选字段」声明，缺失时不视为出错。
 *
 * 与排盘类型分开放，是因为这是**另一个后端**：契约各自独立演进，
 * `types.ts` 保持与 web 版逐行一致，不受这里影响。
 */

import type { ChartResponse, Element } from './types'

/* --------------------------------- 错误码 -------------------------------- */

/**
 * 解读侧错误码（api-contract.md 第 10 节）。
 *
 * 两件事只有知道才处理得对：
 *   1. `RATE_LIMITED` 要按服务端的 `Retry-After` 退避，不能立刻重试；
 *   2. `TASK_NOT_FOUND` / `TASK_EXPIRED` 是可恢复的（重新提交即可），
 *      提示「系统错误」会让用户直接放弃。
 */
export type JieduErrorCode =
  | 'INVALID_CHART'
  | 'UNSUPPORTED_SECTION'
  | 'INVALID_OPTION'
  | 'TASK_NOT_FOUND'
  | 'TASK_EXPIRED'
  | 'CONTENT_BLOCKED'
  | 'RATE_LIMITED'
  | 'LLM_UNAVAILABLE'
  | 'GENERATION_FAILED'
  | 'INTERNAL_ERROR'
  /** 传输层与入口校验（如 Content-Length 非法），正常请求遇不到，兜底用 */
  | 'INVALID_REQUEST'

/* --------------------------------- 提交任务 ------------------------------- */

/** 读者类型：同时决定章节集、术语解释方式与报告语气 */
export type JieduAudience = 'beginner' | 'practitioner' | 'fun'

/** 篇幅档位 */
export type JieduLength = 'brief' | 'standard' | 'detailed'

/** 生成策略：分段生成 / 先骨架后成文 */
export type JieduStrategy = 'sectioned' | 'skeleton_first'

/** 章节 key。**不要写死**——三套章节集会随 audience 变，运行时用 GET /v1/sections 取 */
export type JieduSectionKey = string

export interface JieduSubmitRequest {
  /** 排盘结果，原样传 bazi-api POST /v1/charts 的响应体 */
  chart: ChartResponse
  /** 指定章节；不传则由 `style.audience` 决定那一套 */
  sections?: JieduSectionKey[]
  style?: {
    audience?: JieduAudience
    length?: JieduLength
  }
  options?: {
    strategy?: JieduStrategy
    /** 是否返回逐条断语与理由；false 只回总断与收尾（省 token） */
    showVerdicts?: boolean
    includeTerms?: boolean
    /** 是否允许命中/写入缓存 */
    cache?: boolean
    /** 是否从输出中隐去精确出生时间与地点 */
    redacted?: boolean
  }
  /**
   * 幂等键。同一份输入用同一个值，重复提交会返回**同一个任务**而不是扣两次钱。
   * 网络抖动是最常见的重复提交来源，务必带上。
   */
  clientRequestId?: string
}

/** 任务状态 */
export type JieduTaskStatus =
  | 'queued'
  | 'running'
  | 'succeeded'
  | 'partial'
  | 'failed'
  | 'expired'

export interface JieduProgress {
  done: number
  total: number
  percent: number
  currentSection: string | null
  completedSections: string[]
}

/**
 * 任务受理（202）与查询（200）的公共部分。
 *
 * 注意 `pollAfterMs` **只在 202 里给**，`GET` 不返回——轮询循环必须沿用
 * 受理时拿到的那个值，否则服务端按篇幅档位调间隔的意图就落空了。
 */
export interface JieduTask {
  taskId: string
  status: JieduTaskStatus
  chartFingerprint?: string
  progress?: JieduProgress
  /** 服务端解析后的实际章节清单（不传 sections 时由 audience 决定） */
  sections?: JieduSectionKey[]
  /** 预计耗时（秒），可用于「预计约 X 秒」的提示 */
  estimatedSeconds?: number
  /** 建议轮询间隔（毫秒）。**仅 202 响应有此字段** */
  pollAfterMs?: number
  pollUrl?: string
  createdAt?: string
  startedAt?: string
  /** 结果过期时间。默认只保留 30 分钟（reportTtlSeconds） */
  expiresAt?: string
  /** 是否命中缓存；命中时直接带完整 report，无需轮询 */
  cached?: boolean
  redacted?: boolean
  /** 完整报告。**只有终态才有**，生成中的响应里没有这个字段 */
  report?: JieduReport
  /** 部分成功时的降级说明（与章节级 warnings 结构不同，别混用） */
  warnings?: JieduTaskWarning[]
}

/** 任务级降级说明：某个章节被放弃时出现 */
export interface JieduTaskWarning {
  section?: string
  code?: string
  reason?: string
  attempts?: number
}

/* ---------------------------------- 报告 --------------------------------- */

export interface JieduChartSummary {
  eightCharacters?: string
  dayMaster?: string
  dayMasterElement?: Element
  /**
   * 日主旺衰。`score` **只进 JSON，不进版面**——正文只印档位（如「身弱」），
   * 读者要的是「为什么判你身弱」，不是一个 30.8。
   */
  dayMasterStrength?: { level?: string; score?: number }
  gender?: string
  genderLabel?: string
  elementWeights?: Partial<Record<Element, number>>
  elementCounts?: Partial<Record<Element, number>>
}

/** 一条依据链（`evidence` 内部结构）。证据不进版面，这里只做类型占位 */
export interface JieduEvidenceBasis {
  type?: string
  holds?: boolean
  detail?: string
  source?: string
  weight?: number
}

export interface JieduEvidence {
  factId?: string
  label?: string
  value?: unknown
  source?: string
  confidence?: string
  convention?: string | null
  basis?: JieduEvidenceBasis[]
}

/** 报告的最小单位：一条断语 + 它的理由（+ 可选反证） */
export interface JieduVerdict {
  /** 本节内序号，从 1 开始。**做锚点/折叠用它，不要用数组下标**（下标会被过滤错位） */
  index: number
  /** 断语 */
  verdict: string
  /** 理由，用命理语言写作 */
  because: string
  /** 引用的合法事实 ID（用于追溯，不渲染） */
  basedOn?: string[]
  /**
   * 反证：什么情况下这条断不成立。
   *
   * **可选**，缺省为空字符串——缺失不代表出错（定义性断言天然没有反证）。
   * 渲染时判空即可，不要显示「数据缺失」。
   */
  counter?: string
}

export interface JieduTerm {
  term: string
  explain: string
}

/** 章节状态：`ok` 正常 / `partial` 有警告但可用 / `unavailable` 本节失败无内容 */
export type JieduSectionStatus = 'ok' | 'partial' | 'unavailable'

export interface JieduSection {
  key: string
  title: string
  order: number
  status: JieduSectionStatus
  /** 本节一句话总断，渲染在正文最前 */
  summary?: string
  verdicts?: JieduVerdict[]
  /** 本节收尾的方向性话语，渲染在断语列表之后 */
  conclusion?: string
  /** 新手向术语解释（仅 beginner / fun 且 includeTerms=true 时返回） */
  terms?: JieduTerm[]
  /** 本节实际采用的命理口径 ID */
  conventions?: string[]
  model?: { name?: string; tier?: string }
  usage?: JieduTokenUsage
  /** 本节尝试次数，>1 说明经历过重试或降级 */
  attempts?: number
  elapsedMs?: number
  /** 章节级告警（字符串数组）。**与任务级 warnings 结构不同** */
  warnings?: string[]
  /** 推导依据。不进版面，且占响应体积约 60%（见 ADR-17b） */
  evidence?: JieduEvidence[]
}

export interface JieduTokenUsage {
  promptTokens?: number
  completionTokens?: number
  totalTokens?: number
}

export interface JieduConvention {
  id: string
  name: string
  summary: string
  alternatives?: string[]
}

export interface JieduDisclaimer {
  /** **必须渲染**：这是合规四件套之一，不是可选文案 */
  text: string
  aiGenerated?: boolean
  conventions?: JieduConvention[]
  generatedBy?: {
    model?: string
    provider?: string
    fallbackModel?: string
    strategy?: string
  }
  generatedAt?: string
}

/** 报告元信息。`missingFacts` 指向因数据不足而无法推断的维度 */
export interface JieduReportMeta {
  strategy?: string
  cached?: boolean
  llmCalls?: number
  totalTokens?: JieduTokenUsage
  elapsedMs?: number
  missingFacts?: string[]
  promptVersion?: string
  conventionVersion?: string
}

/** 解读报告（核心交付物） */
export interface JieduReport {
  reportId: string
  chartFingerprint?: string
  generatedAt?: string
  audience?: JieduAudience
  chartSummary?: JieduChartSummary
  sections: JieduSection[]
  disclaimer?: JieduDisclaimer
  meta?: JieduReportMeta
}

/* --------------------------------- 能力声明 ------------------------------- */

export interface JieduSectionMeta {
  key: string
  title: string
  order: number
  goal?: string
  factDeps?: string[]
  requiredFacts?: string[]
  priorSections?: string[]
  constraints?: string[]
}

export interface JieduSectionSet {
  key: string
  label: string
  sections: string[]
  defaultFor?: string[]
}

/**
 * 能力说明（GET /v1/meta）。
 *
 * 接入期**必看 `models.provider`**：取值 `mock` 时报告的结构、字段、依据全是真的，
 * 只有正文是假的——接口通、报告有、内容假，是最难被发现的一类故障。
 */
export interface JieduMetaResponse {
  name?: string
  version?: string
  audience?: JieduAudience
  sectionSet?: string
  sectionSetLabel?: string
  sections?: JieduSectionMeta[]
  sectionSets?: JieduSectionSet[]
  strategies?: { key: string; label: string; default?: boolean; description?: string }[]
  styles?: { audience: JieduAudience[]; length: JieduLength[] }
  models?: { provider?: string; flagship?: string; fallback?: string }
  limits?: {
    maxSectionsPerRequest?: number
    maxConcurrentTasks?: number
    sectionTimeoutSeconds?: number
    maxAttemptsPerSection?: number
    reportTtlSeconds?: number
    cacheTtlSeconds?: number
  }
  compliance?: {
    disclaimerRequired?: boolean
    contentModeration?: boolean
    piiNotStored?: boolean
    exportRedactionSupported?: boolean
  }
  promptVersion?: string
  conventionVersion?: string
  sectionSchemaVersion?: string
}

/** 章节目录（GET /v1/sections?audience=） */
export interface JieduSectionsResponse {
  audience: JieduAudience
  sectionSet: string
  sectionSetLabel?: string
  sections: JieduSectionMeta[]
  sectionSets?: JieduSectionSet[]
}
