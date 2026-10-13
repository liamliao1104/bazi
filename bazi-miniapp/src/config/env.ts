/**
 * 运行时环境配置。
 *
 * 这里读到的 `process.env.TARO_APP_*` 由构建期注入（见 config/index.ts 的
 * defineConstants），因此改后端地址不需要改代码，只要在命令前带环境变量：
 *
 *   # 默认：微信云托管（免域名免备案）
 *   npm run build:weapp
 *
 *   # 临时切回本机后端联调（需在开发者工具勾选「不校验合法域名」）
 *   TARO_APP_TRANSPORT=http npm run build:weapp
 *
 *   # 直连自有 HTTPS 已备案域名
 *   TARO_APP_TRANSPORT=http TARO_APP_API_BASE=https://api.example.com npm run build:weapp
 */

export type Transport = 'http' | 'cloud'

/** 当前传输方式，默认走微信云托管 */
export const TRANSPORT: Transport = process.env.TARO_APP_TRANSPORT === 'http' ? 'http' : 'cloud'

/** 后端根地址（TRANSPORT = http 时生效）。默认指向本机排盘服务。 */
export const API_BASE: string = process.env.TARO_APP_API_BASE || 'http://127.0.0.1:8000'

/** 微信云托管环境 ID（TRANSPORT = cloud 时必填） */
export const CLOUD_ENV: string = process.env.TARO_APP_CLOUD_ENV || 'cloud1-d4gz3iv6k75fdd04c'

/** 微信云托管服务名（TRANSPORT = cloud 时必填） */
export const CLOUD_SERVICE: string = process.env.TARO_APP_CLOUD_SERVICE || 'bazi-api'

/** 开发期调试日志开关 */
export const DEBUG = process.env.NODE_ENV === 'development'
