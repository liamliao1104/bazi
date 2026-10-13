/**
 * 后端 bazi-api 的响应类型定义。
 *
 * 与 web 版 web/src/api/types.ts 完全一致——与 Python 侧
 * `BaziChart.to_dict()` / `Router` 的返回结构严格对应，
 * 改动后端输出字段时需同步这里。
 */

/** 五行 */
export type Element = '金' | '木' | '水' | '火' | '土'

/** 柱位角色 */
export type PillarRole = 'year' | 'month' | 'day' | 'hour'

/** 排盘口径选项 */
export interface CastOptions {
  /** 是否启用真太阳时（默认 true，强烈建议开启） */
  useTrueSolarTime?: boolean
  /** 晚子时（23:00 后）日柱是否进位（默认 true） */
  lateZiNextDay?: boolean
  /** 年柱分界：lichun（立春，默认）/ lunar_new_year */
  yearBoundary?: 'lichun' | 'lunar_new_year'
  /** 是否套用夏令时修正（默认 true） */
  applyDst?: boolean
}

/** 排盘请求体（POST /v1/charts）的公共字段（不含出生时间） */
interface CastRequestBase {
  /** 性别：男/女/male/female/m/f/1/0 */
  gender: string
  /** 出生地城市名（如「杭州」）；未收录城市请改用 longitude/latitude */
  city?: string
  longitude?: number
  latitude?: number
  timezoneOffset?: number
  /** 只返回指定分析器；缺省为全部 */
  analyzers?: string[]
  options?: CastOptions
  /** 排多少步大运，默认 10 */
  luckCycleCount?: number
  /**
   * 流年起始年份。
   *
   * **可以省略**：省略时后端取「近期流年窗口」（当前年前后共 6 个），
   * 这正是界面与解读要讲的那一段。窗口常量只在后端定义一处
   * （bazi-api `domain/calculators/luck_cycle.py`），前端不再各存一份，
   * 因此不会出现「漏改一处、流年章节静默变空、接口仍返回 200」的故障。
   * 排盘响应的 `/v1/meta → annualWindow` 会公布当前窗口口径。
   */
  annualLuckStartYear?: number
  /** 排多少个流年。省略时与 annualLuckStartYear 一起取后端的近期窗口默认值 */
  annualLuckSpan?: number
}

/** 公历输入的排盘请求 */
export interface SolarCastRequest extends CastRequestBase {
  calendar?: 'solar'
  /** 出生时间，支持 "1990-05-20 14:30" / "1990-05-20T14:30:00" 等 */
  birthTime: string
}

/**
 * 农历输入的排盘请求。
 *
 * 年月日按**农历**解读；闰月是独立维度而非日期的一部分——农历月份本身
 * 就有重名（四月与闰四月），仅凭年月日无法唯一定位，故用 `lunarLeapMonth`
 * 单独指明。
 */
export interface LunarCastRequest extends CastRequestBase {
  calendar: 'lunar'
  lunarYear: number
  /** 农历月份 1—12（闰月同样填本月的月序，另用 lunarLeapMonth 标明） */
  lunarMonth: number
  /** 农历日期 1—30 */
  lunarDay: number
  /** 是否为闰月 */
  lunarLeapMonth?: boolean
  hour: number
  minute: number
}

export type CastRequest = SolarCastRequest | LunarCastRequest

/** 农历日期（后端 LunarDate.to_dict()） */
export interface LunarDateInfo {
  year: number
  month: number
  day: number
  isLeapMonth: boolean
  /** 如「四月」「闰四月」 */
  monthName: string
  /** 如「廿六」 */
  dayName: string
  /** 该农历年的年干支，如「庚午」 */
  yearGanZhi: string
  /** 生肖，如「马」 */
  zodiac: string
  /** 完整文本，如「农历庚午年四月廿六」 */
  text: string
  /** 以下三项仅出现在请求归一化回显中 */
  time?: string
  hour?: number
  minute?: number
}

/** 某农历月的信息（后端 LunarMonth.to_dict()） */
export interface LunarMonthInfo {
  lunarYear: number
  month: number
  /** 是否为闰月 */
  isLeap: boolean
  /** 如「正月」「闰二月」 */
  name: string
  days: number
  startDate: string
  endDate: string
}

/** GET /v1/lunar/months 响应：某农历年的月份表 */
export interface LunarMonthsResponse {
  year: number
  /** 该农历年正月初一对应的公历日期 */
  newYearDate: string
  yearGanZhi: string
  zodiac: string
  /** 该年的闰月月序；无闰月为 null */
  leapMonth: number | null
  leapMonthDays: number | null
  months: LunarMonthInfo[]
}

/** GET /v1/lunar/convert 响应：农历与公历互转 */
export interface LunarConvertResponse {
  solarDate: string
  lunar: LunarDateInfo
  /** 仅农历 → 公历时返回 */
  weekday?: string
}

export interface GeoLocation {
  name: string
  longitude: number
  latitude: number
  timezoneOffset: number
}

export interface Profile {
  localTime: string
  /** 出生时刻对应的公历日期（YYYY-MM-DD），农历输入时即为换算结果 */
  solarDate: string
  gender: 'male' | 'female'
  genderLabel: string
  location: GeoLocation
  /** 出生日的农历日期；公历输入同样返回 */
  lunar: LunarDateInfo | null
}

export interface CalendarInfo {
  clockTime: string
  standardTime: string
  trueSolarTime: string
  utcTime: string
  longitudeOffsetMinutes: number
  equationOfTimeMinutes: number
  dstOffsetHours: number
  useTrueSolarTime: boolean
  solarTerm: string
  jieStartTime: string
  nextJieTime: string
  solarYear: number
  isLateZi: boolean
  dayBasisDate: string
}

export interface HiddenStem {
  stem: string
  tenGod: string
  level: string
  weight: number
}

export interface PillarInfo {
  role: PillarRole
  label: string
  ganZhi: string
  stem: string
  branch: string
  stemElement: Element
  branchElement: Element
  tenGod: string
  naYin: string | null
  starStage: string
  selfStage: string
  hiddenStems: HiddenStem[]
}

export interface ChartSummary {
  eightCharacters: string
  dayMaster: string
  dayMasterElement: Element
  elementDistribution: Record<Element, number>
  elementWeights: Record<Element, number>
}

export interface LuckStart {
  direction: 'forward' | 'backward'
  directionLabel: string
  years: number
  months: number
  days: number
  startYear: number
  startAge: number
  startAgeReal: number
  description: string
}

export interface LuckCycle {
  index: number
  ganZhi: string
  tenGod: string
  starStage: string
  startAge: number
  endAge: number
  startYear: number
  endYear: number
}

export interface AnnualLuck {
  year: number
  age: number
  ganZhi: string
  tenGod: string
  starStage: string
  naYin: string | null
}

/* ------------------------------- 分析器产出 ------------------------------- */

export interface KongWangEntry {
  basis: string
  xun: string
  voidBranches: string[]
  hitPillars: string[]
  description: string
}

export interface KongWangExtra {
  day: KongWangEntry
  year: KongWangEntry
}

export interface TenGodDistributionItem {
  pillar: PillarRole
  position: string
  stem: string
  tenGod: string
}

export interface TenGodsExtra {
  dayMaster: string
  dayMasterElement: Element
  stemCounts: Record<string, number>
  hiddenCounts: Record<string, number>
  distribution: TenGodDistributionItem[]
}

export interface HiddenStemsExtra {
  [role: string]: {
    branch: string
    items: { stem: string; element: Element; tenGod: string; level: string; weight: number }[]
  }
}

export interface NaYinExtra {
  [role: string]: { ganZhi: string; naYin: string | null }
}

export interface TwelveStagesExtra {
  dayMasterStage: { stem: string; items: Record<string, string> }
  selfStage: Record<string, string>
  hiddenStage: Record<string, Record<string, string>>
  dayMasterIndex: number
}

export interface ElementStrengthExtra {
  rawCounts: Record<Element, number>
  weights: Record<Element, number>
  strongest: Element | null
  weakest: Element | null
  present: Element[]
  missing: Element[]
  dayMasterElement: Element
}

export interface ShenShaHit {
  pillar: PillarRole
  position: string
  symbol: string
}

export interface ShenShaItem {
  name: string
  category: string
  note: string
  hits: ShenShaHit[]
}

export interface ShenShaExtra {
  items: ShenShaItem[]
  byPillar: Record<string, string[]>
  totalCount: number
}

/** 分析器产出的集合，键即分析器的 key */
export interface ChartExtras {
  kongWang?: KongWangExtra
  tenGods?: TenGodsExtra
  hiddenStems?: HiddenStemsExtra
  naYin?: NaYinExtra
  twelveStages?: TwelveStagesExtra
  elementStrength?: ElementStrengthExtra
  shenSha?: ShenShaExtra
}

/** 归一化后的请求回显 */
export interface NormalizedInput {
  /** 公历输入时为标准化后的时刻；农历输入时为 null */
  birthTime: string | null
  /** 本次输入是否为农历 */
  birthTimeIsLunar: boolean
  gender: string
  city: string | null
  longitude: number | null
  latitude: number | null
  timezoneOffset: number | null
  calendar: string
  /** 农历输入的原始值回显 */
  lunar: LunarDateInfo | null
  options: Required<CastOptions>
  analyzers: string[] | null
  luckCycleCount: number
  annualLuckSpan: number
}

/** 排盘响应（POST /v1/charts） */
export interface ChartResponse {
  profile: Profile
  calendar: CalendarInfo
  pillars: Record<PillarRole, PillarInfo>
  summary: ChartSummary
  luckStart: LuckStart | null
  luckCycles: LuckCycle[]
  annualLucks: AnnualLuck[]
  extras: ChartExtras
  input: NormalizedInput
  availableAnalyzers: { key: string; label: string }[]
}

/* --------------------------------- 其他接口 -------------------------------- */

export interface CityHit {
  name: string
  region: string
  longitude: number
  latitude: number
  timezoneOffset: number
}

export interface CitySearchResponse {
  keyword: string
  count: number
  items: CityHit[]
}

export interface ApiErrorBody {
  error?: {
    code?: string
    message?: string
    detail?: unknown
    /** 服务端是否声明可重试（两个后端都会给）。用作自动重试的判据 */
    retryable?: boolean
  }
}

/** 历法能力说明（/v1/meta 的 calendar 段） */
export interface CalendarCapability {
  values: string[]
  note: string
  /** 支持的时间写法示例 */
  lunarFormats: string[]
  lunarDateRange: [number, number]
  misc: string
}

export interface MetaResponse {
  version: string
  supportedDateRange: [number, number]
  calendar?: CalendarCapability
  gender: { values: string[]; aliases: string[] }
  birthTimeFormats: string[]
  options: Record<string, string>
  analyzers: { key: string; label: string }[]
}

/** GET /health */
export interface HealthResponse {
  status: string
  version: string
}
