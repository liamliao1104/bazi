/**
 * 命局简评 —— 由命盘数据自动归纳的提示性文字。
 *
 * 说明：后端只负责「排盘 + 客观分析」（四柱、五行力量、十神、神煞、大运），
 * 不做主观断语。这里的简评把这些**客观指标**串成一段便于阅读的归纳，
 * 不引入任何额外命理判断，因此措辞保持克制，仅供传统文化学习参考。
 *
 * 与 web 版 lib/interpret.ts 逐行一致。
 */

import type { ChartResponse } from '../api/types'
import { ELEMENT_ORDER } from './element'

function topEntry(record: Record<string, number>): [string, number] | null {
  const entries = Object.entries(record).filter(([, v]) => v > 0)
  if (entries.length === 0) return null
  return entries.reduce((best, cur) => (cur[1] > best[1] ? cur : best))
}

export function buildInterpretation(chart: ChartResponse): string {
  const { summary, calendar, pillars, luckStart, luckCycles, extras } = chart
  const sentences: string[] = []

  // 1. 日主与月令
  const monthBranch = pillars.month.branch
  sentences.push(
    `日主${summary.dayMaster}${summary.dayMasterElement}，生于${monthBranch}月（${calendar.solarTerm}节令内）。`,
  )

  // 2. 五行格局
  const strength = extras.elementStrength
  if (strength) {
    const w = strength.weights
    const strongest = strength.strongest
    const weakest = strength.weakest
    let text = ''
    if (strongest && weakest) {
      text = `命局五行以${strongest}最旺（${w[strongest]}%），${weakest}最弱（${w[weakest]}%）。`
    }
    if (strength.missing.length > 0) {
      text += `四柱中未见${strength.missing.join('、')}，`
      text += strength.missing.includes(summary.dayMasterElement)
        ? '日主本身为无根之象，宜多留意根基与外部支持。'
        : '相关领域的力量需向他柱或岁运中借取。'
    } else {
      text += '五行俱全，气机相对流通。'
    }
    sentences.push(text)
  }

  // 3. 十神主导
  const tenGods = extras.tenGods
  if (tenGods) {
    const topStem = topEntry(tenGods.stemCounts)
    const topHidden = topEntry(tenGods.hiddenCounts)
    if (topStem || topHidden) {
      const parts: string[] = []
      if (topStem) parts.push(`三柱天干以${topStem[0]}为多（${topStem[1]}）`)
      if (topHidden) parts.push(`地支藏干以${topHidden[0]}为多（${topHidden[1]}）`)
      sentences.push(`${parts.join('，')}。`)
    }
  }

  // 4. 神煞提示
  const shenSha = extras.shenSha
  if (shenSha && shenSha.items.length > 0) {
    const names = shenSha.items.slice(0, 5).map((i) => i.name)
    sentences.push(
      `命局见${names.join('、')}${shenSha.items.length > names.length ? '等' : ''}神煞，具体取用需结合格局喜忌综合判断。`,
    )
  }

  // 5. 大运走向
  if (luckStart) {
    const first = luckCycles[0]
    const tail = first
      ? `首步大运${first.ganZhi}（${first.tenGod}），行${first.startAge}—${first.endAge}虚岁。`
      : ''
    sentences.push(
      `大运${luckStart.directionLabel}，出生后${luckStart.years}年${luckStart.months}个月起运（约${luckStart.startAgeReal}周岁，${luckStart.startYear}年）。${tail}`,
    )
  }

  // 6. 五行数据一览（保证至少有一句实质内容）
  if (sentences.length === 1) {
    const dist = ELEMENT_ORDER.map((e) => `${e}${summary.elementWeights[e] ?? 0}%`).join('、')
    sentences.push(`五行力量分布：${dist}。`)
  }

  return sentences.join('')
}
