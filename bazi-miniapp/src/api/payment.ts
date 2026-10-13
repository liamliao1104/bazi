/**
 * 支付能力（预留模块）
 * ============================================================================
 * 本次交付**不接入真实支付**，只把调用链路口子留好：
 * 页面侧只需要调用 `purchasePlan(planId)`，后续接入时填充下面的 createOrder /
 * queryOrder 实现即可，页面代码无需再改。
 *
 * 接入微信支付的前置条件（属运营动作，非代码动作）：
 *   1. 小程序主体为企业，并完成微信认证（300 元/年）
 *   2. 申请微信支付商户号，与小程序 AppID 绑定
 *   3. 服务端持有商户私钥 / APIv3 密钥，负责下单与签名（**签名绝不能放前端**）
 *
 * 约定的后端契约（需在 bazi-api 侧实现，路径沿用现有 /v1 前缀）：
 *   POST /v1/pay/orders            创建订单
 *        入参 { planId, openid? }，出参 OrderInfo（含 prepay 支付参数）
 *   GET  /v1/pay/orders/:orderId   查询订单状态（支付后轮询确认）
 *   POST /v1/pay/notify            微信支付结果回调（服务端验签 + 更新订单）
 *
 * 前端流程：
 *   createOrder() → Taro.requestPayment(order.prepay) → queryOrder() 确认 → 刷新权益
 * ============================================================================
 */

import Taro from '@tarojs/taro'
import { ApiError } from './client'

/** 总开关：接入商户号前保持 false，页面据此展示「即将上线」而非报错 */
export const PAY_ENABLED = false

export type OrderStatus = 'created' | 'paying' | 'paid' | 'closed' | 'refunded'

/** 支付套餐（接入后改为由后端下发，这里先内置占位） */
export interface PayPlan {
  id: string
  title: string
  /** 金额，单位：分。避免浮点误差，前后端统一用「分」 */
  amountFen: number
  description?: string
}

/** 小程序端展示用的套餐列表（占位） */
export const PLACEHOLDER_PLANS: PayPlan[] = [
  {
    id: 'report_full',
    title: '完整命书',
    amountFen: 1990,
    description: '解锁大运流年细批与流年提示',
  },
  {
    id: 'vip_month',
    title: '月度会员',
    amountFen: 990,
    description: '不限次排盘与历史记录留存',
  },
]

/** 调起 wx.requestPayment 所需的支付参数（由后端统一下单后返回） */
export interface WxPayParams {
  timeStamp: string
  nonceStr: string
  /** 形如 prepay_id=xxx */
  package: string
  signType: 'RSA' | 'MD5' | 'HMAC-SHA256'
  paySign: string
}

export interface CreateOrderRequest {
  planId: string
  /** 需要把订单绑定到用户时可传（登录后可得） */
  openid?: string
  /** 透传业务参数，后端原样带回 */
  extra?: Record<string, unknown>
}

export interface OrderInfo {
  orderId: string
  planId: string
  amountFen: number
  status: OrderStatus
  createdAt: string
  paidAt?: string | null
  /** 创建订单时后端一并返回，避免二次请求 */
  prepay?: WxPayParams
}

/** 元 → 分，展示用 */
export function fenToYuan(amountFen: number): string {
  return (amountFen / 100).toFixed(2)
}

/* --------------------------------- 接口层 --------------------------------- */

/**
 * 创建订单。
 * 接入时替换为：`return request<OrderInfo>('/v1/pay/orders', { method: 'POST', body: req })`
 */
export async function createOrder(req: CreateOrderRequest): Promise<OrderInfo> {
  throw new ApiError('支付功能尚未开通', 'PAY_NOT_ENABLED', 0, req)
}

/**
 * 查询订单状态。
 * 接入时替换为：`return request<OrderInfo>(`/v1/pay/orders/${orderId}`)`
 */
export async function queryOrder(orderId: string): Promise<OrderInfo> {
  throw new ApiError('支付功能尚未开通', 'PAY_NOT_ENABLED', 0, orderId)
}

/** 调起微信支付收银台 */
export async function requestPayment(order: OrderInfo): Promise<void> {
  if (!order.prepay) {
    throw new ApiError('订单缺少支付参数', 'PAY_PARAMS_MISSING', 0, order.orderId)
  }
  await Taro.requestPayment({
    timeStamp: order.prepay.timeStamp,
    nonceStr: order.prepay.nonceStr,
    package: order.prepay.package,
    signType: order.prepay.signType,
    paySign: order.prepay.paySign,
  })
}

/**
 * 一步完成「下单 → 调起支付 → 确认订单」。
 * 这是页面层唯一需要调用的方法。
 */
export async function purchasePlan(planId: string): Promise<OrderInfo> {
  if (!PAY_ENABLED) {
    throw new ApiError('支付功能即将上线，敬请期待', 'PAY_NOT_ENABLED', 0, planId)
  }
  const order = await createOrder({ planId })
  await requestPayment(order)
  return queryOrder(order.orderId)
}
