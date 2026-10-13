/**
 * 首页 —— 对应 web 版 pages/Home.tsx：
 * Hero（品牌主张 + 示例命盘卡）→ 排盘流程科普 → 页脚。
 */

import { Text, View } from '@tarojs/components'
import Taro from '@tarojs/taro'
import AppFooter from '../../components/AppFooter'
import './index.scss'

const steps = [
  {
    num: '壹',
    title: '排定四柱',
    desc: '将出生年、月、日、时换算为干支纪法，得到四组干支，共八个字，即「生辰八字」。',
  },
  {
    num: '贰',
    title: '找出日主',
    desc: '出生日的天干称为「日主」，代表命主自身，是整张命盘分析的出发点。',
  },
  {
    num: '叁',
    title: '权衡五行',
    desc: '统计金木水火土在命局中的分布与强弱，找出过旺或缺失的部分，确定喜用之神。',
  },
  {
    num: '肆',
    title: '推演大运',
    desc: '结合大运与流年干支，观察五行气势的消长变化，判断人生的起伏节点。',
  },
]

const pillars = [
  { label: '年柱', gan: '甲', zhi: '辰' },
  { label: '月柱', gan: '丙', zhi: '寅' },
  { label: '日柱', gan: '戊', zhi: '午', day: true },
  { label: '时柱', gan: '壬', zhi: '戌' },
]

const elements = [
  { name: '金', count: 1, cls: 'el-metal' },
  { name: '木', count: 2, cls: 'el-wood' },
  { name: '水', count: 1, cls: 'el-water' },
  { name: '火', count: 3, cls: 'el-fire' },
  { name: '土', count: 2, cls: 'el-earth' },
]

export default function Home() {
  const goPaipan = () => {
    Taro.switchTab({ url: '/pages/paipan/index' })
  }

  const scrollToSteps = () => {
    Taro.pageScrollTo({ selector: '#steps', duration: 300 }).catch(() => {})
  }

  return (
    <View className='page home'>
      {/* 首屏 Hero */}
      <View className='hero'>
        <Text className='hero-badge'>传统命理学 · 入门科普</Text>
        <Text className='hero-title'>{'四柱八字\n读懂人生节律'}</Text>
        <Text className='hero-sub'>
          以出生年、月、日、时的天干地支为坐标，解析性格特质、五行平衡与运势起伏，让流传千年的命理智慧，成为认识自己的另一面镜子。
        </Text>
        <View className='hero-cta-row'>
          <View className='btn-pill hero-cta-primary' hoverClass='btn-hover' onClick={goPaipan}>
            <Text>立即排盘</Text>
          </View>
          <View className='btn-pill hero-cta-ghost' hoverClass='btn-hover' onClick={scrollToSteps}>
            <Text>了解排盘原理</Text>
          </View>
        </View>
        <Text className='hero-trust'>理论源自《渊海子平》《滴天髓》等经典命学著作</Text>
      </View>

      {/* 四柱示例卡 */}
      <View className='pad home-sample'>
        <View className='card sample-card'>
          <View className='card-head'>
            <Text className='card-title'>四柱排盘示例</Text>
            <Text className='card-note'>公历 1984-02-06 08 时</Text>
          </View>
          <View className='sample-pillars'>
            {pillars.map((p) => (
              <View key={p.label} className={p.day ? 'sample-pillar sample-pillar-day' : 'sample-pillar'}>
                <Text className={p.day ? 'sample-label sample-label-day' : 'sample-label'}>
                  {p.label}
                </Text>
                <Text className='sample-gan'>{p.gan}</Text>
                <Text className='sample-zhi'>{p.zhi}</Text>
              </View>
            ))}
          </View>
          <View className='divider' />
          <View className='sample-elements'>
            {elements.map((e) => (
              <Text key={e.name} className={`sample-element ${e.cls}`}>
                {e.name} · {e.count}
              </Text>
            ))}
          </View>
        </View>
      </View>

      {/* 排盘流程区 */}
      <View className='steps' id='steps'>
        <View className='steps-head'>
          <Text className='steps-eyebrow'>排 盘 流 程</Text>
          <Text className='steps-title'>如何看一张命盘</Text>
          <Text className='steps-sub'>从出生时间到命局解读，四个步骤看懂八字的基本框架</Text>
        </View>
        <View className='step-cards'>
          {steps.map((s) => (
            <View key={s.num} className='step-card'>
              <Text className='step-num'>{s.num}</Text>
              <Text className='step-title'>{s.title}</Text>
              <Text className='step-desc'>{s.desc}</Text>
            </View>
          ))}
        </View>
      </View>

      <AppFooter />
    </View>
  )
}
