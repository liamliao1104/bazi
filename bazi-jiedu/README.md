# bazi-jiedu

八字解读服务 —— 消费排盘结果，先由 Python 确定性地推导「可展示的依据」，再由大模型逐条给出**断语 + 理由**，产出**过程可追溯**的结构化报告。

> 定位互补：`bazi-paipan` 负责**算得准**（排盘），`bazi-jiedu` 负责**讲得清**（解读）。两者同级目录、完全解耦、可独立部署。

---

## 项目状态

| 阶段 | 状态 |
| --- | --- |
| 需求沟通与决策 | ✅ 已完成（21 项 ADR，见 `docs/requirements.md`） |
| 文档产出 | ✅ 已完成（需求 / 架构 / 接口契约 / 提示词工程） |
| 代码实现 | ✅ 已完成（四层结构，核心零依赖） |
| 测试与质量基线 | ✅ 434 项（+640 subtests），双环境全绿；`ruff` 零告警、`mypy --strict` 零错误（81 源文件） |
| 复现方式 | `./bootstrap.sh --dev` 装工具链 → `./scripts/check.sh` 跑完整自检基线 |

---

## 它解决什么问题

传统 AI 命理解读的通病是「只给结论、不给过程」—— 用户看到一段玄乎的断语，既不知道依据是什么，也无法验证真假。

`bazi-jiedu` 的做法是：

1. **算的归算**：五行力量、十神、藏干、旺衰、生克关系全部由 Python 算出，每一条都带来源（`chart` 字段路径或规则 ID）。
2. **讲的归讲**：大模型只负责解释这些事实意味着什么，并且**每一条推理步骤都必须引用具体的事实 ID**。
3. **可校验**：服务端检查模型引用的 ID 是否真实存在 —— 引用不存在的事实即判定为幻觉并触发定向重试。

于是报告里的每一条判断都长成同一副样子 —— **断语 + 理由**，理由后面挂着它引用的事实；当这条断语存在反例时，再补一句**反证**：

```
                 ┌─ 断语：你属于"身旺"的一类（模型表述）
  依据（Python）─┤
                 └─ 理由：月令得令，且天干有比劫帮扶（引用事实 ID）
                    └─ 反证：唯一可议之处是时支泄身（可选，见 ADR-18）
```

反证是**可选**的：定义性的判断（"日柱天干乙代表你"）本来就提不出反例，此时留空即可 —— 提示词明说不要硬凑。所以"某一节一条反证都没有"是正常状态，不是缺陷。

报告正文**不出现字段名、评分、权重、百分比**（ADR-17a）：这些是内部数据，读者要看的是结论和它的理由，不是推导过程的中间变量。

---

## 核心特性

| 特性 | 说明 |
| --- | --- |
| **零第三方依赖** | 核心运行时 `dependencies = []`，HTTP 调用用标准库 |
| **断语可追溯** | 每条理由都引用具体事实 ID；引用不存在的事实判为幻觉并触发定向重试 |
| **依据按需返回** | `sections[].evidence` **默认不返回**：它由 Python 推导、占响应体积约 57%~70%，而只有校验链路与机器消费方用得到（版面与小程序的读者看不到也不需要）。要它显式传 `options.includeEvidence: true`。CLI、Skill 与 `/export` 默认仍给完整依据 —— 它们本来就是机器消费方 |
| **读者适配** | `--audience` 一个开关同时决定「用哪套章节集」「要不要解释术语」「用什么语气」 |
| **可插拔章节** | 新增分析维度 = 注册一个章节插件，不改既有代码（三套章节集就是这么加的） |
| **可插拔生成策略** | 分段生成（默认）与两阶段生成，同一套契约 |
| **可插拔存储** | 默认不落盘；预留 SQLite / 云数据库接口 |
| **多入口一致** | REST（标准库 / FastAPI）、CLI、Skill 共用同一内核 |
| **指纹匿名化** | 命盘指纹不含出生时间与地点，可安全用于缓存键与日志 |
| **合规内建** | 免责声明 + 双层内容安全 + 全链路 PII 防护 + 脱敏导出 |

---

## 快速开始

```bash
# 0. 安装（可编辑模式：改 src/ 立即生效）
pip3 install --user -e .

# 1. 配置密钥：复制模板，只改一行。
#    也可以改用环境变量 —— 环境变量优先级更高。
cp .env.example .env && ${EDITOR:-vi} .env      # 填 BAZI_JIEDU_ZHIPU_API_KEY

# 1b. 可选但推荐：确认账号能用哪些型号。
#     型号不是「存在就能用」——有些需要单独开通，未开通时返回 403 + code 1220，
#     而那个错误要到主力档真正失败时才暴露。这个脚本提前问清楚。
python tools/probe_models.py

# 1c. 可选：觉得生成太慢时，先量一遍再动手（换模型/改层数后复测同一命令即可）。
#     走生产代码路径真实调用，会计费：单节约 5 千 token、整份约 3.5 万/模型。
python tools/bench_latency.py --models glm-4.6,glm-4.5-air --sections life_blueprint

# 2. 拿到一份排盘结果。本项目**不自行排盘**，排盘永远由 bazi-paipan 负责。
cd ../bazi-paipan
PYTHONPATH=src python3 -m bazi_paipan cast \
  --time "1990-05-20 14:30" --gender 女 --city 杭州 \
  --format json > /tmp/chart.json

# 3. 生成解读报告
cd ../bazi-jiedu
bazi-jiedu read --chart /tmp/chart.json --out 报告.md

# 3b. 想要能直接用浏览器打开的报告：换成 html 格式。
#     产物是单文件、无外部资源，可以离线打开、当附件发出去。
bazi-jiedu read --chart /tmp/chart.json --format html --out 报告.html

# 4. 启动 HTTP 服务（默认 8001）
bazi-jiedu serve --port 8001
```

不想起两个进程时，用 `--chart-api` 让解读服务自己取排盘结果：

```bash
# 先在 bazi-paipan 目录：PYTHONPATH=src python3 -m bazi_paipan serve --port 8000
bazi-jiedu read --chart-api http://localhost:8000 \
  --time "1990-05-20 14:30" --gender 女 --city 杭州
```

`--time/--gender/--city` 必须与 `--chart-api` 同时出现：本项目不做排盘，
单独给出这三项没有意义 —— CLI 会直接拒绝，而不是假装能算。

常用选项：

| 选项 | 用途 |
| --- | --- |
| `--audience beginner` | 读者类型（默认 `beginner`）。同时决定用哪套章节集与什么语气：`beginner` → 人生维度，`practitioner` → 分析手法，`fun` → 趣味解读 |
| `--sections overview,elements` | 只生成指定章节，逗号分隔；不指定则由 `--audience` 决定该套章节集（可跨集取用，用 `bazi-jiedu sections` 查全部 key） |
| `--length detailed` | 篇幅档位：`brief` / `standard` / `detailed` |
| `--out 报告.md` | 写入文件（默认打印到标准输出） |
| `--format markdown\|html\|json\|text` | 输出格式（`html` 为单文件自包含网页） |
| `--no-verdicts` | 只留总断与收尾，不返回逐条断语理由 |
| `--no-terms` | 不返回术语表（`beginner` 与 `fun` 默认会带，`practitioner` 本来就不带） |
| `--redact` | 输出脱敏版（隐去出生时间与地点） |
| `--no-cache` | 绕过报告缓存，强制重新生成 |

没有 Key 也想先看看报告长什么样：`BAZI_JIEDU_LLM=mock bazi-jiedu read --chart /tmp/chart.json`
（离线假模型：不联网、不要凭据，结构完整但正文是占位文本，报告会如实声明这一点）。

Python 内调用：

```python
from bazi_jiedu.application.service import create_default_service
from bazi_jiedu.application.dto import ReadingRequest

service = create_default_service()
request = ReadingRequest.from_mapping({"chart": chart_dict, "audience": "beginner"})
report = service.read(request)              # 同步；异步用 service.submit() 拿 taskId 轮询

section = report.sections[0]
print(section.summary)                      # 本节总断
for v in section.verdicts:                  # 逐条：断语 + 理由 + 引用的事实 + 可选反证
    print(v.verdict, "｜", v.because, "｜", v.basedOn, "｜", v.counter)
print(section.conclusion)                   # 本节收尾
print(section.evidence)                     # 可展示的依据链
print(report.redacted().to_dict())          # 脱敏版（JSON 导出与 Markdown 渲染共用这一份实现）
```

---

## 文档

| 文档 | 内容 |
| --- | --- |
| [需求规格](./docs/requirements.md) | 项目定位、21 项决策记录、功能/非功能需求、验收标准 |
| [架构设计](./docs/architecture.md) | 四层结构、端口契约、事实推导引擎、章节插件、异步编排、缓存与降级 |
| [接口契约](./docs/api-contract.md) | 全部端点、请求/响应结构、`ReadingReport` Schema、错误码 |
| [提示词工程](./docs/prompt-design.md) | 系统提示词模板、事实注入格式、输出校验、安全防线、成本优化 |
| [小程序接入](./docs/miniprogram.md) | 域名/备案/HTTPS 约束、轮询而非 SSE 的理由、必须显式传的三个参数、鉴权与部署清单 |
| [趣味解读方案](./docs/proposal-fun-reading.md) | 第三套章节集的评估过程与落地偏差记录（已实施） |
| [生成耗时](./docs/perf-latency.md) | 端到端实测基线（现状 100 秒）、层结构为何是瓶颈、压到 30 秒的路径与代价 |

---

## 架构一览

```
src/bazi_jiedu/
├── domain/          命理知识与确定性推导（零依赖）
│   ├── constants.py    干支五行表、章节集定义、三个版本常量
│   ├── conventions.py  命理口径声明（供报告末尾标注）
│   ├── redaction.py    PII 脱敏 —— 全项目唯一一份实现
│   ├── models/         chart_view / evidence / report
│   ├── inference/      foundation / elements / strength / relations /
│   │                   ten_god_pattern / yong_shen / palace / luck
│   └── sections/       16 个章节插件（三套：6 + 6 + 4）+ 注册表
│                       共用事实清单在 _shared_facts.py
├── application/     用例编排
│   ├── ports.py     LLMProvider / ReadingRepository / TaskStore / ReportCache / ContentGuard
│   ├── prompting.py 提示词组装
│   ├── validate.py  输出校验 + 引用幻觉检测
│   ├── runner.py    分层并发调度
│   ├── service.py   唯一组合根
│   └── strategies/  sectioned（默认） / skeleton_first
├── infrastructure/  智谱客户端 / 内容安全 / 内存缓存与任务表 / 日志
└── interfaces/      REST 内核 / stdlib / FastAPI / CLI / Skill / Markdown 渲染
```

依赖方向严格单向向内：`interfaces → application → domain ← infrastructure`。
唯一组合根：`application/service.py::create_default_service()`。

---

## 报告章节

章节有**三套**，回答的是**同一个命盘的三种讲法**（ADR-19 / ADR-20）。注册表装的是三套的并集（16 节），
具体生成哪一套由 `--audience` 决定 —— 也可以混着用 `--sections` 自己挑。

**`life` —— 人生维度**（`--audience beginner`，默认）

| 顺序 | key | 标题 |
| --- | --- | --- |
| 1 | `life_blueprint` | 命盘速览 |
| 2 | `life_character` | 我是什么样的人 |
| 3 | `life_energy` | 我的心力节奏 |
| 4 | `life_career` | 事业与才华 |
| 5 | `life_relations` | 感情与家人 |
| 6 | `life_stages` | 人生各阶段 |

**`analytical` —— 分析手法**（`--audience practitioner`）

| 顺序 | key | 标题 |
| --- | --- | --- |
| 1 | `overview` | 命盘总览与四柱结构 |
| 2 | `elements` | 五行力量与日主旺衰 |
| 3 | `ten_gods` | 十神格局与性格特质 |
| 4 | `yong_shen` | 用神喜忌与调候 |
| 5 | `relatives` | 六亲宫位 |
| 6 | `luck_overview` | 大运流年概览 |

**`fun` —— 趣味解读**（`--audience fun`）

| 顺序 | key | 标题 |
| --- | --- | --- |
| 1 | `fun_persona` | 性格底色 |
| 2 | `fun_study_career` | 学业与事业 |
| 3 | `fun_love_family` | 感情与家庭 |
| 4 | `fun_trend` | 流年趋势 |

三套不是"新版取代旧版"：命理师核对的是推算链条，看 `analytical` 才顺手；新手关心的是"这对我意味着什么"，
看 `life` 才读得进去；随手翻翻、只想听人话的读者看 `fun`。用一套去打三类读者，必然有两边难受。

`fun` 集只有 4 节是**刻意的**，理由不是"内容少"而是**层数**：它的两个根节点
（`fun_persona` / `fun_trend`）之间没有叙述依赖，所以分层只有 2 层，
而耗时按「层数 × 单节耗时」估算 —— 硬凑成 6 节 3 层会让全局耗时 +50%。

三套的**合规底线完全相同**（尤其是「不得对具体亲属做人格判断」「不得预测具体事件」这两条），
趣味集只是语气不同，另外多一条「不许星座化」。另外 `life_character` / `fun_persona` 等
讲同一批议题的章节**共用同一份事实清单**（`sections/_shared_facts.py`），
避免两边各自演化后悄悄分叉。

`life_career` / `life_relations` 与它们的趣味版对应章节本期**只给概览**（事实基础还不够支撑细断），
报告会如实标注这一点，不会用空话填满篇幅。

新增专题（财富、健康等）本期不实现，但扩展点已就位（见架构文档第 6 节）。

---

## 配置

全部通过环境变量注入，前缀 `BAZI_JIEDU_`；也可以写进项目根的 `.env`
（**环境变量压过 `.env`** —— `.env` 是本机默认值，不是覆盖部署配置的手段）。
完整列表见 [架构文档第 12 节](./docs/architecture.md#12-配置项)。

两条部署时容易踩的：

- **`BAZI_JIEDU_ENABLE_THINKING=false` 应当显式设置。** `glm-4.6` 的账号侧默认是"开"，
  实测同一节里思维链吃掉 **87%** 的 `max_tokens`（单节 105 秒 vs 关掉后 27 秒）。
  预算被吃光意味着 `detailed` 篇幅档必然截断，而截断后的响应只有思维链、没有正文，
  会被判失败并触发整条降级链。`.env.example` 里已经写好这一行。
- **模型型号不是"存在就能用"。** 有些型号需要在控制台单独开通，未开通时返回
  `403 + code 1220` —— 而那个错误要到主力档真正失败的那一刻才暴露。
  用 `python tools/probe_models.py` 提前问清楚（退出码 0 表示当前配置可用）。

> **密钥纪律**：API Key 只从环境变量或 `.env` 读取，绝不写进代码、配置、文档、测试或日志。
> 仓库只提供 `.env.example`（仅变量名与占位符），`.env` 已加入 `.gitignore`。

---

## 部署到公网前：账单保护

`bazi-jiedu` **默认不鉴权、不限流、不限预算** —— 这是为了让本地开发和 Web 端
一配就能跑（Web 走公网直连，拿不到 `X-WX-OPENID`，默认开启鉴权会让它全线 401）。
代价是服务对任何能访问到地址的人开放，所以 `serve` 启动时会打醒目警告。

上线前请逐项确认：

| 想解决什么 | 配置 | 说明 |
| --- | --- | --- |
| 谁能调 | `BAZI_JIEDU_AUTH_MODE` | `wx-openid`（小程序云托管）/ `token`（Web、自建）。**对全部 `/v1` 端点生效**；`/` 与 `/health` 恒匿名，保证还没配凭据时也能问出服务活没活 |
| 单个人刷得太快 | `BAZI_JIEDU_RATE_LIMIT_SECTION_UNITS` | 按**章节单元**计，不按次数计。一次请求最多 16 节、每节最多 3 次尝试（最坏 48 次模型调用），按次数计会让防护力缩水数十倍 |
| 整体额度被烧光 | `BAZI_JIEDU_DAILY_TOKEN_BUDGET` | 最后一道闸门。触顶整体熔断，按自然日重置；用量随时可从 `GET /health` 的 `runtime.admission.tokensSpentToday` 读到 |
| 省掉 87% 的预算 | `BAZI_JIEDU_ENABLE_THINKING=false` | 见上一节，成本为零、见效最快 |

额度采用**预留 → 结算**：提交时按 `章节数 × TOKEN_RESERVE_PER_SECTION` 先占额
（在途任务也计入），完成后用报告的真实 `totalTokens` 结算，多退少补。
命中缓存不占额度。两个闸门分别返回 `429 RATE_LIMITED` 与 `429 QUOTA_EXCEEDED`，
都带 `Retry-After` —— 前者是"退避几秒"，后者是"今天别试了"。

> 边界：准入状态在单实例内存里，与任务表同根因。**单实例部署时自洽；
> 要水平扩容，限流与任务表必须一起外置**，否则实际额度会变成「配置值 × 实例数」。

---

## 合规声明

- 本服务输出的内容由人工智能生成，**仅供文化研究与娱乐参考**，不构成医疗、投资、法律、婚姻或职业决策建议。
- 服务端默认**不持久化**任何出生信息与报告内容。
- 日志与任务表中仅保留匿名命盘指纹，不含出生时间、姓名与精确地点。
- 所有输出经内容安全策略检查，拦截疾病/灾祸/死亡断言与宿命论表述。
- 报告会明确标注所采用的命理口径，以及该口径存在流派分歧的事实。

---

## License

MIT
