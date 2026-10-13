/**
 * 解读链路的离线自测：跑**真实的 `src/` 代码**，打**真实运行的后端**。
 *
 * 与「用 curl 手工试接口」的区别在于：这里验的是前端自己的代码逻辑 ——
 * 轮询是否真的采用服务端给的间隔、幂等键是否稳定、作废任务能否自动恢复、
 * 错误码翻得对不对。这些都属于「读代码看不出来」的事。
 *
 * 运行方式（不要直接 node 这个文件，它需要先被打包）：
 *
 *     npm run test:jiedu
 *
 * 前置条件：本机两个后端都在跑（命令见 README「解读功能」一节）。
 *
 * 两条容易踩的坑，写在最前面：
 *
 *   1. **每次运行必须用新的 `clientRequestId`。** 服务端的幂等表是跨请求
 *      存活的，复用旧键会拿到上一次（可能已被 DELETE）的任务，测试结果
 *      就不可信了。下面的 `runKey` 带时间戳正是为此。
 *   2. 这一跑会**真的调用大模型**（会产生 token 费用）。脚本刻意只请求
 *      1 个章节 + `brief` 篇幅，把成本压到最低。
 */

import { fetchChart, ApiError } from '../../src/api/client'
import {
  buildClientRequestId, deleteReading, describeJieduError, fetchJieduMeta,
  getReading, pollReading, reportHasContent, submitAndWait, submitReading,
} from '../../src/api/jiedu'

let pass = 0
let fail = 0

function check(name: string, ok: boolean, extra = '') {
  if (ok) {
    pass += 1
    console.log(`  PASS  ${name}${extra ? ' — ' + extra : ''}`)
  } else {
    fail += 1
    console.log(`  FAIL  ${name}${extra ? ' — ' + extra : ''}`)
  }
}

const SECTIONS = ['life_blueprint']
const STYLE = { audience: 'beginner' as const, length: 'brief' as const }

async function main() {
  console.log('\n[1] 流年窗口：由后端默认给出（前端不再自持常量）')
  const chart = await fetchChart({
    calendar: 'solar', birthTime: '1990-05-20 14:30', gender: '女', city: '杭州',
  })
  const nowYear = new Date().getFullYear()
  const years = chart.annualLucks.map((a) => a.year)
  check('不传窗口也能拿到近期流年（当前年前后共 6 个，不是出生年起 10 个）',
    years.length === 6 && years[0] === nowYear - 1, `年份=${years.join(',')}`)

  console.log('\n[2] 用 app 自身的 client 排盘（Taro.request 走桩）')
  check('排盘成功', Boolean(chart.summary.eightCharacters), chart.summary.eightCharacters)

  console.log('\n[3] 幂等键必须是"同输入同值"')
  const k1 = buildClientRequestId(chart, STYLE)
  check('同输入 → 同 id', k1 === buildClientRequestId(chart, STYLE), k1)
  check('不同解读方式 → 不同 id', k1 !== buildClientRequestId(chart, { ...STYLE, audience: 'fun' }))

  console.log('\n[4] 能力自检 /v1/meta')
  const meta = await fetchJieduMeta()
  check('provider 不是 mock', meta.models?.provider !== 'mock',
    `provider=${meta.models?.provider} flagship=${meta.models?.flagship}`)

  const runKey = `selftest-${k1}-${Date.now().toString(36)}`

  console.log('\n[5] submitAndWait：提交 → （缓存命中则直达，否则轮询） → 终态')
  const t0 = Date.now()
  let progressCalls = 0
  const final = await submitAndWait(
    { chart, sections: SECTIONS, style: STYLE, clientRequestId: runKey },
    { onProgress: () => { progressCalls += 1 } },
  )
  const elapsed5 = Date.now() - t0
  console.log(`  用时 ${(elapsed5 / 1000).toFixed(2)}s，进度回调 ${progressCalls} 次`)
  check('拿到终态', ['succeeded', 'partial', 'failed', 'expired'].includes(final.status),
    `status=${final.status}`)

  console.log('\n[5b] 轮询是否真的采用传入的间隔（写死间隔会立刻露馅）')
  // 对一个已是终态的任务轮询：实现会先 sleep(initialDelayMs) 再 GET，
  // 所以耗时应≈传入值。若实现忽略它而写死 1500ms，耗时立刻暴露。
  const tPoll = Date.now()
  await pollReading(final.taskId, { initialDelayMs: 300 })
  const pollMs = Date.now() - tPoll
  check('采用传入间隔（300ms 量级，而非写死 1500ms）', pollMs >= 250 && pollMs < 1000, `${pollMs}ms`)

  console.log('\n[6] 报告能被前端消费')
  check('终态带 report', Boolean(final.report))
  check('有可用内容', reportHasContent(final.report))
  const sec = final.report?.sections?.[0]
  check('章节含 title/status/verdicts', Boolean(sec?.title && sec?.status && sec?.verdicts?.length))
  check('断语含 verdict/because/index',
    Boolean(sec?.verdicts?.[0]?.verdict && sec?.verdicts?.[0]?.because && sec?.verdicts?.[0]?.index === 1))
  check('counter 是字符串（允许空串，不算错）',
    sec?.verdicts?.every((v) => typeof v.counter === 'string') ?? false)
  check('免责声明存在（合规必须渲染）', Boolean(final.report?.disclaimer?.text))

  console.log('\n[7] 幂等：同一 clientRequestId 再提交')
  const again = await submitReading({ chart, sections: SECTIONS, style: STYLE, clientRequestId: runKey })
  check('返回同一个任务（未重复扣费）', again.taskId === final.taskId, `${again.taskId}`)

  console.log('\n[8] 换键必须换任务（否则「重新生成」是空操作）')
  const forced = await submitReading({
    chart, sections: SECTIONS, style: STYLE, clientRequestId: `${runKey}-r1`,
  })
  check('新幂等键 → 新 taskId', forced.taskId !== final.taskId, `${final.taskId} → ${forced.taskId}`)

  console.log('\n[9] 作废任务自动恢复（用户上次中途离开留下的死路）')
  // 复现：任务被 DELETE 掉，而幂等键还指向它
  await deleteReading(final.taskId)
  await new Promise((r) => setTimeout(r, 300))
  const recovered = await submitAndWait({ chart, sections: SECTIONS, style: STYLE, clientRequestId: runKey })
  console.log(`  完成后 status=${recovered.status} taskId=${recovered.taskId}` +
    `${recovered.taskId === final.taskId ? '（仍是旧任务）' : '（换成了新任务 → 走了恢复分支）'}`)
  check('未把作废任务当结果返回', recovered.status !== 'expired', `status=${recovered.status}`)
  check('最终拿到可用报告', reportHasContent(recovered.report), `status=${recovered.status}`)

  console.log('\n[10] 错误翻码：不存在的 taskId')
  try {
    await getReading('rd_不存在_000000')
    check('应当抛错', false)
  } catch (err) {
    const e = err as ApiError
    const d = describeJieduError(err)
    check('翻成 TASK_NOT_FOUND', e.code === 'TASK_NOT_FOUND', `status=${e.status}`)
    check('提示可恢复且不是"系统错误"', d.canRetry && !d.message.includes('系统'), d.message)
  }

  console.log('\n[11] 清理（DELETE 不抛错）')
  await deleteReading(final.taskId)
  check('DELETE 静默成功', true)

  console.log('\n[12] 取消的优先级：已取消就不该再发起请求')
  const t12 = Date.now()
  try {
    await pollReading('rd_任意不存在的任务', { initialDelayMs: 300, shouldContinue: () => false })
    check('应当抛 POLL_ABORTED', false)
  } catch (e) {
    check('抛的是 POLL_ABORTED（而不是 404）', (e as ApiError).code === 'POLL_ABORTED',
      `code=${(e as ApiError).code}`)
  }
  check('取消时直接短路，不空等', Date.now() - t12 < 200, `${Date.now() - t12}ms`)

  console.log('\n[13] 取消后不得"自动换键重来"（否则点了取消还在扣费）')
  const staleKey = `${runKey}-stale`
  const staleTask = await submitReading({ chart, sections: SECTIONS, style: STYLE, clientRequestId: staleKey })
  await deleteReading(staleTask.taskId)
  await new Promise((r) => setTimeout(r, 300))
  const reprobe = await submitReading({ chart, sections: SECTIONS, style: STYLE, clientRequestId: staleKey })
  console.log(`  服务端处置：status=${reprobe.status} cached=${reprobe.cached} ` +
    `hasReport=${Boolean(reprobe.report)} ${reprobe.taskId === staleTask.taskId ? '同一任务' : '新任务'}`)

  // 不变量：取消态下 submitAndWait 要么原样返回那个任务，要么以 POLL_ABORTED 结束；
  // 绝不能"换键另开一个任务"——那等于用户点了取消却仍在烧 token。
  let noRecover = false
  try {
    const r = await submitAndWait(
      { chart, sections: SECTIONS, style: STYLE, clientRequestId: staleKey },
      { shouldContinue: () => false },
    )
    noRecover = r.taskId === staleTask.taskId || r.taskId === reprobe.taskId
  } catch (e) {
    noRecover = (e as ApiError).code === 'POLL_ABORTED'
  }
  check('取消态下不另开新任务', noRecover)

  console.log(`\n结果：${pass} 通过 / ${fail} 失败`)
  process.exit(fail === 0 ? 0 : 1)
}

main().catch((e) => {
  console.error('\n自测异常：', e)
  process.exit(2)
})
