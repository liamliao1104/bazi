/**
 * 自测桩：用 Node 的 http 实现 `Taro.request` 的最小行为。
 *
 * 为什么不能直接继承真实 Taro：真实实现依赖小程序运行时，Node 里跑不起来。
 * 但**行为必须照实模拟**，否则测出来的"通过"没有意义。这里的关键一条是：
 *
 *     4xx / 5xx 也必须 resolve，而不是 reject。
 *
 * 这正是 `wx.request` 的行为，也是「明明被限流了却当成成功」这类 bug 的来源。
 * 如果桩把它 reject 掉，被测代码里"先看 statusCode 再决定"的分支就永远不会
 * 被走到，测出来的绿灯是假的。
 *
 * 只需要 request 一个能力 —— 其余方法（storage/toast 等）给空实现即可，
 * 因为解读链路只用到 request。
 */

import http from 'node:http'

interface ReqOpt {
  url: string
  method?: string
  data?: unknown
  header?: Record<string, string>
  timeout?: number
}

function nodeRequest(o: ReqOpt): Promise<unknown> {
  return new Promise((resolve, reject) => {
    const u = new URL(o.url)
    const body = o.data === undefined ? null : JSON.stringify(o.data)
    const headers: Record<string, string> = { ...(o.header || {}) }
    if (body) headers['content-length'] = String(Buffer.byteLength(body))

    const req = http.request(
      {
        hostname: u.hostname,
        port: u.port,
        path: u.pathname + u.search,
        method: o.method || 'GET',
        headers,
        timeout: o.timeout || 15000,
      },
      (res) => {
        const chunks: Buffer[] = []
        res.on('data', (c: Buffer) => chunks.push(c))
        res.on('end', () => {
          const text = Buffer.concat(chunks).toString('utf8')
          let data: unknown = null
          if (text) {
            try {
              data = JSON.parse(text)
            } catch {
              data = text
            }
          }
          // 刻意对 4xx/5xx 也 resolve —— 与 wx.request 一致，见文件头说明。
          resolve({ statusCode: res.statusCode, data, header: res.headers })
        })
      },
    )
    req.on('timeout', () => req.destroy(new Error('request timeout')))
    req.on('error', reject)
    if (body) req.write(body)
    req.end()
  })
}

const Taro = {
  request: nodeRequest,
  getStorageSync: () => null,
  setStorageSync: () => {},
  showToast: () => {},
  showLoading: () => {},
  hideLoading: () => {},
  navigateTo: async () => {},
}

export default Taro
