/**
 * 排盘页 —— 对应 web 版 pages/Paipan.tsx：
 * 出生信息表单（上）→ 排盘结果（下），提交后滚动到结果区。
 * 表单交互在 components/BirthForm，结果展示在 components/ChartResult。
 */

import { useEffect, useRef, useState } from 'react'
import { Text, View } from '@tarojs/components'
import Taro from '@tarojs/taro'
import { ApiError, checkHealth, fetchChart } from '../../api/client'
import type { ChartResponse } from '../../api/types'
import BirthForm, { type BirthFormSubmit } from '../../components/BirthForm'
import ChartResult from '../../components/ChartResult'
import AppFooter from '../../components/AppFooter'
import { putChart } from '../../lib/readingSession'
import './index.scss'

const PLACEHOLDER_PILLARS = ['年柱', '月柱', '日柱', '时柱']

export default function Paipan() {
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [chart, setChart] = useState<ChartResponse | null>(null)
  const [name, setName] = useState('')
  const [backend, setBackend] = useState<{ ok: boolean; version: string } | null>(null)

  // 首次成功排盘后需要把结果区滚进视野，用标记避免首屏就滚动
  const hasResultRef = useRef(false)

  // 启动时探活：后端没起来时给出明确提示，而不是让用户对着按钮干等
  useEffect(() => {
    checkHealth()
      .then((res) => setBackend({ ok: res.status === 'ok', version: res.version }))
      .catch(() => setBackend({ ok: false, version: '' }))
  }, [])

  const handleSubmit = async ({ payload, name: nick }: BirthFormSubmit) => {
    setError(null)
    setName(nick)
    setLoading(true)
    try {
      const data = await fetchChart(payload)
      setChart(data)
      setBackend((prev) => ({ ok: true, version: prev?.version ?? '' }))
      if (hasResultRef.current) {
        Taro.pageScrollTo({ selector: '#result', duration: 300 }).catch(() => {})
      }
      hasResultRef.current = true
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

  /**
   * 带命盘去解读页。
   *
   * 命盘 JSON 体积太大，不能走页面参数（会被长度限制截断），
   * 因此写入模块级缓存由解读页读取，见 lib/readingSession.ts。
   */
  const handleReading = () => {
    if (!chart) return
    putChart(chart, name)
    Taro.navigateTo({ url: '/pages/reading/index' }).catch(() => {
      Taro.showToast({ title: '打开解读页失败，请重试', icon: 'none' })
    })
  }

  return (
    <View className='page paipan'>
      {/* 标题区 */}
      <View className='paipan-hero'>
        <Text className='paipan-eyebrow'>排 盘 · 起 局</Text>
        <Text className='paipan-title'>生辰排盘</Text>
        <Text className='paipan-sub'>
          填写出生信息，由排盘引擎换算真太阳时并定盘，生成四柱、五行强弱、十神神煞与大运流年。
        </Text>
      </View>

      {/* 表单 */}
      <View className='pad'>
        <BirthForm loading={loading} error={error} backend={backend} onSubmit={handleSubmit} />
      </View>

      {/* 结果区 */}
      <View className='pad result-root' id='result'>
        {chart ? (
          <>
            <View className='result-banner'>
              <Text className='result-banner-name'>{name || '本命'}</Text>
              <Text className='result-banner-sub'>
                {chart.summary.eightCharacters} · {chart.profile.genderLabel}命 ·{' '}
                {chart.profile.location.name}
                {chart.profile.lunar ? ` · ${chart.profile.lunar.text}` : ''}
              </Text>
            </View>

            {/* 解读入口：排盘完成后才出现，命盘已就绪才能解读 */}
            <View className='card reading-entry'>
              <View className='card-head'>
                <Text className='card-subtitle'>命理解读</Text>
                <Text className='card-note'>约需 1～2 分钟</Text>
              </View>
              <Text className='result-text'>
                依据这张命盘逐条给出「断语 + 理由」，每条都能回溯到命盘事实。
              </Text>
              <View
                className='btn-pill btn-primary btn-block'
                hoverClass='btn-hover'
                onClick={handleReading}
              >
                <Text>生成解读报告</Text>
              </View>
            </View>

            <ChartResult chart={chart} />
          </>
        ) : (
          <View className='card result-placeholder'>
            <Text className='card-title'>命盘将在此生成</Text>
            <Text className='result-text'>
              填写上方出生信息后点击「开始排盘」，将展示四柱命盘、命局简评、五行强弱、真太阳时换算、大运流年与神煞空亡。
            </Text>
            <View className='placeholder-pillars'>
              {PLACEHOLDER_PILLARS.map((label) => (
                <View key={label} className='placeholder-pillar'>
                  <Text className='placeholder-label'>{label}</Text>
                  <Text className='placeholder-gan'>—</Text>
                  <Text className='placeholder-zhi'>—</Text>
                </View>
              ))}
            </View>
          </View>
        )}
      </View>

      <AppFooter />
    </View>
  )
}
