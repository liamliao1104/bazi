/**
 * 重拍 bazi-web 的三张 README 截图（docs/screenshot-*.png）。
 *
 * 用途：界面改动后文档截图会过期，跑一遍即可重新生成，无需手工截屏拼图。
 * 前置条件：
 *   1. 根目录 .venv 已初始化（bootstrap.sh）
 *   2. 一体化服务已启动：  cd apps/web && ../../.venv/bin/python serve.py --port 8123
 *   3. 无头 Chrome 已启动（自身沙箱需关闭，加 --no-sandbox --disable-gpu）：
 *      "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless=new \
 *        --no-sandbox --disable-gpu --disable-dev-shm-usage --remote-debugging-port=9223 \
 *        --user-data-dir=/tmp/chrome-bazi --no-first-run --window-size=1280,900 about:blank
 *   4. 先 npm run build（serve.py 托管的是 web/dist 静态产物）
 * 运行：node scripts/screenshot.mjs
 *
 * 输出三张图：
 *   screenshot-paipan.png   整页（公历 1990-05-20 14:30 女 杭州）
 *   screenshot-pillars.png  结果区上半（四柱 + 右栏三卡）
 *   screenshot-lunar.png    农历选择器（2023 闰二月十五 + 公历回显）
 */
const CDP_PORT = 9223
const APP = 'http://127.0.0.1:8123'
const OUT = new URL('../docs/', import.meta.url).pathname

const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

async function connect() {
  const r = await fetch(`http://127.0.0.1:${CDP_PORT}/json/new?${encodeURIComponent(APP + '/paipan')}`, {
    method: 'PUT',
  })
  if (!r.ok) throw new Error('无法新建标签页: ' + (await r.text()))
  const t = await r.json()
  const ws = new WebSocket(t.webSocketDebuggerUrl)
  await new Promise((res, rej) => {
    ws.onopen = res
    ws.onerror = () => rej(new Error('WebSocket 连接失败'))
  })

  let msgId = 0
  const pending = new Map()
  const events = []
  ws.onmessage = (e) => {
    const m = JSON.parse(e.data)
    if (m.id && pending.has(m.id)) {
      const { res, rej } = pending.get(m.id)
      pending.delete(m.id)
      m.error ? rej(new Error(m.error.message)) : res(m.result)
    } else if (m.method) {
      events.push(m)
    }
  }
  const send = (method, params = {}) =>
    new Promise((res, rej) => {
      const i = ++msgId
      pending.set(i, { res, rej })
      ws.send(JSON.stringify({ id: i, method, params }))
    })
  const waitEvent = (name, timeout = 30000) =>
    new Promise((res, rej) => {
      const t0 = Date.now()
      const look = () => {
        const i = events.findIndex((e) => e.method === name)
        if (i >= 0) return res(events.splice(i, 1)[0])
        if (Date.now() - t0 > timeout) return rej(new Error('等待事件超时: ' + name))
        setTimeout(look, 40)
      }
      look()
    })
  return { send, waitEvent }
}

const cdp = await connect()
await cdp.send('Page.enable')
await cdp.send('Runtime.enable')
await cdp.send('Emulation.setDeviceMetricsOverride', {
  width: 1280,
  height: 900,
  deviceScaleFactor: 2,
  mobile: false,
})

async function evalPage(expr) {
  const r = await cdp.send('Runtime.evaluate', {
    expression: expr,
    awaitPromise: true,
    returnByValue: true,
  })
  if (r.exceptionDetails) {
    throw new Error('页面脚本执行失败: ' + (r.exceptionDetails.exception?.description || r.exceptionDetails.text))
  }
  return r.result.value
}

async function shot(clip, file) {
  const r = await cdp.send('Page.captureScreenshot', {
    format: 'png',
    captureBeyondViewport: true,
    clip,
  })
  const { writeFileSync } = await import('node:fs')
  writeFileSync(`${OUT}/${file}`, Buffer.from(r.data, 'base64'))
  console.log('已保存', file)
}

async function clipOf(selector) {
  const rect = await evalPage(`(() => {
    const el = document.querySelector(${JSON.stringify(selector)});
    if (!el) throw new Error('找不到元素: ' + ${JSON.stringify(selector)});
    const r = el.getBoundingClientRect();
    // captureScreenshot 的 clip 用的是页面坐标，要把视口相对坐标加回滚动量
    return JSON.stringify({
      x: r.left + window.scrollX,
      y: r.top + window.scrollY,
      width: r.width,
      height: r.height,
    });
  })()`)
  const c = JSON.parse(rect)
  // dsf 已设为 2（retina），clip.scale 再乘会变成 4x，这里保持 1
  return { x: c.x, y: c.y, width: c.width, height: c.height, scale: 1 }
}

/** 等待页面上某断言成立（轮询） */
async function waitPage(expression, timeout = 20000) {
  const t0 = Date.now()
  for (;;) {
    const ok = await evalPage(`!!(${expression})`)
    if (ok) return
    if (Date.now() - t0 > timeout) {
      const body = await evalPage(
        `(document.body ? document.body.innerHTML.slice(0, 500) : 'NO BODY')`,
      )
      throw new Error(`等待超时: ${expression}\n页面内容开头: ${body}`)
    }
    await sleep(150)
  }
}

// ---------------- 通用：打开排盘页 ----------------
async function openPaipan() {
  await cdp.send('Page.navigate', { url: APP + '/#/paipan' })
  await cdp.waitEvent('Page.loadEventFired')
  await sleep(400)
  await waitPage(`document.querySelector('.submit-btn')`)
}

// ---------------- 截图一：公历整页 ----------------
await openPaipan()

// 选「女」
await evalPage(`(() => {
  const btns = [...document.querySelectorAll('.seg-group .seg-item')];
  const f = btns.find(b => b.textContent.trim() === '女');
  if (!f) throw new Error('找不到性别按钮');
  f.click();
})()`)
await sleep(120)

// 填城市并等联想，点第一条（先 focus —— 下拉列表只在聚焦时展开）
await evalPage(`(() => {
  const el = document.querySelector('#pp-place');
  el.focus();
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
  setter.call(el, '杭州');
  el.dispatchEvent(new Event('input', { bubbles: true }));
})()`)
await waitPage(`document.querySelectorAll('.city-dropdown .city-option').length > 0`)
await sleep(150)
await evalPage(`(() => {
  const opt = document.querySelector('.city-dropdown .city-option');
  if (!opt) throw new Error('联想列表为空');
  opt.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, cancelable: true }));
})()`)
await sleep(150)
console.log('城市选中 =', await evalPage(`document.querySelector('#pp-place').value`))

// 提交并等结果渲染
await evalPage(`document.querySelector('.submit-btn').click()`)
await waitPage(`document.querySelector('.result-col') && !document.querySelector('.result-placeholder')`)
await waitPage(`document.querySelector('.result-col .pillar-gan')`) // 四柱已渲染
await sleep(400)

const full = await evalPage(`JSON.stringify({
  w: document.documentElement.scrollWidth,
  h: document.documentElement.scrollHeight,
})`)
const dim = JSON.parse(full)
await shot({ x: 0, y: 0, width: dim.w, height: dim.h, scale: 1 }, 'screenshot-paipan.png')
await shot(await clipOf('.result-top'), 'screenshot-pillars.png')

// ---------------- 截图二：农历选择器 ----------------
// 切到农历，选 2023 闰二月十五（与 README 样例一致）
await evalPage(`(() => {
  const btns = [...document.querySelectorAll('.cal-toggle .cal-item')];
  const b = btns.find(x => x.textContent.trim() === '农历');
  if (!b) throw new Error('找不到农历切换按钮');
  b.click();
})()`)
await waitPage(`document.querySelectorAll('.lunar-picker select').length === 3`)
await waitPage(`!document.querySelector('.lunar-picker select[aria-label="农历月份"]').disabled`)

const setSelect = (sel, value) => `(() => {
  const el = document.querySelector(${JSON.stringify(sel)});
  const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set;
  setter.call(el, ${JSON.stringify(value)});
  el.dispatchEvent(new Event('change', { bubbles: true }));
})()`
await evalPage(setSelect('.lunar-picker select[aria-label="农历年份"]', '2023'))
await sleep(600) // 月份表按年重拉
await waitPage(`!document.querySelector('.lunar-picker select[aria-label="农历月份"]').disabled`)
await evalPage(setSelect('.lunar-picker select[aria-label="农历月份"]', '2L'))
await sleep(300)
await evalPage(setSelect('.lunar-picker select[aria-label="农历日期"]', '15'))
await sleep(800) // 等回显

const echo = await evalPage(`document.querySelector('.field-info')?.textContent?.trim() ?? ''`)
console.log('农历回显 =', echo)
await shot(await clipOf('.lunar-picker').then((c) => ({ ...c, height: c.height + 46 })), 'screenshot-lunar.png')

console.log('全部完成')
process.exit(0)
