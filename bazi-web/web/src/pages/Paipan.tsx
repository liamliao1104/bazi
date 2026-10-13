import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import Header from '../components/Header'
import Footer from '../components/Footer'
import ChartResult from '../components/ChartResult'
import {
  ApiError,
  checkHealth,
  fetchChart,
  fetchLunarMonths,
  lunarToSolar,
  searchCities,
  solarToLunar,
} from '../api/client'
import type {
  CastRequest,
  ChartResponse,
  CityHit,
  LunarConvertResponse,
  LunarMonthsResponse,
} from '../api/types'

type Gender = 'male' | 'female'
type CalendarKind = 'solar' | 'lunar'

const GENDER_LABEL: Record<Gender, string> = { male: '男', female: '女' }

/** 历法引擎的适用区间，对应后端 /v1/meta 的 supportedDateRange */
const LUNAR_YEAR_MIN = 1900
const LUNAR_YEAR_MAX = 2100

const LUNAR_YEARS = Array.from(
  { length: LUNAR_YEAR_MAX - LUNAR_YEAR_MIN + 1 },
  (_, i) => LUNAR_YEAR_MIN + i,
)

const DAY_TENS = ['初', '十', '廿', '三']
const DAY_UNITS = ['十', '一', '二', '三', '四', '五', '六', '七', '八', '九']

/** 农历日的汉字写法（初一…初十、十一…十九、二十、廿一…廿九、三十） */
function lunarDayLabel(day: number): string {
  if (day === 10) return '初十'
  if (day === 20) return '二十'
  if (day === 30) return '三十'
  return DAY_TENS[Math.floor(day / 10)] + DAY_UNITS[day % 10]
}

/** 农历月的唯一键：闰月与本月月序相同，需另加标记区分 */
function monthKeyOf(month: number, isLeap: boolean): string {
  return `${month}${isLeap ? 'L' : ''}`
}

export default function Paipan() {
  // ------------------------------------------------------------ 表单状态 --
  const [name, setName] = useState('')
  const [gender, setGender] = useState<Gender>('male')
  const [calendar, setCalendar] = useState<CalendarKind>('solar')
  const [time, setTime] = useState('14:30')
  const [place, setPlace] = useState('')

  // 公历输入（两种历法各自独立保存，切换时互不干扰）
  const [date, setDate] = useState('1990-05-20')

  // 农历输入：默认与公历默认值指向同一天（1990-05-20 = 农历四月廿六）
  const [lunarYear, setLunarYear] = useState(1990)
  const [lunarMonthKey, setLunarMonthKey] = useState('4')
  const [lunarDay, setLunarDay] = useState(26)

  // ------------------------------------------------ 农历月份表（异步加载） --
  const [lunarTable, setLunarTable] = useState<LunarMonthsResponse | null>(null)
  const [lunarTableLoading, setLunarTableLoading] = useState(false)
  const [lunarTableError, setLunarTableError] = useState<string | null>(null)
  // 所选农历日期换算出的公历日期，用于即时回显
  const [lunarEcho, setLunarEcho] = useState<LunarConvertResponse | null>(null)

  // -------------------------------------------------------- 出生地联想 --
  const [suggestions, setSuggestions] = useState<CityHit[]>([])
  const [cityOpen, setCityOpen] = useState(false)
  const [cityLoading, setCityLoading] = useState(false)

  // ---------------------------------------------------------- 请求状态 --
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [chart, setChart] = useState<ChartResponse | null>(null)
  const [backend, setBackend] = useState<{ ok: boolean; version: string } | null>(null)

  const resultRef = useRef<HTMLDivElement>(null)

  // ------------------------------------------------------ 农历派生状态 --
  const lunarMonths = lunarTable?.months ?? []
  const selectedMonth = useMemo(
    () => lunarMonths.find((m) => monthKeyOf(m.month, m.isLeap) === lunarMonthKey) ?? null,
    [lunarMonths, lunarMonthKey],
  )
  const selectedMonthNo = selectedMonth?.month ?? 0
  const selectedMonthLeap = selectedMonth?.isLeap ?? false
  /** 当前农历月的天数；月份表未就绪时按最长月给足 30 天，避免误裁 */
  const lunarDayCount = selectedMonth?.days ?? 30

  // 启动时探活：后端没起来时给出明确提示，而不是让用户对着按钮干等
  useEffect(() => {
    const controller = new AbortController()
    checkHealth(controller.signal)
      .then((res) => setBackend({ ok: res.status === 'ok', version: res.version }))
      .catch((err) => {
        if (err instanceof DOMException && err.name === 'AbortError') return
        setBackend({ ok: false, version: '' })
      })
    return () => controller.abort()
  }, [])

  // 出生地输入防抖联想（250ms），并随输入变化取消上一次请求
  useEffect(() => {
    const keyword = place.trim()
    if (!keyword) {
      setSuggestions([])
      setCityLoading(false)
      return
    }
    const controller = new AbortController()
    setCityLoading(true)
    const timer = window.setTimeout(() => {
      searchCities(keyword, controller.signal)
        .then((res) => setSuggestions(res.items))
        .catch((err) => {
          if (err instanceof DOMException && err.name === 'AbortError') return
          setSuggestions([])
        })
        .finally(() => {
          if (!controller.signal.aborted) setCityLoading(false)
        })
    }, 250)

    return () => {
      controller.abort()
      window.clearTimeout(timer)
    }
  }, [place])

  // 按农历年拉取月份表：月长有大小月、且可能插入闰月，
  // 无法在前端推算，必须由历法引擎给出（GET /v1/lunar/months）。
  useEffect(() => {
    if (calendar !== 'lunar') return
    const controller = new AbortController()
    setLunarTableLoading(true)
    setLunarTableError(null)

    fetchLunarMonths(lunarYear, controller.signal)
      .then((res) => {
        setLunarTable(res)
        // 换年后原先选中的月可能不存在（例如上一年有闰月），回落到正月
        setLunarMonthKey((prev) =>
          res.months.some((m) => monthKeyOf(m.month, m.isLeap) === prev)
            ? prev
            : monthKeyOf(res.months[0].month, res.months[0].isLeap),
        )
      })
      .catch((err) => {
        if (err instanceof DOMException && err.name === 'AbortError') return
        setLunarTable(null)
        setLunarTableError(
          err instanceof ApiError ? err.message : '农历月份表加载失败，请稍后重试。',
        )
      })
      .finally(() => {
        if (!controller.signal.aborted) setLunarTableLoading(false)
      })

    return () => controller.abort()
  }, [calendar, lunarYear])

  // 小月只有 29 天，换月后把日号收进合法范围
  useEffect(() => {
    if (calendar !== 'lunar') return
    setLunarDay((prev) => Math.min(prev, lunarDayCount))
  }, [calendar, lunarDayCount])

  // 所选农历日期 → 公历，做即时回显，省去用户自行换算
  useEffect(() => {
    if (calendar !== 'lunar' || selectedMonthNo === 0) {
      setLunarEcho(null)
      return
    }
    const controller = new AbortController()
    const timer = window.setTimeout(() => {
      lunarToSolar(
        { year: lunarYear, month: selectedMonthNo, day: lunarDay, leap: selectedMonthLeap },
        controller.signal,
      )
        .then((res) => {
          if (!controller.signal.aborted) setLunarEcho(res)
        })
        .catch(() => {
          if (!controller.signal.aborted) setLunarEcho(null)
        })
    }, 150)

    return () => {
      controller.abort()
      window.clearTimeout(timer)
    }
  }, [calendar, lunarYear, lunarDay, selectedMonthNo, selectedMonthLeap])

  const pickCity = useCallback((city: CityHit) => {
    setPlace(city.name)
    setCityOpen(false)
  }, [])

  // ------------------------------------------------------- 历法切换 --
  // 从公历切到农历时，把已选的公历日期换算成农历并预选，
  // 免得用户为了同一天再填一遍（农历日期难以手算）。
  const chooseLunar = useCallback(() => {
    setCalendar('lunar')
    setError(null)
    if (!date) return
    solarToLunar(date)
      .then((res) => {
        setLunarYear(res.lunar.year)
        setLunarMonthKey(monthKeyOf(res.lunar.month, res.lunar.isLeapMonth))
        setLunarDay(res.lunar.day)
      })
      .catch(() => {
        // 换算失败就沿用当前选择，不打断用户操作
      })
  }, [date])

  const chooseSolar = useCallback(() => {
    setCalendar('solar')
    setError(null)
  }, [])

  // ------------------------------------------------------------ 提交排盘 --
  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault()
    setError(null)

    if (!time) {
      setError('请填写出生时辰。')
      return
    }
    if (!place.trim()) {
      setError('请填写出生地（排盘依赖出生地经度换算真太阳时）。')
      return
    }

    // 流年窗口不必再显式传：排盘后端默认取「近期流年窗口」（当前年前后共 6 个）。
    // 窗口常量只在后端定义一处（bazi-api domain/calculators/luck_cycle.py），
    // 前端不再各存一份 ＝ 不会再有「漏改一处、流年章节静默变空」。

    let payload: CastRequest
    if (calendar === 'lunar') {
      if (!selectedMonth) {
        setError(
          lunarTableLoading
            ? '农历月份表加载中，请稍候再试。'
            : '农历月份表不可用，请稍后重试或改用公历输入。',
        )
        return
      }
      const [hour, minute] = time.split(':').map((v) => Number(v) || 0)
      // 拆分字段写法：闰月是独立维度，不能塞进日期字符串
      payload = {
        calendar: 'lunar',
        lunarYear,
        lunarMonth: selectedMonth.month,
        lunarDay,
        lunarLeapMonth: selectedMonth.isLeap,
        hour,
        minute,
        gender: GENDER_LABEL[gender],
        city: place.trim(),
      }
    } else {
      if (!date) {
        setError('请填写完整的出生日期与出生时辰。')
        return
      }
      payload = {
        calendar: 'solar',
        birthTime: `${date} ${time}`,
        gender: GENDER_LABEL[gender],
        city: place.trim(),
      }
    }

    setLoading(true)
    try {
      const data = await fetchChart(payload)
      setChart(data)
      setBackend((prev) => ({ ok: true, version: prev?.version ?? '' }))
      window.setTimeout(
        () => resultRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }),
        60,
      )
    } catch (err) {
      setChart(null)
      if (err instanceof ApiError) {
        setError(err.message)
        if (err.code === 'NETWORK_ERROR') setBackend({ ok: false, version: '' })
      } else {
        setError('排盘失败，请稍后重试。')
      }
    } finally {
      setLoading(false)
    }
  }

  return (
    <>
      <Header ctaLabel="返回首页" ctaTo="/" ghost />

      {/* 排盘页标题区 */}
      <section className="paipan-hero">
        <span className="paipan-eyebrow">排 盘 · 起 局</span>
        <h1 className="paipan-title">生辰排盘</h1>
        <p className="paipan-sub">
          填写出生信息，由排盘引擎换算真太阳时并定盘，生成四柱、五行强弱、十神神煞与大运流年。
        </p>
      </section>

      {/* 排盘主体区 */}
      <section className="paipan-main">
        <form className="form-card" onSubmit={handleSubmit}>
          <div className="form-title-row">
            <span className="form-title">出生信息</span>
            <span className="form-req">时辰与出生地影响最大</span>
          </div>

          {/* 上下结构下表单横向铺开，字段按 6 栅格排布：上排三项、下排两项 */}
          <div className="form-grid">
            <div className="field col-2">
              <label className="field-label" htmlFor="pp-name">
                姓名
              </label>
              <input
                id="pp-name"
                className="field-input"
                placeholder="请输入姓名（选填，仅用于展示）"
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            </div>

            <div className="field col-2">
              <span className="field-label">性别</span>
              <div className="seg-group">
                <button
                  type="button"
                  className={gender === 'male' ? 'seg-item active' : 'seg-item'}
                  onClick={() => setGender('male')}
                >
                  男
                </button>
                <button
                  type="button"
                  className={gender === 'female' ? 'seg-item active' : 'seg-item'}
                  onClick={() => setGender('female')}
                >
                  女
                </button>
              </div>
            </div>

            <div className="field col-2">
              <label className="field-label" htmlFor="pp-place">
                出生地
              </label>
              <div className="city-field">
                <input
                  id="pp-place"
                  className="field-input"
                  placeholder="输入城市名，如：杭州"
                  autoComplete="off"
                  value={place}
                  onChange={(e) => setPlace(e.target.value)}
                  onFocus={() => setCityOpen(true)}
                  onBlur={() => window.setTimeout(() => setCityOpen(false), 150)}
                />
                {cityOpen && (suggestions.length > 0 || cityLoading) && (
                  <div className="city-dropdown">
                    {suggestions.map((city) => (
                      <button
                        key={`${city.name}-${city.region}`}
                        type="button"
                        className="city-option"
                        onMouseDown={(e) => {
                          e.preventDefault()
                          pickCity(city)
                        }}
                      >
                        <span className="city-option-name">{city.name}</span>
                        <span className="city-option-region">{city.region}</span>
                        <span className="city-option-coord">{city.longitude.toFixed(2)}°E</span>
                      </button>
                    ))}
                    {suggestions.length === 0 && cityLoading && (
                      <span className="city-empty">查询中…</span>
                    )}
                  </div>
                )}
              </div>
              <span className="field-hint">
                经度每差 1° 真太阳时约差 4 分钟，请尽量填写精确出生地
              </span>
            </div>

            <div className="field col-3">
              <div className="field-label-row">
                <label className="field-label" htmlFor="pp-date">
                  出生日期
                </label>
                <div className="cal-toggle">
                  <button
                    type="button"
                    className={calendar === 'solar' ? 'cal-item active' : 'cal-item'}
                    onClick={chooseSolar}
                  >
                    公历
                  </button>
                  <button
                    type="button"
                    className={calendar === 'lunar' ? 'cal-item active' : 'cal-item'}
                    onClick={chooseLunar}
                  >
                    农历
                  </button>
                </div>
              </div>

              {calendar === 'solar' ? (
                <input
                  id="pp-date"
                  className="field-input"
                  type="date"
                  min="1900-01-01"
                  max="2100-12-31"
                  value={date}
                  onChange={(e) => setDate(e.target.value)}
                />
              ) : (
                <>
                  <div className="lunar-picker">
                    <select
                      id="pp-date"
                      className="field-input"
                      aria-label="农历年份"
                      value={lunarYear}
                      onChange={(e) => setLunarYear(Number(e.target.value))}
                    >
                      {LUNAR_YEARS.map((y) => (
                        <option key={y} value={y}>
                          {y} 年
                        </option>
                      ))}
                    </select>
                    <select
                      className="field-input"
                      aria-label="农历月份"
                      value={lunarMonthKey}
                      disabled={lunarTableLoading || lunarMonths.length === 0}
                      onChange={(e) => setLunarMonthKey(e.target.value)}
                    >
                      {lunarMonths.length === 0 && (
                        <option value={lunarMonthKey}>
                          {lunarTableError ? '不可用' : '加载中…'}
                        </option>
                      )}
                      {lunarMonths.map((m) => (
                        <option key={monthKeyOf(m.month, m.isLeap)} value={monthKeyOf(m.month, m.isLeap)}>
                          {m.name}（{m.days} 天）
                        </option>
                      ))}
                    </select>
                    <select
                      className="field-input"
                      aria-label="农历日期"
                      value={lunarDay}
                      onChange={(e) => setLunarDay(Number(e.target.value))}
                    >
                      {Array.from({ length: lunarDayCount }, (_, i) => i + 1).map((d) => (
                        <option key={d} value={d}>
                          {lunarDayLabel(d)}
                        </option>
                      ))}
                    </select>
                  </div>

                  {lunarTableError ? (
                    <span className="field-warn">{lunarTableError}</span>
                  ) : (
                    <span className="field-hint">
                      {lunarTable
                        ? `农历${lunarTable.yearGanZhi}${lunarTable.zodiac}年 · 正月初一为 ${lunarTable.newYearDate}` +
                          (lunarTable.leapMonth
                            ? ` · 本年${lunarTable.months.find((m) => m.isLeap)?.name ?? ''}`
                            : '')
                        : '正在读取农历月份表…'}
                    </span>
                  )}
                </>
              )}

              {calendar === 'lunar' && lunarEcho && (
                <span className="field-info">
                  对应公历 {lunarEcho.solarDate}
                  {lunarEcho.weekday ? `（星期${lunarEcho.weekday}）` : ''}
                  {' · '}
                  {lunarEcho.lunar.text}
                </span>
              )}
            </div>

            <div className="field col-3">
              <label className="field-label" htmlFor="pp-time">
                出生时辰
              </label>
              <input
                id="pp-time"
                className="field-input"
                type="time"
                value={time}
                onChange={(e) => setTime(e.target.value)}
              />
              <span className="field-hint">不确定可先填写大概时间，时辰对命盘影响较大</span>
            </div>
          </div>

          {error && <div className="form-error">{error}</div>}

          <div className="form-actions">
            <button type="submit" className="btn-pill submit-btn" disabled={loading}>
              {loading ? '排盘中…' : '开始排盘'}
            </button>
            <span className="form-note">
              排盘数据仅用于本次计算，不作留存
              {backend &&
                (backend.ok ? (
                  <span className="backend-status online">
                    · 排盘引擎已连接{backend.version ? ` v${backend.version}` : ''}
                  </span>
                ) : (
                  <span className="backend-status offline">· 排盘引擎未连接</span>
                ))}
            </span>
          </div>
        </form>

        <div className="result-col-root" ref={resultRef}>
          {chart ? (
            <>
              <div className="result-banner">
                <span className="result-banner-name">{name.trim() || '本命'}</span>
                <span className="result-banner-sub">
                  {chart.summary.eightCharacters} · {chart.profile.genderLabel}命 ·{' '}
                  {chart.profile.location.name}
                  {chart.profile.lunar ? ` · ${chart.profile.lunar.text}` : ''}
                </span>
              </div>
              <ChartResult chart={chart} />
            </>
          ) : (
            <div className="result-card result-placeholder">
              <span className="result-title">命盘将在此生成</span>
              <p className="result-text">
                填写左侧出生信息后点击「开始排盘」，将展示四柱命盘、命局简评、五行强弱、
                真太阳时换算、大运流年与神煞空亡。
              </p>
              <div className="pillars">
                {['年柱', '月柱', '日柱', '时柱'].map((label) => (
                  <div key={label} className="pillar placeholder">
                    <span className="pillar-label">{label}</span>
                    <span className="pillar-gan">—</span>
                    <span className="pillar-zhi">—</span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </section>

      <Footer />
    </>
  )
}
