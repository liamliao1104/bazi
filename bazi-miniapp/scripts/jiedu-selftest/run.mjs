#!/usr/bin/env node
/**
 * 解读链路自测的运行器。
 *
 * `cases.ts` 里 import 的是工程的 TS 源码，Node 不能直接跑，所以这里先打包
 * 再执行。这么做而不是引入 ts-node / vitest，是为了**不新增任何依赖**：
 * 打包用的 esbuild 已随 Taro 装在 node_modules 里。
 *
 * 三件它替你做掉的事：
 *
 *   1. 把 `@tarojs/taro` 换成 `taro-stub.ts`（Node 里没有小程序运行时）；
 *   2. 注入 `TARO_APP_*` 构建期常量 —— 与 `config/index.ts` 的 defineConstants
 *      同源，所以这里测的就是**真实的传输层选择逻辑**，不是另写一套；
 *   3. 打包到临时目录执行，跑完即删，不在仓库里留产物。
 *
 * 用法：
 *
 *     npm run test:jiedu
 *
 * 换后端地址（对应 npm run dev 的那套环境变量）：
 *
 *     TARO_APP_API_BASE=http://127.0.0.1:8000 \
 *     TARO_APP_JIEDU_BASE=http://127.0.0.1:8001 npm run test:jiedu
 */

import { spawnSync } from 'node:child_process'
import { mkdtempSync, rmSync } from 'node:fs'
import { createRequire } from 'node:module'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const require = createRequire(import.meta.url)

let esbuild
try {
  esbuild = require('esbuild')
} catch {
  console.error('[jiedu-selftest] 找不到 esbuild。')
  console.error('  它目前由 Taro（@tarojs/helper）间接提供。若已缺失，执行：')
  console.error('      npm i -D esbuild')
  process.exit(2)
}

const env = process.env
const pick = (key, fallback) => env[key] && env[key].trim() ? env[key] : fallback

const defs = {
  transport: pick('TARO_APP_TRANSPORT', 'http'),
  apiBase: pick('TARO_APP_API_BASE', 'http://127.0.0.1:8000'),
  jieduBase: pick('TARO_APP_JIEDU_BASE', 'http://127.0.0.1:8001'),
}

// 冷启动提示：自测的失败最常见的原因是「后端没起」，先把地址打出来，
// 免得对着一串网络错误猜。
console.log(`[jiedu-selftest] esbuild ${esbuild.version} · 传输方式 ${defs.transport}`)
console.log(`[jiedu-selftest] 排盘 ${defs.apiBase} · 解读 ${defs.jieduBase}`)

const outDir = mkdtempSync(path.join(tmpdir(), 'jiedu-selftest-'))
const outfile = path.join(outDir, 'selftest.mjs')

try {
  await esbuild.build({
    entryPoints: [path.join(here, 'cases.ts')],
    bundle: true,
    platform: 'node',
    format: 'esm',
    outfile,
    // 与 src/api/client.ts 的 import '@tarojs/taro' 对应
    alias: { '@tarojs/taro': path.join(here, 'taro-stub.ts') },
    // 与 config/index.ts 的 defineConstants 对应（同样的键名）
    define: {
      'process.env.TARO_APP_TRANSPORT': JSON.stringify(defs.transport),
      'process.env.TARO_APP_API_BASE': JSON.stringify(defs.apiBase),
      'process.env.TARO_APP_JIEDU_BASE': JSON.stringify(defs.jieduBase),
      'process.env.TARO_APP_CLOUD_ENV': JSON.stringify('cloud1-selftest'),
      'process.env.TARO_APP_CLOUD_SERVICE': JSON.stringify('bazi-api'),
      'process.env.TARO_APP_JIEDU_SERVICE': JSON.stringify('bazi-jiedu'),
      'process.env.NODE_ENV': JSON.stringify('production'),
    },
    logLevel: 'warning',
  })

  // 用当前 node 跑，不假设 PATH 里有 node
  const result = spawnSync(process.execPath, [outfile], { stdio: 'inherit' })
  process.exit(result.status ?? 1)
} finally {
  rmSync(outDir, { recursive: true, force: true })
}
