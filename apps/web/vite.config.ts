import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// 后端 API 地址：开发期由 Vite 代理转发，生产期由 apps/web/serve.py 同端口提供
const API_TARGET = process.env.BAZI_PAIPAN_TARGET || 'http://127.0.0.1:8000'

export default defineConfig({
  // 相对路径产物：构建后可直接双击 dist/index.html 离线预览
  base: './',
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      // 统一以 /api 为前缀调用后端，开发与生产行为一致：
      //   开发：Vite 代理到 127.0.0.1:8000，并剥掉 /api 前缀
      //   生产：serve.py 在同一端口同时托管前端与 API，同样剥掉 /api 前缀
      '/api': {
        target: API_TARGET,
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ''),
      },
    },
  },
})
