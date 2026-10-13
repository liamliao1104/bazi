/**
 * 运行时环境配置。
 *
 * 这里读到的 `process.env.TARO_APP_*` 由构建期注入（见 config/index.ts 的
 * defineConstants），因此改后端地址不需要改代码，只要在命令前带环境变量。
 * 传输通道默认值按构建模式区分（dev -> http，build -> cloud）：
 *
 *   # 开发联调：默认连本机后端
 *   npm run dev:weapp
 *
 *   # 提审/上线：默认走微信云托管
 *   npm run build:weapp
 *
 *   # 需要时显式覆盖默认通道
 *   TARO_APP_TRANSPORT=cloud npm run dev:weapp     # 开发时直连线上云托管
 *   TARO_APP_TRANSPORT=http  npm run build:weapp   # 生产包直连本机后端
 *
 *   # 直连自有 HTTPS 已备案域名
 *   TARO_APP_TRANSPORT=http TARO_APP_API_BASE=https://api.example.com npm run build:weapp
 *
 * 解读服务（bazi-jiedu）是**第二个后端**，地址单列，别和排盘的混用：
 *   TARO_APP_JIEDU_BASE     —— http 模式下解读服务的根地址（默认 http://127.0.0.1:8001）
 *   TARO_APP_JIEDU_SERVICE  —— cloud 模式下解读服务的云托管服务名（默认 bazi-jiedu）
 *
 *   # 例：本机联调时解读服务在别的机器上
 *   TARO_APP_JIEDU_BASE=http://192.168.1.20:8001 npm run dev:weapp
 */

export type Transport = 'http' | 'cloud'

/**
 * 后端服务标识。
 *
 * 本工程要连两个**独立部署**的服务，它们的地址与云托管服务名都不同：
 *   chart —— bazi-api，排盘引擎
 *   jiedu —— bazi-jiedu，解读引擎（消费排盘结果产出报告）
 */
export type BackendService = 'chart' | 'jiedu'

/**
 * 当前传输方式。
 *
 * 实际默认值由 config/index.ts 按构建模式注入（dev 注入 http、build 注入 cloud），
 * 这里兜底到 `cloud` 只在环境变量缺失时才生效。
 */
export const TRANSPORT: Transport = process.env.TARO_APP_TRANSPORT === 'http' ? 'http' : 'cloud'

/** 后端根地址（TRANSPORT = http 时生效）。默认指向本机排盘服务。 */
export const API_BASE: string = process.env.TARO_APP_API_BASE || 'http://127.0.0.1:8000'

/** 微信云托管环境 ID（TRANSPORT = cloud 时必填） */
export const CLOUD_ENV: string = process.env.TARO_APP_CLOUD_ENV || 'cloud1-d4gz3iv6k75fdd04c'

/** 微信云托管服务名（TRANSPORT = cloud 时必填） */
export const CLOUD_SERVICE: string = process.env.TARO_APP_CLOUD_SERVICE || 'bazi-api'

/** 解读服务根地址（TRANSPORT = http 时生效）。默认指向本机解读服务。 */
export const JIEDU_BASE: string = process.env.TARO_APP_JIEDU_BASE || 'http://127.0.0.1:8001'

/**
 * 解读服务的云托管服务名（TRANSPORT = cloud 时生效）。
 *
 * 与 CLOUD_SERVICE 是两个不同的服务，最终体现在 `X-WX-SERVICE` 请求头上——
 * 云托管据此把请求路由到对应容器。写错会 404 到排盘服务上。
 */
export const JIEDU_SERVICE: string = process.env.TARO_APP_JIEDU_SERVICE || 'bazi-jiedu'

/** 开发期调试日志开关 */
export const DEBUG = process.env.NODE_ENV === 'development'
