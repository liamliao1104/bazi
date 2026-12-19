# 微信小程序接入指南

本文回答「小程序怎么调这套 API」。**权威契约是 `docs/api-contract.md`**，
本文只讲小程序端特有的约束与取舍 —— 那些在通用契约里看不出来、
但一定会让人返工的东西。

参考实现（可直接跑）：`examples/miniprogram/`。

---

## 1. 三个硬约束（先看这三条，其余都是细节）

| # | 约束 | 后果 |
| --- | --- | --- |
| 1 | **域名必须 HTTPS + ICP 备案**，不能用 IP / localhost | 没备案域名时只能勾「不校验合法域名」，且**只在开发工具/真机调试下有效**，上线必挂 |
| 2 | **`wx.request` 超时上限就是 60 秒**，而一份报告要 90～150 秒 | 「发一个长请求等结果」这条路不通，必须是**异步任务 + 轮询** |
| 3 | **服务端目前没有任何鉴权** | 直接暴露公网 = 把 LLM 额度送给所有人。**上线前必须在网关层加鉴权** |

> 第 3 条不是"以后再说"的事。单份报告 3～5 万 token，`glm-4.6` 按量计费，
> 一个不懂事的爬虫一晚上就能烧掉一个月预算。而服务端连个限流之外的闸门都没有。

---

## 2. 调用链

小程序**不需要**自己实现推导或拼提示词，它做三件事：取排盘 → 提交解读 → 轮询取件。

```
小程序                     bazi-paipan                bazi-jiedu
  │                           │                        │
  ├─ POST /v1/charts ────────►│                        │
  │   （birthTime/gender/city │                        │
  │    + annualLuck 窗口）    │                        │
  │◄──── chart JSON ──────────┤                        │
  │                                                    │
  ├─ POST /v1/readings ──────────────────────────────► │  202 + taskId
  │                                                     │  （命中缓存则直接带 report）
  │◄──── taskId / pollAfterMs ─────────────────────────┤
  │                                                    │
  ├─ GET /v1/readings/{taskId} ──────────────────────► │  running + progress
  │◄──── {status:"running", progress:{done,total}} ────┤
  │           … 按 pollAfterMs 间隔重复 …               │
  │◄──── {status:"succeeded", report:{…}} ─────────────┤
  │                                                    │
  └─ DELETE /v1/readings/{taskId} ───────────────────► │  收工，别占着内存
```

**为什么排盘要单独一跳**：`bazi-jiedu` 不 import bazi_paipan 包、也不在运行时调 bazi-paipan，
两者的唯一耦合是 `chart` JSON 契约（见 `requirements.md` **ADR-01**）。
这个小程序侧看起来"多一跳"的代价，换来的是两个服务可以独立部署与升级。
嫌两跳麻烦就走第 9 节的 BFF 方案。

---

## 3. 用到的端点

解读服务（默认 8001）：

| 端点 | 用途 | 注意 |
| --- | --- | --- |
| `POST /v1/readings` | 提交任务 | 返回 **202**；命中缓存时直接 200 + 完整 `report`，**不必再轮询** |
| `GET /v1/readings/{taskId}` | 查状态 / 取报告 | 生成中**不含** `report` 字段，别写 `res.report.sections` 之类的取值 |
| `DELETE /v1/readings/{taskId}` | 清理 | 页面卸载时调，结果默认只留 30 分钟（`reportTtlSeconds: 1800`） |
| `GET /v1/readings/{taskId}/export` | 导出 md/html/json | `redact` **默认 true** |
| `GET /v1/meta` | 能力自检 | 接入期先调它，确认 `models.provider` 不是 `mock` |
| `GET /v1/sections` | 章节目录 | **不要写死章节 key**；三套章节集会随 `audience` 变 |
| `GET /health` | 健康检查 | 运维用 |

排盘服务（默认 8000）：

| 端点 | 用途 |
| --- | --- |
| `POST /v1/charts` | 排盘（主接口） |
| `GET /v1/cities?keyword=` | 城市名检索 —— **表单必接**，见 §4.3 |
| `GET /v1/lunar/convert` | 公历↔农历换算，做农历输入时用 |
| `GET /v1/meta` | 支持的日期范围、时间格式、性别取值 |

---

## 4. 两个"不显式传就一定出问题"的参数

### 4.1 流年窗口：**已从源头消除**（2026-10-13 更新）

**本节原先是一个真实发生过的缺陷的说明，现已不适用 —— 保留作历史记录。**

`bazi-paipan` 的 `annualLucks` 曾经默认自**出生年**起排 10 个流年（1986-11-04 出生 → 1986…1995），
而「大运流年概览」/「流年趋势」要讲的是**近几年**，两者没有交集；
那一节于是拿到空数据，**报告不报错、接口返回 200**，只是内容变得含糊其辞。

**现在**：排盘接口在调用方不传窗口时，默认就取「近期流年窗口」
（当前年前 1 年、后 4 年，共 6 个），窗口常量只在
`bazi-paipan/domain/calculators/luck_cycle.py` 定义一处。因此：

```javascript
// 不需要再传了。要确认当前口径就读 /v1/meta 的 annualWindow 字段。
```

客户端与前端**不再各自维护常量**，也就没有「改窗口时要两边一起改」这件事。
解读侧的 `annual_window()` 保留为**过滤边界**（独立后端不能假设输入一定排了近期窗口），
两处常量由仓库根 `scripts/check.sh` 比对，不一致即报错。

> 解读侧的第二道防线仍然有效：事实自己声明 `usable`，空内容会被预检拦下并在
> `meta.missingFacts` 里指名（形如 `流年列表（luck.annuals：无可用内容）`）。
> 那是"失败得诚实"，用来兜住**旧版排盘产出的 chart**。

### 4.2 真太阳时：默认已开，别关

`useTrueSolarTime` 默认 `true`。它做两件事：经度修正（每度 4 分钟）与均时差（±16 分钟）。
**只做经度修正会错一个时辰。** 实测：成都 10:05 出生，真太阳时 09:13:37。

除非用户明确要求按北京时间排盘，否则不要动它。

### 4.3 出生城市：宁可让用户重选，不要猜

城市匹配**不让别名参与模糊匹配** —— 拼错了不会"帮你猜一个最像的"，
而是直接报 `UNKNOWN_LOCATION`（HTTP 422）。

这对表单的含义是明确的：

- 用 `GET /v1/cities?keyword=` 做输入联想，让用户**从列表里选**，而不是自由手输；
- 真的匹配不上时，引导用户改用经纬度（`longitude` / `latitude`），这比继续猜城市名精确；
- 提示语要说人话：不要暴露"UNKNOWN_LOCATION"，说「没能识别这个出生地，请换个更常见的城市名」。

### 4.4 顺带：农历输入已经能用了

`calendar: "lunar"` 时 `birthTime` 的年月日按农历解读，闰月用 `lunarLeapMonth`
或直接写「1990年闰四月廿六」。实测农历「1986年十月初三 10:05」与公历
「1986-11-04 10:05」排出同一组四柱（丙寅 戊戌 壬子 乙巳）。

做农历表单时用 `GET /v1/lunar/convert` 做即时换算给用户确认，
比事后再算靠谱 —— 农历生日是相当多用户唯一记得的日期。

---

## 5. 为什么用轮询，而不是 SSE

服务端有 `GET /v1/readings/{taskId}/events` 的 SSE 端点，
但它的端点描述里就写着「**小程序与 Skill 请用轮询**」。这不是偷懒，是算过账：

**小程序没有 `EventSource`，也没有 `responseType: 'stream'`。** 能做，但要自己拼：

```javascript
// 大致长这样，但下面每一行都是坑
wx.request({ url, enableChunked: true, responseType: 'arraybuffer', enableHttp2: false, ... })
requestTask.onChunkReceived(res => { /* ArrayBuffer → UTF-8 → 按行切 SSE */ })
```

要付的代价：

| 坑 | 说明 |
| --- | --- |
| 必须 `enableChunked: true` + `responseType: 'arraybuffer'` | 两者缺一不可，且 `chunked` 与 HTTP/2 有兼容问题，要显式 `enableHttp2: false` |
| 要自己处理**跨块的 UTF-8 多字节字符** | 一个汉字被切成两个 chunk 是常态，不处理就是乱码 |
| Nginx 默认会缓冲 | 必须 `proxy_buffering off;` + `proxy_http_version 1.1;`，否则"流"会被攒成一次返回 |
| 开发者工具与真机行为不一致 | 很常见的现象是工具里流式、真机上一次返回 |
| 基础库要求 ≥ 2.20.1 | 低版本直接静默失效 |

**换到的东西是什么？** 只是"第几节生成好了"的进度条。
而报告要 90～150 秒，轮询间隔服务端在**受理时就给了**（`pollAfterMs`：
`detailed` 档 2500ms，其余 1500ms）—— 一次生成大约 **60～100 次轻量 GET**，
每次响应只有一个 `progress` 对象（几百字节）。

**结论：进度条的收益远小于上面这张表的成本。** 轮询。真想优化体验，
把力气花在「提交后允许用户离开页面，回来时从历史记录读结果」上。

> **一个要注意的接口不对称**：`pollAfterMs` **只在 `POST /v1/readings` 的 202 响应里给**，
> `GET /v1/readings/{taskId}` **不返回这个字段**（`TaskRecord.to_dict()` 里没有它）。
> 所以轮询循环拿不到"每次该等多久"的指示，只能沿用 202 那一次的值 ——
> 客户端务必把它存下来传进轮询循环（参考实现里的 `initialDelayMs`），
> 否则服务端按篇幅档位调间隔的意图就落空了。
>
> 顺带一提这也是个值得补的地方：从历史记录里恢复轮询的客户端（只有 taskId）
> 根本无从得知建议间隔。给 `GET` 也带上 `pollAfterMs` 是个小改动，收益明确。

---

## 6. 渲染：用结构化 JSON 自己画，别塞 HTML

报告本来就是**结构化数据**，小程序不该去解析 HTML：

| 方案 | 判断 |
| --- | --- |
| 直接渲染 `report` JSON | ✅ 推荐。`sections[].verdicts[].{verdict, because, counter}` 就是为版面设计的 |
| `export?format=html` | ❌ 小程序不能渲染 HTML。`rich-text` 只支持极受限的子集，报告里的 `details` / `dl` 全丢 |
| `export?format=markdown` | 仅供「复制/分享到别处」，不作为页面渲染路径 |

### 6.1 一个重要细节：`evidence` 不该下载

按 **ADR-17b**，`evidence` **只进 JSON 与校验链路，不进版面** ——
小程序一次也用不到它，却要为它付大部分流量。
（别和 ADR-17a 记混：17a 说的是"正文里不许出现字段名与评分"，是另一个约束。）

实测体积构成（1986 男命，life 集 6 节）：

| 部分 | 字节 | 占比 |
| --- | --- | --- |
| **整体 JSON** | 64.4 KB | 100% |
| ⤷ `sections[].evidence` | **45.0 KB** | **70%** |
| ⤷ 正文字段（`verdict`/`because`/`counter`/`summary`/`conclusion`） | 11.9 KB | 18% |
| ⤷ 其余（`chartSummary`/`disclaimer`/`meta`/术语表等） | 7.6 KB | 12% |

> 统计口径：紧凑序列化（无缩进）后的 UTF-8 字节数，即线上实际传输量；
> 每项用「删掉该字段后总量减少多少」测出，不是把子串长度相加
> —— 后者会把 JSON 的结构开销重复计入。

**只有正文是给用户看的，占 18%；`evidence` 占 70% 而小程序一次都用不到。**

两点说明：

- **`evidence` 的 45.0 KB 是精确值。** 它由 Python 推导，与模型无关 ——
  换 provider、换模型都不会变，所以这是一笔硬开销。
- **64.4 KB 的总量偏低。** 上面用的是 mock 生成的报告，正文比真实报告短
  （mock 约 3,300 字，真实报告约 7,200 字）。按比例折算，
  **真实报告 JSON 约 78 KB，其中 `evidence` 约占 57%**。
  这个 78 KB 是估计值；45.0 KB 与那 57% 的分母都来自实测。

**已实现**：`options.includeEvidence`，默认 **`false`**（不带依据）。
实测效果：**响应从 64.4 KB 降到 19.4 KB，省 70%** ——
一次生成只下载一次报告，看起来不多，但对小程序这种流量与内存都敏感的环境，
以及在弱网下等待「最后那一跳」的用户来说，这个开关很值。

> 默认取 `false` 而不是本文档早先建议的 `true`：服务上线前没有兼容包袱，而默认
> "带"意味着每个接入方都要记得关 —— 需要记得做的事一定会有人漏，漏掉的那一端
> 就是两三倍流量。要依据的显式传 `includeEvidence: true`。
>
> 按契约变更的规矩走了：`SECTION_SCHEMA_VERSION` `2.2.0 → 2.3.0`，
> `api-contract.md` 已同步。它是个**新字段**，别偷偷加 —— 升版本号这一步最容易漏，
> 而漏掉的后果不是报错，是"字段悄悄没了、服务端一声不响"（见 §11）。

### 6.2 渲染时的两个细节

- **`counter`（反证）可以有可以没有**，缺失不代表出错（ADR-18）。渲染时用
  `wx:if` 判空，不要因为某条断语没有反证就显示"数据缺失"。
- **`status !== 'ok'` 的章节要如实标注**「本节未能生成」，不要静默跳过 ——
  少一节和"这节没写"对读者的含义完全不同。
- **免责声明必须渲染**。`report.disclaimer.text` 是合规四件套之一，不是可选文案。

---

## 7. 部署清单

### 7.1 域名与证书

| 项 | 要求 |
| --- | --- |
| 协议 | HTTPS（`wx.request` 不接受 http） |
| 备案 | **域名必须经过 ICP 备案** |
| 形式 | 不能用 IP、不能用 localhost |
| 端口 | **可以配端口**（如 `https://api.example.com:8443`），但配了就只能请求该端口；不配端口时 URL 里连 `:443` 都不能写 |
| 子域名 | 不支持"配置父域名自动覆盖子域名"，逐个配 |
| 数量 | 每类最多 200 个 |

配置入口：小程序后台 → 开发 → 开发设置 → 服务器域名。
**开发期**可在开发者工具里勾「不校验合法域名」，但**上线前必须配好**，否则线上直接请求失败。

> 顺带一条捷径：用**微信云托管**部署时，小程序通过 `callContainer` 走私有协议调用，
> **无需配置通讯域名**。如果还没定部署方案，这条路能省掉域名 + 备案 + 证书三件事。

### 7.2 反向代理

`bazi-jiedu serve` 用的是标准库 HTTP 服务器，**不支持 HTTPS**，也不该直接对公网。
前面挂一层 Nginx/Caddy 终止 TLS：

```nginx
server {
    listen 443 ssl http2;
    server_name api.example.com;

    # 报告提交后是异步的，超时给宽一点；轮询本身很快
    proxy_read_timeout 120s;

    # 只有用 SSE 时才需要下面两行（见 §5，小程序不走这条路）
    # proxy_buffering off;
    # proxy_http_version 1.1;

    location / {
        proxy_pass http://127.0.0.1:8001;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
    }
}
```

### 7.3 鉴权（**必做**）

服务端没有鉴权，所以鉴权要在它前面做。三种做法，任选：

1. **网关闭环**：Nginx 层校验一个自定义 Header（如 `X-App-Token`），
   小程序请求时带上。简单，但 token 在小程序包里可被提取，只适合"挡住爬虫"这个目标。
2. **BFF 鉴权（推荐）**：小程序只调你自己的后端，后端用 `wx.login` 换 `openid`、
   查自己的用户表、再决定是否放行。这也是第 9 节推荐的架构。
3. **云托管 + 云调用**：`callContainer` 自带微信侧身份，天然不可伪造。

无论选哪种，**都还要再加一层按用户/IP 的限流** ——
服务端只有 `maxConcurrentTasks: 4` 的并发闸门，
它保护的是"服务不被压垮"，不是"账单不被刷爆"。

### 7.4 CORS 不用管

小程序没有 Web 的同源策略，`wx.request` **不受 CORS 限制**。
服务端那个 `--cors` 开关是给 Web 演示页用的，小程序侧无需理会。
（反过来说：**别因为"小程序能调"就以为接口是安全的** —— CORS 从来不是访问控制。）

---

## 8. 错误码处置

`wx.request` 的 `success` 对 4xx/5xx **也会触发**，必须自己判 `statusCode`。
参考实现里 `utils/jiedu.js` 已统一翻成带 `code` 的 `Error`。

下表**混了两个服务的错误码** —— 小程序要依次调排盘与解读，
两边的错误都得处理。前三条来自 **bazi-paipan**，其余来自 **bazi-jiedu**：

| code | HTTP | 来源 | 小程序该做什么 |
| --- | --- | --- | --- |
| `INVALID_BIRTH_INPUT` | 400 | bazi-paipan | 定位到具体输入框，提示用户改 |
| `UNSUPPORTED_DATE_RANGE` | 400 | bazi-paipan | 说明只支持 1900—2100 |
| `UNKNOWN_LOCATION` | 422 | bazi-paipan | 引导改选城市或改用经纬度（**可恢复，别提示"系统错误"**） |
| `INVALID_CHART` | 400 | jiedu | 内部问题（排盘结果不完整），上报 + 重试 |
| `INVALID_OPTION` | 400 | jiedu | 参数写错了，属开发期问题 |
| `TASK_NOT_FOUND` | 404 | jiedu | 本地缓存的 taskId 失效，重新提交 |
| `TASK_EXPIRED` | 410 | jiedu | 结果已清理，提示重新生成 |
| `CONTENT_BLOCKED` | 422 | jiedu | 展示原因，可换解读方式重试 |
| `RATE_LIMITED` | 429 | jiedu | **按 `Retry-After` 退避**，别立即重试 |
| `LLM_UNAVAILABLE` | 502 | jiedu | 稍后重试，别把重试次数烧完 |
| `GENERATION_FAILED` | 500 | jiedu | 展示 `warnings`，允许重试 |

> 解读侧的错误码全表在 `api-contract.md` 第 10 节。
> 另有一个 `INVALID_REQUEST`（400）来自**传输层与入口校验** ——
> 标准库适配器在 `Content-Length` 不是整数时就会回它（`stdlib_server.py`），
> Skill 入口的输入校验也用这个码。小程序正常请求不会遇到，
> **但兜底分支要留着**：未知 code 一律按"服务端问题 + 可重试"处理，
> 而不是掉进"未知错误"这种等于没提示的文案。

两条实践建议：

- **可恢复 vs 不可恢复要分开**。`UNKNOWN_LOCATION` 改一下城市就好了，
  当成"系统内部错误"提示会让用户直接放弃。
- **幂等**。提交时带 `clientRequestId`（同一份输入用同一个值），
  网络抖动导致的重复提交会返回同一个任务，而不是扣两次钱。

---

## 9. 两种架构：两跳直连 vs BFF

| | 两跳直连 | BFF（推荐） |
| --- | --- | --- |
| 小程序请求数 | 2 个域名、2 次提交 | 1 个域名、1 次提交 |
| 合法域名配置 | 2 个 | 1 个 |
| 出生时间/地点 | 在**客户端**经过两次传输 | 只到你的后端，不进小程序外发链路 |
| 鉴权 | 只能靠网关 header | 可绑 `openid`，能限流、能记账、能封号 |
| 额外成本 | 0 | 一个薄层（云函数即可） |

**建议 BFF**，理由是第 3 条：出生时间与地点是本项目唯一的高敏输入。
直连方案里它要在客户端多走一跳、多落一个网络日志，而 BFF 能把它收在你自己可控的边界内。

> 注意：`bazi-jiedu` 侧「不调 bazi-paipan」的约定**不约束 BFF**。
> BFF 是独立部署单元，它串起两个服务不违反那两个项目的解耦约定。

参考实现默认按**两跳直连**写（零新增后端即可跑通），
换 BFF 只需替换 `utils/jiedu.js` 里的 `fetchChart`（文件头有说明）。

---

## 10. 参考实现

```
examples/miniprogram/
├── utils/jiedu.js            API 客户端：请求包装、错误翻码、轮询、幂等
├── utils/jiedu.selftest.js   离线自测（桩掉 wx，纯 node 可跑）
└── pages/reading/
    ├── reading.js            表单 + 进度 + 错误处理
    ├── reading.wxml          结构化渲染（章节 / 断语 / 理由 / 反证 / 术语表）
    ├── reading.wxss
    └── reading.json
```

用法：把 `examples/miniprogram/` 里的内容拷进你的小程序工程，
**改 `utils/jiedu.js` 顶部的两个 baseUrl**，再把 `pages/reading` 注册进 `app.json`。

`utils/jiedu.js` 的每一条设计约束都在文件头写了理由 ——
**改之前先读那五条**，它们各自对应一个真实的踩坑点。

改完客户端跑一次自测（不需要小程序环境，也不需要联网）：

```bash
node utils/jiedu.selftest.js
```

它验四件靠读代码看不出来的事：排盘请求有没有带流年窗口、轮询会不会用服务端给的
间隔并在终态停下、429 有没有退避、`wx.request` 的 4xx 有没有被翻成错误码。
**其中「是否采用 pollAfterMs」是用耗时断言判的**（桩里给 5ms，若客户端忽略它
而用写死的 1500ms，耗时立刻露馅）—— 这条断言在开发时就抓到过一次真问题。

---

## 11. 已知边界

| 事项 | 说明 |
| --- | --- |
| **服务端没有鉴权** | 必须由网关或 BFF 补，见 §7.3。这是上线前的阻断项，不是优化项 |
| 任务结果只留 30 分钟 | 服务端任务表在内存，**重启即丢**（ADR-14 的已接受取舍）。小程序要想"历史记录"，得自己存，或等 `ReadingRepository` 落盘实现（ADR-15） |
| 不能水平扩容 | 任务状态在单实例内存里。多实例部署时轮询可能打到没有该任务的实例上 → 需要粘性会话或先实现共享存储 |
| `report` 只在终态返回 | 生成中的轮询响应里没有 `report` 字段，别提前取值 |
| `pollAfterMs` 只在 202 里给 | `GET` 不返回它，客户端得自己存；从历史记录恢复轮询时无从得知建议间隔（见 §5 末尾） |
| `evidence` 已可减掉 | 占响应体积 57%~70% 而小程序用不到；`options.includeEvidence` **默认 false**，即默认就不带，见 §6.1 |
| 农历 / 真太阳时 | 都已支持（实测农历与公历排出同一组四柱），测试覆盖见 `tests/` |
