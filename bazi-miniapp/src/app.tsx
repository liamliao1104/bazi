import { PropsWithChildren } from 'react'
import './app.scss'

/**
 * 应用根组件。
 *
 * 全局主题（深墨 + 鎏金）定义在 app.scss 的 `page` 选择器上，
 * 各页面 / 组件直接引用其中的 CSS 变量（--gold、--cream 等）。
 */
export default function App({ children }: PropsWithChildren) {
  return children
}
