import React from 'react'
import ReactDOM from 'react-dom/client'
import { HashRouter } from 'react-router-dom'
import App from './App'
import './styles/global.css'

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    {/* HashRouter：静态托管 / 本地直接打开产物都能正常跳转，无需服务端 rewrite */}
    <HashRouter>
      <App />
    </HashRouter>
  </React.StrictMode>,
)
