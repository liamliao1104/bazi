/**
 * 出生信息表单 —— 与 web 版 pages/Paipan.tsx 的表单部分逻辑一致：
 *   姓名 / 性别 / 出生地（防抖联想）/ 出生日期（公历·农历可切换）/ 出生时辰
 *
 * 小程序侧的适配：
 *   - 原生 <input type=date/time> 换成 <Picker>（小程序没有原生日期控件）
 *   - 农历三段 <select> 换成三个 <Picker mode="selector">
 *   - 城市联想由悬浮下拉改为内联列表（避免原生组件层级与遮挡问题）
 *   - fetch 无 AbortController，用自增请求序号丢弃过期响应
 */

import { useEffect, useMemo, useRef, useState } from 'react'
import { Input, Picker, Text, View } from '@tarojs/components'
import {
  ApiError,
  fetchLunarMonths,
  lunarToSolar,
  searchCities,
  solarToLunar,
} from '../../api/client'
import type {
  CastRequest,
  CityHit,
  LunarConvertResponse,
  LunarMonthsResponse,
} from '../../api/types'
import './index.scss'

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
const LUNAR_YEAR_LABELS = LUNAR_YEARS.map((y) => `${y} 年`)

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

export interface BirthFormSubmit {
  payload: CastRequest
  name: string
}

/**
 * 原生 input 的样式补丁（走 props 内联，优先级最高）：
 *  1. 小程序的原生 input 不继承父级 color，必须显式给色值；
 *  2. 部分基础库对原生组件上的 CSS 变量解析不稳定，故这里用字面色值兜底；
 *  3. placeholderClass 在个别基础库上不生效，同时用 placeholderStyle 兜底。
 */
const INPUT_STYLE = { color: '#f0e7d5', fontSize: '26rpx' }
const PLACEHOLDER_STYLE = 'color:#6e6450'

interface Props {
  loading: boolean
  /** 页面级错误（API 报错等），与表单校验错误合并展示 */
  error: string | null
  backend: { ok: boolean; version: string } | null
  onSubmit: (submit: BirthFormSubmit) => void
}

export default function BirthForm({ loading, error, backend, onSubmit }: Props) {
  // ------------------------------------------------------------ 表单状态 --
  const [name, setName] = useState('')
  const [gender, setGender] = useState<Gender>('male')
  const [calendar, setCalendar] = useState<CalendarKind>('solar')
  const [time, setTime] = useState('14:30')
  const [place, setPlace] = useState('')

  // 公历输入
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
  const [cityLoading, setCityLoading] = useState(false)

  // 本地表单校验错误
  const [formError, setFormError] = useState<string | null>(null)

  // 请求序号：丢弃过期响应（替代 web 版的 AbortController）
  const cityReqRef = useRef(0)
  const lunarReqRef = useRef(0)
  const echoReqRef = useRef(0)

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

  const lunarMonthLabels = useMemo(
    () => lunarMonths.map((m) => `${m.name}（${m.days} 天）`),
    [lunarMonths],
  )
  const lunarMonthIndex = useMemo(
    () => lunarMonths.findIndex((m) => monthKeyOf(m.month, m.isLeap) === lunarMonthKey),
    [lunarMonths, lunarMonthKey],
  )
  const lunarDayLabels = useMemo(
    () => Array.from({ length: lunarDayCount }, (_, i) => lunarDayLabel(i + 1)),
    [lunarDayCount],
  )

  // 出生地输入防抖联想（250ms），过期响应直接丢弃
  useEffect(() => {
    const keyword = place.trim()
    if (!keyword) {
      setSuggestions([])
      setCityLoading(false)
      return
    }
    setCityLoading(true)
    const timer = setTimeout(() => {
      const reqId = ++cityReqRef.current
      searchCities(keyword)
        .then((res) => {
          if (reqId === cityReqRef.current) setSuggestions(res.items)
        })
        .catch(() => {
          if (reqId === cityReqRef.current) setSuggestions([])
        })
        .finally(() => {
          if (reqId === cityReqRef.current) setCityLoading(false)
        })
    }, 250)

    return () => clearTimeout(timer)
  }, [place])

  // 按农历年拉取月份表：月长有大小月、且可能插入闰月，
  // 无法在前端推算，必须由历法引擎给出（GET /v1/lunar/months）。
  useEffect(() => {
    if (calendar !== 'lunar') return
    const reqId = ++lunarReqRef.current
    setLunarTableLoading(true)
    setLunarTableError(null)

    fetchLunarMonths(lunarYear)
      .then((res) => {
        if (reqId !== lunarReqRef.current) return
        setLunarTable(res)
        // 换年后原先选中的月可能不存在（例如上一年有闰月），回落到正月
        setLunarMonthKey((prev) =>
          res.months.some((m) => monthKeyOf(m.month, m.isLeap) === prev)
            ? prev
            : monthKeyOf(res.months[0].month, res.months[0].isLeap),
        )
      })
      .catch((err) => {
        if (reqId !== lunarReqRef.current) return
        setLunarTable(null)
        setLunarTableError(
          err instanceof ApiError ? err.message : '农历月份表加载失败，请稍后重试。',
        )
      })
      .finally(() => {
        if (reqId === lunarReqRef.current) setLunarTableLoading(false)
      })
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
    const timer = setTimeout(() => {
      const reqId = ++echoReqRef.current
      lunarToSolar({
        year: lunarYear,
        month: selectedMonthNo,
        day: lunarDay,
        leap: selectedMonthLeap,
      })
        .then((res) => {
          if (reqId === echoReqRef.current) setLunarEcho(res)
        })
        .catch(() => {
          if (reqId === echoReqRef.current) setLunarEcho(null)
        })
    }, 150)

    return () => clearTimeout(timer)
  }, [calendar, lunarYear, lunarDay, selectedMonthNo, selectedMonthLeap])

  // ------------------------------------------------------- 历法切换 --
  // 从公历切到农历时，把已选的公历日期换算成农历并预选，
  // 免得用户为了同一天再填一遍（农历日期难以手算）。
  const chooseLunar = () => {
    setCalendar('lunar')
    setFormError(null)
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
  }

  const chooseSolar = () => {
    setCalendar('solar')
    setFormError(null)
  }

  const pickCity = (city: CityHit) => {
    setPlace(city.name)
    setSuggestions([])
  }

  // ------------------------------------------------------------ 提交排盘 --
  const handleSubmit = () => {
    setFormError(null)

    if (!time) {
      setFormError('请填写出生时辰。')
      return
    }
    if (!place.trim()) {
      setFormError('请填写出生地（排盘依赖出生地经度换算真太阳时）。')
      return
    }

    // 流年窗口不必再显式传：排盘后端默认取「近期流年窗口」（当前年前后共 6 个）。
    // 窗口常量只在后端定义一处（bazi-api domain/calculators/luck_cycle.py）。

    let payload: CastRequest
    if (calendar === 'lunar') {
      if (!selectedMonth) {
        setFormError(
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
        setFormError('请填写完整的出生日期与出生时辰。')
        return
      }
      payload = {
        calendar: 'solar',
        birthTime: `${date} ${time}`,
        gender: GENDER_LABEL[gender],
        city: place.trim(),
      }
    }

    setSuggestions([])
    onSubmit({ payload, name: name.trim() })
  }

  const shownError = formError ?? error

  return (
    <View className='form-card card'>
      <View className='card-head'>
        <Text className='card-title'>出生信息</Text>
        <Text className='card-note'>时辰与出生地影响最大</Text>
      </View>

      <View className='field'>
        <Text className='field-label'>姓名</Text>
        <Input
          className='field-input'
          style={INPUT_STYLE}
          placeholder='请输入姓名（选填，仅用于展示）'
          placeholderClass='input-placeholder'
          placeholderStyle={PLACEHOLDER_STYLE}
          value={name}
          onInput={(e) => {
            // 必须 return 新值：小程序表单组件非受控，Taro 的数据 diff 会因
            // 「值与 data 一致」跳过 setData，导致输入内容被旧值回写覆盖。
            const value = e.detail.value
            setName(value)
            return value
          }}
        />
      </View>

      <View className='field'>
        <Text className='field-label'>性别</Text>
        <View className='seg-group'>
          <View
            className={gender === 'male' ? 'seg-item seg-active' : 'seg-item'}
            hoverClass='btn-hover'
            onClick={() => setGender('male')}
          >
            <Text>男</Text>
          </View>
          <View
            className={gender === 'female' ? 'seg-item seg-active' : 'seg-item'}
            hoverClass='btn-hover'
            onClick={() => setGender('female')}
          >
            <Text>女</Text>
          </View>
        </View>
      </View>

      <View className='field'>
        <Text className='field-label'>出生地</Text>
        <Input
          className='field-input'
          style={INPUT_STYLE}
          placeholder='输入城市名，如：杭州'
          placeholderClass='input-placeholder'
          placeholderStyle={PLACEHOLDER_STYLE}
          value={place}
          onInput={(e) => {
            const value = e.detail.value
            setPlace(value)
            return value
          }}
        />
        {(suggestions.length > 0 || (cityLoading && place.trim())) && (
          <View className='city-list'>
            {suggestions.map((city) => (
              <View
                key={`${city.name}-${city.region}`}
                className='city-option'
                hoverClass='city-option-hover'
                onClick={() => pickCity(city)}
              >
                <Text className='city-option-name'>{city.name}</Text>
                <Text className='city-option-region'>{city.region}</Text>
                <Text className='city-option-coord'>{city.longitude.toFixed(2)}°E</Text>
              </View>
            ))}
            {suggestions.length === 0 && cityLoading && (
              <Text className='city-empty'>查询中…</Text>
            )}
          </View>
        )}
        <Text className='field-hint'>
          经度每差 1° 真太阳时约差 4 分钟，请尽量填写精确出生地
        </Text>
      </View>

      <View className='field'>
        <View className='field-label-row'>
          <Text className='field-label'>出生日期</Text>
          <View className='cal-toggle'>
            <Text
              className={calendar === 'solar' ? 'cal-item cal-active' : 'cal-item'}
              onClick={chooseSolar}
            >
              公历
            </Text>
            <Text
              className={calendar === 'lunar' ? 'cal-item cal-active' : 'cal-item'}
              onClick={chooseLunar}
            >
              农历
            </Text>
          </View>
        </View>

        {calendar === 'solar' ? (
          <Picker
            mode='date'
            value={date}
            start='1900-01-01'
            end='2100-12-31'
            onChange={(e) => setDate(String(e.detail.value))}
          >
            <View className='field-input field-picker'>
              <Text className='field-picker-value'>{date || '请选择日期'}</Text>
              <Text className='field-picker-arrow'>▾</Text>
            </View>
          </Picker>
        ) : (
          <>
            <View className='lunar-picker'>
              <Picker
                mode='selector'
                range={LUNAR_YEAR_LABELS}
                value={Math.max(0, LUNAR_YEARS.indexOf(lunarYear))}
                onChange={(e) => setLunarYear(LUNAR_YEARS[Number(e.detail.value)] ?? lunarYear)}
              >
                <View className='field-input field-picker'>
                  <Text className='field-picker-value'>{lunarYear} 年</Text>
                  <Text className='field-picker-arrow'>▾</Text>
                </View>
              </Picker>

              <Picker
                mode='selector'
                range={lunarMonthLabels}
                value={Math.max(0, lunarMonthIndex)}
                disabled={lunarTableLoading || lunarMonths.length === 0}
                onChange={(e) => {
                  const m = lunarMonths[Number(e.detail.value)]
                  if (m) setLunarMonthKey(monthKeyOf(m.month, m.isLeap))
                }}
              >
                <View
                  className={
                    lunarTableLoading || lunarMonths.length === 0
                      ? 'field-input field-picker field-picker-disabled'
                      : 'field-input field-picker'
                  }
                >
                  <Text className='field-picker-value'>
                    {lunarMonths.length === 0 ? (lunarTableError ? '不可用' : '加载中…') : selectedMonth?.name ?? '月份'}
                  </Text>
                  <Text className='field-picker-arrow'>▾</Text>
                </View>
              </Picker>

              <Picker
                mode='selector'
                range={lunarDayLabels}
                value={Math.min(lunarDay, lunarDayCount) - 1}
                onChange={(e) => setLunarDay(Number(e.detail.value) + 1)}
              >
                <View className='field-input field-picker'>
                  <Text className='field-picker-value'>{lunarDayLabel(lunarDay)}</Text>
                  <Text className='field-picker-arrow'>▾</Text>
                </View>
              </Picker>
            </View>

            {lunarTableError ? (
              <Text className='field-warn'>{lunarTableError}</Text>
            ) : (
              <Text className='field-hint'>
                {lunarTable
                  ? `农历${lunarTable.yearGanZhi}${lunarTable.zodiac}年 · 正月初一为 ${lunarTable.newYearDate}` +
                    (lunarTable.leapMonth
                      ? ` · 本年${lunarTable.months.find((m) => m.isLeap)?.name ?? ''}`
                      : '')
                  : '正在读取农历月份表…'}
              </Text>
            )}
          </>
        )}

        {calendar === 'lunar' && lunarEcho && (
          <Text className='field-info'>
            对应公历 {lunarEcho.solarDate}
            {lunarEcho.weekday ? `（星期${lunarEcho.weekday}）` : ''}
            {' · '}
            {lunarEcho.lunar.text}
          </Text>
        )}
      </View>

      <View className='field'>
        <Text className='field-label'>出生时辰</Text>
        <Picker mode='time' value={time} onChange={(e) => setTime(String(e.detail.value))}>
          <View className='field-input field-picker'>
            <Text className='field-picker-value'>{time || '请选择时辰'}</Text>
            <Text className='field-picker-arrow'>▾</Text>
          </View>
        </Picker>
        <Text className='field-hint'>不确定可先填写大概时间，时辰对命盘影响较大</Text>
      </View>

      {shownError && <View className='form-error'><Text>{shownError}</Text></View>}

      <View
        className={loading ? 'btn-pill btn-primary btn-block btn-disabled' : 'btn-pill btn-primary btn-block'}
        hoverClass={loading ? '' : 'btn-hover'}
        onClick={loading ? undefined : handleSubmit}
      >
        <Text>{loading ? '排盘中…' : '开始排盘'}</Text>
      </View>

      <View className='form-foot'>
        <Text className='form-note'>排盘数据仅用于本次计算，不作留存</Text>
        {backend &&
          (backend.ok ? (
            <Text className='backend-status backend-online'>
              · 排盘引擎已连接{backend.version ? ` v${backend.version}` : ''}
            </Text>
          ) : (
            <Text className='backend-status backend-offline'>· 排盘引擎未连接</Text>
          ))}
      </View>
    </View>
  )
}
