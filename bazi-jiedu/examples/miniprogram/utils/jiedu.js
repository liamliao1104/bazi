/**
 * bazi-jiedu / bazi-api 的小程序调用封装。
 *
 * 设计要点（每条都对应一个真实的踩坑点，改之前先看理由）：
 *
 * 1. **wx.request 对 4xx/5xx 也走 success。**
 *    它只把"网络层失败"给 fail。服务端的 400/429/502 全都会进 success，
 *    必须自己判 statusCode。不判的后果是：限流了以为成功了、参数错了以为生成了。
 *
 * 2. **报告要 90～150 秒，而 wx.request 超时上限是 60 秒。**
 *    所以主接口是异步任务 + 轮询，不是"发一个长请求等结果"。
 *    轮询间隔用服务端返回的 `pollAfterMs`，不要自己写死 —— 服务端按篇幅档位调它。
 *
 * 3. **流年窗口必须显式传。**
 *    bazi-api 的 `annualLucks` 默认自**出生年**起排 10 个流年
 *    （1986 年生 → 只给 1986–1995）。不显式给窗口，"近期流年"那一节会拿到空数据，
 *    而报告不会报错，只会含糊其辞。这是本项目历史上真实发生过的缺陷。
 *    窗口定义与解读侧共用一份：看 JIEDU_ANNUAL_LOOKBACK / LOOKAHEAD。
 *
 * 4. **出生时间与地点是 PII，`redacted: true` 是整条任务生命周期的属性。**
 *    提交时要求脱敏，之后每次查询与导出都会脱敏。别只在渲染时"假装"擦掉。
 *
 * 5. **不要在客户端存任何 API Key。** 服务端目前没有鉴权
 *    （见 docs/miniprogram.md 的部署清单），凭证必须留在网关/后端。
 */

// ---------------------------------------------------------------- 配置 --

// 解读服务。**必须是 https 且域名已 ICP 备案**，并在小程序后台配置为 request 合法域名。
const JIEDU_BASE_URL = 'https://api.example.com';
// 排盘服务。走 BFF 时置为 null（见 docs/miniprogram.md 的两种架构）。
const CHART_BASE_URL = 'https://chart.example.com';

// 流年窗口：与解读侧 domain/inference/luck.py 的 annual_window() 保持一致。
//   lookback=1, lookahead=4  →  [今年-1, 今年+4]  →  span=6
const JIEDU_ANNUAL_LOOKBACK = 1;
const JIEDU_ANNUAL_LOOKAHEAD = 4;

const DEFAULT_TIMEOUT_MS = 30000;

/**
 * 把 wx.request 包装成 Promise，并把服务端的错误体翻译成带 code 的 Error。
 *
 * 注意成功分支也要判 statusCode —— wx.request 的 success 不等于 HTTP 2xx。
 */
function request(options) {
  const { url, method = 'GET', data, header, timeout = DEFAULT_TIMEOUT_MS } = options;
  return new Promise((resolve, reject) => {
    wx.request({
      url,
      method,
      data,
      timeout,
      header: Object.assign({ 'content-type': 'application/json' }, header),
      success(res) {
        const statusCode = res.statusCode;
        const body = res.data;
        const respHeader = res.header || {};
        if (statusCode >= 200 && statusCode < 300) {
          resolve({ statusCode, body, header: respHeader });
          return;
        }
        // 4xx / 5xx 也走这里。服务端错误体固定是 { error: { code, message, detail, retryable } }
        const err = (body && body.error) || {};
        const e = new Error(err.message || `请求失败（HTTP ${statusCode}）`);
        e.code = err.code || `HTTP_${statusCode}`;
        e.statusCode = statusCode;
        e.retryable = !!err.retryable;
        e.detail = err.detail;
        // 429 时服务端给 Retry-After（秒）
        e.retryAfterSeconds = Number(respHeader['Retry-After'] || respHeader['retry-after'] || 0);
        reject(e);
      },
      fail(res) {
        const e = new Error(res.errMsg || '网络请求失败');
        e.code = 'NETWORK_ERROR';
        e.retryable = true; // 网络抖动值得重试
        reject(e);
      },
    });
  });
}

function requireBaseUrl(baseUrl, what) {
  if (!baseUrl) {
    throw new Error(`${what} 的 baseUrl 未配置，请先在 utils/jiedu.js 顶部填写`);
  }
  return baseUrl.replace(/\/+$/, '');
}

// ------------------------------------------------------------ 排盘（跳 1）--

/**
 * 取排盘结果。返回的对象原样交给解读服务，**不要自己改字段**。
 *
 * 走 BFF 时把本函数替换成"调你自己的后端"，其余代码不用动。
 *
 * @param {{date:string, time:string, gender:'male'|'female', city?:string,
 *          longitude?:number, latitude?:number, calendar?:'solar'|'lunar'}} birth
 * @param {number} [nowYear] 传入便于测试；默认取当前年
 */
function fetchChart(birth, nowYear) {
  const base = requireBaseUrl(CHART_BASE_URL, '排盘服务');
  const year = nowYear || new Date().getFullYear();

  const payload = {
    birthTime: `${birth.date} ${birth.time}`,
    gender: birth.gender,
    // 农历输入：calendar='lunar' 时 birthTime 的年月日按农历解读
    calendar: birth.calendar || 'solar',
  };
  if (birth.city) payload.city = birth.city;
  if (birth.longitude !== undefined) payload.longitude = birth.longitude;
  if (birth.latitude !== undefined) payload.latitude = birth.latitude;

  // —— 这一行是必须的，理由见文件头第 3 条 ——
  payload.annualLuckStartYear = year - JIEDU_ANNUAL_LOOKBACK;
  payload.annualLuckSpan = JIEDU_ANNUAL_LOOKBACK + JIEDU_ANNUAL_LOOKAHEAD + 1;

  return request({ url: `${base}/v1/charts`, method: 'POST', data: payload }).then((r) => r.body);
}

/** 城市名检索。表单里做输入联想用，避免用户拼错城市导致 UNKNOWN_LOCATION(422)。 */
function searchCities(keyword) {
  const base = requireBaseUrl(CHART_BASE_URL, '排盘服务');
  return request({
    url: `${base}/v1/cities`,
    data: { keyword },
  }).then((r) => (r.body && r.body.items) || []);
}

// ------------------------------------------------------------ 解读（跳 2）--

/**
 * 提交解读任务。返回 202 的受理凭据；命中缓存时会直接带回完整报告。
 *
 * @param {object} params
 * @param {object} params.chart        排盘结果
 * @param {string} [params.audience]   beginner | practitioner | fun
 * @param {string} [params.length]     brief | standard | detailed
 * @param {string} [params.strategy]   sectioned | skeleton_first
 * @param {string[]} [params.sections] 不传则由 audience 决定那一套；可跨集取用
 * @param {boolean} [params.redacted]  是否脱敏（PII 场景建议 true）
 * @param {string} [params.clientRequestId] 幂等键，重试同一份请求时复用
 */
function submitReading(params) {
  const base = requireBaseUrl(JIEDU_BASE_URL, '解读服务');
  const style = {};
  if (params.audience) style.audience = params.audience;
  if (params.length) style.length = params.length;

  const body = { chart: params.chart, style };
  if (params.sections && params.sections.length) body.sections = params.sections;
  if (params.clientRequestId) body.clientRequestId = params.clientRequestId;

  const options = {};
  if (params.strategy) options.strategy = params.strategy;
  if (params.redacted !== undefined) options.redacted = !!params.redacted;
  if (Object.keys(options).length) body.options = options;

  return request({ url: `${base}/v1/readings`, method: 'POST', data: body }).then((r) => r.body);
}

/** 查询任务状态。status: queued|running|succeeded|partial|failed|expired */
function getReading(taskId) {
  const base = requireBaseUrl(JIEDU_BASE_URL, '解读服务');
  return request({ url: `${base}/v1/readings/${taskId}` }).then((r) => r.body);
}

/** 主动清理任务，省下内存与结果留存。用户离开页面时调用是好习惯。 */
function deleteReading(taskId) {
  const base = requireBaseUrl(JIEDU_BASE_URL, '解读服务');
  return request({ url: `${base}/v1/readings/${taskId}`, method: 'DELETE' }).then((r) => r.body);
}

/**
 * 轮询直到出结果。
 *
 * 为什么是轮询而不是 SSE：见 docs/miniprogram.md 第 5 节。结论是小程序的
 * SSE 需要 enableChunked + 自行解 ArrayBuffer + 处理跨块 UTF-8，
 * 而这里的进度只是"第几节好了"，不值这个复杂度。
 *
 * @param {string} taskId
 * @param {object} [opts]
 * @param {(p:{done:number,total:number,percent:number,currentSection:string})=>void} [opts.onProgress]
 * @param {{cancelled:boolean}} [opts.token] 页面卸载时置 cancelled=true 即可停下
 * @param {number} [opts.initialDelayMs] 首次间隔。**务必传 202 响应里的 pollAfterMs** ——
 *        GET 的响应不带它，不传就只能用一个写死的默认值，服务端按篇幅档位
 *        调间隔的意图就落空了。
 * @param {number} [opts.maxWaitMs] 兜底上限，默认 8 分钟
 */
function waitForReport(taskId, opts) {
  const options = opts || {};
  const token = options.token || { cancelled: false };
  const maxWaitMs = options.maxWaitMs || 8 * 60 * 1000;
  const startedAt = Date.now();
  let delay = options.initialDelayMs || 1500;

  function step() {
    if (token.cancelled) {
      return Promise.reject(Object.assign(new Error('已取消'), { code: 'CANCELLED' }));
    }
    if (Date.now() - startedAt > maxWaitMs) {
      return Promise.reject(
        Object.assign(new Error('生成超时，请稍后在历史记录里查看'), { code: 'CLIENT_TIMEOUT' })
      );
    }
    return getReading(taskId)
      .then((task) => {
        if (options.onProgress && task.progress) options.onProgress(task.progress);
        if (task.status === 'succeeded' || task.status === 'partial') {
          return { taskId, status: task.status, report: task.report, warnings: task.warnings || [] };
        }
        if (task.status === 'failed') {
          const e = new Error('生成失败，请稍后重试');
          e.code = 'GENERATION_FAILED';
          e.detail = task.warnings;
          throw e;
        }
        if (task.status === 'expired') {
          const e = new Error('结果已过期，请重新生成');
          e.code = 'TASK_EXPIRED';
          throw e;
        }
        // 服务端**目前只在 POST 202 的响应里给 pollAfterMs，GET 查询不带**
        // （TaskRecord.to_dict 里没有这个字段）。所以这一行现在是空转，
        // 保留是为了服务端补上之后自动生效；间隔实际由 initialDelayMs 决定。
        if (task.pollAfterMs) delay = task.pollAfterMs;
        return sleep(delay).then(step);
      })
      .catch((err) => {
        // 限流退避；网络抖动也重试一次。其余错误直接抛，别把参数错误重试成 3 次。
        if (err.code === 'RATE_LIMITED' || err.code === 'NETWORK_ERROR') {
          delay = Math.max(err.retryAfterSeconds * 1000 || 0, 3000);
          return sleep(delay).then(step);
        }
        throw err;
      });
  }

  return step();
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/**
 * 一站式：出生信息 → 报告。
 * 走 BFF 时把 fetchChart 换成自己的后端调用即可（或者整个换成一次请求）。
 */
function createReading(birth, opts) {
  const options = opts || {};
  return fetchChart(birth).then((chart) =>
    submitReading({
      chart,
      audience: options.audience,
      length: options.length,
      strategy: options.strategy,
      sections: options.sections,
      redacted: options.redacted !== undefined ? options.redacted : true,
      clientRequestId: options.clientRequestId,
    }).then((task) => {
      if (options.onProgress && task.progress) options.onProgress(task.progress);
      // 缓存命中：202 的响应里就带完整报告，不必轮询
      if (task.status === 'succeeded' || task.status === 'partial') {
        return { taskId: task.taskId, status: task.status, report: task.report, warnings: [] };
      }
      return waitForReport(task.taskId, {
        onProgress: options.onProgress,
        token: options.token,
        // 把 202 响应里服务端建议的间隔带进去；GET 查询不带这个字段
        initialDelayMs: task.pollAfterMs,
      });
    })
  );
}

module.exports = {
  JIEDU_BASE_URL,
  CHART_BASE_URL,
  JIEDU_ANNUAL_LOOKBACK,
  JIEDU_ANNUAL_LOOKAHEAD,
  fetchChart,
  searchCities,
  submitReading,
  getReading,
  deleteReading,
  waitForReport,
  createReading,
};
