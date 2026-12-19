# 架构设计

本文说明 `bazi-paipan` 的分层结构、依赖规则、扩展点与关键设计取舍。
阅读本文前建议先看 [README](../README.md) 的「架构」一节。

---

## 1. 设计目标与约束

| 目标 | 落地手段 |
| --- | --- |
| **分层清晰** | 四层目录（domain / infrastructure / application / interfaces），每层职责单一 |
| **扩展性强** | 分析维度走插件协议；历法数据源走端口协议；两条扩展线均不改既有代码 |
| **低耦合** | 核心零第三方依赖；领域层只依赖自己定义的 `Protocol` |
| **多入口一致** | 所有入口共用同一个 `BaziService` 门面与同一个框架无关路由内核 |
| **可迁移** | 无框架锁定：REST（stdlib / FastAPI）、CLI、Skill、云函数都是薄壳 |

硬性约束（不可打破）：

1. `dependencies = []` —— 核心运行时零第三方依赖，全部基于标准库。
2. **依赖方向严格单向向内** —— 外层可依赖内层，内层永不反向依赖外层。
3. **领域层不知道 HTTP、不知道 JSON、不知道 CLI** —— 只抛领域异常。

---

## 2. 分层与职责

```
src/bazi_paipan/
├── domain/            领域层：纯业务规则。不引用任何其他层，零外部依赖
├── infrastructure/    基础设施层：实现领域层声明的端口
├── application/       应用层：用例编排 + 输入归一化
└── interfaces/        接口层：把领域能力翻译成具体传输形态
```

### 2.1 domain —— 领域层

**唯一职责：承载八字业务知识。** 不知道调用方是谁，也不关心结果怎么传输。

| 模块 | 内容 | 说明 |
| --- | --- | --- |
| `constants.py` | 天干、地支、五行、藏干及权重、纳音、十二长生、神煞、节气黄经表 | 整个系统的「知识底座」，纯数据 |
| `errors.py` | `BaziError` 及 5 个子类 | 领域异常；接口层负责翻译成状态码 |
| `models/` | `GanZhi` / `Pillar` / `PillarRole` / `BaziChart` / `CalendarContext` / `BirthProfile` / `GeoLocation` / `LuckCycle` / `AnnualLuck` / `LuckStart` | 值对象与聚合根 |
| `calendar/` | `julian.py`（儒略日）、`delta_t_table.py`（ΔT）、`solar_time.py`（真太阳时）、`ports.py`（**端口协议**） | 历法引擎；`ports.py` 是本层对外唯一的「需求声明」 |
| `calculators/` | `four_pillars.py`、`luck_cycle.py`、`context.py` | 排盘算法本体 |
| `analyzers/` | `base.py`（协议 + 注册中心）、`basic.py`、`shen_sha.py` | 可插拔解读插件 |

**领域层唯一的「外向」依赖是 `ports.py` 里的两个 `Protocol`：**

```python
class SolarTermProvider(Protocol):
    def term_instant(self, year: int, name: str) -> datetime: ...
    def terms_of_year(self, year: int) -> tuple[SolarTermEvent, ...]: ...

class SunLongitudeProvider(Protocol):
    def apparent_longitude(self, instant_utc: datetime) -> float: ...
```

领域层表达「我需要知道某年某节气的时刻」，但**不知道**这个时刻是算出来的、查表得来的、还是远程 API 返回的。
注意 `Protocol` 是结构化子类型——实现者**不需要 import 领域层**，也不需要继承任何东西。

### 2.2 infrastructure —— 基础设施层

**唯一职责：实现领域层声明的端口。** 依赖方向 `infrastructure → domain`。

| 模块 | 实现 | 关键点 |
| --- | --- | --- |
| `solar/astronomy.py` | VSOP87D 截断级数 + IAU1980 章动 + 光行差 | 太阳视黄经，纯数学 |
| `solar/ephemeris_data.py` | 级数系数数据表 | 由 `tools/build_ephemeris_data.py` 生成 |
| `solar/provider.py` | `MeeusSolarTermProvider` | 实现 `SolarTermProvider` + `SunLongitudeProvider`；牛顿迭代求节气时刻 |
| `geo/city_data.py` | 约 340 城市 + `PROVINCE_CAPITALS` 省级映射 | 纯数据 |
| `geo/city_repository.py` | `CityRepository.find/search/resolve` | 受约束的行政区匹配算法 |
| `geo/dst.py` | `dst_offset_hours(moment, region)` | 中国大陆 1986—1991、中国台湾地区历史夏令时 |

**替换任何一个实现都不需要改动业务代码。** 例如换成查表法提供节气：

```python
class TableSolarTermProvider:          # 不 import domain 的任何东西
    def term_instant(self, year, name): ...
    def terms_of_year(self, year): ...

service = BaziService(
    city_repository=...,
    solar_provider=TableSolarTermProvider(),   # 仅换这一行
    analyzer_registry=AnalyzerRegistry.default(),
)
```

### 2.3 application —— 应用层

**唯一职责：编排用例 + 归一化输入。** 依赖方向 `application → domain`。

| 模块 | 职责 |
| --- | --- |
| `dto.py` | `CastRequest` / `CastOptions`：把「任意来源的宽松输入」归一化为强类型请求。**所有入口共用的闸门** |
| `service.py` | `BaziService` 门面 + `create_default_service()` 组合根 |

`dto.py` 是「脏活集中营」，把入口的混乱挡在一处：

* 6 种出生时间格式解析
* 性别别名归一化（`男/女/male/female/m/f/1/0/nan/nv`）
* **选项布尔归一化**：解决 HTTP query 里 `lateZiNextDay=false` 的 `"false"` 非空字符串恒为真这一经典陷阱
* **选项别名归一化**：`useTrueSolarTime` / `trueSolarTime` / `use_true_solar_time` 全部映射到同一个规范键，避免互相覆盖
* **三层优先级**：嵌套 `options` 子对象 > 顶层平铺键

`service.py` 的编排流程（`BaziService.cast`）：

```
1. 解析出生地        _cities.resolve(...)            -> GeoLocation
2. 处理夏令时        dst_resolver(...)                -> 标准时
3. 组装历法环境      CalendarEnv(solar_provider)      -> 交给领域层的纯函数
4. 四柱定盘          compute_four_pillars(...)        -> PillarBasis
5. 组装命盘骨架      BaziChart(profile, calendar, pillars)
6. 大运与流年        compute_luck_cycles / annual_lucks
7. 执行分析器        analyzer_registry.run_selected / run_all
8. 返回聚合根        BaziChart
```

**`create_default_service()` 是唯一的组合根。** 所有具体实现的绑定只在这一个函数里发生：

```python
def create_default_service() -> BaziService:
    from ..infrastructure.geo.city_repository import default_repository
    from ..infrastructure.geo.dst import dst_offset_hours
    from ..infrastructure.solar.provider import MeeusSolarTermProvider

    return BaziService(
        city_repository=default_repository(),
        solar_provider=MeeusSolarTermProvider(),
        analyzer_registry=AnalyzerRegistry.default(),
        dst_resolver=dst_offset_hours,
    )
```

这是**依赖倒置**的落点：应用层用构造函数接收抽象（`Any` / `Protocol`），基础设施实现在这里注入。
因此测试可以注入假实现，生产可以换真实现，业务代码一行不动。

### 2.4 interfaces —— 接口层

**唯一职责：翻译。** 薄壳，业务逻辑**不允许**落在这里。依赖方向 `interfaces → application → domain`。

| 模块 | 形态 | 说明 |
| --- | --- | --- |
| `api/router.py` | `Router.handle(method, path, query, body) -> Response` | **框架无关路由内核**，纯函数 |
| `api/stdlib_server.py` | 零依赖 HTTP 服务 | 用 `http.server` 包一层 |
| `api/fastapi_app.py` | FastAPI 适配器 | 自动 OpenAPI 文档；模块级受控导入 |
| `cli/` | `python -m bazi_paipan ...` | 命令行 |
| `skill/` | JSON in / JSON out | WorkBuddy Skill 适配器 |
| `render.py` | 中文对齐表格 / Markdown | 显示宽度对齐（CJK 占 2 格） |

**路由内核是接口层最重要的一块。** 它把 REST 语义抽成纯函数，于是：

```
POST /v1/charts  ──┐
                   ├──> Router.handle("POST", "/v1/charts", query, body) ──> Response
GET  /v1/charts/preview ──┘
```

* FastAPI 适配器：把 `Request` 拆成 `(method, path, query, body)` 交给内核，把 `Response` 转成 `JSONResponse`
* stdlib 服务器：从 socket 解析请求，同样交给内核
* 未来的微信云函数入口：同理
* **单元测试可以直接调用 `Router.handle(...)`，无需启动任何服务器**

这是「多入口行为逐字节一致」的根本原因——它们确实跑的是同一份代码。

---

## 3. 依赖规则

```
        interfaces
             │  依赖
             ▼
        application
             │  依赖
             ▼
          domain  ◄──── infrastructure
        （端口）  implements（实现）
```

三条铁律：

1. **domain 不 import 任何其他层。** 校验方式：`grep -rn "from \.\." src/bazi_paipan/domain/` 只应出现 `..domain` 内部的相对引用。
2. **infrastructure 可以 import domain**（为了满足 `Protocol` 的签名），但 domain 不反过来 import infrastructure。
3. **interfaces 之间不互相依赖。** `fastapi_app.py` 不 import `stdlib_server.py`；两者都只 import `router.py`。

依赖注入全部在 `create_default_service()` 完成，因此**没有任何模块级全局单例**（除了纯数据表）。

---

## 4. 扩展点

### 4.1 扩展线 A：新增分析维度（最常用）

`analyzer` 插件协议把「排盘」与「解读」彻底切开：

```
排盘 calculators  ──> BaziChart 骨架（不可变）──>  解读 analyzers（插件）
```

新增「星运」只需三步，**不动任何既有文件**：

```python
# 1. 实现协议（结构化子类型，无需继承）
class StarFortuneAnalyzer:
    key = "starFortune"
    label = "星运"

    def analyze(self, chart: BaziChart, context: AnalysisContext) -> Any:
        return {"items": [...]}          # 任意可 JSON 序列化结构

# 2. 注册
service = create_default_service()
service.analyzer_registry.register(StarFortuneAnalyzer())

# 3. 结果自动出现在 chart.extras["starFortune"]，
#    并立即被 REST / CLI / Skill 三个入口与渲染层识别
```

**为什么结果放 `extras` 字典而不是给 `BaziChart` 加字段？**
`BaziChart` 是聚合根，每加一个分析维度就改一次它的结构，会导致 5 个入口 + 渲染层 + 全部测试跟着改。
`extras: dict[str, Any]` 让「新增维度」变成零侵入操作——这正是开闭原则要的效果。

注册中心的保证：

| 场景 | 行为 |
| --- | --- |
| `key` 重复注册 | 抛 `AnalyzerError`，需显式 `override=True` 才覆盖 |
| 单个分析器内部抛异常 | 包装为 `AnalyzerError` 并携带 `key`，**不静默吞掉**，也不拖垮整盘 |
| 请求了未注册的 `key` | 抛 `UnknownAnalyzerError` → HTTP **400**（调用方传错，客户端错误） |
| 分析器运行中出错 | `AnalyzerError` → HTTP **500**（服务端插件故障） |

最后两条的区分很重要：把「调用方写错标识」报成 500 会让排障方向完全跑偏。

`AnalysisContext` 是分析器的运行时上下文。**未来新增需求只给它加字段，分析器签名保持稳定**——
这是避免「每加一个功能就要改所有分析器签名」的关键设计。

### 4.2 扩展线 B：替换历法/地理数据源

实现 `SolarTermProvider` 后注入 `BaziService` 即可（见 2.2 示例）。
适用场景：追求秒级精度的查表法、接入外部历法服务、改用其他星历算法。

---

## 5. 关键设计取舍

### 5.1 为什么真太阳时用「经度 + 均时差」双修正？

墙上时钟时间与命理所用的「太阳视时」有两个偏差来源：

| 来源 | 量级 | 处理 |
| --- | --- | --- |
| 经度偏离时区中央经线 | 每度 4 分钟（杭州约 +0.6 分，乌鲁木齐可达 −30 分） | `longitude_offset_minutes` |
| 地球轨道偏心率 + 黄赤交角 | ±16 分钟（2/11 极小 ≈ −14.2 分，11/3 极大 ≈ +16.4 分） | `equation_of_time_minutes` |

两者相加才是真太阳时。仅做经度修正会引入最大 16 分钟的误差——**足以把时柱整体挪错一个时辰**。

`CalendarContext` 保留全部中间量（真太阳时、均时差、夏令时、所属节气、交节时刻），
排盘结果出现争议时这些数据是复盘依据。

### 5.2 为什么节气要算到秒级？

节气时刻是**月柱分界的硬边界**。出生时刻落在交节前后，月柱会完全不同。
所以本项目把节气精度做到与 JPL DE421 行星历表偏差 ≤ 2.1 秒（详见 README「精度验证」）。

技术支柱三件：VSOP87D 截断级数 + IAU1980 章动 + ΔT 实测表（1890—2025）。

### 5.3 为什么宁可报错也不猜测？

两个真实事故驱动了这条原则：

* 城市匹配曾用宽松子串匹配，`city="火星城"` 因「长沙」的别名「星城」是它的子串，**静默**返回 HTTP 200 并用长沙排盘。
* 分析器 `resolve` 曾直接过滤未注册的 `key`，调用方写了错别字却拿到 `ok: true` 和一个空结果。

两处现在都改为明确报错：`UNKNOWN_LOCATION` / `UNKNOWN_ANALYZER`，HTTP 422 / 400。
**错误的答案比没有答案更危险。**

### 5.4 为什么 FastAPI 适配器用模块级受控导入？

`from __future__ import annotations` 会让所有注解变成字符串，由 Pydantic 在运行时到**模块全局命名空间**解析。
如果路由函数里写 `from fastapi.responses import JSONResponse`（函数内局部导入），
注解 `-> JSONResponse` 就成了无法解析的 `ForwardRef`，导致 `/openapi.json` 直接抛 `PydanticUserError`
——而 OpenAPI 文档恰恰是选 FastAPI 的主要理由。

因此 `fastapi_app.py` 改为**模块级** `try/except ModuleNotFoundError` 受控导入，
配合 `-> Any` 与 `response_model=None`，既保证零依赖环境能 import，又保证 FastAPI 文档正常生成。

### 5.5 为什么零依赖？

目标运行时包含 Serverless、边缘节点、微信小程序后端。第三方依赖越多，可部署面越窄、供应链风险越大。
标准库足够实现天文历法、城市库与 HTTP 服务，因此没必要引入依赖。

代价是代码量（约 9800 行含测试），但换来了「`pip install` 后即可运行，无需编译任何 C 扩展」。

---

## 6. 数据流全景

```
                   ┌──────────────────────────────────────────────┐
用户输入（宽松）    │ {"birthTime":"1990-05-20 14:30",            │
                   │  "gender":"女","city":"杭州",                │
                   │  "options":{"useTrueSolarTime":true}}        │
                   └───────────────────┬──────────────────────────┘
                                       │
                ┌──────────────────────┴──────────────────────┐
                │ 接口层：router / cli / skill                 │
                │ （薄壳，只做传输格式转换）                     │
                └──────────────────────┬──────────────────────┘
                                       ▼
                ┌──────────────────────────────────────────────┐
                │ 应用层：CastRequest.from_mapping              │
                │ 归一化日期格式 / 性别 / 布尔选项 / 别名         │
                └──────────────────────┬──────────────────────┘
                                       ▼
                ┌──────────────────────────────────────────────┐
                │ 应用层：BaziService.cast 编排                 │
                └───┬──────────────┬──────────────┬────────────┘
                    │              │              │
          ┌─────────▼──────┐ ┌─────▼──────┐ ┌────▼─────────────┐
          │ city_repository│ │dst_resolver│ │solar_provider 端口│
          │  → GeoLocation │ │ → 标准时    │ │ → CalendarEnv    │
          └────────────────┘ └────────────┘ └────┬─────────────┘
                                                  ▼
                              ┌──────────────────────────────────┐
                              │ 领域层纯函数                     │
                              │ compute_four_pillars → PillarBasis│
                              │ compute_luck_cycles / annual_lucks│
                              └───────────────┬──────────────────┘
                                              ▼
                              ┌──────────────────────────────────┐
                              │ BaziChart 聚合根（不可变骨架）    │
                              └───────────────┬──────────────────┘
                                              ▼
                              ┌──────────────────────────────────┐
                              │ 分析器插件：registry.run_*(chart) │
                              │ → chart.extras[key]              │
                              └───────────────┬──────────────────┘
                                              ▼
                              ┌──────────────────────────────────┐
                              │ chart.to_dict() → JSON           │
                              │ 或 render.py → 中文对齐表格       │
                              └──────────────────────────────────┘
```

---

## 7. 代码地图

| 关注点 | 入口文件 |
| --- | --- |
| 想加分析维度 | `src/bazi_paipan/domain/analyzers/base.py` + `basic.py` 示例 |
| 想换节气算法 | `src/bazi_paipan/infrastructure/solar/provider.py` |
| 想加城市 | `src/bazi_paipan/infrastructure/geo/city_data.py` |
| 想改输入解析规则 | `src/bazi_paipan/application/dto.py` |
| 想加 HTTP 端点 | `src/bazi_paipan/interfaces/api/router.py` 的 `_register()` |
| 想改输出格式 | `src/bazi_paipan/interfaces/render.py`（显示）/ `models/chart.py`（JSON） |
| 想接新入口 | 参考 `interfaces/skill/`，只需调 `BaziService` |
| 想验证节气精度 | `tools/verify_solar_terms.py` |
| 想了解真值来源 | `tests/refdata.py` |

---

## 8. 测试策略

| 层次 | 文件 | 关注点 |
| --- | --- | --- |
| 知识底座 | `test_constants.py` | 数据表自洽性（五行循环、藏干权重和 = 100、纳音分组） |
| 天文精度 | `test_astronomy.py` | 对 JPL DE421 逐项比对，每项 ≤ 5 秒 |
| 排盘正确性 | `test_four_pillars.py` / `test_luck_cycle.py` | **全表枚举**（十神 10×10、五虎遁 10×12、五鼠遁全表）+ 手工推演样例 |
| 插件体系 | `test_analyzers.py` | 注册/覆盖/未知标识报错/扩展性 |
| 输入归一化 | `test_dto.py` / `test_city_repository.py` | 边界与**回归锁定**（`find("火星城") is None`） |
| 接口一致性 | `test_api.py` | 路由内核纯函数直调 + 真实 socket + **FastAPI 与 stdlib 逐字节对比** |
| 渲染 | `test_render.py` | 显示宽度对齐、列数平衡 |

零第三方依赖环境下 320 项通过；安装 FastAPI 后 328 项通过。

`tests/refdata.py` 集中存放**外部真值**（JPL 节气表、手工推演命盘、十神/遁法全表），
是「测试凭什么可信」的答案来源。
