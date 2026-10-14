import SectionLink from './SectionLink'

export default function Footer() {
  return (
    <footer className="footer" id="knowledge">
      <div className="footer-deco">命</div>
      <div className="footer-top">
        <div className="brand-col">
          <div className="footer-logo">
            <div className="seal">命</div>
            <div className="brand-name">八字命理</div>
          </div>
          <p className="footer-tagline">
            一柱知命，八字观乾坤。以传统子平命理为纲，用现代语言解读生辰八字，让古老的东方智慧照进日常生活。
          </p>
        </div>
        <div className="link-cols">
          <div className="link-col">
            <span className="link-col-title">快速导航</span>
            <SectionLink id="intro">命理入门</SectionLink>
            <SectionLink id="steps">排盘流程</SectionLink>
          </div>
          <div className="link-col">
            <span className="link-col-title">命理知识</span>
            <button type="button">天干地支</button>
            <button type="button">五行生克</button>
          </div>
          <div className="link-col">
            <span className="link-col-title">关于我们</span>
            <button type="button">联系我们</button>
            <button type="button">加入社群</button>
          </div>
        </div>
      </div>
      <div className="footer-divider" />
      <div className="footer-bottom">
        <span>2026 八字命理 · 真我能量 版权所有</span>
        <span>本页内容仅供传统文化学习参考，不构成任何决策依据</span>
      </div>
    </footer>
  )
}
