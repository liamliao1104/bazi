# bazi-paipan

八字排盘引擎。输入**出生时间 + 出生地 + 性别**，输出四柱八字、真太阳时、大运流年，  
以及空亡、十神、藏干、纳音、十二长生、五行力量、神煞等分析结果。

设计目标：**分层清晰、扩展性强、低耦合**，同一份核心能力可交付给 REST API、CLI、  
WorkBuddy Skill，未来可直接复用到 Web 前端与微信小程序后端。

---

## 亮点

| 维度          | 说明                                                                              |
| ----------- | ------------------------------------------------------------------------------- |
| **核心零依赖**   | `dependencies = []`。历法天文、农历、城市库、HTTP 服务全部用标准库实现，可嵌入任意运行时（Serverless、边缘节点、小程序后端） |
| **天文精度**    | 节气时刻对比 **JPL DE421 行星历表**，偏差 ≤ **2.2 秒**（实测均值 1.35 秒）                           |
| **农历输入**    | 定朔 + 中气定序按 GB/T 33661-2017 置闰，支持农历生日排盘与公历/农历互转；1900—2100 逐日与独立实现比对零差异           |
| **真太阳时**    | 经度修正 + 均时差 + 夏令时（含中国大陆 1986—1991 历史区间），自动换算                                     |
| **插件化分析器**  | 新增「星运」等维度只需注册一个 `Analyzer`，**不改动任何既有代码**，符合开闭原则                                 |
| **多入口一致**   | REST / CLI / Skill 共用同一个**框架无关路由内核**，实测响应逐字节相同                                  |
| **宁可报错不猜测** | 认不出的地名、分析器一律明确报错，绝不静默回退到错误结果                                                    |

---

## 快速开始

```bash
cd bazi-paipan
export PYTHONPATH=src        # 或 pip install -e .
```

### 1. Python 内调用

```python
from bazi_paipan import create_default_service

service = create_default_service()
result = service.cast_dict({
    "birthTime": "1990-05-20 14:30",
    "gender": "女",
    "city": "杭州",
})

print(result["summary"]["eightCharacters"])   # 庚午 辛巳 乙酉 癸未
print(result["calendar"]["trueSolarTime"])    # 1990-05-20 13:34:09
print(result["luckStart"]["description"])     # 出生后 4 年 9 个月 25 天起运（虚岁 6 岁）
print(result["profile"]["lunar"]["text"])     # 农历庚午年四月廿六

# 农历生日直接排盘（闰月是独立维度，用 lunarLeapMonth 标明）
lunar_result = service.cast_dict({
    "calendar": "lunar",
    "lunarYear": 2023, "lunarMonth": 2, "lunarDay": 15,
    "lunarLeapMonth": True, "hour": 8, "minute": 0,
    "gender": "男", "city": "北京",
})
print(lunar_result["profile"]["solarDate"])   # 2023-04-05
print(lunar_result["profile"]["lunar"]["text"])  # 农历癸卯年闰二月十五
```

### 2. 命令行

输出示例：

```
══════════════════════════════════════════════
  八 字 排 盘
══════════════════════════════════════════════
出生：1990-05-20 14:30:00  浙江省杭州
性别：女
真太阳时：1990-05-20 13:34:09（经度 +0.6 分，均时差 +3.5 分）
夏令时修正：-1 小时
节令：立夏（交节 1990-05-06 02:35:28）

────────────────────────────────────────────────────────────────
             年柱          月柱          日柱          时柱
────────────────────────────────────────────────────────────────
  主星       正官          七杀          日主          偏印
  天干        庚            辛            乙            癸
  地支        午            巳            酉            未
  藏干      丁/己        丙/庚/戊         辛         己/丁/乙
  副星    食神/偏财   伤官/正官/正财     七杀     偏财/食神/比肩
  星运       长生          沐浴           绝            养
  自坐       沐浴           死            绝            墓
  纳音      路旁土        白蜡金        泉中水        杨柳木
────────────────────────────────────────────────────────────────
八字：庚午 辛巳 乙酉 癸未
日主：乙（木）
五行：木14.4%  火19.4%  土13.1%  金40.6%  水12.5%
```

### 3. HTTP 服务

**零依赖模式**（开箱即用）：

```bash
python -m bazi_paipan serve --port 8000            # 默认 stdlib 引擎
```

**FastAPI 模式**（自动 OpenAPI 文档）：

```bash
pip install "bazi-paipan[server]"
uvicorn bazi_paipan.interfaces.api.fastapi_app:app --reload
```

两者共用同一路由内核，接口行为**完全一致**（有回归测试保证）。

| 方法   | 路径                                          | 说明                        |
| ---- | ------------------------------------------- | ------------------------- |
| GET  | `/health`                                   | 健康检查                      |
| GET  | `/v1/meta`                                  | 能力与选项说明                   |
| GET  | `/v1/analyzers`                             | 可用分析器列表                   |
| GET  | `/v1/cities?q=杭州`                           | 出生地联想查询                   |
| GET  | `/v1/solar-terms?year=2024`                 | 某年二十四节气精确时刻               |
| GET  | `/v1/lunar/months?year=2024`                | 某农历年的月份表（月长、闰月、公历区间）      |
| GET  | `/v1/lunar/convert?year=2024&month=1&day=1` | 农历与公历互转（`?solarDate=` 反向） |
| POST | `/v1/charts`                                | 排盘（主接口）                   |
| GET  | `/v1/charts/preview`                        | 排盘（GET 便捷版，参数走 query）     |

```bash
curl -X POST http://127.0.0.1:8000/v1/charts \
  -H 'content-type: application/json' \
  -d '{"birthTime":"1990-05-20 14:30","gender":"女","city":"杭州"}'
```

### 4. Skill 适配器（JSON in / JSON out）

```bash
# 通过参数
python -m bazi_paipan.interfaces.skill --input '{"birthTime":"1990-05-20 14:30","gender":"女","city":"杭州"}'

# 或通过管道
echo '{"birthTime":"1990-05-20 14:30","gender":"女","city":"杭州"}' | python -m bazi_paipan.interfaces.skill

# 获取工具描述（可直接写入 SKILL.md 供 Agent 注册）
python -m bazi_paipan.interfaces.skill --action describe
```

```python
from bazi_paipan.interfaces.skill import run, describe

run({"birthTime": "1990-05-20 14:30", "gender": "女", "city": "杭州",
     "analyzers": ["kongWang", "shenSha"]})
# -> {"ok": True, "format": "json", "data": {...}}
```

---

## 输入参数

| 参数                                      | 别名                                                | 说明                                                 |
| --------------------------------------- | ------------------------------------------------- | -------------------------------------------------- |
| `birthTime`                             | `birth_time` / `birthday` / `datetime` / `date`   | 出生时间，见下方支持格式；`calendar=lunar` 时年月日按**农历**解读        |
| `calendar`                              | `calendarType`                                    | `solar`（默认）/ `lunar`                               |
| `lunarYear` / `lunarMonth` / `lunarDay` | —                                                 | 农历出生日期的拆分写法，优先于 `birthTime`                        |
| `lunarLeapMonth`                        | `leapMonth` / `isLeapMonth` / `leap`              | 是否为闰月；农历月份本身有重名（四月与闰四月），仅凭年月日无法唯一定位                |
| `gender`                                | `sex`                                             | `男`/`女`/`male`/`female`/`m`/`f`/`1`/`0`/`nan`/`nv` |
| `city`                                  | `birthCity` / `birthPlace` / `place` / `location` | 城市名，内置约 340 个中外城市                                  |
| `longitude` / `latitude`                | `lng` / `lat`                                     | 直接给经纬度最精确，优先于 `city`                               |
| `timezoneOffset`                        | `timezone` / `tz`                                 | 时区偏移（小时），默认 8                                      |
| `analyzers`                             | `analyze`                                         | 只返回指定分析器，支持 key（`kongWang`）或中文名（`空亡`）；逗号分隔或数组      |
| `luckCycleCount`                        | —                                                 | 排多少步大运，默认 10                                       |
| `annualLuckStartYear`                   | —                                                 | 流年起始公历年。**省略即取「近期流年窗口」**（当前年往前 1 年）                |
| `annualLuckSpan`                        | —                                                 | 排多少个流年，默认 6（与起始年成对；只给其中一个时，另一个用默认值）                |
| `options`                               | —                                                 | 排盘口径选项，见下表                                         |

> **流年窗口（近期流年）**：`annualLuckStartYear` / `annualLuckSpan` 都不传时，  
> 排 **当前年前后**共 6 个流年（往前 1、往后 4，以立春为界换年），而不是自出生年起 10 个。  
> 理由是读盘的人关心眼下与往后几年。窗口常量**只在本服务定义一处**  
> （`domain/calculators/luck_cycle.py` 的 `RECENT_ANNUAL_*`），  
> 调用方不必自行维护 —— 需要知道当前口径时读 `GET /v1/meta` 的 `annualWindow` 字段。  
> 显式传值则完全按传入值排（响应 `input.annualLuckStartYear` / `annualLuckSpan` 回显生效值）。

支持的出生时间格式（公历）：

```
1990-05-20 14:30        1990-05-20T14:30:00     1990/5/20 14:30
1990年5月20日14时30分     199005201430            1990-05-20（默认 00:00）
```

农历输入的三种写法（优先级由高到低，时刻规则同公历）：

```
1) 拆分字段：  {"lunarYear":1990,"lunarMonth":4,"lunarDay":26,"lunarLeapMonth":false,"hour":14,"minute":30}
2) 中文写法：  {"calendar":"lunar","birthTime":"1990年四月廿六 14:30"}   ← 「闰四月」即闰月
3) 数字写法：  {"calendar":"lunar","birthTime":"1990-04-26 14:30"}      ← 闰月须 lunarLeapMonth=true
```

响应中 `profile.lunar` 始终返回出生日的农历日期（`text` 如「农历庚午年四月廿六」），公历输入同样回带；农历输入则会在 `profile.solarDate` 给出换算后的公历日期。

排盘选项（`options` 子对象，或在 GET 请求中平铺为顶层参数）：

| 选项                 | 默认       | 说明                                     |
| ------------------ | -------- | -------------------------------------- |
| `useTrueSolarTime` | `true`   | 是否启用真太阳时。**强烈建议开启**                    |
| `lateZiNextDay`    | `true`   | 晚子时（23:00 后）日柱是否进位                     |
| `yearBoundary`     | `lichun` | 年柱分界：`lichun`（立春）或 `lunar_new_year`    |
| `applyDst`         | `true`   | 是否套用夏令时修正（覆盖中国大陆 1986—1991、中国台湾地区历史区间） |

---

## 输出结构

```jsonc
{
  "profile":  { "localTime": "...", "gender": "female", "genderLabel": "女", "location": {...} },
  "calendar": { "clockTime": "...", "standardTime": "...", "trueSolarTime": "...",
                "utcTime": "...", "longitudeOffsetMinutes": 0.62, "equationOfTimeMinutes": 3.54,
                "dstOffsetHours": 1.0, "solarTerm": "立夏", "jieStartTime": "...",
                "nextJieTime": "...", "solarYear": 1990, "isLateZi": false, "dayBasisDate": "..." },
  "pillars":  { "year": {...}, "month": {...}, "day": {...}, "hour": {...} },
  "summary":  { "eightCharacters": "庚午 辛巳 乙酉 癸未", "dayMaster": "乙",
                "dayMasterElement": "木", "elementDistribution": {...}, "elementWeights": {...} },
  "luckStart":    { "direction": "backward", "directionLabel": "逆行", "years": 4,
                    "months": 9, "days": 25, "startYear": 1995,
                    "startAge": 6, "startAgeReal": 4, "description": "..." },
  "luckCycles":   [ { "index": 1, "ganZhi": "庚辰", "tenGod": "正官",
                      "startAge": 6, "endAge": 15, "startYear": 1995, "endYear": 2004 } ],
  "annualLucks":  [ { "year": 2025, "age": 36, "ganZhi": "乙巳", "tenGod": "比肩" },
                    /* … 近期流年窗口：当前年前后共 6 个 … */ ],
  "extras":       { "kongWang": {...}, "tenGods": {...}, "shenSha": {...}, ... },
  "input":            { /* 归一化后的请求 */ },
  "availableAnalyzers": [ { "key": "kongWang", "label": "空亡" } ]
}
```

**年龄口径**：同时给出两种，避免歧义 —— `startAge` 为虚岁（传统命理惯用，出生即 1 岁），  
`startAgeReal` 为周岁（出生后经过的整年数，与 `description` 中的数字一致）。

---

## 架构

```
src/bazi_paipan/
├── domain/              领域层 —— 纯业务规则，零第三方依赖
│   ├── constants.py         知识底座（干支、五行、藏干、纳音、节气……）
│   ├── errors.py            领域异常（接口层负责翻译成 HTTP 状态码）
│   ├── models/              值对象与聚合根（GanZhi / Pillar / BaziChart / LuckCycle）
│   ├── calendar/            历法引擎（儒略日、ΔT、真太阳时、农历编排规则）+ 端口协议
│   ├── calculators/         排盘算法（四柱、大运、流年）
│   └── analyzers/           可插拔分析器协议 + 注册中心
│
├── infrastructure/      基础设施 —— 领域端口的具体实现
│   ├── solar/               VSOP87D + IAU1980 + ΔT 表 → MeeusSolarTermProvider
│   ├── lunar/               Meeus 朔望（第 49 章）+ 中气定序 → MeeusLunarCalendar
│   └── geo/                 城市库（约 340 城市）、行政区匹配、夏令时规则
│
├── application/         应用层 —— 用例编排与门面
│   ├── dto.py               输入归一化（日期格式、性别、选项）—— 所有入口共用闸门
│   └── service.py           BaziService 门面 + create_default_service 组合根
│
└── interfaces/          接口层 —— 薄壳，业务逻辑不落在这里
    ├── api/                 router（框架无关内核）/ stdlib_server / fastapi_app
    ├── cli/                 命令行
    ├── skill/               JSON in / JSON out 适配器
    └── render.py            文本 / Markdown 渲染
```

**依赖方向严格单向向内**：`interfaces → application → domain ← infrastructure`。  
领域层通过 `domain/calendar/ports.py` 定义协议（`SolarTermProvider`、`SunLongitudeProvider`），  
由基础设施层实现，因此替换太阳位置算法、城市数据源、夏令时规则都不需要改动业务代码。

详见 [`docs/architecture.md`](docs/architecture.md)。

---

## 扩展：新增一个分析维度

以「星运」为例，只需三步，**不动任何既有文件**：

```python
# 1. 实现协议（结构化子类型，无需继承基类）
class StarFortuneAnalyzer:
    key = "starFortune"
    label = "星运"

    def analyze(self, chart, context):
        return {"items": [...]}      # 任意可 JSON 序列化的结构

# 2. 注册
from bazi_paipan import create_default_service
service = create_default_service()
service.analyzer_registry.register(StarFortuneAnalyzer())

# 3. 结果自动出现在 chart.extras["starFortune"]，并立即被
#    REST / CLI / Skill 三个入口与渲染层识别
```

约束与保障：

- `key` 重复会抛 `AnalyzerError`（需显式 `override=True` 才覆盖）
- 单个分析器抛异常会被包装成 `AnalyzerError` 并携带 `key`，不会静默吞掉
- 请求了未注册的 `key` 会抛 `UnknownAnalyzerError`（HTTP 400），**不会静默返回空结果**

---


## 精度验证

节气时刻是四柱定盘的边界依据，因此做了严格交叉验证。

**方法**：用 Skyfield + **JPL DE421 行星历表**（NASA 官方数值历表）作为基准真值。

**2024 年二十四节气结果**：

| 对比对象                 | 平均偏差        | 偏差范围             |
| -------------------- | ----------- | ---------------- |
| 本项目 vs **JPL DE421** | **−1.35 秒** | [−2.14, −0.47] 秒 |
| 本项目 vs 常见中文节气表       | +12.7 秒     | [+11, +14] 秒     |

结论：本项目实现与 JPL 历表一致到 2.2 秒以内。网络上流传的中文节气表系统性偏早约 14 秒  
（推测使用了较旧的 ΔT 预测或低精度太阳位置模型），**不宜作为基准**。

其他已交叉验证项：

- 太阳视黄经与参考实现偏差 < 0.022 角秒
- 均时差与天文年历偏差 < 0.4 分钟（2 月 11 日约 −14.2 分、11 月 3 日约 +16.4 分）
- ΔT 采用 1890—2025 实测表 + Espenak & Meeus 多项式外推，2024 年取 69.2 秒
- 十神 10×10 全表、五虎遁 10 年干 × 12 月支全表、五鼠遁全表逐项核对
- 排盘端到端样例逐柱手工推演核对（见 `tests/refdata.py`）
- **农历**：1900—2100 共 73,384 天与 `lunardate` 逐日比对**零差异**；2,487 次朔  
  时刻与 PyEphem（独立天文算法）比对，最大偏差 98.8 秒、**北京日期不一致 0 次**；  
  节点事实核验（中秋逢国庆、2033 闰十一月等）全部通过

重新验证：

```bash
pip install "bazi-paipan[verify]"
python tools/verify_solar_terms.py
```

---

## 测试

```bash
export PYTHONPATH=src
python -m unittest discover -s tests -v
```

- 403 项用例，**零第三方测试依赖**（仅用标准库 `unittest`）
- 安装 FastAPI 后增至 411 项（额外覆盖适配器一致性与 OpenAPI 文档生成）
- 覆盖：知识底座自洽性、天文精度、农历编排规则（人工桩数据）与朔望算法、  
  十神/遁法全表、四柱端到端、大运折算、分析器插件体系、城市解析回归、  
  DTO 归一化（含农历输入）、路由内核与错误码、渲染对齐

---

## 代码质量

```bash
pip install ruff mypy
ruff check src tests tools     # 静态检查（配置见 pyproject.toml）
mypy src/bazi_paipan                  # 严格类型检查（strict = true）
```

两项检查均为**零告警**：

| 工具   | 范围                                | 结果                |
| ---- | --------------------------------- | ----------------- |
| ruff | `E F W I UP B C4 SIM N ANN` 规则集   | All checks passed |
| mypy | `src/bazi_paipan` 45 个文件，`strict = true` | no issues found   |

---

## 已知边界

- **可靠区间 1900—2100**：受 ΔT 数据表与 VSOP87 截断范围约束，公历与农历同用此区间，超区间报错
- **城市库约 340 个**：未收录的城市请直接传 `longitude`/`latitude`（更精确）
- 节气时刻与 JPL 存在 ≤ 2.2 秒的系统性偏差，仅当出生时刻落在节气/时辰边界 2 秒内才有影响
- 朔时刻自研实现与高精度历表存在 ≤ 99 秒偏差，仅当朔恰好落在北京时间午夜 1.5 分钟内  
  才可能让农历月首差一天；1900—2100 全区间逐日比对已确认**无此情形**
- 1929 年前农历日界采用北京地方平太阳时（UTC+7:45:40），与当时官颁历书一致；  
  沿用标准时制的查表类库在这一窗口可能相差一天

---

## License

MIT
