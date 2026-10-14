import { PropsWithChildren } from 'react'
import { useLaunch } from '@tarojs/taro'
import { warmupBackends } from './lib/warmup'
import './app.scss'

/**
 * 应用根组件。
 *
 * 全局主题（深墨 + 鎏金）定义在 app.scss 的 `page` 选择器上，
 * 各页面 / 组件直接引用其中的 CSS 变量（--gold、--cream 等）。
 *
 * `useLaunch` 里做**后端预唤醒**：两个后端都按需启动（`minNum: 0`），
 * 借用户从启动到填完生辰这段时间把实例叫醒，避免第一次调用卡在冷启动上。
 * 冷启动才触发，正是后端可能也冷的时候 —— 理由见 src/lib/warmup.ts。
 */
export default function App({ children }: PropsWithChildren) {
  useLaunch(() => {
    warmupBackends()
  })

  return children
}
