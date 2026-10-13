import { useLocation, useNavigate } from 'react-router-dom'
import type { ReactNode } from 'react'

interface SectionLinkProps {
  /** 目标区块的 DOM id（位于首页内） */
  id: string
  className?: string
  children: ReactNode
}

/**
 * 平滑滚动到首页指定区块的链接。
 *
 * 注意：本项目使用 HashRouter，`href="#intro"` 会被当成路由路径 /intro 而匹配不到路由（白屏），
 * 因此这里统一用 button + scrollIntoView 实现页内锚点。
 * 若当前不在首页，先跳回首页再滚动。
 */
export default function SectionLink({ id, className, children }: SectionLinkProps) {
  const navigate = useNavigate()
  const location = useLocation()

  const scrollTo = () => {
    document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }

  const handleClick = () => {
    if (location.pathname === '/') {
      scrollTo()
      return
    }
    navigate('/')
    window.setTimeout(scrollTo, 120)
  }

  return (
    <button type="button" className={className} onClick={handleClick}>
      {children}
    </button>
  )
}
