import path from 'node:path'
import { defineConfig } from '@tarojs/cli'
import devConfig from './dev'
import prodConfig from './prod'

/**
 * Taro 编译配置。
 *
 * 设计要点：
 *  1. designWidth = 750：样式里的 `px` 会被转成小程序的 `rpx`（750 设计稿基准）。
 *  2. API 地址与传输方式通过 defineConstants 注入，
 *     见 src/config/env.ts —— 代码里读 `process.env.TARO_APP_*`。
 *     想换后端地址时，只需在命令前带环境变量，例如：
 *       TARO_APP_TRANSPORT=cloud TARO_APP_CLOUD_ENV=xxx npm run build:weapp
 */
export default defineConfig<'webpack5'>(async (merge, { command: _command, mode: _mode }) => {
  const baseConfig = {
    projectName: 'bazi-miniapp',
    date: '2026-10-09',
    designWidth: 750,
    deviceRatio: {
      640: 2.34 / 2,
      750: 1,
      828: 1.81 / 2,
    },
    sourceRoot: 'src',
    outputRoot: 'dist',
    plugins: [],
    defineConstants: {
      // 传输方式：http = Taro.request 直连后端；cloud = 微信云托管 callContainer
      // 默认 cloud：普通构建即连线上云托管服务；本机联调时加 TARO_APP_TRANSPORT=http 覆盖
      'process.env.TARO_APP_TRANSPORT': JSON.stringify(process.env.TARO_APP_TRANSPORT || 'cloud'),
      // 后端地址（TRANSPORT=http 时生效）。默认指向本机排盘服务。
      'process.env.TARO_APP_API_BASE': JSON.stringify(
        process.env.TARO_APP_API_BASE || 'http://127.0.0.1:8000',
      ),
      // 微信云托管环境 ID 与服务名（TRANSPORT=cloud 时生效）
      'process.env.TARO_APP_CLOUD_ENV': JSON.stringify(
        process.env.TARO_APP_CLOUD_ENV || 'cloud1-d4gz3iv6k75fdd04c',
      ),
      'process.env.TARO_APP_CLOUD_SERVICE': JSON.stringify(
        process.env.TARO_APP_CLOUD_SERVICE || 'bazi-api',
      ),
    },
    copy: {
      // tabBar 图标需要以真实文件出现在产物目录里，故直接拷贝
      patterns: [{ from: 'src/assets/tab', to: 'dist/assets/tab' }],
      options: {},
    },
    framework: 'react',
    compiler: {
      type: 'webpack5',
      prebundle: { enable: false },
    },
    cache: { enable: false },
    sass: {
      // 所有 scss 均可直接使用变量与混合宏而不必重复 @use
      data: '',
    },
    alias: {
      '@': path.resolve(__dirname, '..', 'src'),
    },
    mini: {
      postcss: {
        pxtransform: { enable: true, config: {} },
        url: { enable: true, config: { limit: 1024 } },
        cssModules: { enable: false },
      },
    },
    h5: {
      publicPath: '/',
      staticDirectory: 'static',
      postcss: {
        autoprefixer: { enable: true, config: {} },
        cssModules: { enable: false },
      },
    },
  }

  if (process.env.NODE_ENV === 'development') {
    return merge({}, baseConfig, devConfig)
  }
  return merge({}, baseConfig, prodConfig)
})
