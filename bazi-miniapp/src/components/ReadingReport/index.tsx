/**
 * 解读报告展示 —— 结构化渲染，不解析 HTML。
 *
 * 为什么自己画而不导 HTML：报告本来就是结构化数据
 * （`sections[].verdicts[].{verdict, because, counter}` 就是为版面设计的），
 * 而小程序不能渲染 HTML（`rich-text` 只支持极受限子集，
 * 报告里的 `details` / `dl` 会全丢）。markdown 导出只适合"复制到别处"。
 *
 * 三条不可省略的渲染规则（都来自后端文档，漏掉会出错或误导用户）：
 *   1. **`counter`（反证）是可选字段**，缺省为空字符串。缺失不代表出错 ——
 *      判空即可，绝不能显示"数据缺失"。
 *   2. **`status !== 'ok'` 的章节要如实标注**。少一节和"这节没写"
 *      对读者的含义完全不同，静默跳过是最糟的处理。
 *   3. **免责声明必须渲染**。`report.disclaimer.text` 是合规四件套之一，
 *      不是可选文案。
 *
 * 另外：`evidence`（占响应体积约 60%）**不渲染** —— 它是给校验链路与机器
 * 消费方用的，版面里只讲道理，不列技术数据。
 */

import { useState } from 'react'
import { Text, View } from '@tarojs/components'
import type {
  JieduReport,
  JieduSection,
  JieduSectionStatus,
  JieduTerm,
} from '../../api/jiedu-types'
import './index.scss'

interface Props {
  report: JieduReport
  /** 报告标题，通常带用户姓名，如「张三 · 命理解读」 */
  title?: string
}

const SECTION_NOTE: Record<Exclude<JieduSectionStatus, 'ok'>, string> = {
  partial: '本节部分内容未能生成（其余内容可用）',
  unavailable: '本节未能生成',
}

/** 章节不是 ok 时的如实标注。未知状态也要有个说法，不能渲染出空白 */
function sectionNote(status: JieduSectionStatus): string {
  return SECTION_NOTE[status as 'partial' | 'unavailable'] ?? '本节内容有异常，请谨慎参考'
}

/** ISO 时间串 → 「2026-10-13 15:06」，避免小程序里 Date 解析的兼容问题 */
function formatTime(iso?: string): string {
  if (!iso) return ''
  return iso.replace('T', ' ').slice(0, 16)
}

/** 报告头：八字 / 日主 / 旺衰 / 生成时间 */
function ReportHead({ report, title, generatedAt }: Props & { generatedAt?: string }) {
  const s = report.chartSummary
  const meta = report.meta
  const missing = meta?.missingFacts ?? []

  return (
    <View className='card reading-head'>
      <View className='card-head'>
        <Text className='card-title'>{title || '命理解读'}</Text>
        {generatedAt ? <Text className='card-note'>{formatTime(generatedAt)}</Text> : null}
      </View>

      {s ? (
        <View className='reading-head-facts'>
          {s.eightCharacters ? (
            <Text className='reading-head-ganzhi'>{s.eightCharacters}</Text>
          ) : null}
          <Text className='reading-head-line'>
            日主 {s.dayMaster}
            {s.dayMasterElement}
            {s.dayMasterStrength?.level ? ` · ${s.dayMasterStrength.level}` : ''}
            {s.genderLabel ? ` · ${s.genderLabel}命` : ''}
          </Text>
        </View>
      ) : null}

      {/* 数据不足时如实说明，而不是让读者以为"这一节写得含糊是正常的" */}
      {missing.length > 0 ? (
        <Text className='reading-missing'>
          以下维度因数据不足未能推断：{missing.join('、')}
        </Text>
      ) : null}
    </View>
  )
}

/** 术语表（可折叠：默认收起，避免长报告里术语块抢走正文注意力） */
function TermList({ terms }: { terms: JieduTerm[] }) {
  const [open, setOpen] = useState(false)
  if (terms.length === 0) return null

  return (
    <View className='reading-terms'>
      <View
        className='reading-terms-head'
        hoverClass='reading-terms-head-hover'
        onClick={() => setOpen((v) => !v)}
      >
        <Text className='reading-terms-title'>术语说明（{terms.length}）</Text>
        <Text className='reading-terms-toggle'>{open ? '收起' : '展开'}</Text>
      </View>
      {open ? (
        <View className='reading-terms-body'>
          {terms.map((t) => (
            <View key={t.term} className='reading-term'>
              <Text className='reading-term-name'>{t.term}</Text>
              <Text className='reading-term-explain'>{t.explain}</Text>
            </View>
          ))}
        </View>
      ) : null}
    </View>
  )
}

/** 单个章节：总断 → 逐条断语（理由 / 反证）→ 收尾 → 术语 */
function SectionCard({ section }: { section: JieduSection }) {
  const verdicts = section.verdicts ?? []
  const degraded = section.status !== 'ok'
  // 章节级 warnings 是字符串数组（与任务级 warnings 结构不同，别混用）
  const warnings = section.warnings ?? []

  return (
    <View className='card reading-section'>
      <View className='card-head'>
        <Text className='card-subtitle'>{section.title}</Text>
        <Text className='card-note'>{section.order}</Text>
      </View>

      {degraded ? <Text className='reading-section-flag'>{sectionNote(section.status)}</Text> : null}

      {section.summary ? <Text className='reading-summary'>{section.summary}</Text> : null}

      {verdicts.length > 0 ? (
        <View className='reading-verdicts'>
          {verdicts.map((v) => (
            <View key={v.index} className='reading-verdict'>
              <View className='reading-verdict-head'>
                <Text className='reading-verdict-index'>{v.index}</Text>
                <Text className='reading-verdict-text'>{v.verdict}</Text>
              </View>
              {v.because ? <Text className='reading-because'>{v.because}</Text> : null}
              {/* 反证可选：缺失 ≠ 出错，判空即可，不提示"数据缺失" */}
              {v.counter ? (
                <View className='reading-counter'>
                  <Text className='reading-counter-label'>反证</Text>
                  <Text className='reading-counter-text'>{v.counter}</Text>
                </View>
              ) : null}
            </View>
          ))}
        </View>
      ) : null}

      {section.conclusion ? (
        <View className='reading-conclusion'>
          <Text className='reading-conclusion-label'>收尾</Text>
          <Text className='reading-conclusion-text'>{section.conclusion}</Text>
        </View>
      ) : null}

      {warnings.length > 0 ? (
        <View className='reading-warnings'>
          {warnings.map((w) => (
            <Text key={w} className='reading-warning-item'>
              {w}
            </Text>
          ))}
        </View>
      ) : null}

      <TermList terms={section.terms ?? []} />
    </View>
  )
}

export default function ReadingReport({ report, title }: Props) {
  const sections = report.sections ?? []
  const disclaimer = report.disclaimer

  return (
    <View className='result-col'>
      <ReportHead report={report} title={title} generatedAt={report.generatedAt} />

      {sections.map((sec) => (
        <SectionCard key={sec.key} section={sec} />
      ))}

      {/* 免责声明：必渲染，不是可选项 */}
      {disclaimer?.text ? (
        <View className='card reading-disclaimer'>
          <Text className='card-subtitle'>免责声明</Text>
          <Text className='reading-disclaimer-text'>{disclaimer.text}</Text>
          {disclaimer.generatedBy?.model ? (
            <Text className='reading-disclaimer-note'>
              生成模型：{disclaimer.generatedBy.provider ?? ''} {disclaimer.generatedBy.model}
            </Text>
          ) : null}
        </View>
      ) : null}
    </View>
  )
}
