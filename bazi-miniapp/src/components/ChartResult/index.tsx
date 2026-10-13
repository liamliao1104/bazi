/**
 * 排盘结果区 —— 与 web 版 components/ChartResult.tsx 结构一致：
 *   四柱命盘（含神煞·空亡）/ 五行强弱 / 真太阳时·历法 / 命局简评 / 大运 / 流年
 * 仅把桌面双栏改为移动端单列卡片流；大运、流年改为横向滚动。
 */

import { ScrollView, Text, View } from '@tarojs/components'
import type { ChartResponse, Element, PillarRole } from '../../api/types'
import { ELEMENT_COLOR, ELEMENT_ORDER, elementColorOf } from '../../lib/element'
import { buildInterpretation } from '../../lib/interpret'
import './index.scss'

const PILLAR_ORDER: PillarRole[] = ['year', 'month', 'day', 'hour']

interface Props {
  chart: ChartResponse
}

/** 四柱命盘 + 干支明细 + 神煞空亡（神煞紧接纳音之后，同处一张卡） */
function PillarBoard({ chart }: Props) {
  const { summary, pillars, calendar } = chart
  const shenSha = chart.extras.shenSha
  const kongWang = chart.extras.kongWang

  return (
    <View className='card'>
      <View className='card-head'>
        <Text className='card-title'>四柱命盘</Text>
        <Text className='card-note'>
          日主 {summary.dayMaster}
          {summary.dayMasterElement} · 生于 {pillars.month.branch} 月（{calendar.solarTerm}）
        </Text>
      </View>

      <View className='pillars-4'>
        {/* 与下方明细行的名称列对齐的占位 */}
        <View className='detail-name detail-name-blank' />
        {PILLAR_ORDER.map((role) => {
          const p = pillars[role]
          const isDay = role === 'day'
          return (
            <View key={role} className={isDay ? 'pillar pillar-day' : 'pillar'}>
              <Text className={isDay ? 'pillar-label pillar-label-day' : 'pillar-label'}>
                {p.label}
              </Text>
              <Text className='pillar-ten-god'>{p.tenGod}</Text>
              <Text className='pillar-gan' style={{ color: elementColorOf(p.stemElement) }}>
                {p.stem}
              </Text>
              <Text className='pillar-zhi' style={{ color: elementColorOf(p.branchElement) }}>
                {p.branch}
              </Text>
              <Text className='pillar-five'>
                {p.stemElement} · {p.branchElement}
              </Text>
            </View>
          )
        })}
      </View>

      <View className='divider' />

      <View className='detail-rows'>
        <View className='detail-row'>
          <Text className='detail-name'>藏干</Text>
          {PILLAR_ORDER.map((role) => (
            <Text key={role} className='detail-cell'>
              {chart.pillars[role].hiddenStems.map((h) => h.stem).join('/')}
            </Text>
          ))}
        </View>
        <View className='detail-row'>
          <Text className='detail-name'>副星</Text>
          {PILLAR_ORDER.map((role) => (
            <Text key={role} className='detail-cell'>
              {chart.pillars[role].hiddenStems.map((h) => h.tenGod).join('/')}
            </Text>
          ))}
        </View>
        <View className='detail-row'>
          <Text className='detail-name'>星运</Text>
          {PILLAR_ORDER.map((role) => (
            <Text key={role} className='detail-cell'>
              {chart.pillars[role].starStage}
            </Text>
          ))}
        </View>
        <View className='detail-row'>
          <Text className='detail-name'>自坐</Text>
          {PILLAR_ORDER.map((role) => (
            <Text key={role} className='detail-cell'>
              {chart.pillars[role].selfStage}
            </Text>
          ))}
        </View>
        <View className='detail-row'>
          <Text className='detail-name'>纳音</Text>
          {PILLAR_ORDER.map((role) => (
            <Text key={role} className='detail-cell'>
              {chart.pillars[role].naYin ?? '—'}
            </Text>
          ))}
        </View>
      </View>

      <View className='divider' />

      {/* 神煞 · 空亡：并入四柱命盘，紧接纳音之后 */}
      <View className='card-head'>
        <Text className='card-subtitle'>神煞 · 空亡</Text>
        <Text className='card-note'>共命中 {shenSha?.totalCount ?? 0} 处</Text>
      </View>

      {kongWang && (
        <Text className='result-text'>
          {kongWang.day.description}；{kongWang.year.description}。
        </Text>
      )}

      {shenSha && shenSha.items.length > 0 ? (
        <View className='ss-list'>
          {shenSha.items.map((item) => (
            <View key={item.name} className='ss-row'>
              <View className='ss-row-head'>
                <Text className='ss-name'>{item.name}</Text>
                <Text className='ss-cat'>{item.category}</Text>
              </View>
              <Text className='ss-hits'>
                {item.hits
                  .map((h) => `${h.position}${h.symbol ? `（${h.symbol}）` : ''}`)
                  .join('、')}
              </Text>
            </View>
          ))}
        </View>
      ) : (
        <Text className='result-text'>四柱未见规则内的神煞。</Text>
      )}
    </View>
  )
}

/** 五行强弱 */
function ElementBars({ chart }: Props) {
  const weights = chart.summary.elementWeights
  const strength = chart.extras.elementStrength

  return (
    <View className='card'>
      <View className='card-head'>
        <Text className='card-title'>五行强弱</Text>
        <Text className='card-note'>含藏干加权 · 合计 100%</Text>
      </View>
      <View className='el-rows'>
        {ELEMENT_ORDER.map((name: Element) => {
          const value = weights[name] ?? 0
          return (
            <View key={name} className='el-row'>
              <Text className='el-label' style={{ color: ELEMENT_COLOR[name] }}>
                {name}
              </Text>
              <View className='el-track'>
                <View className='el-bar' style={{ width: `${value}%`, background: ELEMENT_COLOR[name] }} />
              </View>
              <Text className='el-value'>{value}%</Text>
            </View>
          )
        })}
      </View>
      {strength && (
        <Text className='result-text'>
          最旺为{strength.strongest}（{weights[strength.strongest as Element] ?? 0}%），最弱为
          {strength.weakest}（{weights[strength.weakest as Element] ?? 0}%）
          {strength.missing.length > 0
            ? `；四柱未见${strength.missing.join('、')}。`
            : '；五行俱全。'}
        </Text>
      )}
    </View>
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
    <View className='card'>
      <View className='card-head'>
        <Text className='card-title'>真太阳时 · 历法</Text>
        <Text className='card-note'>
          {calendar.useTrueSolarTime ? '已启用真太阳时' : '未启用真太阳时'}
          {calendar.isLateZi ? ' · 晚子时' : ''}
        </Text>
      </View>
      <View className='kv-list'>
        {rows.map(([k, v]) => (
          <View key={k} className='kv-item'>
            <Text className='kv-key'>{k}</Text>
            <Text className='kv-value'>{v}</Text>
          </View>
        ))}
      </View>
    </View>
  )
}

/** 大运（横向滑动） */
function LuckCycles({ chart }: Props) {
  const { luckStart, luckCycles } = chart
  if (luckCycles.length === 0) return null

  return (
    <View className='card'>
      <View className='card-head'>
        <Text className='card-title'>大运</Text>
        <Text className='card-note'>{luckStart?.description ?? ''}</Text>
      </View>
      <ScrollView scrollX enhanced showScrollbar={false} className='luck-scroll'>
        <View className='luck-track'>
          {luckCycles.map((c) => (
            <View key={c.index} className='luck-item'>
              <Text className='luck-ganzhi'>{c.ganZhi}</Text>
              <Text className='luck-ten-god'>{c.tenGod}</Text>
              <Text className='luck-age'>
                {c.startAge}—{c.endAge} 岁
              </Text>
              <Text className='luck-year'>
                {c.startYear}—{c.endYear}
              </Text>
            </View>
          ))}
        </View>
      </ScrollView>
    </View>
  )
}

/** 流年（横向滑动） */
function AnnualLucks({ chart }: Props) {
  const { annualLucks } = chart
  if (annualLucks.length === 0) return null

  // 年份区间从数据本身算出，不写死 —— 窗口由后端决定（近期流年窗口，
  // 见 bazi-api domain/calculators/luck_cycle.py），写死会出现
  // 「注释与数据不一致」这种没人会发现的问题
  const first = annualLucks[0].year
  const last = annualLucks[annualLucks.length - 1].year

  return (
    <View className='card'>
      <View className='card-head'>
        <Text className='card-title'>流年</Text>
        <Text className='card-note'>
          {first}–{last} 年 · 以立春为界换年
        </Text>
      </View>
      <ScrollView scrollX enhanced showScrollbar={false} className='luck-scroll'>
        <View className='luck-track'>
          {annualLucks.map((a) => (
            <View key={a.year} className='luck-item'>
              <Text className='luck-year-top'>{a.year}</Text>
              <Text className='luck-ganzhi'>{a.ganZhi}</Text>
              <Text className='luck-ten-god'>{a.tenGod}</Text>
              <Text className='luck-age'>虚岁 {a.age}</Text>
            </View>
          ))}
        </View>
      </ScrollView>
    </View>
  )
}

/** 命局简评 */
function Interpretation({ chart }: Props) {
  return (
    <View className='card'>
      <View className='card-head'>
        <Text className='card-title'>命局简评</Text>
        <Text className='card-note'>依命盘数据自动归纳</Text>
      </View>
      <Text className='result-text'>{buildInterpretation(chart)}</Text>
      <Text className='t-note'>
        以上为据排盘数据所做的客观归纳，仅供传统文化学习参考，不构成任何决策依据。
      </Text>
    </View>
  )
}

/** 结果区：单列卡片流（四柱 → 真太阳时 → 五行 → 简评 → 大运 → 流年） */
export default function ChartResult({ chart }: Props) {
  return (
    <View className='result-col'>
      <PillarBoard chart={chart} />
      <CalendarCard chart={chart} />
      <ElementBars chart={chart} />
      <Interpretation chart={chart} />
      <LuckCycles chart={chart} />
      <AnnualLucks chart={chart} />
    </View>
  )
}
