# bazi-jiedu 接口契约

本文件是 `bazi-jiedu` 对外接口的唯一权威定义。Web、小程序、Skill、CLI 的实现都必须以此为准。

- 默认端口：`8001`（`bazi-paipan` 使用 `8000`，两者可同时启动）
- 路径前缀：`/v1`
- 编码：全部 `application/json; charset=utf-8`

---

## 1. 端点总览

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/` | 服务索引与端点清单 |
| GET | `/health` | 健康检查 |
| GET | `/v1/meta` | 能力说明：章节、风格、策略、口径声明、模型档位、限制 |
| GET | `/v1/sections` | 可用章节列表（未来扩展后可自动发现） |
| POST | `/v1/readings` | **提交解读任务**（主接口），返回 `202` + `taskId` |
| GET | `/v1/readings/{taskId}` | 查询任务状态与结果 |
| GET | `/v1/readings/{taskId}/events` | SSE 进度流（可选，Web 端体验优化） |
| GET | `/v1/readings/{taskId}/export` | 导出报告（`format=markdown\|json`，支持 `redact`） |
| DELETE | `/v1/readings/{taskId}` | 主动清理任务 |

### 状态码

| 码 | 含义 |
| --- | --- |
| 200 | 成功 |
| 202 | 任务已受理（异步） |
| 400 | 请求非法（chart 契约不符、章节不存在、参数越界） |
| 401 | 未通过身份校验（`auth.mode != none` 时缺少或错误的凭据） |
| 404 | 任务不存在 |
| 410 | 任务已过期 |
| 422 | 内容被安全策略拦截 |
| 429 | 触发限流或配额耗尽（见 `error.code`） |
| 500 | 服务内部错误 |
| 502 / 503 | 上游大模型不可用 |

---

## 2. 输入契约：`chart`

`chart` 字段直接接收 `bazi-paipan` 的 `POST /v1/charts` 响应体。**只读**，不会被修改。

### 2.1 必需字段

| 路径 | 类型 | 说明 |
| --- | --- | --- |
| `pillars.year` | object | 年柱，须含 `ganZhi` / `stem` / `branch` |
| `pillars.month` | object | 月柱 |
| `pillars.day` | object | 日柱 |
| `pillars.hour` | object | 时柱 |
| `summary.eightCharacters` | string | 八字字符串，如 `"庚午 辛巳 丁丑 丁未"` |
| `summary.dayMaster` | string | 日主天干，如 `"丁"` |
| `summary.dayMasterElement` | string | 日主五行，如 `"火"` |
| `profile.gender` | string | `"male"` / `"female"`（大运顺逆依赖它） |

### 2.2 可选字段（缺失时对应能力降级）

| 路径 | 缺失影响 |
| --- | --- |
| `summary.elementWeights` | `elements` 章节退化为只用计数，报告标注"权重不可用" |
| `pillars.*.hiddenStems` | 藏干相关推论不可用 |
| `pillars.*.tenGod` | 十神相关推论不可用，`ten_gods` 章节降级 |
| `luckStart` | `luck_overview` 章节不可用 |
| `luckCycles` | 大运概览不可用 |
| `annualLucks` | 流年提示不可用。**注意"在"和"有内容"是两件事**：数组存在但为空时，`luck.annuals` 会自声明 `usable=false`，本节按数据不足处理并如实标注，而不是让模型对着空数组编 —— 详见下方 |
| `calendar.*` | 真太阳时推演过程不可展示（其余不受影响） |
| `extras.*` | 对应扩展分析缺失（空亡、神煞等） |
| `profile.lunar` | 农历信息不展示 |

> **流年窗口由排盘方给默认值，解读不再要求调用方显式传。**
> `bazi-paipan` 的 `POST /v1/charts` 默认即取「近期流年窗口」（当前年前 1 年、后 4 年，
> 共 6 个），窗口常量只在 `bazi-paipan` 的 `domain/calculators/luck_cycle.py` 定义一处。
> 显式传 `annualLuckStartYear` / `annualLuckSpan` 可覆盖默认窗口。
> 解读侧取哪几年由 `domain/inference/luck.py::annual_window(now_year)` 定义
> （当前：前 1 年、后 4 年）—— 它在这里的角色是**过滤边界**，不是对外要求。
>
> 只有拿到**旧版排盘**产出的 chart（自出生年起 10 个）时才会出现"字段在、数组空"；
> 此时解读侧如实说数据不足，并把这条事实写进 `meta.missingFacts`
> （形如 `流年列表（luck.annuals：无可用内容）`），不会替调用方猜窗口。

### 2.3 忽略字段

`input`、`availableAnalyzers` 会被忽略，不参与校验与指纹计算。

---

## 3. POST /v1/readings

### 3.1 请求体

```json
{
  "chart": { "...": "bazi-paipan 的排盘结果，原样传入" },
  "sections": ["overview", "elements", "ten_gods", "yong_shen", "relatives", "luck_overview"],
  "style": {
    "audience": "beginner",
    "length": "standard"
  },
  "options": {
    "strategy": "sectioned",
    "showVerdicts": true,
    "includeTerms": true,
    "includeEvidence": false,
    "cache": true,
    "redacted": false
  },
  "clientRequestId": "web-7f3a91c2-用户会话内的幂等标识"
}
```

| 字段 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `chart` | object | **必填** | 排盘结果，见第 2 节 |
| `sections` | string[] | 由 `style.audience` 决定的那一套 | 指定要生成的章节；顺序不敏感，服务端按固定顺序输出。**显式指定时不受章节集限制，可跨集取用**（ADR-19a）|
| `style.audience` | string | `"beginner"` | 读者类型。**同时决定三件事**：默认使用哪一套章节集、术语解释方式、报告语气。`beginner` → 人生维度 6 节（术语随文解释）/ `practitioner` → 分析手法 6 节（术语不解释）/ `fun` → 趣味解读 4 节（术语随文解释，语气更像聊天）。三个取值以外一律报 `INVALID_OPTION`（400）|
| `style.length` | string | `"standard"` | `brief`（约 150 字/节）/ `standard`（约 300～450 字/节）/ `detailed`（约 600 字/节） |
| `options.strategy` | string | `"sectioned"` | `sectioned` / `skeleton_first` |
| `options.showVerdicts` | bool | `true` | 是否返回逐条断语与理由。为 `false` 时只返回总断与收尾（省 token）。旧名 `showReasoning` 仍被接受 |
| `options.includeTerms` | bool | `true` | 是否返回术语表 |
| `options.includeEvidence` | bool | `false` | 是否返回依据（`sections[].evidence`）。**默认不带**：依据由 Python 推导、与模型无关，占响应体积约 57%~70%，而用得到它的只有校验链路与机器消费方 —— 正文与小程序的读者看不到也不需要。要为它付这份流量，显式写 `true`。该值**随任务记录持久化**，`GET` 轮询与提交时的呈现保持一致（否则会出现"首次响应 19 KB、轮询响应 78 KB"，而调用方从响应里看不出原因）|
| `options.cache` | bool | `true` | 是否允许命中/写入缓存 |
| `options.redacted` | bool | `false` | 是否从输出中隐去精确出生时间与地点 |
| `clientRequestId` | string | null | 幂等键；相同值重复提交返回既有任务 |

### 3.2 响应（202）

```json
{
  "taskId": "rd_9f2c7ab41d8e",
  "status": "running",
  "chartFingerprint": "0a1f3308...b147df",
  "progress": {
    "done": 0, "total": 6, "percent": 0,
    "currentSection": "life_blueprint", "completedSections": []
  },
  "sections": ["life_blueprint", "life_character", "life_energy",
               "life_career", "life_relations", "life_stages"],
  "estimatedSeconds": 48,
  "pollAfterMs": 1500,
  "pollUrl": "/v1/readings/rd_9f2c7ab41d8e",
  "createdAt": "2026-10-10T16:23:41+08:00",
  "startedAt": "2026-10-10T16:23:41+08:00",
  "expiresAt": "2026-10-10T16:53:41+08:00",
  "cached": false,
  "redacted": false
}
```

`sections` 回显的是**服务端实际解析出的那一套**（未传 `sections` 时由 `style.audience`
决定）。调用方据此就能知道"不传 `sections` 到底会生成哪几节"，不必自己复刻这份映射。

`redacted` 是**整条任务生命周期**的属性，不是单次请求的参数：提交时要求脱敏，
之后每次查询与导出都脱敏，否则用户刷新一次页面就看到了原始出生信息。

`includeEvidence` 同理，并且**在任务载荷里回显**：提交时定了，之后每次轮询都用同一种
呈现。前端若发现体积没降，第一件要确认的就是这个字段 —— 它自己就能查到，不必来问服务端。

**缓存命中时**：`status` 直接为 `succeeded`，`cached` 为 `true`，并附完整 `report`，调用方无需轮询。

### 3.3 校验失败（400）

```json
{
  "error": {
    "code": "INVALID_CHART",
    "message": "排盘结果缺少必需字段",
    "detail": {
      "missing": ["pillars.month.ganZhi", "summary.dayMaster"],
      "hint": "请确认传入的是 bazi-paipan POST /v1/charts 的完整响应体"
    }
  }
}
```

---

## 4. GET /v1/readings/{taskId}

### 4.1 生成中（200）

```json
{
  "taskId": "rd_9f2c7ab41d8e",
  "status": "running",
  "chartFingerprint": "3c1f8a...e07b",
  "progress": {
    "done": 3,
    "total": 6,
    "percent": 50,
    "currentSection": "yong_shen",
    "completedSections": ["overview", "elements", "ten_gods"]
  },
  "startedAt": "2026-10-10T16:23:41+08:00",
  "expiresAt": "2026-10-10T16:53:41+08:00"
}
```

### 4.2 完成（200）

```json
{
  "taskId": "rd_9f2c7ab41d8e",
  "status": "succeeded",
  "chartFingerprint": "3c1f8a...e07b",
  "progress": { "done": 6, "total": 6, "percent": 100, "currentSection": null, "completedSections": ["..."] },
  "report": { "...": "见第 6 节 ReadingReport 结构" },
  "expiresAt": "2026-10-10T16:53:41+08:00"
}
```

### 4.3 部分成功（200）

```json
{
  "taskId": "rd_9f2c7ab41d8e",
  "status": "partial",
  "report": { "...": "..." },
  "warnings": [
    {
      "section": "relatives",
      "code": "SECTION_UNAVAILABLE",
      "reason": "上游模型连续失败，已按降级链放弃该节",
      "attempts": 3
    }
  ]
}
```

### 4.4 任务状态枚举

| 状态 | 含义 |
| --- | --- |
| `queued` | 已受理，等待执行 |
| `running` | 生成中 |
| `succeeded` | 全部章节成功 |
| `partial` | 部分章节成功，其余标记不可用 |
| `failed` | 全部失败 |
| `expired` | 结果已过保留期被清理 |

---

## 5. GET /v1/readings/{taskId}/events

SSE 进度流，仅在 Web 端使用；小程序与 Skill 请使用轮询。

```
event: progress
data: {"done":2,"total":6,"percent":33,"currentSection":"ten_gods"}

event: section
data: {"key":"overview","status":"ok","elapsedMs":8420}

event: done
data: {"status":"succeeded","reportUrl":"/v1/readings/rd_9f2c7ab41d8e"}
```

---

## 6. ReadingReport 结构

这是本项目的核心交付物。**每个章节由「断语 + 理由」的成对条目构成**（ADR-17）——
读者要的是「为什么这么断」，不是「系统算了哪些数」。

两个要点，都直接影响怎么消费这份 JSON：

1. **`evidence` 是给机器看的，`verdicts` 是给人看的。** 依据由 Python 算好后放在
   `evidence`，它只进 JSON 与校验链路，**不进版面**；正文只呈现模型写的断语与理由。
   版面里不出现字段名、评分、权重、百分比（ADR-17a）。
2. **每条断语可选带一条「反证」**（ADR-18）：说明「什么情况下这条断不成立」。
   它是**可选**字段，缺失不代表出错 —— 定义性断言天然没有反证。所以消费方
   不应该假设它一定有值，也不应该把"空"当成降级信号。

```json
{
  "reportId": "rp_4b81e6d90a2f",
  "chartFingerprint": "3c1f8a...e07b",
  "generatedAt": "2026-10-10T16:24:58+08:00",
  "audience": "beginner",
  "chartSummary": {
    "eightCharacters": "庚午 辛巳 丁丑 丁未",
    "dayMaster": "丁",
    "dayMasterElement": "火",
    "dayMasterStrength": { "level": "偏弱", "score": 34.5 },
    "gender": "female",
    "elementWeights": { "木": 12.3, "火": 38.1, "土": 24.6, "金": 15.2, "水": 9.8 }
  },
  "sections": [
    {
      "key": "overview",
      "title": "命盘总览与四柱结构",
      "order": 10,
      "status": "ok",
      "summary": "日主丁火生于巳月，火势当令而身弱，全局以木为最需。",
      "evidence": [
        {
          "factId": "pillars.month",
          "label": "月柱",
          "value": { "ganZhi": "辛巳", "tenGod": "偏财", "branchElement": "火" },
          "source": "chart.pillars.month",
          "confidence": "exact",
          "convention": null
        },
        {
          "factId": "strength.dayMaster",
          "label": "日主旺衰",
          "value": { "level": "偏弱", "score": 34.5 },
          "source": "rule:strength.three_essentials",
          "confidence": "derived",
          "convention": "strength.three_essentials",
          "basis": [
            {
              "type": "得令",
              "holds": true,
              "detail": "巳月为火之临官，日主丁火得月令之助",
              "source": "chart.calendar.solarTerm + rule:strength.month_command",
              "weight": 0.4
            },
            {
              "type": "得地",
              "holds": false,
              "detail": "四柱地支中无午、戌等火之强根，未土为余气之根",
              "source": "chart.pillars.*.branch + rule:strength.rooting",
              "weight": 0.3
            },
            {
              "type": "得势",
              "holds": false,
              "detail": "天干辛、庚皆为金，克泄日主，无同类相扶",
              "source": "chart.pillars.*.stem + rule:strength.allies",
              "weight": 0.3
            }
          ]
        }
      ],
      "verdicts": [
        {
          "index": 1,
          "verdict": "命主是丁火，性格偏向柔和而持久。",
          "because": "因为日主丁火。丁火不像太阳那样炽烈，更像烛光 —— 亮度不高，但耐烧。这类命局的人通常不靠声势压人，而是靠耐心把事情做长。",
          "basedOn": ["pillars.day", "summary.dayMaster"],
          "counter": "若日支换成亥子一类水旺之字，火气被压得更低，这条断就要改判为柔弱易受影响，而不是柔和耐久。"
        },
        {
          "index": 2,
          "verdict": "整体看，命主属于偏弱的一类，做事更需要借力。",
          "because": "因为月令上虽得气，但地支里没有能让火扎下深根的字，天干上又都是克泄日主的力量，没有同类来帮。得令而失地与势，所以判偏弱。",
          "basedOn": ["strength.dayMaster", "strength.dayMaster.basis[1]", "strength.dayMaster.basis[2]"],
          "counter": ""
        },
        {
          "index": 3,
          "verdict": "需要留意的是，偏弱不等于不好。",
          "because": "因为这类结构的人往往更擅长借助环境与他人，而不是硬扛。这不是缺陷，是另一种走法。",
          "basedOn": ["strength.dayMaster"],
          "counter": ""
        }
      ],
      "conclusion": "日主丁火偏弱，命局的关注点在于如何扶助日主 —— 后续章节会从喜用神的角度给出具体方向。",
      "terms": [
        { "term": "日主", "explain": "八字中代表你自己的那一个字，即日柱的天干。" },
        { "term": "得令", "explain": "日主在出生的月份处于旺相状态，相当于「占了天时」。" },
        { "term": "通根", "explain": "天干在地支中有同类五行作为支撑，如同树木扎下了根。" }
      ],
      "conventions": ["strength.three_essentials"],
      "model": { "name": "glm-4.6", "tier": "flagship" },
      "usage": { "promptTokens": 3820, "completionTokens": 1160, "totalTokens": 4980 },
      "attempts": 1,
      "elapsedMs": 8420
    }
  ],
  "disclaimer": {
    "text": "本报告由人工智能基于传统命理规则生成，仅供文化研究与娱乐参考，不构成任何医疗、投资、法律、婚姻或职业决策建议。命理分析属于传统文化范畴，不具有科学必然性，请理性看待，切勿因报告内容做出重大人生决策。",
    "aiGenerated": true,
    "conventions": [
      {
        "id": "strength.three_essentials",
        "name": "日主旺衰三要法",
        "summary": "以月令得令为主、地支通根为辅、天干生扶为助，三者合参判定强弱。",
        "alternatives": ["量化记分法", "月令司权法"]
      },
      {
        "id": "yong_shen.balance_first",
        "name": "用神取法（扶抑为主，调候为辅）",
        "summary": "先以扶抑所需定用神方向，再结合月令寒暖燥湿做调候修正。",
        "alternatives": ["病药取用", "通关取用", "专旺取用"]
      }
    ],
    "generatedBy": { "model": "glm-4.6", "provider": "智谱AI GLM" },
    "generatedAt": "2026-10-10T16:24:58+08:00"
  },
  "meta": {
    "strategy": "sectioned",
    "cached": false,
    "llmCalls": 6,
    "totalTokens": { "promptTokens": 21460, "completionTokens": 6820, "totalTokens": 28280 },
    "elapsedMs": 76930,
    "missingFacts": [],
    "promptVersion": "2.2.0",
    "conventionVersion": "1.0.0"
  }
}
```

> **上面这份示例是 `includeEvidence: true` 时的情况。** 默认不带依据 ——
> `sections[].evidence` 这个键**整个不出现**，注意它不是空数组：
> "键缺席"表示"这一份没要依据"（常态），空数组表示"这一节真的没有任何
> 依据"（异常）。照着写解析时别假设它一定在。
>
> **`chartSummary.dayMasterStrength.score` 只出现在 JSON 里，不进版面。**
> 报告正文只印档位（如「身弱」），不印评分 —— 评分是推导的中间产物，
> 读者要的是「为什么判你身弱」，不是一个 30.8（ADR-17a）。机器消费方
> 仍可从 JSON 拿到它，用于排序、筛选或自建看板。

### 6.1 字段语义要点

| 字段 | 说明 |
| --- | --- |
| `summary` | 本节一句话总断，渲染在正文最前 |
| `evidence` | **由 Python 生成**，不是模型产出。它是校验链路与机器消费方（追溯、报表）用的，**默认既不进版面、也不进响应** —— 正文只讲道理、不列技术数据（ADR-17b）。要它得显式 `options.includeEvidence: true`；缺省时这个键**整个不出现**，不是空数组 |
| `evidence[].basis` | 逐条依据链，含 `holds`（是否成立）。`verdicts[].basedOn` 的合法取值全部来自这里 |
| `verdicts` | **由模型生成**，报告的最小单位：每条 = 一条断语 + 它的理由。理由必须通过 `basedOn` 指向合法的事实 ID |
| `verdicts[].index` | 本节内的序号，从 1 开始。前端做折叠/锚点时用它，不要用数组下标 —— 下标会因为过滤而错位 |
| `verdicts[].because` | 理由，用命理语言写作（「因为日主壬水，水主智」），不得出现字段名、评分与权重 |
| `verdicts[].basedOn` | 若引用了不存在的事实 ID，服务端会重试；最终仍失败则该节降级为 `partial` |
| `verdicts[].counter` | **反证（可选）**：什么情况下这条断不成立。缺省为空字符串，**不是错误**（ADR-18）。渲染时带「反证」标记，与理由分块显示。反证沿用该条的 `basedOn`，不另设锚点（ADR-18a）|
| `conclusion` | 本节收尾的一句方向性话语，渲染在断语列表之后 |
| `terms` | 新手向术语解释，仅**需要术语解释的读者类型**（`beginner` / `fun`）且 `includeTerms = true` 时返回 |
| `conventions` | 本节实际采用的命理口径 ID 列表 |
| `model` | 本节实际使用的模型名与档位（`flagship` / `fallback`）。降级发生时这里就是证据 |
| `usage` | 单节 token 用量，便于成本核算 |
| `attempts` | 本节实际尝试次数，> 1 说明经历了重试或降级 |
| `status` | `ok` / `partial`（有警告但可用）/ `unavailable`（本节失败，无内容） |
| `meta.missingFacts` | 数据不足导致无法推断的维度，报告已如实标注 |

> `meta` 里**没有** `sectionSchemaVersion`。报告自身的 JSON 形态版本由
> `promptVersion` / `conventionVersion` 配合推断；`sectionSchemaVersion`
> 只在 `GET /v1/meta` 里作为**服务端当前能力**暴露。
> 若你需要**只凭一份报告**判断它是不是含 `counter` 字段的新形态，
> 目前只能靠"字段在不在"来判断 —— 这是已知的取舍，见第 7 节。

### 6.2 引用语法

`basedOn` 支持两种形式：

| 形式 | 示例 | 含义 |
| --- | --- | --- |
| 事实 ID | `"strength.dayMaster"` | 整条事实 |
| 事实依据下标 | `"strength.dayMaster.basis[1]"` | 该事实的第 2 条依据 — 用于把推理锚定到**具体某一条依据**上，而非笼统引用 |

---

## 7. GET /v1/meta

```json
{
  "name": "bazi-jiedu",
  "version": "0.1.0",
  "description": "八字解读 API —— 消费排盘结果，由确定性事实推导 + 大模型推理，产出过程可追溯的解读报告",
  "inputContract": "bazi-paipan POST /v1/charts 的响应体",

  "audience": "beginner",
  "sectionSet": "life",
  "sectionSetLabel": "人生维度",
  "sections": [
    { "key": "life_blueprint", "title": "命盘速览", "order": 110, "factDeps": ["summary.dayMaster", "pillars.year"] }
  ],
  "sectionSets": [
    {
      "key": "analytical", "label": "分析手法",
      "sections": ["overview", "elements", "ten_gods", "yong_shen", "relatives", "luck_overview"],
      "defaultFor": ["practitioner"]
    },
    {
      "key": "life", "label": "人生维度",
      "sections": ["life_blueprint", "life_character", "life_energy",
                   "life_career", "life_relations", "life_stages"],
      "defaultFor": ["beginner"]
    },
    {
      "key": "fun", "label": "趣味解读",
      "sections": ["fun_persona", "fun_study_career", "fun_love_family", "fun_trend"],
      "defaultFor": ["fun"]
    }
  ],

  "strategies": [
    { "key": "sectioned", "label": "分段生成", "default": true, "description": "逐章节独立生成，单节可重试，支持并发" },
    { "key": "skeleton_first", "label": "两阶段生成", "default": false, "description": "先生成全书推理骨架，再逐节成文，全局一致性更好" }
  ],
  "styles": {
    "audience": ["beginner", "practitioner", "fun"],
    "length": ["brief", "standard", "detailed"]
  },
  "models": { "provider": "zhipu", "flagship": "glm-4.6", "fallback": "glm-4.5-flash" },
  "limits": {
    "maxSectionsPerRequest": 16,
    "maxConcurrentTasks": 4,
    "sectionTimeoutSeconds": 180,
    "maxAttemptsPerSection": 3,
    "reportTtlSeconds": 1800,
    "cacheTtlSeconds": 21600,
    "rateLimitWindowSeconds": 3600,
    "maxSectionUnitsPerWindow": 0,
    "dailyTokenBudget": 0,
    "tokensSpentToday": 0
  },
  "auth": { "mode": "none", "required": false },
  "compliance": {
    "disclaimerRequired": true,
    "contentModeration": true,
    "piiNotStored": true,
    "exportRedactionSupported": true
  },
  "promptVersion": "2.2.0",
  "conventionVersion": "1.0.0",
  "sectionSchemaVersion": "2.3.0"
}
```

`/v1/meta` 里的章节字段是**服务端当前能力声明**，恒按默认读者类型（`beginner`）取值，
不随请求变化 —— 所以这里的 `audience` 含义是「默认读者类型」，不是「你请求的那一类」。
要按自己的读者类型查目录，用 `GET /v1/sections?audience=`。

几个容易误用的字段：

| 字段 | 说明 |
| --- | --- |
| `sectionSets` | **全部**章节集（三套）。需要跨集取用章节时看这里 |
| `sections` | 仅**默认那一套**（`audience=beginner` 时是 life 的 6 节）。它不是"全部 16 节" |
| `models.provider` | **必看**。取值为 `mock` 时，报告的结构、字段、依据全是真的，只有正文是假的 —— 接口通、报告有、内容假，是最难被发现的一类故障 |
| `limits.maxSectionsPerRequest` | 注册表里的章节总数（当前 16），**不是**单次默认生成数（4～6）|
| `limits.maxSectionUnitsPerWindow` | 每个身份每窗口可用的**章节额度**。`0` = 不限。见第 12 节 |
| `limits.dailyTokenBudget` | 本实例每日 token 预算；`0` = 不限。`tokensSpentToday` 是已用掉的量 |
| `auth.mode` | `none` / `wx-openid` / `token`。`required` 为 `true` 时所有 `/v1` 端点都要求凭据 |
| `sectionSchemaVersion` | 报告内单节 JSON 的形态版本。加字段（如 `verdicts[].counter`）也会升它 |

---

## 8. GET /v1/sections

章节目录。接入方**应当**先调它拿到实际的 `key`，而不是把章节名写死在客户端 ——
ADR-19 / ADR-20 之后有三套章节集，写死的清单会随默认集变化而失效。

| 参数 | 取值 | 默认 | 说明 |
| --- | --- | --- | --- |
| `audience` | `beginner` / `practitioner` / `fun` | `beginner` | 按哪类读者查看章节集 |

**取值非法时返回 400 `INVALID_OPTION`，不会静默回落到默认套。** 这一点值得强调：
同一个参数名在 `POST /v1/readings` 上也是判 400 的，两个端点判决一致。
若这里改成"非法就给默认套"，调用方拼错 `practioner` 会拿到一份 200 和
一份**看起来很正常**的目录，然后照着它去写集成 —— 而它永远不会知道自己问错了。

```json
{
  "audience": "beginner",
  "sectionSet": "life",
  "sectionSetLabel": "人生维度",
  "sections": [
    { "key": "life_blueprint", "title": "命盘速览", "order": 110,
      "goal": "先告诉读者哪一个字代表他自己…",
      "factDeps": ["summary.dayMaster", "calendar.trueSolarTime", "pillars.year"],
      "requiredFacts": ["pillars.day"],
      "priorSections": [],
      "constraints": ["**第一件事是说清「哪个字代表你」**…"] }
  ],
  "sectionSets": [
    { "key": "analytical", "label": "分析手法",
      "sections": ["overview", "elements", "ten_gods", "yong_shen", "relatives", "luck_overview"],
      "defaultFor": ["practitioner"] },
    { "key": "life", "label": "人生维度",
      "sections": ["life_blueprint", "life_character", "life_energy",
                   "life_career", "life_relations", "life_stages"],
      "defaultFor": ["beginner"] },
    { "key": "fun", "label": "趣味解读",
      "sections": ["fun_persona", "fun_study_career", "fun_love_family", "fun_trend"],
      "defaultFor": ["fun"] }
  ]
}
```

两个层次必须分清，混为一谈会让调用方困惑：

| 字段 | 是什么 | 拿它做什么 |
| --- | --- | --- |
| `sections` | **当前读者类型实际会生成的那一套**（4～6 节）| 回答"我不传 `sections` 会得到什么" |
| `sectionSets` | **全部**章节集（三套共 16 节）| 需要跨集取用章节时在这里挑，跨集取用合法（ADR-19a）|

`sections` **不给全部 16 节**：它回答的问题是"默认会生成什么"，
给 16 节会被读成"默认生成 16 节"，而实际只生成 4～6 节。
文档与行为不一致比信息少更糟。

> `fun` 集只有 4 节，是**刻意的**：它的两个根节点（`fun_persona` / `fun_trend`）
> 之间没有叙述依赖，所以分层只有 2 层，而耗时按「层数 × 单节耗时」估算。
> 硬凑成 6 节 3 层会让全局耗时 +50%，换来的只是一张对称的依赖图。

`priorSections` 声明生成顺序上的依赖（如 `life_career` 依赖 `life_character`），
服务端据此分层并发。它是**排程信息**，不是"必须先调用某接口"的约束 ——
章节顺序由服务端保证，调用方无需关心。

---

## 9. GET /v1/readings/{taskId}/export

| 参数 | 取值 | 默认 | 说明 |
| --- | --- | --- | --- |
| `format` | `markdown` / `html` / `json` | `markdown` | 导出格式 |
| `redact` | `true` / `false` | `true` | 是否隐去精确出生时间与地点（**默认脱敏**） |
| `includeEvidence` | `true` / `false` | `true` | 仅对 `format=json` 有意义：是否包含依据。**默认包含** —— 与 `POST` 的默认相反，理由见下 |

`includeEvidence` 在这里默认 `true`，是刻意的：导出是取证动作，每次都得有人
主动调，缺一样东西就要整单重跑（几万 token）；而 `POST` 是常规 UI 流量，前端
连依据都不看。两处默认不同不是疏漏，是同一种信号在两种场景下的正确取值。

`markdown` 与 `html` 都由 `interfaces/render.py` 现场渲染，脱敏共用
`ReadingReport.redacted()`（不各维护一份字段清单）。HTML 版是**单文件自包含**
网页：内联 CSS、零外链、打印友好。

报告正文的形态是「**断语 + 理由**」成对排列（ADR-17）—— 一条断语紧跟它的理由，
不再有独立的「依据」「推导过程」两段：

```markdown
# 八字解读报告

> 八字：庚午 辛巳 丁丑 丁未 ｜ 日主：丁（火） ｜ 日主旺衰：身弱 ｜ 生成时间：2026-10-10 16:24

## 一、命盘总览与四柱结构

> 日主丁火生于巳月，火势当令而身弱。

1. **日主丁火生于巳月，处于临官之地**

   因为丁火生在巳月，巳中本气为丙火，属日主同类。日主在月令上得气……

2. **地支无强根、天干无同类，故综合判为偏弱**

   因为四柱地支中没有午、戌等火之强根，天干辛、庚又皆为金……

**收尾**：日主丁火偏弱，命局的关注点在于如何扶助日主……

<details>
<summary>术语说明</summary>

- **日主**：八字中代表你自己的那一个字，即日柱的天干。
- **得令**：日主在出生的月份处于旺相状态。

</details>

---

## 免责声明
本报告由人工智能基于传统命理规则生成，仅供文化研究与娱乐参考……
```

**报告标题随章节集变化**：`analytical` / `life` 是「八字解读报告」，
`fun` 是「八字趣味解读」。趣味档必须让读者一眼看出这是轻松版 ——
同一张盘的分析版语气完全不同，标题一样的话读者会拿"逐条核对推演链条"的标准来读它，
而趣味版本来就不打算逐条展开。标题是读者一定会看到的那唯一一行字，
用它把预期摆正，本身就是"让读者知道该用什么心态看这份东西"的一部分。

> **版面上不出现内部数据**（ADR-17a）：字段名、评分、权重、百分比一律不写进
> 正文。上面的 `日主旺衰：身弱` 只印**档位**，评分留在 JSON 里
> （`chartSummary.dayMasterStrength.score`）。
> **例外条款**：节气、落在哪个时辰、真太阳时修正多少分钟、是否行夏令时**可以写** ——
> 那是排盘依据本身，不是内部实现细节。
>
> `json` 导出则**包含**全部依据（`evidence`）与断语锚点（`verdicts[].basedOn`），
> 供机器核对与审计；这两样东西「不进版面」不等于「不存在」。
>
> 导出的默认与提交端**刻意相反**：导出是有明确目的的取证动作，默认给全
> （少一样东西就得整单重跑，代价是几万 token），要瘦身显式传
> `?includeEvidence=false`；提交是常规 UI 流量，默认不给。
> 把两处对齐成一样，只会让审计方以为导出坏了。

---

## 10. 错误码全表

| code | HTTP | 说明 | 调用方处置 |
| --- | --- | --- | --- |
| `INVALID_CHART` | 400 | 排盘 JSON 不符契约 | 检查 `detail.missing`，修正后重试 |
| `UNSUPPORTED_SECTION` | 400 | 章节 key 不存在 | 从 `GET /v1/sections` 获取合法值 |
| `INVALID_OPTION` | 400 | 策略/风格取值非法 | 检查 `error.detail` |
| `TASK_NOT_FOUND` | 404 | 任务不存在 | 检查 taskId |
| `TASK_EXPIRED` | 410 | 任务结果已过保留期 | 重新提交 |
| `CONTENT_BLOCKED` | 422 | 输出被安全策略拦截 | 展示 `reason`，可换风格重试 |
| `UNAUTHORIZED` | 401 | 缺少或错误的调用凭据 | 按 `detail.expectedHeader` 补上凭据；**不要重试** |
| `RATE_LIMITED` | 429 | 该身份在本窗口内的章节额度已用尽 | 按 `Retry-After` 退避重试 |
| `QUOTA_EXCEEDED` | 429 | 本实例当日的 token 预算已耗尽 | 等额度按自然日重置，**不要立即重试** |
| `LLM_UNAVAILABLE` | 502 | 上游大模型不可用 | 稍后重试 |
| `GENERATION_FAILED` | 500 | 全部章节生成失败 | 展示 `warnings`，可重试 |
| `INTERNAL_ERROR` | 500 | 未预期的内部错误 | 记录 taskId 反馈 |

错误响应统一结构：

```json
{
  "error": {
    "code": "LLM_UNAVAILABLE",
    "message": "上游模型服务暂时不可用",
    "detail": { "provider": "zhipu", "attempts": 3, "lastStatus": 503 },
    "taskId": "rd_9f2c7ab41d8e",
    "retryable": true
  }
}
```

---

## 11. 完整调用示例

### 10.1 Web / 小程序 / Skill 的推荐流程

```bash
# 1. 先调 bazi-paipan 排盘
CHART=$(curl -s -X POST http://localhost:8000/v1/charts \
  -H 'content-type: application/json' \
  -d '{"birthTime":"1990-05-20 14:30","gender":"女","city":"杭州"}')

# 2. 把排盘结果提交给 bazi-jiedu
TASK=$(curl -s -X POST http://localhost:8001/v1/readings \
  -H 'content-type: application/json' \
  -d "{\"chart\": $CHART, \"style\": {\"audience\": \"beginner\"}}")

# 3. 轮询直到完成
TASK_ID=$(echo "$TASK" | python3 -c "import sys,json;print(json.load(sys.stdin)['taskId'])")
curl -s "http://localhost:8001/v1/readings/$TASK_ID"

# 4. 导出 Markdown（默认脱敏）
curl -s "http://localhost:8001/v1/readings/$TASK_ID/export?format=markdown&redact=true"
```

### 10.2 只生成部分章节

```json
{
  "chart": { "...": "..." },
  "sections": ["overview", "elements"],
  "style": { "audience": "beginner", "length": "brief" }
}
```

> 上面这一例**跨集取用**：挑的是 `analytical` 集的两节，而 `audience` 是 `beginner`。
> 这是合法的（ADR-19a），且**语气由 `audience` 决定，不由挑出来的章节决定** ——
> 所以这一份读起来是给新手看的口吻（术语随文解释、篇幅偏短）。
> 想要分析手法的口吻，把 `audience` 换成 `practitioner`。

### 10.3 强制重新生成（绕过缓存）

```json
{
  "chart": { "...": "..." },
  "options": { "cache": false }
}
```

---

## 12. 鉴权与配额

这一节描述**部署在公网时**服务端如何保护模型额度。默认配置下（`auth.mode = none`、
额度全为 `0`）两项均不生效，行为与本节加入前完全一致。

### 12.1 鉴权

由 `BAZI_JIEDU_AUTH_MODE` 决定，取值三选一：

| mode | 身份来源 | 适用 |
| --- | --- | --- |
| `none`（默认） | 无，视为匿名 | 本地开发；或已在网关层做了访问控制的部署 |
| `wx-openid` | `X-WX-OPENID` 请求头（微信云托管容器自动注入） | 小程序云托管 |
| `token` | `Authorization: Bearer <token>` 或 `X-Api-Token` | Web / 自建服务 |

两点必须知道：

- **鉴权只覆盖 `/v1` 下的端点。** `/` 与 `/health` 恒为匿名可访问 ——
  健康检查若也要凭据，"还没配好凭据"与"服务挂了"会表现成同一个症状。
- **`none` 是默认值，不是"安全默认"。** 它是为了不让 Web 端（公网直连、
  拿不到 `X-WX-OPENID`）全线 401 而做的取舍，代价是服务对任何能访问到
  地址的人开放。`bazi-jiedu serve` 会在启动时打醒目警告。

失败一律返回 `401 UNAUTHORIZED`，`detail.expectedHeader` 指明该补哪个头。

### 12.2 限流与配额

两把闸门，解决的问题不同：

| 闸门 | 配置 | 触发码 | 语义 |
| --- | --- | --- | --- |
| 按身份限流 | `BAZI_JIEDU_RATE_LIMIT_SECTION_UNITS` | `RATE_LIMITED` | "你太快了" —— 该身份在本窗口内的章节额度用尽 |
| 每日预算熔断 | `BAZI_JIEDU_DAILY_TOKEN_BUDGET` | `QUOTA_EXCEEDED` | "今天没额度了" —— 本实例当日 token 预算耗尽，整体熔断 |

**额度按「章节单元」计，不按提交次数计。** 一次请求最多可选 16 个章节，
叠加每节 3 次重试，最坏触发 48 次模型调用；按次数计会让额度的实际
防护力缩水数十倍。

**额度采用「预留 → 结算」而非「检查 → 计数」。** 提交时按
`章节数 × BAZI_JIEDU_TOKEN_RESERVE_PER_SECTION` 先占额（在途任务也计入），
任务完成后用报告 `meta.totalTokens.totalTokens` 的实际值结算，多退少补。
"检查 → 计数"防不住并发：四个请求同时进来时会一起通过，熔断恰好在
最需要它的时候失守。命中缓存不占用额度（一个 token 都没花）。

两者都返回 `429` 并带 `Retry-After`（秒）。调用方请据此退避；
`QUOTA_EXCEEDED` 的 `Retry-After` 是到次日零点的秒数，**不要立即重试**。

### 12.3 观测

- `GET /health` → `runtime.admission`：`tokensSpentToday`、`tokensReservedInFlight`、
  `identitiesTracked` 等。账单异常时第一个该看的地方。
- `GET /v1/meta` → `limits` 与 `auth`：当前实例的额度和鉴权模式。

> 单实例边界：准入状态在进程内，与任务表同根因。单实例部署时自洽；
> 要水平扩容，限流与任务表必须**一起**外置，否则实际额度会变成
> 「配置值 × 实例数」。
