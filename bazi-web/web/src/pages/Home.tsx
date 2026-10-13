import { Link } from 'react-router-dom'
import Header from '../components/Header'
import Footer from '../components/Footer'
import SectionLink from '../components/SectionLink'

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
  return (
    <>
      <Header ctaLabel="开始排盘" ctaTo="/paipan" />

      {/* 首屏 Hero */}
      <section className="hero" id="intro">
        <div className="hero-inner">
          <div className="hero-copy">
            <span className="hero-badge">传统命理学 · 入门科普</span>
            <h1 className="hero-title">{'四柱八字\n读懂人生节律'}</h1>
            <p className="hero-sub">
              以出生年、月、日、时的天干地支为坐标，解析性格特质、五行平衡与运势起伏，让流传千年的命理智慧，成为认识自己的另一面镜子。
            </p>
            <div className="cta-row">
              <Link to="/paipan" className="btn-pill cta-primary">
                立即排盘
              </Link>
              <SectionLink id="steps" className="btn-pill cta-ghost">
                了解排盘原理
              </SectionLink>
            </div>
            <p className="hero-trust">
              理论源自《渊海子平》《滴天髓》等经典命学著作
            </p>
          </div>

          <div className="chart-card">
            <div className="chart-header">
              <span className="chart-title">四柱排盘示例</span>
              <span className="chart-note">公历 1984-02-06 08 时</span>
            </div>
            <div className="pillars">
              {pillars.map((p) => (
                <div key={p.label} className={p.day ? 'pillar day' : 'pillar'}>
                  <span className="pillar-label">{p.label}</span>
                  <span className="pillar-gan">{p.gan}</span>
                  <span className="pillar-zhi">{p.zhi}</span>
                </div>
              ))}
            </div>
            <div className="chart-divider" />
            <div className="elements">
              {elements.map((e) => (
                <span key={e.name} className={`element-tag ${e.cls}`}>
                  {e.name} · {e.count}
                </span>
              ))}
            </div>
          </div>
        </div>
      </section>

      {/* 排盘流程区 */}
      <section className="steps" id="steps">
        <div className="steps-head">
          <span className="steps-eyebrow">排 盘 流 程</span>
          <h2 className="steps-title">如何看一张命盘</h2>
          <p className="steps-sub">
            从出生时间到命局解读，四个步骤看懂八字的基本框架
          </p>
        </div>
        <div className="step-cards">
          {steps.map((s) => (
            <div key={s.num} className="step-card">
              <span className="step-num">{s.num}</span>
              <h3 className="step-title">{s.title}</h3>
              <p className="step-desc">{s.desc}</p>
            </div>
          ))}
        </div>
      </section>

      <Footer />
    </>
  )
}
