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
 *  3. 本项目要连**两个**后端：排盘（bazi-api）与解读（bazi-jiedu）。
 *     两者是独立部署单元，各自有 http 地址与 cloud 服务名，四组变量见下。
 */
export default defineConfig<'webpack5'>(async (merge, { command: _command, mode: _mode }) => {
  // dev 构建（taro build --watch，即 npm run dev:weapp）与生产构建的默认通道不同：
  //   开发 -> http  直连本机后端，开箱即可联调
  //   生产 -> cloud 直连线上云托管服务
  const isDev = process.env.NODE_ENV === 'development'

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
      // 默认值按构建模式区分：dev -> http（本机联调），build -> cloud（线上云托管）。
      // 想反过来用（例如开发时直连线上），显式带 TARO_APP_TRANSPORT=cloud|http 覆盖。
      'process.env.TARO_APP_TRANSPORT': JSON.stringify(
        process.env.TARO_APP_TRANSPORT || (isDev ? 'http' : 'cloud'),
      ),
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
      // 解读服务（bazi-jiedu）——与排盘服务是两个独立部署单元，故需第二套地址/服务名。
      //   http  模式：TARO_APP_JIEDU_BASE    默认本机 8001
      //   cloud 模式：TARO_APP_JIEDU_SERVICE 默认云托管服务名 bazi-jiedu
      // 注意 TARO_APP_JIEDU_BASE 与 TARO_APP_API_BASE 不是同一个东西，别互相覆盖。
      'process.env.TARO_APP_JIEDU_BASE': JSON.stringify(
        process.env.TARO_APP_JIEDU_BASE || 'http://127.0.0.1:8001',
      ),
      'process.env.TARO_APP_JIEDU_SERVICE': JSON.stringify(
        process.env.TARO_APP_JIEDU_SERVICE || 'bazi-jiedu',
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
