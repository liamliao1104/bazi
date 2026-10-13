/**
 * jiedu.js 的离线自测：把 wx.request 换成桩，验证四件靠肉眼看不出来的事——
 *   1. 排盘请求真的带上了 annualLuckStartYear / annualLuckSpan
 *   2. 轮询采用 202 响应里的 pollAfterMs，并在终态停下（不会转不停）
 *   3. 429 会按 Retry-After 退避重试，且只在可重试的错误上重试
 *   4. 4xx 走 success 也能被翻成带 code 的 Error
 *
 * 用两个独立场景而非一个：混在一起时"耗时"这一个指标同时受
 * pollAfterMs 与退避地板影响，断言会既测不准也说不清。
 *
 * 跑法（不需要小程序环境，桩掉了 wx）：
 *     node utils/jiedu.selftest.js
 */
const jiedu = require('./jiedu.js');

let calls = [];
let nextTaskId = 'rd_ok';
let countByTask = {};

global.wx = {
  request(options) {
    calls.push({ url: options.url, method: options.method, data: options.data });
    const url = options.url;
    const ok = (body, statusCode, header) =>
      setTimeout(() => options.success({ statusCode: statusCode || 200, data: body, header: header || {} }), 1);

    if (url.endsWith('/v1/charts')) {
      ok({ summary: { eightCharacters: '丙寅 戊戌 壬子 乙巳' } });
      return;
    }
    if (url.endsWith('/v1/readings') && options.method === 'POST') {
      ok({ taskId: nextTaskId, status: 'running', pollAfterMs: 5 }, 202);
      return;
    }
    const m = url.match(/\/v1\/readings\/([^/]+)$/);
    if (m) {
      const id = m[1];
      countByTask[id] = (countByTask[id] || 0) + 1;
      const n = countByTask[id];

      if (id === 'rd_missing') {
        ok({ error: { code: 'TASK_NOT_FOUND', message: '无此任务' } }, 404);
        return;
      }
      if (id === 'rd_rl' && n === 1) {
        ok({ error: { code: 'RATE_LIMITED', message: '排队中', retryable: true } }, 429, { 'Retry-After': '0' });
        return;
      }
      if (n === 1) {
        // 生成中。刻意**不带** pollAfterMs —— 复刻服务端现状（GET 不返回该字段）
        ok({ taskId: id, status: 'running', progress: { done: 2, total: 6, percent: 33, currentSection: 'life_energy' } });
        return;
      }
      if (id === 'rd_rl' && n === 2) {
        // 429 之后的第一次查询仍是生成中，确保"退避后继续轮询"也被覆盖
        ok({ taskId: id, status: 'running', progress: { done: 3, total: 6, percent: 50, currentSection: 'life_career' } });
        return;
      }
      ok({
        taskId: id,
        status: 'succeeded',
        progress: { done: 6, total: 6, percent: 100, currentSection: null },
        report: { reportId: 'rp_x', sections: [{ key: 'life_blueprint', title: '命盘速览' }] },
      });
      return;
    }
    ok({ error: { code: 'TASK_NOT_FOUND', message: '无此任务' } }, 404);
  },
};

let failures = 0;
function check(label, cond, extra) {
  if (cond) {
    console.log('  PASS  ' + label);
  } else {
    failures += 1;
    console.log('  FAIL  ' + label + (extra !== undefined ? '  → ' + JSON.stringify(extra) : ''));
  }
}
function reset(taskId) {
  calls = [];
  countByTask = {};
  nextTaskId = taskId;
}

const BIRTH = { date: '1986-11-04', time: '10:05', gender: 'male', city: '雅安' };

(async () => {
  const nowYear = new Date().getFullYear();

  console.log('1) 排盘请求的流年窗口');
  const chart = await jiedu.fetchChart(BIRTH, nowYear);
  const chartCall = calls.find((c) => c.url.endsWith('/v1/charts'));
  console.log('     payload:', JSON.stringify(chartCall.data));
  check('带 annualLuckStartYear = 今年-1', chartCall.data.annualLuckStartYear === nowYear - 1, chartCall.data);
  check('带 annualLuckSpan = 6', chartCall.data.annualLuckSpan === 6, chartCall.data);
  check('birthTime 拼装正确', chartCall.data.birthTime === '1986-11-04 10:05', chartCall.data);
  check('city 透传', chartCall.data.city === '雅安');
  check('排盘结果原样返回', !!chart && chart.summary.eightCharacters === '丙寅 戊戌 壬子 乙巳', chart);

  console.log('2) 正常路径：采用 pollAfterMs、在终态停下');
  reset('rd_ok');
  const seen = [];
  const t0 = Date.now();
  const res = await jiedu.createReading(BIRTH, { audience: 'beginner', onProgress: (p) => seen.push(p.percent) });
  const elapsed = Date.now() - t0;
  check('拿到 report', !!res.report && res.report.reportId === 'rp_x', res);
  check('状态 succeeded', res.status === 'succeeded', res.status);
  check('进度回调含 33%', seen.indexOf(33) >= 0, seen);
  check('终态停止（共 2 次 GET）', countByTask.rd_ok === 2, countByTask.rd_ok);
  // 桩里 pollAfterMs=5ms，两次等待共约 10ms。若客户端忽略它而用写死的 1500ms，耗时 ≥1500ms。
  check('采用 202 的 pollAfterMs（耗时 ' + elapsed + 'ms < 800ms）', elapsed < 800, elapsed);

  console.log('3) 429 退避：重试后成功，且按 Retry-After 走地板');
  reset('rd_rl');
  const t1 = Date.now();
  const res2 = await jiedu.createReading(BIRTH, {});
  const elapsed2 = Date.now() - t1;
  check('退避后仍拿到 report', !!res2.report, res2);
  check('429 后重试了（共 3 次 GET）', countByTask.rd_rl === 3, countByTask.rd_rl);
  check('退避地板 3s 生效（耗时 ' + elapsed2 + 'ms ≥ 3000ms）', elapsed2 >= 3000, elapsed2);

  console.log('4) 业务错误翻成带 code 的 Error');
  try {
    await jiedu.getReading('rd_missing');
    check('应抛错', false);
  } catch (e) {
    check('TASK_NOT_FOUND 被识别', e.code === 'TASK_NOT_FOUND', e.code);
    check('HTTP 状态码被保留', e.statusCode === 404, e.statusCode);
  }

  console.log('');
  console.log(failures === 0 ? '全部通过（' + '共 4 组）' : failures + ' 项未通过');
  process.exit(failures === 0 ? 0 : 1);
})();
