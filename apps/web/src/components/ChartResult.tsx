/**
 * 结果区各卡片。
 *
 * ⚠️ 两处产品决定，都不是遗漏：
 *
 *   1. 「真太阳时 · 历法」**本页保留展示**，而小程序**刻意不展示**
 *      （2026-10-14 产品决定）。这是**有意的跨端差异**，不是两端没同步 ——
 *      小程序侧的 CalendarCard 与其专属样式已移除，恢复方法见
 *      bazi-miniapp/src/components/ChartResult/index.tsx 头部注释。
 *
 *   2. 「神煞 · 空亡」区块**刻意不渲染**（2026-10-14 产品决定，两端一致）。
 *      接口照常返回 extras.shenSha / extras.kongWang，只是不展示 ——
 *      要恢复就把下面 PillarBoard 末尾那段加回来（样式 .ss-* 在 git 历史里）。
 */

import type { ChartResponse, Element, PillarRole } from '../api/types'
import { ELEMENT_COLOR, ELEMENT_ORDER, elementColorOf } from '../lib/element'
import { buildInterpretation } from '../lib/interpret'

const PILLAR_ORDER: PillarRole[] = ['year', 'month', 'day', 'hour']

interface Props {
  chart: ChartResponse
}

/** 四柱命盘 + 干支明细 */
function PillarBoard({ chart }: Props) {
  const { summary, pillars, calendar } = chart

  return (
    <div className="result-card">
      <div className="result-head">
        <span className="result-title">四柱命盘</span>
        <span className="result-note">
          日主 {summary.dayMaster}
          {summary.dayMasterElement} · 生于 {pillars.month.branch} 月（{calendar.solarTerm}）
        </span>
      </div>

      <div className="pillars-4">
        {/* 占位单元格：与下方明细行的名称列对齐 */}
        <span />
        {PILLAR_ORDER.map((role) => {
          const p = pillars[role]
          const isDay = role === 'day'
          return (
            <div key={role} className={isDay ? 'pillar day' : 'pillar'}>
              <span className={isDay ? 'pillar-label pillar-label-day' : 'pillar-label'}>
                {p.label}
              </span>
              <span className="pillar-ten-god">{p.tenGod}</span>
              <span className="pillar-gan" style={{ color: elementColorOf(p.stemElement) }}>
                {p.stem}
              </span>
              <span className="pillar-zhi" style={{ color: elementColorOf(p.branchElement) }}>
                {p.branch}
              </span>
              <span className="pillar-five">
                {p.stemElement} · {p.branchElement}
              </span>
            </div>
          )
        })}
      </div>

      <div className="chart-divider" />

      <div className="detail-rows">
        <div className="detail-row">
          <span className="detail-name">藏干</span>
          {PILLAR_ORDER.map((role) => (
            <span key={role} className="detail-cell">
              {chart.pillars[role].hiddenStems.map((h) => h.stem).join(' / ')}
            </span>
          ))}
        </div>
        <div className="detail-row">
          <span className="detail-name">副星</span>
          {PILLAR_ORDER.map((role) => (
            <span key={role} className="detail-cell">
              {chart.pillars[role].hiddenStems.map((h) => h.tenGod).join(' / ')}
            </span>
          ))}
        </div>
        <div className="detail-row">
          <span className="detail-name">星运</span>
          {PILLAR_ORDER.map((role) => (
            <span key={role} className="detail-cell">
              {chart.pillars[role].starStage}
            </span>
          ))}
        </div>
        <div className="detail-row">
          <span className="detail-name">自坐</span>
          {PILLAR_ORDER.map((role) => (
            <span key={role} className="detail-cell">
              {chart.pillars[role].selfStage}
            </span>
          ))}
        </div>
        <div className="detail-row">
          <span className="detail-name">纳音</span>
          {PILLAR_ORDER.map((role) => (
            <span key={role} className="detail-cell">
              {chart.pillars[role].naYin ?? '—'}
            </span>
          ))}
        </div>
      </div>
    </div>
  )
}

/** 五行强弱 */
function ElementBars({ chart }: Props) {
  const weights = chart.summary.elementWeights
  const strength = chart.extras.elementStrength

  return (
    <div className="result-card">
      <div className="result-head">
        <span className="result-title">五行强弱</span>
        <span className="result-note">含藏干加权 · 合计 100%</span>
      </div>
      <div className="el-rows">
        {ELEMENT_ORDER.map((name: Element) => {
          const value = weights[name] ?? 0
          return (
            <div key={name} className="el-row">
              <span className="el-label" style={{ color: ELEMENT_COLOR[name] }}>
                {name}
              </span>
              <div className="el-track">
                <div
                  className="el-bar"
                  style={{ width: `${value}%`, background: ELEMENT_COLOR[name] }}
                />
              </div>
              <span className="el-value">{value}%</span>
            </div>
          )
        })}
      </div>
      {strength && (
        <p className="result-text">
          最旺为{strength.strongest}（{weights[strength.strongest as Element] ?? 0}%），最弱为
          {strength.weakest}（{weights[strength.weakest as Element] ?? 0}%）
          {strength.missing.length > 0
            ? `；四柱未见${strength.missing.join('、')}。`
            : '；五行俱全。'}
        </p>
      )}
    </div>
  )
}

/** 真太阳时与历法信息 */
function CalendarCard({ chart }: Props) {
  const { calendar, profile, input } = chart
  const lunar = profile.lunar
  const rows: [string, string][] = [
    ['出生地', `${profile.location.name}（${profile.location.longitude}°E, ${profile.location.latitude}°N）`],
    ['公历', profile.solarDate],
  ]
  if (lunar) {
    rows.push([
      '农历',
      `${lunar.text} · ${lunar.yearGanZhi}年属${lunar.zodiac}${lunar.isLeapMonth ? '（闰月）' : ''}`,
    ])
  }
  rows.push(
    [
      '输入时间',
      input.birthTimeIsLunar && input.lunar
        ? `农历${input.lunar.monthName}${input.lunar.dayName} ${input.lunar.time ?? ''}`.trim()
        : calendar.clockTime,
    ],
    ['真太阳时', calendar.trueSolarTime],
    ['经度修正', `${calendar.longitudeOffsetMinutes} 分钟`],
    ['均时差', `${calendar.equationOfTimeMinutes} 分钟`],
    ['夏令时修正', calendar.dstOffsetHours ? `${calendar.dstOffsetHours} 小时` : '无'],
    ['节令', `${calendar.solarTerm}（交节 ${calendar.jieStartTime}）`],
    ['下一节', calendar.nextJieTime],
  )

  return (
    <div className="result-card">
      <div className="result-head">
        <span className="result-title">真太阳时 · 历法</span>
        <span className="result-note">
          {calendar.useTrueSolarTime ? '已启用真太阳时' : '未启用真太阳时'}
          {calendar.isLateZi ? ' · 晚子时' : ''}
        </span>
      </div>
      <div className="kv-grid">
        {rows.map(([k, v]) => (
          <div key={k} className="kv-item">
            <span className="kv-key">{k}</span>
            <span className="kv-value">{v}</span>
          </div>
        ))}
      </div>
    </div>
  )
}

/** 大运 */
function LuckCycles({ chart }: Props) {
  const { luckStart, luckCycles } = chart
  if (luckCycles.length === 0) return null

  return (
    <div className="result-card">
      <div className="result-head">
        <span className="result-title">大运</span>
        <span className="result-note">{luckStart?.description ?? ''}</span>
      </div>
      <div className="luck-grid">
        {luckCycles.map((c) => (
          <div key={c.index} className="luck-item">
            <span className="luck-ganzhi">{c.ganZhi}</span>
            <span className="luck-ten-god">{c.tenGod}</span>
            <span className="luck-age">
              {c.startAge}—{c.endAge} 岁
            </span>
            <span className="luck-year">
              {c.startYear}—{c.endYear}
            </span>
          </div>
        ))}
      </div>
    </div>
  )
}

/** 流年 */
function AnnualLucks({ chart }: Props) {
  const { annualLucks } = chart
  if (annualLucks.length === 0) return null

  // 年份区间从数据本身算出，不写死 —— 窗口由后端决定（近期流年窗口，
  // 见 bazi-paipan domain/calculators/luck_cycle.py），写死会出现
  // 「注释与数据不一致」这种没人会发现的问题
  const first = annualLucks[0].year
  const last = annualLucks[annualLucks.length - 1].year

  return (
    <div className="result-card">
      <div className="result-head">
        <span className="result-title">流年</span>
        <span className="result-note">
          {first}–{last} 年 · 以立春为界换年
        </span>
      </div>
      <div className="luck-grid">
        {annualLucks.map((a) => (
          <div key={a.year} className="luck-item">
            <span className="luck-year-top">{a.year}</span>
            <span className="luck-ganzhi">{a.ganZhi}</span>
            <span className="luck-ten-god">{a.tenGod}</span>
            <span className="luck-age">虚岁 {a.age}</span>
          </div>
        ))}
      </div>
    </div>
  )
}

/** 命局简评 */
function Interpretation({ chart }: Props) {
  return (
    <div className="result-card interpret-card">
      <div className="result-head">
        <span className="result-title">命局简评</span>
        <span className="result-note">依命盘数据自动归纳</span>
      </div>
      <p className="result-text">{buildInterpretation(chart)}</p>
      <span className="form-note">
        以上为据排盘数据所做的客观归纳，仅供传统文化学习参考，不构成任何决策依据。
      </span>
    </div>
  )
}

/**
 * 结果区：上排两栏 ——
 *   左：四柱命盘、五行强弱
 *   右：真太阳时 · 历法、命局简评
 * 两栏由 grid 自动落位，**同一行的两张卡等高**（高度取较大者并 stretch），
 * 故左右两栏的上下边界严格齐平；其下大运、流年各占一整排。
 */
export default function ChartResult({ chart }: Props) {
  return (
    <div className="result-col">
      {/* 落位顺序即 grid 的自动流顺序：第 1、2 张卡进第一行，第 3、4 张进第二行 */}
      <div className="result-top">
        <PillarBoard chart={chart} />
        <CalendarCard chart={chart} />
        <ElementBars chart={chart} />
        <Interpretation chart={chart} />
      </div>

      <LuckCycles chart={chart} />
      <AnnualLucks chart={chart} />
    </div>
  )
}
