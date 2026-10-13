import { Link } from 'react-router-dom'
import SectionLink from './SectionLink'

interface HeaderProps {
  /** 右上角按钮文字 */
  ctaLabel: string
  /** 右上角按钮跳转目标 */
  ctaTo: string
  /** 是否为描边样式（次按钮） */
  ghost?: boolean
}

export default function Header({ ctaLabel, ctaTo, ghost = false }: HeaderProps) {
  return (
    <header className="header">
      <Link to="/" className="logo-group" style={{ textDecoration: 'none' }}>
        <div className="seal">命</div>
        <div className="brand-name">八字命理</div>
      </Link>
      <nav className="nav-links">
        <SectionLink id="intro">命理入门</SectionLink>
        <SectionLink id="steps">排盘流程</SectionLink>
        <SectionLink id="knowledge">命理知识</SectionLink>
      </nav>
      <Link
        to={ctaTo}
        className={ghost ? 'btn-pill cta-ghost btn-sm' : 'btn-pill header-cta'}
      >
        {ctaLabel}
      </Link>
    </header>
  )
}
