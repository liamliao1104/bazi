import { useEffect, useRef, useState } from 'react'
import { Routes, Route } from 'react-router-dom'
import Home from './pages/Home'
import Paipan from './pages/Paipan'

const DESIGN_WIDTH = 1440

/** 等比缩放舞台：保留 1440px 原始画布，按窗口宽度等比缩放 */
function ScaleStage({ children }: { children: React.ReactNode }) {
  const stageRef = useRef<HTMLDivElement>(null)
  const wrapRef = useRef<HTMLDivElement>(null)
  const [scale, setScale] = useState(1)

  useEffect(() => {
    const rescale = () => {
      const next = window.innerWidth / DESIGN_WIDTH
      setScale(next)
    }
    rescale()
    window.addEventListener('resize', rescale)
    return () => window.removeEventListener('resize', rescale)
  }, [])

  useEffect(() => {
    const wrap = wrapRef.current
    const stage = stageRef.current
    if (!wrap || !stage) return

    // 舞台按 scale 缩放，但它的**布局高度**不受 transform 影响，
    // 因此外层容器要按 布局高度 × scale 撑开，否则页面整体高度不对。
    // 排盘后结果区高度会大幅增长，所以必须持续监听舞台尺寸变化，
    // 只在窗口 resize 时同步一次会导致页脚被压住、滚动范围错误。
    const sync = () => {
      wrap.style.height = stage.offsetHeight * scale + 'px'
    }
    sync()

    const observer = new ResizeObserver(sync)
    observer.observe(stage)
    return () => observer.disconnect()
  }, [scale])

  return (
    <div id="stage-wrap" ref={wrapRef}>
      <div
        id="stage"
        ref={stageRef}
        style={{ width: DESIGN_WIDTH, transform: `scale(${scale})` }}
      >
        {children}
      </div>
    </div>
  )
}

export default function App() {
  return (
    <ScaleStage>
      <Routes>
        <Route path="/" element={<Home />} />
        <Route path="/paipan" element={<Paipan />} />
      </Routes>
    </ScaleStage>
  )
}
