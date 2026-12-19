# bazi-jiedu 架构设计

本文说明 `bazi-jiedu` 的分层结构、端口契约、事实推导引擎、生成编排与关键取舍。
阅读前建议先看 [需求规格](./requirements.md)。

---

## 1. 设计目标与硬性约束

| 目标 | 落地手段 |
| --- | --- |
| **分层清晰** | 四层目录，每层职责单一，与 `bazi-paipan` 同构 |
| **扩展性强** | 新增分析维度 = 注册一个章节插件，不改既有代码 |
| **低耦合** | 核心零第三方依赖；LLM / 存储 / 内容安全全部走 `Protocol` 端口 |
| **推导透明** | 依据由 Python 算出，模型只做推理与表述；每条断语的理由必须引用依据 ID。呈现上合并为「断语 + 理由」（ADR-17） |
| **读者适配** | 三套章节集并存（分析手法 / 人生维度 / 趣味解读），同一个 `audience` 字段既决定术语解释方式、也决定默认用哪一套（ADR-19 / ADR-20） |
| **多入口一致** | 所有入口共用同一个 `ReadingService` 与同一个路由内核 |
| **可水平扩容** | 任务表与缓存接口外置化，默认内存实现，可换 Redis / DB |

硬性约束（不可打破）：

1. `dependencies = []` —— 核心运行时零第三方依赖，HTTP 客户端用标准库 `urllib`。
2. **依赖方向严格单向向内** —— 外层可依赖内层，内层永不反向依赖外层。
3. **领域层不知道 HTTP、不知道 JSON、不知道大模型、不知道异步** —— 只承载命理规则与数据结构。
4. **不 import `bazi_paipan` 包** —— 与 `bazi-paipan` 的耦合只存在于数据契约层。

---

## 2. 分层与职责

```
services/jiedu/
├── pyproject.toml
├── README.md
├── docs/
│   ├── requirements.md          需求规格与决策记录
│   ├── architecture.md          本文
│   ├── api-contract.md          接口契约与 JSON Schema
│   └── prompt-design.md         提示词工程与知识注入
├── src/bazi_jiedu/
│   ├── __init__.py              __version__ 等
│   ├── __main__.py              python -m bazi_jiedu 入口
│   ├── domain/                  领域层：命理知识与确定性推导，零依赖
│   │   ├── errors.py            领域异常 + 错误码
│   │   ├── constants.py         三套章节集、宫位表、十神组合模式表、口径常量
│   │   ├── conventions.py       口径登记表（描述每种流派取法）
│   │   ├── redaction.py         PII 递归剥离（唯一一份脱敏实现）
│   │   ├── models/
│   │   │   ├── chart_view.py    排盘 JSON 的只读视图（不复制业务逻辑）
│   │   │   ├── evidence.py      证据包：Fact / Basis / EvidenceBundle
│   │   │   └── report.py        ReadingReport / SectionResult / Verdict / Disclaimer
│   │   ├── inference/           确定性推断引擎（本项目核心增量）
│   │   │   ├── base.py          推断规则协议 + 规则注册表（拓扑排序）
│   │   │   ├── foundation.py    四柱 / 历法语义 / 神煞空亡（直接引用型）
│   │   │   ├── elements.py      五行力量分布
│   │   │   ├── strength.py      日主旺衰（得令 / 得地 / 得势）
│   │   │   ├── ten_god_pattern.py 十神计数与格局倾向（月令本气定格局）
│   │   │   ├── relations.py     五行生克制化、合冲刑害
│   │   │   ├── yong_shen.py     用神喜忌（扶抑为主、调候为辅）
│   │   │   ├── palace.py        六亲宫位映射
│   │   │   └── luck.py          大运流年
│   │   └── sections/            章节插件（未来的扩展点）
│   │       ├── base.py          ReadingSection 协议 + SectionRegistry + 分层
│   │       ├── _shared_facts.py 跨集共用的事实清单（life_* 与 fun_* 引用同一份）
│   │       ├── overview.py      ┐
│   │       ├── elements.py      │
│   │       ├── ten_gods.py      │
│   │       ├── yong_shen.py     │ analytical 集（分析手法，6 节）
│   │       ├── relatives.py     │ 命理师的读盘顺序
│   │       ├── luck_overview.py ┘
│   │       ├── life_blueprint.py  ┐
│   │       ├── life_character.py  │
│   │       ├── life_energy.py     │ life 集（人生维度，6 节）
│   │       ├── life_career.py     │ 新手的提问顺序
│   │       ├── life_relations.py  │
│   │       ├── life_stages.py     ┘
│   │       ├── fun_persona.py       ┐
│   │       ├── fun_study_career.py  │ fun 集（趣味解读，4 节）
│   │       ├── fun_love_family.py   │ 轻松但不轻浮
│   │       └── fun_trend.py         ┘
│   ├── infrastructure/          基础设施层：实现应用层声明的端口
│   │   ├── config.py            环境变量 / .env → Settings（含取值校验）
│   │   ├── http.py              标准库 urllib 的薄封装（超时/头部/解码）
│   │   ├── llm/
│   │   │   ├── zhipu.py         智谱 HTTP 客户端（urllib，含超时与计量）
│   │   │   ├── mock.py          测试用确定性实现（离线全绿的基础）
│   │   │   └── missing_key.py   缺凭据实现：构造通过、调用时报错
│   │   ├── guard/
│   │   │   ├── rules.py         关键词/正则黑名单规则引擎
│   │   │   ├── composite.py     多道审核串联
│   │   │   └── zhipu_moderation.py  可选的服务层内容安全审核
│   │   ├── store/
│   │   │   ├── memory_tasks.py  内存任务表（含 TTL 清理）
│   │   │   ├── memory_cache.py  内存 LRU + TTL 报告缓存
│   │   │   └── null_repository.py 默认不落盘实现
│   │   └── obs/
│   │       ├── logging_setup.py 日志装配（默认挂载 PII 过滤器）
│   │       └── redact.py        PII 脱敏（日志过滤器）
│   ├── application/             应用层：用例编排
│   │   ├── ports.py             应用层声明的端口（LLM/仓储/任务表/审核/时钟）
│   │   ├── dto.py               ReadingRequest 归一化
│   │   ├── prompting.py         提示词组装（领域知识 + 输出约束）
│   │   ├── json_output.py       LLM 输出的严格 JSON 解析与修复
│   │   ├── validate.py          输出校验（schema + 引用幻觉检测 + 反证）
│   │   ├── strategies/
│   │   │   ├── base.py          GenerationStrategy 协议 + 重试/降级链
│   │   │   ├── sectioned.py     分段生成（默认）
│   │   │   └── skeleton_first.py 两阶段生成
│   │   ├── service.py           ReadingService 门面 + create_default_service()
│   │   └── runner.py            后台任务执行器（线程池 + 信号量）
│   └── interfaces/              接口层：薄壳
│       ├── api/
│       │   ├── router.py        框架无关内核 handle()
│       │   ├── stdlib_server.py 标准库 HTTP 服务器
│       │   └── fastapi_app.py   可选 FastAPI 适配器（模块级受控导入）
│       ├── cli.py               命令行入口
│       ├── render.py            结构化报告 → Markdown
│       └── skill.py             Skill 适配器（JSON in / JSON out）
├── web/                         ⏳ 未实现：极简演示页（纯静态）
├── tools/
│   └── probe_models.py          探测账号实际可用的模型型号（开发期工具）
└── tests/
    ├── fixtures/                真实排盘 JSON 快照
    ├── refdata.py               手工推演的期望值
    ├── support.py               公共设施（offline_service 等）
    └── test_*.py
```

### 2.1 domain —— 领域层

**唯一职责：承载命理知识与确定性推导规则。** 不知道调用方是谁，不关心结果怎么传输，不知道有大模型。

| 模块 | 内容 |
| --- | --- |
| `constants.py` | 三套章节集与它们的映射、语气映射、四柱宫位表、十神组合模式表、五行生克关系表、调候表、三个版本常量 |
| `models/chart_view.py` | 对排盘 JSON 的**只读视图**，只做字段定位与类型归一，不含任何命理规则 |
| `models/evidence.py` | `Fact` / `Basis` / `EvidenceBundle` —— 事实与依据的载体 |
| `models/report.py` | `ReadingReport` / `SectionResult` / `Verdict` / `EvidenceItem` / `Term` / `Disclaimer` |
| `redaction.py` | PII 递归剥离。**全项目只有这一份脱敏实现**，JSON 导出与 Markdown 渲染都走它 |
| `inference/` | 确定性推断引擎，每个规则独立成模块，通过注册表编排 |
| `sections/` | 章节插件：决定每节"要讲什么、需要哪些事实、有哪些额外约束" |
| `conventions.py` | 口径登记表，每个有分歧的推断必须挂一个口径 ID |

**领域层不引用任何外部依赖**，也不引用应用层。它是纯函数式的：输入证据，输出证据。

### 2.2 infrastructure —— 基础设施层

实现应用层声明的端口。所有"脏活"都在这里：HTTP、重试、JSON 修复、正则、TTL 清理、日志脱敏。

**唯一的第三方依赖风险点在这里**，且被隔离在实现类内部。核心包 `dependencies` 仍为空。

### 2.3 application —— 应用层

用例编排：归一化输入 → 推导证据 → 选择策略 → 驱动 LLM → 校验输出 → 组装报告 → 落地缓存。

**端口声明在 `application/ports.py`**，而不是像 `bazi-paipan` 那样放在领域层。理由：`bazi-paipan` 的端口（节气、太阳黄经）是**领域知识本身的依赖**；而大模型、任务表、缓存、内容审核是**用例的执行手段**，不是命理规则的一部分。把 LLM 端口放进领域层，会让领域层"知道世界上存在大模型"，反而破坏纯净性。

### 2.4 interfaces —— 接口层

薄壳。零业务逻辑。与 `bazi-paipan` 一致地提供框架无关路由内核 `handle(method, path, query, body) -> Response`，FastAPI / 标准库服务器 / 云函数 / Skill 都只是给这个内核套壳。

---

## 3. 依赖关系图

```
                    ┌──────────────────────────────┐
                    │        interfaces            │
                    │  REST内核 / stdlib / FastAPI  │
                    │  CLI / Skill / MD 渲染        │
                    └───────────────┬──────────────┘
                                    │
                    ┌───────────────▼──────────────┐
                    │        application           │
                    │  ReadingService（唯一门面）    │
                    │  策略 / 提示词 / 校验 / 编排    │
                    │  ports.py（端口声明）          │
                    └───────────────┬──────────────┘
                                    │
                    ┌───────────────▼──────────────┐
                    │           domain             │
                    │  证据包 / 推断引擎 / 章节插件   │
                    │  纯命理规则，零依赖            │
                    └───────────────▲──────────────┘
                                    │ 实现端口，单向注入
                    ┌───────────────┴──────────────┐
                    │       infrastructure         │
                    │  智谱客户端 / 内容安全 / 缓存   │
                    │  任务表 / 脱敏 / 空仓储         │
                    └──────────────────────────────┘
```

- `interfaces → application → domain` 是编译期依赖。
- `infrastructure` 实现 `application/ports.py` 的协议，**由组合根注入**，`domain` 与 `application` 都不 import 它（`create_default_service()` 内部除外）。
- 唯一组合根：`application/service.py::create_default_service()`。

---

## 4. 端口契约

```python
# application/ports.py

class LLMProvider(Protocol):
    """大模型提供方。"""
    def complete(self, request: LLMRequest) -> LLMResponse:
        """单次补全。实现方负责超时、重试、计量。"""

    def ensure_ready(self) -> None:
        """确认"现在真的能生成"，不能就抛 `ConfigurationError`。

        **这是异步接口失败时机的关键，不是可选的便利方法。**
        `POST /v1/readings` 是"提交 + 轮询"，若缺凭据只在 `complete()` 里报错，
        调用方会先拿到 202（一个货真价实的成功回执）再让任务在后台失败 ——
        表面接单、单全废。提交前问一句，才能第一时间回 503。
        """

class ContentGuard(Protocol):
    """内容安全审核。"""
    def check(self, text: str, *, section_key: str) -> GuardResult: ...

class ReadingRepository(Protocol):
    """报告仓储。默认空实现（不落盘）；未来可换 SQLite / 云数据库。

    查询主键刻意是 `cache_key` 而不是报告 ID —— "同盘复用"才是持久化的首要目的。
    """
    def save(self, report: ReadingReport, *, cache_key: str) -> None: ...
    def find_by_cache_key(self, cache_key: str) -> ReadingReport | None: ...
    def delete(self, report_id: str) -> None: ...

class TaskStore(Protocol):
    """异步任务表。默认内存实现。"""
    def create(self, record: TaskRecord) -> None: ...
    def get(self, task_id: str) -> TaskRecord | None: ...
    def update(self, task_id: str, **changes: Any) -> None: ...
    def purge_expired(self, now: datetime) -> int: ...

class ReportCache(Protocol):
    """报告缓存（LRU + TTL），用于同盘复用。"""
    def get(self, key: str) -> ReadingReport | None: ...
    def put(self, key: str, report: ReadingReport) -> None: ...
    def purge_expired(self, now: datetime) -> int: ...

class AdmissionController(Protocol):
    """准入控制：按身份的限流 + 全实例的每日 token 预算。

    两把闸门放同一个端口，是因为它们共享同一份"当前用掉了多少"的状态；
    拆成两个端口就得让两处各持一份计数，而两份计数迟早不一致。

    刻意是「预留 → 结算」而不是「检查 → 计数」：后者防不住并发 ——
    同时进来的请求会一起通过，熔断恰好在最需要它的时候失守。
    """
    def reserve(self, identity: str, units: int) -> Reservation:
        """占额。超限即抛 `RateLimitedError` / `QuotaExceededError`。"""
    def settle(self, reservation: Reservation, tokens: int) -> None:
        """按实际用量结算：预留 → 实耗，多退少补。"""
    def release(self, reservation: Reservation) -> None:
        """退还预留（生成压根没发生）。"""
    def snapshot(self) -> dict[str, Any]:
        """观测快照，供 `/health` 与 `/v1/meta` 使用。"""

@dataclass(frozen=True, slots=True)
class AuthPolicy:
    """鉴权策略：由组合根从配置装配，路由层据此解析调用者身份。

    附在服务上而不是让路由层自己读配置 —— `handle()` 是框架无关的内核，
    测试与嵌入场景会直接调用它，它不该反过来去读环境变量。
    """
    mode: str = "none"    # none / wx-openid / token
    token: str = ""

class GenerationStrategy(Protocol):
    """生成策略。"""
    key: ClassVar[str]
    def generate(self, job: GenerationJob, sink: ProgressSink) -> ReadingReport: ...
```

**关键点**：`LLMRequest` / `LLMResponse` 是纯数据结构（dataclass），不是任何 SDK 的类型。这样换厂商只需新增一个实现类。

**`TaskStore.update(task_id, **changes)` 是原子写语义** —— 这是可水平扩容的前提：
换成 Redis 实现时，这条语义正好映射到 `HGETALL` + `HSET`，不需要调用方改一行。

---

## 5. 事实推导引擎

这是本项目相对排盘引擎的**核心增量**，也是"展示推导过程"能否成立的根基。

### 5.1 事实与依据的数据模型

> 标题曾经叫「三段式数据模型」—— 那个说法来自被 ADR-17 取代的形态（依据 / 推理 / 结论三段）。
> 数据模型本身（`Fact` + `Basis`）一直没变，变的只是它在报告里的呈现方式：
> 结构与依据合并成一条**断语 + 理由**。名字跟着旧形态走，会让读的人以为这里还有三段。

```python
@dataclass(frozen=True, slots=True)
class Basis:
    """一条依据。可展示、可校验、可追溯。"""
    type: str          # 依据类别：得令 / 得地 / 得势 / 月令本气 / 通根 / 生扶 / 调候 ...
    holds: bool        # 该依据是否成立
    detail: str        # 中文说明，直接展示给用户
    source: str        # 溯源：规则 ID（rule:strength.month_command）或 chart 字段路径
    weight: float | None = None      # 在量化判定中的贡献
    convention: str | None = None    # 该条依据所依据的口径 ID

@dataclass(frozen=True, slots=True)
class Fact:
    """一条确定性事实。"""
    id: str            # 全局唯一、可被断语理由引用的 ID，如 "strength.dayMaster"
    label: str         # 中文名：日主旺衰
    value: Any         # 结构化取值：{"level": "偏弱", "score": 34.5}
    basis: tuple[Basis, ...]         # 支撑该事实的依据链
    source: str                      # 直接引用型填 chart 字段路径；派生型填规则 ID
    convention: str | None           # 口径
    confidence: Confidence           # exact（直接引用） / derived（规则推导）
    usable: bool = True              # 该事实**是否有可用的内容**（见 5.4）
```

`Confidence` 是 `Literal["exact", "derived"]`，不是裸 `str` —— 取值只有两种，
用字面量类型能让 mypy 在构造事实时就卡住拼写错误，而不是等到校验层比对字符串。

### 5.2 事实来源分两类

| 类别 | confidence | 处理方式 | 示例 |
| --- | --- | --- | --- |
| **直接引用** | `exact` | 从 chart JSON 原样取出，`source` 写字段路径 | 四柱干支、十神、藏干、纳音、空亡、神煞、五行权重 |
| **规则派生** | `derived` | 由本项目规则计算，`source` 写规则 ID | 日主旺衰、格局、用神喜忌、十神组合、生克关系链、宫位关系 |

> 原则：**能在 Python 里算准的，绝不交给模型算。** 模型只做"这些事实意味着什么"的推理与表达。

### 5.3 推断规则协议

```python
class InferenceRule(Protocol):
    key: ClassVar[str]                     # 规则 ID，如 "strength"
    label: ClassVar[str]                   # 中文名
    requires: ClassVar[tuple[str, ...]]    # 依赖的其它规则 key，拓扑排序后执行
    convention: ClassVar[str | None]       # 本规则所依据的口径 ID
    def run(self, view: ChartView, facts: FactTable) -> FactTable: ...
```

`FactTable` 是 `dict[str, Fact]` 的轻量包装。规则之间通过 key 取用彼此产出，注册表在启动时做**拓扑排序**并检测环。

**为什么这样设计**：新增一个推断规则（例如未来要加"纳音格局"）只需写一个类并注册，不改任何既有代码；且规则之间的依赖关系是显式声明的，不会出现隐式耦合。

### 5.4 证据包

```python
@dataclass(frozen=True, slots=True)
class EvidenceBundle:
    chart_fingerprint: str              # 匿名指纹，PII-free
    generated_at: datetime
    facts: Mapping[str, Fact]           # 全部事实，键即 Fact.id
    missing: tuple[str, ...]            # 上游排盘未提供、拿不到的数据
    conventions: tuple[str, ...]        # 本次实际用到的口径 ID（不是对象）
    unsupported: tuple[str, ...]        # 数据在、但本项目规则推不出来的维度
```

`conventions` 存的是**口径 ID**，不是 `ConventionRef` 对象 —— 事实与提示词都只需要 ID，
把对象塞进来会让证据包同时持有两种表示，迟早出现"这一处是 ID、那一处是对象"的分叉。

`missing` 与 `unsupported` 是**两种不同的诚实性机制**，刻意不合并：

| 字段 | 含义 | 提示词里的措辞 |
| --- | --- | --- |
| `missing` | 上游排盘结果根本没给（如缺神煞段） | 「该维度不可用，报告中必须标注数据不足」 |
| `unsupported` | 数据齐全，但本项目的规则覆盖不到 | 「数据不足，本项目规则无法推导」 |
| `Fact.usable = False` | 事实**存在**，但里面**没有内容** | 「本条事实无可用内容，不得据此推断，只能如实标注数据不足」 |

合并成一个 `missing` 会让模型把"我们没算"说成"你的盘里没有"，而后者是事实陈述，
前者是能力边界 —— 这两句话对读者的含义完全不同。

**第三种机制为什么必须单独存在（ADR-20b）。** 曾经的真实缺陷：
`luck.annuals` 这条事实**一直存在**、格式完全正确、`missing` 里也没有它 ——
只是它的 `items` 是空列表，因为**当时的**排盘默认从**出生年**起排 10 个流年，
与"当前年 ± 窗口"没有任何交集。于是预检看到"事实在、没缺东西"就放行，
模型拿到一个空数组，只能自己编出流年运势。

问题的本质是：**"事实是否存在" 与 "事实是否有内容" 是两件事**，
而原来的模型只有一个位表示它们。加上 `usable` 后，事实自声明是否有内容，
预检据此把它当缺失处理，`ReportMeta.missing_facts` 也会如实列出
（形如 `流年列表（luck.annuals：无可用内容）`）—— 读者能看出是哪一条空着，
而不是只看到一句笼统的"数据不足"。

**`usable=False` 只影响"必需事实"的判可用性；非必需事实仍会进提示词** ——
它是"可选参考"，切掉反而丢信息。所以 `Fact.render()` 在 `not usable` 时
多输出一行「注意：本条事实无可用内容，不得据此推断，只能如实标注数据不足」。
这行不是装饰：少了它，模型看到一具空壳，会**替它把内容补出来**。

> 与"预检消费 `basis.holds`"是同一个思路的两半：`basis.holds=False` 表示**依据不成立**，
> `usable=False` 表示**结论没料**。两者都由事实自己声明，而不是让调用方去猜 value 的形态 ——
> 猜形态意味着每个调用方都要学会"空列表算不算有内容"，而它们迟早会给出不同答案。

#### 顺带把"该排哪几年"变成单点定义

`usable` 让空事实**不再冒充有内容**，但空着本身也是问题 —— 流年一节读不到任何流年。
根因不在解读侧，而在**取数时没说清要哪几年的流年**。因此把窗口定义提到
`domain/inference/luck.py` 的公开接口：

```python
ANNUAL_WINDOW_LOOKBACK = 1      # 往前看 1 年
ANNUAL_WINDOW_LOOKAHEAD = 4     # 往后看 4 年

def annual_window(now_year: int) -> tuple[int, int]:
    """解读侧关心的流年窗口 [low, high]。"""
```

`luck.annuals` 的事实推导用它决定向 chart 要哪几年的数据；
`interfaces/cli.py` 的 `--chart-api` 便利路径**也来问它**
（算成 `annualLuckStartYear` / `annualLuckSpan` 放进 `POST /v1/charts` 的请求体）。

**这是刻意的单向依赖：CLI 向领域层要窗口，而不是自己 `now.year - 1` 起算。**

> **2026-10-13 更新：窗口定义已上移到排盘后端，成为全项目单一来源。**
> 上面这套"每个调用方都来问解读侧要窗口"只覆盖了 CLI 一处；Web 并不
> import 解读后端，只能各自复制一份常量 —— 复制出来的那几份没有任何机制保证同步。
> 现在改由排盘接口给默认值：`bazi-paipan` 的 `domain/calculators/luck_cycle.py` 定义
> `RECENT_ANNUAL_LOOKBACK` / `RECENT_ANNUAL_LOOKAHEAD`，调用方不传窗口时即取它，
> 两个前端已删除各自的常量文件。
> 本模块的 `annual_window()` 保留，但角色变为**独立后端的过滤边界**（解读消费任意
> 来源的 chart，不能假设对方一定排了近期窗口）；两处常量由仓库根 `platform/scripts/check.sh`
> 比对，不一致即报错 —— 从"靠注释互相提醒"变成"失败得响亮"。
两处各写一份表达式，改窗口时必然会漏掉一处 —— 而漏掉的表现与本次的缺陷一模一样：
事实存在、内容为空、报告看起来正常。`POST /v1/charts` 早就支持这两个字段，
所以这个修复完全在解读侧完成，不需要动 `bazi-paipan`。

> `luck.annuals` 的 basis `detail` 在 `items` 为空时也补了一句可操作线索
> （提到 `--annual-start`）：空事实的自述里带上"怎么才能不空"，
> 比一句"数据不足"有用得多。

### 5.5 口径登记与版本

`domain/conventions.py` 维护口径表：

```python
@dataclass(frozen=True, slots=True)
class ConventionRef:
    id: str
    name: str
    summary: str
    alternatives: tuple[str, ...] = ()

CONVENTIONS: Final[dict[str, ConventionRef]] = {
    "strength.three_essentials": ConventionRef(
        id="strength.three_essentials",
        name="日主旺衰三要法",
        summary="以月令得令为主、地支通根为辅、天干生扶为助，三者合参判定强弱。",
        alternatives=("量化记分法", "月令司权法"),
    ),
    "yong_shen.balance_first": ...,
    "pattern.month_command_primary": ...,
    # relations.standard_tables / yong_shen.season_climate_simplified /
    # relatives.ten_god_mapping / palace.four_pillar / luck.direction_by_gender_year_stem
}
```

**是一张按 ID 索引的表，不是一堆散落的常量** —— 校验层要按 ID 反查
（"模型回填的这个口径 ID 到底存不存在"），散落常量做不到这件事，只能写一堆 `if`。

`ConventionRef.render()` 注入提示词时用 `｜`（U+FF5C）显式分隔：

```
strength.three_essentials ｜ 日主旺衰三要法 ｜ 以月令得令为主…；其它可选口径：量化记分法、月令司权法
```

**这个分隔符是踩过坑之后改的，不是排版偏好。** 早先写成 `id（名称）：说明`，
括号把 ID 与名称粘在一起，模型回填 `conventions` 时很容易整段照抄成
`strength.three_essentials（日主旺衰三要法）` —— 校验层只认裸 ID，于是判为未登记口径
**静默丢弃**，整节的口径声明全没了。而报告恰恰是靠口径声明交代"我按哪一派算的"。

口径 ID 会写进事实、写进提示词、写进报告，并且 **`CONVENTION_VERSION` 参与缓存键**。口径调整时旧缓存自动失效，避免新旧口径的报告混在一起。

---

## 6. 章节插件体系 —— 未来的扩展点

`bazi-paipan` 用 `Analyzer` 插件扩展分析维度；`bazi-jiedu` 用 **`ReadingSection` 插件**扩展解读维度，思想完全一致。

```python
class ReadingSection(Protocol):
    key: ClassVar[str]                # "life_career"
    label: ClassVar[str]              # "事业与才华"
    order: ClassVar[int]              # 展示顺序
    goal: ClassVar[str]               # 我讲什么（直接进提示词）
    fact_ids: ClassVar[tuple[str, ...]]       # 我要用到哪些事实（切片注入）
    required_facts: ClassVar[tuple[str, ...]] # 缺了哪几项我就不出结论
    constraints: ClassVar[tuple[str, ...]]    # 本节特有的禁令
    convention: ClassVar[str | None]
    terms_hint: ClassVar[tuple[str, ...]]     # 需要随文解释的术语
    prior_sections: ClassVar[tuple[str, ...]] # 叙述依赖（不是数据依赖）

    def extra_context(self, ctx: SectionContext) -> str:
        """本节特有的补充说明（可选，默认返回空串）。"""
```

子类继承 `BaseSection` 后**通常只需要声明类属性** —— 章节是"配置"，不是"逻辑"。
真正的逻辑在推断引擎里，章节只负责挑选事实、提出约束。唯一允许覆写的方法是
`extra_context()`，用来补一句本节的特殊说明（如"本节为概览，需如实标注"）。

`extra_context()` 收到的是 `SectionContext`，其中有一个字段值得单独说：

```python
@dataclass(frozen=True, slots=True)
class SectionContext:
    chart: ChartView
    bundle: EvidenceBundle
    audience: str
    length: str
    section_set: str                          # 本次用的是哪一套讲法（必填）
    prior_summaries: Mapping[str, str] = ...  # 前序章节摘要，控制 token
    show_verdicts: bool = True
    include_terms: bool = True
```

`section_set` **必填、没有默认值**。原因：它的唯一用途是决定语气（系统提示词），
而"忘了传"的后果是**静默**拿到一个默认语气 —— 一份本该轻松的报告写得像论文，
不报错、不告警、测试也全绿（因为测试通常只断言"有内容"）。
必填把这类错误变成 `TypeError`，在装配时立刻暴露。

> 同一条纪律适用于所有"会改变产物、但看起来只是元信息"的字段：
> **能必填就必填，不要用默认值换方便。** 默认值的代价是把一个必然会被发现的
> `TypeError` 换成一个永远不会被发现的错误产物。

#### 三个易混淆的概念

| 声明 | 是什么 | 谁消费 |
| --- | --- | --- |
| `fact_ids` | 本节**展示**需要的事实，切一片注入提示词 | 提示词组装 |
| `required_facts` | 缺任一项则本节**不出结论**，如实说明数据不足 | 校验层 |
| `prior_sections` | **叙述依赖**：先讲五行再讲用神，读者才跟得上 | 分层并发 + 前序摘要注入 |

`prior_sections` 刻意不叫 `fact_ids` 的兄弟名 —— 事实来自推断引擎，与章节无关；
这两个是不同维度的东西，名字像了就会被当成一回事。声明得越准确，
并发收益越大、叙述也越连贯。

### 6.1 三套章节集（ADR-19 / ADR-20）

注册表装的是**三套的并集（16 节）**，`SECTION_SETS` 才是"哪一套包含哪些节"。
两者分开是为了支持跨集取用：`sections: ["overview", "life_character"]` 是合法的。

```python
SECTION_SETS: Final[dict[str, tuple[str, ...]]] = {
    "analytical": ("overview", "elements", "ten_gods",
                   "yong_shen", "relatives", "luck_overview"),
    "life":       ("life_blueprint", "life_character", "life_energy",
                   "life_career", "life_relations", "life_stages"),
    "fun":        ("fun_persona", "fun_study_career",
                   "fun_love_family", "fun_trend"),
}
SECTION_SET_LABELS = {"analytical": "分析手法", "life": "人生维度", "fun": "趣味解读"}
SECTION_SET_VOICE  = {"analytical": "practitioner", "life": "teacher", "fun": "companion"}
AUDIENCE_SECTION_SET = {"beginner": "life", "practitioner": "analytical", "fun": "fun"}
DEFAULT_AUDIENCE = "beginner"
```

| 集 | 面向 | 切分轴 | 为什么这么切 |
| --- | --- | --- | --- |
| `analytical` | 命理师 | **分析手法** | 五行 → 十神 → 用神 → 六亲，这是读盘的自然顺序 |
| `life` | 新手 | **人生维度** | 我是什么样的人 → 精力如何 → 事业 → 感情 → 人生阶段 |
| `fun` | 想听人话的读者 | **"我想问什么"** | 我是什么人 → 学习工作 → 感情家里 → 最近如何，像朋友聊天 |

**三套不是同一批章节换个名字。** 让读者自己把「十神」拼成「性格」、
把「用神」拼成「该做什么」，是这套产品原本最大的落空点 —— 这正是 ADR-19 要解决的。
`fun` 集更进一步：它连"该做什么"都不急着给，先回答"我是个什么样的人"。

`life_career` 与 `life_relations` **先出概览版**（ADR-19c），在正文里如实标注"未展开"。
理由：现有分析器没有直接支撑"事业往哪走"的推导规则，硬写会退化成套话，
**而套话比标注「未展开」更糟 —— 它看起来像结论。** `fun` 集里的同类章节沿用同一取舍。

#### 跨集共用的事实清单

`life_*` 与 `fun_*` 讲的是同一批人生议题。若各自抄一份 `fact_ids`，
两边迟早分叉 —— 一边补了字段、另一边没补，而两份报告看起来都正常。
因此把清单抽到 `sections/_shared_facts.py`：

```python
CHARACTER_FACTS = ("dayMaster.strength", "tenGods.groups", ...)
CAREER_FACTS    = ("tenGods.groups", "yongShen.favorable", ...)
RELATIONS_FACTS = ("palace.spouse", "palace.parents", ...)
STAGES_FACTS    = ("luck.cycles", "luck.annuals", ...)
```

`life_character` 与 `fun_persona` 都写 `fact_ids = CHARACTER_FACTS`。
**让两个章节引用同一个元组对象，而不是各自写一遍字面量**：这样"改一处、两集同时生效"
是结构性保证，不依赖任何人记得去改第二处。

#### 语气跟着章节集走（ADR-20a）

`SECTION_SET_VOICE` 把章节集映射到语气档，`system_prompt_for(section_set)` 是唯一取值入口。

**语气不跟 `audience` 走，跟 `section_set` 走。** `audience` 回答"读者是谁"，
`section_set` 回答"这批章节要写成什么样"。两者的默认映射由 `AUDIENCE_SECTION_SET` 给出，
但用户可以显式传 `sections` 跨集取用 —— 那时该按**章节集**定语气，
而不是按读者类型去猜。三套语气共用同一份 `_SHARED_METHOD` 与 `_SHARED_RULES`，
各自只有一段 `_VOICE_*` 不同，因此改一处硬约束三套同时生效。

#### 趣味集刻意只有 4 节（ADR-20）

`fun` 集是 4 节而不是像前两套那样 6 节，理由不是"内容少"，而是**层数**：

```
fun 集（2 层）
Layer 0:  fun_persona, fun_trend
Layer 1:  fun_study_career, fun_love_family
```

`fun_trend`（流年概览）依赖的是 `luck.cycles` / `luck.annuals` 这类事实，
与 `fun_persona` 没有叙述依赖。若为了"看起来整齐"把它挂到 `fun_persona` 之后，
集合就变成 3 层，而耗时按「层数 × 单节耗时」估算 —— **平白多出一层，全局耗时 +50%，
换来的只是一张对称的依赖图。**

#### 启动时的双向断言

`_assert_section_sets_are_registered()` 在启动时**双向**对齐注册表与章节集：

- 正方向：集里引用的 key 必须已注册 → 否则报错。
- 反方向：注册了的章节必须属于某一套 → 否则报错。

反方向才是**静默失效**：写了一个新章节、注册进 `default_registry()`、
忘了加进任何 `SECTION_SETS` —— 这个章节于是**永远不会被默认生成**。
没有任何报错，`/v1/sections` 也照常返回该集的全部章节，看起来一切正常；
只有显式传它的 key 才拿得到，而没有人知道要这么传。
正方向的错至少会在生成时炸，反方向连炸都不会。

### 6.2 新增一个维度（例如"事业"）的两步

```python
# 1. 写一个章节插件 —— 照 life_career.py 的真实形态
class CareerSection(BaseSection):
    key: ClassVar[str] = "career"
    label: ClassVar[str] = "事业发展"
    order: ClassVar[int] = 170                      # 排在 life 集之后
    prior_sections: ClassVar[tuple[str, ...]] = ("life_energy",)
    goal: ClassVar[str] = "从十神结构读出做事的节奏偏好，不推荐具体职业"
    fact_ids: ClassVar[tuple[str, ...]] = ("tenGods.groups", "yongShen.favorable")
    required_facts: ClassVar[tuple[str, ...]] = ("tenGods.groups",)
    constraints: ClassVar[tuple[str, ...]] = (
        "严禁推荐具体行业、职业或公司。",
        "不得出现字段名、评分、权重或百分比。",
    )
    terms_hint: ClassVar[tuple[str, ...]] = ("官杀", "食伤")

    def extra_context(self, ctx): ...                # 可选

# 2. 注册（唯一改动点）
registry.register(CareerSection())
# 并且**必须**把它加进 SECTION_SETS 的某一套，
# 否则启动断言会拦住你 —— 见上面的双向断言。
```

3. **无需改动**服务层、路由层、CLI、Skill、渲染层、Web 页 —— 它们全部通过 `SectionRegistry` 发现章节，`GET /v1/sections` 与 `GET /v1/meta` 会自动列出新章节。

若新维度还缺事实，再写一个 `InferenceRule` 注册进 `InferenceRegistry`，同样不改既有代码。

---

## 7. 生成编排

### 7.1 一次解读的完整流程

```
POST /v1/readings
   │
   ├─ 1. DTO 归一化           ReadingRequest.from_mapping()
   ├─ 2. chart 契约校验 + 指纹  validate_chart() / chart_fingerprint()
   ├─ 3. 幂等检查              clientRequestId 已存在 → 返回既有 taskId
   ├─ 4. 缓存查询              cache_key 命中 → 直接置 succeeded，返回
   ├─ 5. 凭据自检              LLMProvider.ensure_ready()（缺凭据 → 503，不发 202）
   ├─ 6. 创建任务              TaskStore.create() → 202 {taskId}
   │
   └─ 后台线程 ────────────────────────────────────────────────┐
        ├─ 7. 事实推导        InferenceRegistry.run(view) → EvidenceBundle
        ├─ 8. 选择策略        sectioned（默认） / skeleton_first
        ├─ 9. 逐节生成        并发受信号量限制，按 prior_sections 分层
        │     ├─ 组装提示词   build_section_prompt(section, ctx)
        │     ├─ 调用 LLM     LLMProvider.complete()（带修复指令重试 → 降级档）
        │     ├─ JSON 解析    严格解析 + 一次性修复
        │     ├─ 输出校验     字段 / 引用幻觉 / 反证 / 字数
        │     ├─ 内容审核     ContentGuard.check()（命中 → 改写 → 再命中则弃用）
        │     └─ 回填进度     TaskStore.update(progress)
        ├─ 10. 组装报告       ReadingReport（含 disclaimer / meta）
        ├─ 11. 写缓存         ReportCache.put()
        └─ 12. 可选落仓储     ReadingRepository.save()（默认空实现）
```

> 第 5 步的 `ensure_ready()` 是**异步接口失败时机**的关键：缺凭据若只在
> `complete()` 里报错，`POST /v1/readings` 会先回 202（一个货真价实的成功回执）
> 再让任务失败 —— 表面接单、单全废。`read()` / `submit()` 开头各问一次。

### 7.2 分段生成（默认）

- 每节独立 `complete()` 调用，提示词中注入本节的依据切片 + 前序章节的**结论摘要**（不是全文，控制 token）。
- 并发度由信号量控制（默认 4）；有 `prior_sections` 依赖的章节需等待前置章节结论，实际并发在依赖图上分层展开。
- 单节失败只重试该节，不影响其它节。重试链见 §11。

**优点**：可控、可单节重试、可并发、成本可预测、单节 prompt 更聚焦。
**代价**：章节间缺少全局视野，衔接需要靠上下文摘要补。

### 7.3 两阶段生成

- **阶段一（骨架）**：一次调用，输入完整证据包（不做切片），要求产出全书骨架，**不成文**：

  ```json
  {
    "skeleton": [
      {
        "key": "life_character",
        "summary": "该节核心结论，40 字以内",
        "points": [
          {"verdict": "该节的一条断语，一句话", "basedOn": ["事实ID"]}
        ]
      }
    ]
  }
  ```

  每节 3—5 条断语；每条至少引用 1 个 ID；各节之间不得出现相互矛盾的结论。
- **阶段二（成文）**：按骨架逐节成文，每节 prompt 里带上自己的骨架片段作为约束。

> 骨架阶段的 `points[].verdict` 与被 ADR-17 取代的旧形态**不是一回事**：
> 它只列「断什么」，理由留到成文阶段补。骨架是编排手段，读者看不到它。

阶段一失败时**自动回落到 `sectioned`**，而不是让整个任务失败 ——
骨架是加速手段，不是必需品。

**优点**：全局一致性最好，不会出现前后矛盾。
**代价**：token 成本最高（证据包被送两次），延迟更长。

两种策略共享同一套章节定义、证据包、校验与审核逻辑，差异只在编排顺序上 —— 这正是把它做成端口的价值。

### 7.4 依赖分层与并发

层号取**最长路径深度**（不是一遍扫描），保证任意章节的层号严格大于其全部前序章节。

```
analytical 集（3 层）
Layer 0:  overview, elements, ten_gods
Layer 1:  yong_shen（依赖 elements + ten_gods）, relatives（依赖 ten_gods）
Layer 2:  luck_overview（依赖 yong_shen）

life 集（3 层）
Layer 0:  life_blueprint
Layer 1:  life_character, life_energy          （都依赖 life_blueprint）
Layer 2:  life_career（依赖 life_character + life_energy）,
          life_relations（依赖 life_character）,
          life_stages（依赖 life_energy）

fun 集（2 层）
Layer 0:  fun_persona, fun_trend
Layer 1:  fun_study_career, fun_love_family
```

同一层内并发，层与层之间串行。这样既拿到并发收益，又保证后序章节能读到前序结论。

**并发上限的真正约束是层数，不是节数**：6 节 3 层，并行收益是 6→3；
把并发度从 4 调到 8 不会更快 —— 第 4 个线程无事可做。这也是
`estimate_duration_seconds()` 按「层数 × 单节耗时」而不是「节数 ÷ 并发度」估算的原因。

这条也解释了 `fun` 集为什么是 4 节 2 层而不是 6 节 3 层：
**少一层就是少一轮串行等待，而节数从 6 降到 4 省下的 token 远比层数省下的时间便宜。**

---

## 8. 幻觉抑制机制

"展示推导过程"若没有约束，模型会编造依据 —— 这是本项目最大的质量风险。对策是**把每条断语的理由锚定到事实 ID 上**：

```json
{
  "summary": "该节核心结论，40 字以内",
  "verdicts": [
    {
      "verdict": "你属于先想清楚再动手的类型",
      "because": "日主偏弱而印星有力，做事习惯先积攒把握再行动。",
      "basedOn": ["strength.dayMaster", "tenGods.groups"],
      "counter": "若印星被财星压制，这种「先想后做」会转成犹豫不决。"
    }
  ],
  "conclusion": "本节收尾（50—110 字）",
  "conventions": ["strength.three_essentials"]
}
```

> `counter`（反证，ADR-18）**可选**：不给不判 error，只在该节一条都没有时记 warning。
> 它与 `because` 的地位不同 —— `because` 是断语的**组成部分**（没有它断语就不成立），
> 反证是**加分项**（没有它断语依然成立）。把加分项当必填项，就是逼模型凑数。

校验流程：

1. 收集证据包中所有合法事实 ID；同时支持 `factId.basis[i]` 形式的依据下标引用 —— 这一条能救回绝大多数"下标写错"的幻觉（引用了只有 3 条依据的 `basis[5]`），而这类错误占了幻觉的多数。
2. 检查每个 `basedOn` 元素是否可解析。
3. 存在无法解析的引用 → **引用幻觉**，构造修正提示（**逐条列全**非法引用 + 合法 ID 清单）定向重试一次。
4. 仍失败 → 该节标记 `partial`，`warnings` 记录，不阻断其它章节。

修正指令里"把合法 ID 列全"是关键：只说"你引用错了，请重试"，
模型大概率会换个方式再错一次。

额外约束（写进系统提示词）：
- 禁止引入证据包之外的新事实；
- 每条断语的理由必须至少引用一条依据；
- 无法从依据推出时，必须显式写"依据不足，无法判断"而非猜测。

**error 与 warning 的分档**（分档是为了不让格式瑕疵把一节内容整个废掉）：

| 档 | 触发 | 处理 |
| --- | --- | --- |
| **error** | 缺 `summary` / `verdicts` / `conclusion`；断语缺 `verdict` 或 `because`；`basedOn` 为空或无法解析 | 判 `ok=False`，定向重试 |
| **warning** | 字数偏离目标区间、断语条数不在 3—5、**需要术语表的读者**术语不足 3 条、整节无一条反证、忽略未登记的口径 ID、**正文或术语名里的字符噪声** | 放行，记入 `warnings` |

> 「需要术语表」这个限定词不能省：`terms` 只对**需要术语解释的读者类型**返回（ADR-12），
> 而 `fun` 档也要术语 —— 它想听人话，不代表它认识「七杀」。
> 对 `practitioner` 记一条"术语解释不足"则是没有意义的 ——
> 组装层本来就会把它丢掉。判断依据统一走 `domain.constants.needs_terms()`，
> 而"哪些读者类型需要"由 `TERM_AUDIENCES` 单点定义（当前 = `{beginner, fun}`），
> 全项目只有这一处。

> 正文字数告警有**宽容系数**（下限 ×0.5、上限 ×3）：卡死区间只会带来无谓重试，
> 明显跑偏才值得提醒。

> **字符噪声只记 warning、绝不判 error。** 模型偶发把单个字符写进词中间
> （实测同一命盘连跑两次：一次出现「转化心力的G力期」「调2候」，另一次干净，
> 而代码与提示词逐字相同 —— 所以它不是代码缺陷，只能来自采样）。判 error 会触发重试，
> 而为一个杂字符把整节推成 `partial`，代价远大于那个字符本身。
>
> 判据刻意**只收两条零误报特征**：正文里**单个**拉丁字母夹在汉字之间
> （合法的拉丁写法是多字母连写，不会命中）、术语名里出现阿拉伯数字。
> **不做**「正文里出现数字」—— 数字在正文里是正当的（虚岁3岁、约68分钟、
> 回退1小时），机械判据分不出「4年9个多月」与「分夺9夺」。
> 误报比漏报更糟：它会给每份正常报告都挂上无用告警，进而训练读者忽略整个 warnings 区。
> 已知边界：数字夹在词中间、汉字重复这两类目前没有可靠判据，只能靠人读。

---

## 9. 异步任务与并发

- **执行模型**：`ThreadPoolExecutor`（LLM 调用是 IO 密集，线程足够）+ `BoundedSemaphore` 限制同时在跑的任务与单任务内的章节并发。
- **任务表**：`MemoryTaskStore`，每个任务含 `taskId / status / progress / createdAt / expiresAt / report / error`；后台清理线程按 `TASK_TTL_SECONDS` 回收。
- **进度模型**：`{done, total, currentSection, percent}`，前端可做进度条。
- **注册表状态**：进程内单例，由 `create_default_service()` 装配。
- **可水平扩容路径**：把 `TaskStore` 与 `ReportCache` 换成 Redis 实现、`ReadingRepository` 换成数据库实现即可多实例部署。接口已经为此设计（`TaskStore.update(**changes)` 是原子写语义）。

**明确接受的取舍**：单实例重启会导致进行中任务丢失，调用方重试即可。这是"不落盘"定位下的合理代价，且已在需求中确认。

---

## 10. 缓存与幂等

### 10.1 三级去重

| 层级 | 键 | 作用 |
| --- | --- | --- |
| 幂等 | `clientRequestId` 或重复的 `taskId` | 同一请求重复提交不新建任务 |
| 报告缓存 | `sha256(chartFingerprint + sorted(sections) + audience + length + strategy + showVerdicts + includeTerms + model + PROMPT_VERSION + CONVENTION_VERSION + SECTION_SCHEMA_VERSION)` | 同盘复用，直接返回不烧 token |
| 仓储 | `cache_key`（未来落盘时） | 跨实例/跨重启复用 |

**键里到底该放什么，判断标准只有一条：改了它，产出的报告会不会不同。**
按这条标准，`strategy`（分段 vs 两阶段，全局一致性不同）、`showVerdicts`
（要不要渲染断语块）、`includeTerms`（要不要术语表）、`model`（旗舰 vs 降级）
都必须入键 —— 它们都会改变产物。漏掉任何一个，用户就会拿到"与请求不符的东西"，
而缓存命中率还看起来一切正常。

`audience` 也在这条判据之下，且它同时管三件事：术语解释方式、默认章节集、**语气**。
键里不需要单独的 `section_set`，因为 `section_set` 是 `audience` 的纯函数
（`SECTION_SET_VOICE[AUDIENCE_SECTION_SET[audience]]`）—— 两者同时入键是冗余，
而冗余的键字段会掩盖"某一维其实没生效"这类问题。

`sections` 必须**排序后**拼接：调用方传入的顺序不敏感（服务端按 `order` 重排），
不排序会让 `["overview","elements"]` 与 `["elements","overview"]` 落在两个键上，
同一份报告被生成两次。

### 10.2 命盘指纹的计算

```python
chart_fingerprint = sha256("|".join([
    eight_characters,        # 八字，如 "庚午 辛巳 丁丑 丁未"
    gender,                  # 性别（大运顺逆依赖它）
    first_luck_ganzhi,       # 首步大运干支
    luck_start_year,         # 起运年份
])).hexdigest()
```

**刻意不包含**：出生时间、出生地点、姓名。因此：

1. 指纹可以安全地写进日志、任务表、缓存键 —— 满足 PII 要求；
2. 相同八字在不同出生时间下（例如同一天不同时辰之外的边界情况）仍能命中同一缓存。

### 10.3 版本参与缓存键

**三个**模块级版本常量全部入键，当前取值：

| 常量 | 当前值 | 什么时候必须升 |
| --- | --- | --- |
| `PROMPT_VERSION` | `2.2.0` | 提示词文本任何实质性改动 |
| `CONVENTION_VERSION` | `1.0.0` | 任何口径定义改动（旺衰、用神、格局的判法） |
| `SECTION_SCHEMA_VERSION` | `2.3.0` | 报告 JSON 形态改动（新增字段也算，见下） |

不升版本的后果是**用旧口径的报告回答新口径的请求** —— 用户拿到的是"过期结论"，
而接口返回 200、字段齐全、看不出任何异常。这是最隐蔽的一类 bug，用版本号把它变成不可能。

> **2.2.0 这一跳比上一跳更隐蔽。** `analytical` 与 `life` 的章节**一节的 key 都没变**，
> 变的是系统提示词从"一个常量"改成"按章节集取"，以及新增了第三套章节集。
> 缓存键里不含提示词内容，只含这两个版本号 —— 不升，改版前生成的报告会被原样发回来，
> 而现象是「改版根本没生效」，且只有恰好命中缓存的那部分请求才出现。
> 版本号在这里不是礼仪，是唯一能把"旧产物"识别出来的标记。

> **加一个可选字段也要升版本。** 曾经有过"只是加个可选的 `counter`，不算破坏性改动，
> 不用升版本"的想法。但缓存里的旧报告**没有这个字段**，它会作为"新版本服务端产出的
> 报告"被返回出去，消费方按新 schema 解析就会拿到 `null` —— 而它无从判断这是
> "模型没给"还是"缓存里就没有"。版本号的主要作用本来就是区分**产物形态**，
> 不是区分"兼容与否"。

> **2.3.0：字段从「恒有」变成「可有」。** 单节的 `evidence` 由恒返回改为默认可
> 缺省（`options.includeEvidence`，默认 `false`）。这一跳的方向与前几跳相反 ——
> 前面都是"多了东西"，这次是"东西可能不在"，而**缺席比多余更难处理**：
> 按旧假设写的 `section["evidence"]` 会直接抛错，而且只在走 HTTP 路径时才发生
> （CLI / Skill / 导出仍保持完整），本地自测根本发现不了。所以照样升。
>
> 另外，`include_evidence` **刻意不进缓存键**，与上面"宁可多升"的原则不矛盾：
> 该进键的是**影响产物的东西**，它只影响出站序列化、不改变生成内容，两个请求
> 可以共用同一份报告。加进键里，同一份命盘会因为"要不要带依据"各生成一次，
> 白烧一遍 token。

守这条不变量的测试在 `tests/test_inference.py` 的 `TestCacheKeyVersioning`
（`test_version_constants_participate` 用 `mock.patch` 把三个常量改成 `9.9.9` 并断言缓存键变化）。
另有一条参数化用例覆盖其余每一个维度 —— 只测版本号会漏掉 `strategy`、`showVerdicts` 这类
"看起来不像参数"的维度。

---

## 11. 失败降级链

单节的重试循环共 `max_attempts` 次（默认 3），**最后一次换降级档**：

```
第 1 … max_attempts-1 次：主力档 model（FLAGSHIP_MODEL）
   ↓ 每次失败都带上**针对性的修复指令**重发
第 max_attempts 次：降级档 model（FALLBACK_MODEL，同一提示词）
   ↓ 仍失败
该节 status = "unavailable"，附 reason
   ↓
整体任务 status = "partial"（其余章节正常返回）
   ↓
若**所有**章节都 unavailable → 整体 status = "failed"
```

- **重试不是退避重试，而是带修复上下文的重试**：失败原因决定下一轮多带一句什么。
  - 引用幻觉 → 附 `build_repair_instruction()` 的输出（逐条列全非法引用 + 合法 ID 清单）；
  - JSON 解析失败 → 附"上一次输出无法解析为 JSON，请只输出一个 JSON 对象"；
  - 校验不过 → 附具体错误列表；
  - 传输故障（`LLMUnavailableError`）→ **不带修复指令**原样重试。
    这条区分很重要：传输失败说明模型还没看懂题目，附一句"你上次输出有问题"
    反而会误导它去改一份其实没问题的内容。
- **档位公式是 `attempt >= max_attempts`，不是 `attempt == 3`** —— 调 `MAX_ATTEMPTS`
  时降级档始终落在最后一次，不会被调成"跑完了也没用过降级档"。
- **4xx（非 429）不重试** —— 参数或内容问题，重试无意义。
- **内容审核命中**：先要求模型改写一次，改写后仍命中则弃用该节（状态 `unavailable`，原因 `content_blocked`），**绝不输出违规内容**。
- 任何情况下都不返回空章节或占位结论伪装成正常结果。

---

## 12. 配置项

全部通过环境变量或 `.env` 注入，不写进代码。前缀统一 `BAZI_JIEDU_`。
**环境变量永远压过 `.env`** —— `.env` 是"本机默认值"，不是"覆盖线上配置的手段"。

### 12.1 凭据与提供方

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `BAZI_JIEDU_ZHIPU_API_KEY` | 无 | 智谱 API Key，**只从环境变量或 `.env` 读** |
| `BAZI_JIEDU_LLM` | `zhipu` | 提供方：`zhipu` / `mock`。`mock` 不联网不要 Key，供离线开发、演示页与 CI |
| `BAZI_JIEDU_BASE_URL` | `https://open.bigmodel.cn/api/paas/v4` | 接口基址，便于切换到兼容网关 |
| `BAZI_JIEDU_MODEL_FLAGSHIP` | `glm-4.6` | 主力档模型名 |
| `BAZI_JIEDU_MODEL_FALLBACK` | `glm-4.5-flash` | 降级档模型名 |

> **默认值必须是"开箱就能跑"的型号。** 降级档原为 `glm-4.6-flash`（与主力档同代，
> 看起来最合理），实测在真实账号上返回 **HTTP 403 + code 1220「您无权访问」** ——
> 该型号需要单独开通。一个需要用户先开通才能用的默认降级档，等于把降级链默认关掉，
> 而且要到主力档真正失败的那一刻才会暴露。
>
> 顺带一提：`1220` 必须与"Key 无效"分开报。**两者的 HTTP 状态码同为 403，
> 含义却相反** —— 一个是"你的 Key 有问题"，另一个是"Key 没问题，是这个型号没开通"。
> 合成一条报错会让人反复检查 Key、重新实名，而真正要做的是换个型号。

**换型号之前先探一次**：

```bash
python tools/probe_models.py                 # 探内置候选清单
python tools/probe_models.py --models a,b,c  # 探控制台里列出的型号
```

它对每个候选型号各发一次最小请求（`max_tokens=16`、单轮对话），
**只看 HTTP 状态与错误码、不看返回内容** —— 上下文被截断或只返回思维链，
都只说明"这次请求太短"，不说明"账号不能用这个型号"。
退出码 0 表示当前配置的主力档与降级档都可用，可以拿去当部署前自检。

### 12.2 生成参数

| 变量 | 默认值 | 取值范围 |
| --- | --- | --- |
| `BAZI_JIEDU_TEMPERATURE` | `0.6` | 0.0—2.0。过低会僵化，过高会飘 |
| `BAZI_JIEDU_MAX_TOKENS` | `4096` | 256—32768，单节输出上限 |
| `BAZI_JIEDU_SECTION_TIMEOUT` | `180` | 5—900 秒，单节超时 |
| `BAZI_JIEDU_MAX_ATTEMPTS` | `3` | 1—5，单节总尝试次数（最后一次走降级档） |
| `BAZI_JIEDU_MAX_CONCURRENCY` | `4` | 1—16，全局并发上限 |
| `BAZI_JIEDU_ENABLE_THINKING` | 未设置 | 三态。**`glm-4.6` 上必须显式设为 `false`**，见下 |
| `BAZI_JIEDU_STRATEGY` | `sectioned` | `sectioned` / `skeleton_first` |

> ### `ENABLE_THINKING` 为什么必须设 `false`
>
> `glm-4.6` 的账号侧默认是**开**，而在本项目上开着的代价实测如下
> （同一节 `life_blueprint` / `standard` 的对比）：
>
> | | completion tokens | 占 4096 预算 | 单节耗时 |
> | --- | --- | --- | --- |
> | 未设置（思维链开） | 3583 | **87%** | 105 秒 |
> | `false` | 789 | 19% | 27 秒 |
>
> 87% 的预算被思维链吃掉，意味着 `detailed` 篇幅档**必然截断**；
> 而截断后的响应只有 `reasoning_content`、没有正文，会被判为失败，
> 进而触发整条降级链（每次又是 105 秒），最终该节 `unavailable`。
> 单节 105 秒 × 3 层 ≈ 5 分钟，也只是在等思维链。
>
> 之所以敢关：报告形态是「断语 + 理由」（ADR-17），**依据全部由 Python 预先算好**，
> 模型做的是表述而不是推理 —— 长思维链在这里没有着力点。
>
> **排错提示**："只返回思维链"这个报错的首要原因是 **`max_tokens` 被思维链耗尽**
> （`finish_reason=length`），其次才是思维链本身。只提示"关掉 thinking"
> 会把人引向"把 `max_tokens` 调小"这类反向操作。

### 12.3 存储、合规与日志

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `BAZI_JIEDU_CACHE_TTL` | `21600` | 报告缓存 TTL（秒），默认 6 小时 |
| `BAZI_JIEDU_CACHE_MAX_ITEMS` | `256` | 缓存容量上限 |
| `BAZI_JIEDU_TASK_TTL` | `1800` | 任务保留时长（秒） |
| `BAZI_JIEDU_ENABLE_MODERATION` | `false` | 是否启用服务层内容安全审核（规则层始终开启） |
| `BAZI_JIEDU_LOG_LEVEL` | `INFO` | `DEBUG` / `INFO` / `WARNING` / `ERROR` / `CRITICAL` |

### 12.4 鉴权与配额（账单闸门）

默认全部关闭（`none` + 额度 `0`），此时行为与本节加入前完全一致。
部署到公网前必须逐项确认 —— 它们不提升报告质量，只决定"谁能在多大程度上烧你的 token"。

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `BAZI_JIEDU_AUTH_MODE` | `none` | `none` / `wx-openid` / `token`。**对 `/v1` 全部端点生效**；`/` 与 `/health` 恒匿名 |
| `BAZI_JIEDU_AUTH_TOKEN` | 空 | `token` 模式下的共享密钥；该模式必填，否则启动即报错 |
| `BAZI_JIEDU_RATE_LIMIT_WINDOW_SECONDS` | `3600` | 限流窗口长度 |
| `BAZI_JIEDU_RATE_LIMIT_SECTION_UNITS` | `0` | 每身份每窗口的**章节额度**，`0` = 不限 |
| `BAZI_JIEDU_DAILY_TOKEN_BUDGET` | `0` | 全实例每日 token 预算，`0` = 不限。触顶整体熔断 |
| `BAZI_JIEDU_TOKEN_RESERVE_PER_SECTION` | `2000` | 提交时按每节预留的 token 估算值 |

三条设计取舍值得记住：

1. **额度按章节单元计，不按提交次数计。** 一次请求最多 16 节、每节最多 3 次尝试，
   最坏 48 次模型调用。按次数计会让额度的实际防护力缩水数十倍。
2. **预留 → 结算，而不是检查 → 计数。** 后者防不住并发：同时进来的请求会一起通过，
   熔断恰好在最需要它的时候失守。提交时先占额（在途也计入），完成时用
   `meta.totalTokens` 结算，多退少补；命中缓存不占额。
3. **默认 `none` 不是"安全默认"。** 它是为了不让 Web 端（公网直连、拿不到
   `X-WX-OPENID`）全线 401 而做的取舍，代价是服务对任何能访问到地址的人开放。
   这个代价用 `serve` 的启动警告来偿还 —— 与 `llm=mock` 同一套处理方式。

> 单实例边界：准入状态在进程内（与任务表同根因，见 ADR-14）。单实例部署时自洽；
> 要水平扩容，**限流与任务表必须一起外置**，只换其中一个会让实际额度变成
> 「配置值 × 实例数」。

### 12.5 三条纪律

1. **非法值立即报错，不做静默纠正。** 把 `TEMPERATURE=abc` 悄悄当成 0.6，
   会让线上跑着一套谁也不知道的参数；宁可启动就失败。报错信息里带上变量名、
   实际取值与取值范围。
2. **任何要把配置输出给外界的地方都必须用 `Settings.redacted()`**，而不是
   `dataclasses.asdict`。它只暴露"Key 是否已配置"这一个布尔，足够排障，
   又不会让密钥顺着健康检查接口或日志泄漏出去。
3. **`.env` 只认 `BAZI_JIEDU_` 前缀的键。** 这个文件是给本项目配置留的口子，
   不是往进程环境里注入任意变量的后门 —— 放行 `PATH`、`PYTHONPATH`、`LD_PRELOAD`
   这类变量的后果比"少配一项"严重得多，且极难排查。非本前缀的行静默忽略。

> **密钥纪律**：任何情况下不得把 Key 写进代码、配置文件、文档、测试或日志。仓库提供 `.env.example` 只列出变量名与占位符。

另有一个特殊变量 `BAZI_JIEDU_ENV_FILE`：显式指定 `.env` 的路径。
不设时从当前目录**逐级向上找 4 层** —— 在 `tests/`、`tools/` 子目录下敲命令是很自然的事，
要求"请先 cd 到根目录"既没必要也容易被忘掉；限定 4 层是因为再往上就可能撞到不相干的目录，
**读到别人家的 `.env` 比读不到更糟**。

---

## 13. 可观测性与 PII 脱敏

- **结构化日志**：每节生成记录 `section / model / tier / attempts / elapsedMs / promptTokens / completionTokens / status`。
- **PII 过滤器**：`infrastructure/obs/redact.py` 提供 `logging.Filter`，对日志记录做正则擦除（出生时间格式、地名后缀、`birthTime` 字段名），并在 `create_default_service()` 中默认挂载。
- **日志中允许出现**：`chartFingerprint`、`taskId`、`reportId`、章节 key、模型档位、耗时、token 数。
- **日志中禁止出现**：出生时间、姓名、精确经纬度、城市名（城市名可推断出生地，同样按 PII 处理）。
- **报告 meta**：汇总 `llmCalls / totalTokens / elapsedMs / cached / strategy`，便于成本核算（NFR-8）。

---

## 14. 测试策略

| 层次 | 内容 |
| --- | --- |
| **契约测试** | 用 `tests/fixtures/` 里的真实排盘 JSON 快照，断言报告结构符合 `api-contract.md` 的 Schema |
| **推断规则测试** | 每个 `InferenceRule` 独立单测；`tests/refdata.py` 记录手工推演过程作为期望值 |
| **离线全绿** | 全部使用 `MockLLMProvider`（按章节 key 返回确定性 JSON），不访问真实 API（AC-5） |
| **引用幻觉测试** | 构造返回非法 `basedOn` 的 Mock，断言触发重试后降级为 `partial` |
| **降级链测试** | 构造连续失败的 Mock，断言最终状态与 `reason` |
| **合规测试** | 黑名单语料逐条断言被拦截或改写；免责声明必须存在 |
| **PII 测试** | 捕获日志输出，断言不含出生时间与地名（AC-4） |
| **缓存/幂等测试** | 同盘两次请求，第二次命中缓存且 LLM 调用次数为 0（AC-8） |
| **指纹测试** | 同八字不同出生时间 → 同一指纹（AC-9） |
| **接口测试** | 四个入口（stdlib / FastAPI / CLI / Skill）对同一输入产出一致结果 |

质量基线（改动后不得低于此）：测试全绿、`ruff` 零告警、`mypy --strict` 零错误。

### 14.1 写用例时的五条约定

这些都是踩过坑之后立的规矩，看起来像洁癖，每一条都对应一次真实的排查。

1. **装配服务一律用 `tests/support.py` 的 `offline_service()`。** 每个服务持一个线程池，
   随手 `make_service()` 几十次不关会留下几十个空闲线程，CI 上表现为"跑着跑着就慢了"，极难归因。
2. **不要 `sleep(固定时长)` 等后台状态，用条件轮询。** 固定 sleep 在慢机器上偶发失败、
   在快机器上白等，两种都是坏结果。
3. **不要比较每次生成都会变的东西**（报告 ID / 生成时间 / 耗时）。要比就比正文段落。
   偶尔红的测试 = 噪音，而噪音会训练人忽略红灯。
4. **断言"不该出现某某"时从输入反推，不要写死常量。** `support.pii_tokens(原始输入)`
   这类反推让断言换命盘时自动跟着走；写死的清单脱钩的那天不会有任何信号。
5. **凡"靠人工同步的清单"都是负资产。** 要么从唯一真源反推，要么在清单旁边放一条
   断言验证它确实与真源一致。曾经有一份写死的 6 个章节标题清单，其中 4 个早已与真实
   章节名不符，故障只注入进 2 节，而断言恰好接受 `partial` —— 它一直绿着，
   而且**再也不会**因新增章节而红。它失去了漂移检测能力，只剩"看起来在检测"。

入口类代码（CLI / Skill）必须**起子进程**测：退出码、stdout 与 stderr 的分工、
"失败也输出合法 JSON"，这些约定只存在于进程边界上，进程内调用 `main()` 测不到。

---

## 15. 与 `bazi-paipan` 的设计差异说明

| 维度 | bazi-paipan | bazi-jiedu | 原因 |
| --- | --- | --- | --- |
| 端口位置 | `domain/calendar/ports.py` | `application/ports.py` | 前者是领域知识依赖，后者是用例执行手段 |
| 核心依赖 | 零依赖 | 保持零依赖 | 大模型调用用标准库 `urllib` 即可完成 |
| 外部不确定性 | 确定性（天文计算） | 非确定性（LLM 输出） | 因此多了校验层、引用锚定、降级链、内容审核 |
| 扩展点 | `Analyzer`（分析维度） | `ReadingSection`（解读维度） | 语义不同但思想一致 |
| 扩展点 | — | `InferenceRule`（推断规则） | 事实推导需要独立的可组合单元 |
| 耗时特征 | 毫秒级 | 分钟级 | 因此引入异步任务与进度模型 |

---

## 16. 已知边界与风险

| 风险 | 说明 | 缓解 |
| --- | --- | --- |
| 模型输出格式漂移 | 长文 JSON 容易缺字段或跑偏 | 严格 Schema + 一次性修复 + 单节重试 + `partial` 降级 |
| 引用幻觉 | 模型编造事实 ID | `basedOn` 锚定 + Python 侧校验 + 定向重试 |
| 口径争议 | 旺衰/用神流派分歧大 | 每个事实挂 `convention`，报告显式声明，版本化 |
| 内容合规 | 命理内容在国内平台审核严 | 双层审核 + 免责声明 + 黑名单兜底 |
| 长文延迟 | 6 节 3 层，最坏情况接近 3 × 单节超时 | 依赖分层并发 + 进度接口 + 缓存复用 |
| 章节集认知成本 | 三套并存后，`sections` 的合法取值从 6 个变成 16 个，"默认会生成什么"不再一眼可见 | `GET /v1/sections` 返回**当前读者类型实际会生成的那一套**，并同时列出其它两套；CLI 把章节集信息打到 stderr |
| 语气漂移 | 三套语气各自演化，很容易某一套悄悄少了硬约束 | 三套共用 `_SHARED_METHOD` / `_SHARED_RULES`，只有一段 `_VOICE_*` 不同；`test_every_voice_shares_one_safety_block` 用最长公共后缀验证共用块仍在 |
| 事实清单分叉 | `life_*` 与 `fun_*` 讲同一批议题，各自抄一份 `fact_ids` 迟早不一致 | 清单抽到 `sections/_shared_facts.py`，两个章节引用**同一个元组对象** |
| 人生维度推导不足 | `life_career` / `life_relations` 缺直接支撑的推断规则 | 先出概览版并如实标注（ADR-19c）；**明确不用套话填充** —— 套话看起来像结论 |
| 单实例重启丢任务 | 内存任务表 | 已确认为可接受取舍；未来换外置任务表即可 |
| 成本不可控 | 同盘重复请求 | LRU+TTL 缓存 + 幂等键 + token 计量 |
