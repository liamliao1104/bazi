const jiedu = require('../../utils/jiedu.js');

Page({
  data: {
    birth: {
      date: '1990-05-20',
      time: '14:30',
      gender: 'male',
      city: '杭州',
    },
    audienceOptions: [
      { value: 'beginner', label: '人生维度' },
      { value: 'practitioner', label: '分析手法' },
      { value: 'fun', label: '趣味解读' },
    ],
    audienceIndex: 0,
    phase: 'idle', // idle | running | done | error
    progress: { done: 0, total: 0, percent: 0, currentSection: '' },
    report: null,
    warnings: [],
    errorMsg: '',
  },

  onLoad() {
    // 取消令牌：页面卸载时置位，轮询循环下一次迭代就会停下
    this.token = { cancelled: false };
  },

  onUnload() {
    this.token.cancelled = true;
    // 主动清理，别让结果在服务端白占 30 分钟
    if (this.taskId) jiedu.deleteReading(this.taskId).catch(() => {});
  },

  onDateChange(e) {
    this.setData({ 'birth.date': e.detail.value });
  },
  onTimeChange(e) {
    this.setData({ 'birth.time': e.detail.value });
  },
  onCityInput(e) {
    this.setData({ 'birth.city': e.detail.value });
  },
  onGenderChange(e) {
    this.setData({ 'birth.gender': e.detail.value });
  },
  onAudienceChange(e) {
    this.setData({ audienceIndex: Number(e.detail.value) });
  },

  onSubmit() {
    const birth = this.data.birth;
    if (!birth.city.trim()) {
      this.setData({ phase: 'error', errorMsg: '请填写出生城市（可填到市一级）' });
      return;
    }
    this.token = { cancelled: false };
    this.setData({
      phase: 'running',
      progress: { done: 0, total: 0, percent: 0, currentSection: '' },
      report: null,
      warnings: [],
      errorMsg: '',
    });

    const audience = this.data.audienceOptions[this.data.audienceIndex].value;
    jiedu
      .createReading(birth, {
        audience,
        length: 'standard',
        strategy: 'sectioned',
        redacted: true, // PII：默认脱敏，整条任务生命周期有效
        token: this.token,
        onProgress: (p) => this.setData({ progress: p }),
      })
      .then((res) => {
        this.taskId = res.taskId;
        this.setData({ phase: 'done', report: res.report, warnings: res.warnings || [] });
      })
      .catch((err) => {
        if (err.code === 'CANCELLED') return;
        this.setData({ phase: 'error', errorMsg: friendlyMessage(err) });
      });
  },

  onReset() {
    this.setData({ phase: 'idle', report: null, errorMsg: '', warnings: [] });
  },
});

/**
 * 把错误码翻译成用户能懂的话。
 *
 * 这张表刻意与 docs/api-contract.md 第 10 节的错误码表一一对应 ——
 * 漏掉一个就会走到兜底文案，用户看到"未知错误"而我们知道原因。
 */
function friendlyMessage(err) {
  switch (err.code) {
    case 'INVALID_BIRTH_INPUT':
      return '出生信息有误，请检查日期与时间';
    case 'UNSUPPORTED_DATE_RANGE':
      return '暂只支持 1900—2100 年之间的出生时间';
    case 'UNKNOWN_LOCATION':
      return '没能识别这个出生地，请换一个更常见的城市名（如「雅安」）';
    case 'INVALID_CHART':
      return '排盘结果不完整，请稍后重试';
    case 'INVALID_OPTION':
      return '参数不被支持，请稍后重试';
    case 'RATE_LIMITED':
      return '当前排队较多，请稍等片刻再试';
    case 'TASK_NOT_FOUND':
    case 'TASK_EXPIRED':
      return '结果已过期，请重新生成';
    case 'CONTENT_BLOCKED':
      return '本次内容未通过安全审核，可换一种解读方式再试';
    case 'LLM_UNAVAILABLE':
      return '解读服务暂时不可用，请稍后再试';
    case 'GENERATION_FAILED':
      return '生成失败，请稍后再试';
    case 'NETWORK_ERROR':
      return '网络不太顺，请检查网络后重试';
    case 'CONFIG_ERROR':
      return '服务地址未配置（请检查 utils/jiedu.js 顶部）';
    default:
      return err.message || '出了点问题，请稍后再试';
  }
}
