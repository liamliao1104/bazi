# bazi-web

八字排盘 Web 版 —— React 前端 + `serve.py` 一体化服务（一个端口同时提供页面与 REST API）。

后端**不内嵌在本目录**：排盘引擎的唯一源是仓库的 `services/paipan`，由仓库根目录的  
`bootstrap.sh` 以**可编辑模式**装进根级虚拟环境 `../.venv`。因此这里只有前端与启动脚本；  
改后端改 `services/paipan`，Web 通过可编辑安装消费同一份源码，不存在副本漂移。

用户填写**出生时间（公历或农历）+ 出生地 + 性别**（信息区在上、结果区在下的上下结构），  
页面即时调用排盘引擎，展示四柱命盘、五行强弱、真太阳时换算、命局简评、大运流年。

---

## 目录结构

```
apps/web/                                # 后端源码在仓库的 services/paipan，不在此目录内
├── web/                 # 前端：Vite + React 18 + TypeScript
│   ├── src/
│   │   ├── api/         #   API 客户端与类型定义  ← 前后端契约所在
│   │   ├── components/  #   Header / Footer / ChartResult（结果展示）
│   │   ├── lib/         #   五行配色、命局简评生成
│   │   ├── pages/       #   Home（首页）/ Paipan（排盘页）
│   │   └── styles/
│   ├── vite.config.ts   #   开发代理：/api -> http://127.0.0.1:8000
│   └── package.json
├── serve.py             # 一体化服务：一个端口同时提供前端页面与 REST API
├── start.sh             # 生产模式一键启动
├── dev.sh               # 开发模式一键启动（前后端分离 + 热更新）
├── scripts/
│   └── screenshot.mjs   # CDP 驱动无头 Chrome 重拍 README 三张截图
├── requirements.txt     # Python 依赖：-e ../../services/paipan（唯一后端源）
└── README.md
```

---

## 快速开始

### 方式一：生产模式（单端口，推荐先跑这个）

```bash
./start.sh                      # 默认 http://127.0.0.1:8000
PORT=9000 ./start.sh            # 指定端口
REBUILD=1 ./start.sh            # 强制重新构建前端
```

脚本会自动安装前端依赖、构建产物，然后由 `serve.py` 在**同一个端口**  
同时提供前端页面和 REST API。浏览器打开 `http://127.0.0.1:8000/` 即可排盘。

### 方式二：开发模式（前后端分离，前端热更新）

```bash
./dev.sh                        # 后端 8000 + 前端 5173（Vite 自动代理 /api）
API_PORT=9000 ./dev.sh          # 指定后端端口
```

前端改动由 Vite 热更新即时生效；后端改动需重启脚本。

### 方式三：手动分步启动

```bash
# 一次性：初始化根级共享环境（建 .venv 并以可编辑模式安装 services/paipan）
cd .. && ./bootstrap.sh && cd bazi-web

# 后端（唯一源是 services/paipan；用共享环境解释器启动，无需任何 PYTHONPATH）
cd ../../services/paipan && ../../.venv/bin/python -m bazi_paipan serve --port 8000

# 前端（另开终端）
cd ../../apps/web && npm install && npm run dev
```

> 环境要求：Python ≥ 3.10（核心零第三方依赖）、Node.js ≥ 18。  
> 若 `python3` 不是目标解释器，可用 `PYTHON=/path/to/python3 ./start.sh`。  
> `./dev.sh` 与 `./start.sh` 会在共享环境缺失时自动调用 `../bootstrap.sh`，通常无需手动执行上面第一步。

---

## 前后端如何交互

### 1. 统一的 `/api` 前缀（开发与生产行为一致）

前端所有请求都以 `/api` 开头，例如 `POST /api/v1/charts`。  
两种运行方式对该前缀的处理不同，但对前端代码完全透明：

| 运行方式         | 请求路径             | 处理者                     | 结果                                         |
| ------------ | ---------------- | ----------------------- | ------------------------------------------ |
| 开发（Vite）     | `/api/v1/charts` | `web/vite.config.ts` 代理 | 剥掉 `/api` → 转发到 `127.0.0.1:8000/v1/charts` |
| 生产（serve.py） | `/api/v1/charts` | `serve.py` 路由分发         | 剥掉 `/api` → 交给框架无关路由内核                     |

`serve.py` 除了识别 `/api` 前缀，还会把与路由表精确匹配的裸路径  
（`/health`、`/v1/*`）也当作 API 请求，因此上面两种来路都能正确处理。

### 2. 前端实际调用的接口

| 方法   | 路径                           | 用途                      | 前端调用位置                                   |
| ---- | ---------------------------- | ----------------------- | ---------------------------------------- |
| POST | `/v1/charts`                 | **排盘主接口**（公历 / 农历均走此接口） | `web/src/api/client.ts` → `fetchChart()` |
| —    | 无网络请求                       | 出生地联想（本地城市库）           | `web/src/lib/cities.ts` → `searchLocalCities()` |
| GET  | `/v1/lunar/months?year=2023` | 农历月份表（月长、闰月），渲染农历日期选择器  | `fetchLunarMonths()`（随农历年份切换）            |
| GET  | `/v1/lunar/convert?...`      | 公历 ↔ 农历互转，即时回显换算结果      | `lunarToSolar()` / `solarToLunar()`      |
| GET  | `/health`                    | 探活，页面显示「引擎已连接」          | `checkHealth()`                          |
| GET  | `/v1/meta`                   | 能力与选项说明（备用）             | `fetchMeta()`                            |

> **出生地联想不经过后端**：城市数据随前端打包在 `web/src/data/cities.json`，
> 由 `scripts/export_cities.py` 从 `bazi-paipan` 的 `city_data.py` 导出。
> 后端没启动时仍能输入城市、看到联想并选中经纬度；只有真正提交排盘时才需要后端。
> 修改后端城市库后必须重跑 `python ../../platform/scripts/export_cities.py`，`../../platform/scripts/check.sh` 会校验一致性。

请求示例（与前端发出的报文完全一致）：

```bash
# 公历输入
curl -X POST http://127.0.0.1:8000/api/v1/charts \
  -H 'content-type: application/json' \
  -d '{"calendar":"solar","birthTime":"1990-05-20 14:30","gender":"女","city":"杭州"}'

# 农历输入（拆分字段写法；闰月是独立维度，用 lunarLeapMonth 标明）
curl -X POST http://127.0.0.1:8000/api/v1/charts \
  -H 'content-type: application/json' \
  -d '{"calendar":"lunar","lunarYear":2023,"lunarMonth":2,"lunarDay":15,
       "lunarLeapMonth":true,"hour":14,"minute":30,"gender":"男","city":"杭州"}'
```

### 3. 契约与字段映射

类型定义集中在 `web/src/api/types.ts`，与后端 `BaziChart.to_dict()`  
的输出结构逐字段对应；后端调整输出字段时，同步该文件即可。  
页面用到的映射关系：

| 页面模块                              | 数据来源                                                                          |
| --------------------------------- | ----------------------------------------------------------------------------- |
| 四柱命盘（干支 / 十神 / 藏干 / 星运 / 自坐 / 纳音） | `pillars.{year,month,day,hour}`                                               |
| 命局简评                              | 由 `summary` + `extras.elementStrength` + `extras.tenGods` + `luckStart` 客户端归纳 |
| 五行强弱（含藏干加权）                       | `summary.elementWeights`、`extras.elementStrength`                             |
| 真太阳时 · 历法                         | `calendar`、`profile.location`                                                 |
| 公历 / 农历日期                         | `profile.solarDate`、`profile.lunar`（公历输入同样回带农历）                               |
| 农历日期选择器                           | `/v1/lunar/months`（月长 + 闰月）与 `/v1/lunar/convert`（双向换算）                        |
| 大运 / 流年                           | `luckCycles`、`annualLucks`、`luckStart`                                        |

> **后端仍返回、但界面不展示**：`extras.shenSha`（神煞）与 `extras.kongWang`（空亡）。  
> 2026-10-14 产品决定两端都不展示（接口不动，只是不渲染；「命局简评」也不提神煞）。  
> 恢复方法见 `web/src/components/ChartResult.tsx` 顶部注释。

**错误处理**：后端返回统一错误结构 `{"error":{"code","message","detail"}}`  
并附带正确的 HTTP 状态码（如出生地无法识别 → 422）。前端 `ApiError`  
保留 `code`/`status`，将 `message` 直接展示在表单下方；若请求根本发不出去  
（后端未启动），提示「无法连接到排盘服务」并把页脚的引擎状态置为未连接。

### 4. 结果展示的补充说明

- **命局简评**由前端根据客观指标（日主、月令、五行旺衰、十神分布、大运方向）  
  归纳成一段提示性文字，**不引入后端之外的命理判断**，措辞保持克制。  
  刻意不含神煞（界面上已无对应可看的区块）。  
  ⚠️ **这与 `bazi-jiedu` 的解读报告不是一回事**：后者是独立的解读后端，每条断语都带  
  可追溯的事实依据。**本前端目前不接解读后端**（2026-10-13 项目 owner 决策）——  
  Web 走公网直连拿不到微信身份的 `X-WX-OPENID`，接入前得先补 BFF / 鉴权这一层，  
  本轮不做。界面文案据此**不要暗示二者等同**。详见  
  `../../platform/deploy/jiedu/cloudrun/README.md` 第四节的方案对比。
- **农历选择器**的月长与闰月数据由后端 `/v1/lunar/months` 给出（农历月有大小月、  
  且可能插入闰月，无法在前端推算）；从公历切到农历时会自动把已选日期换算成农历  
  预选，选好农历日期后即时回显对应公历，结果区同时展示公历与农历两个日期。

---

## 整合过程中对后端做的改动（改动都落在 `services/paipan` 内）

后端整体保持原样，两类改动：

1. 修复标准库 HTTP 服务器的一处编码缺陷：

- `services/paipan/src/bazi_paipan/interfaces/api/stdlib_server.py`  
  `BaseHTTPRequestHandler` 按 iso-8859-1 解析请求行，直接使用 `self.path`  
  会让 `/v1/cities?q=杭州` 里的原始 UTF-8 字节变成乱码，导致中文查询参数失效  
  （浏览器会百分号编码所以不受影响，但 curl / 其它客户端会踩坑）。  
  新增 `_restore_utf8()` 还原为 UTF-8，两种写法均正确。

1. 新增农历输入能力（定朔 + 中气定序，零第三方依赖，细节见 `services/paipan/README.md`）：

- `services/paipan/src/bazi_paipan/domain/calendar/lunar.py` 农历编排规则（朔日为月首、无中气置闰，  
  按 GB/T 33661-2017）
- `services/paipan/src/bazi_paipan/infrastructure/lunar/` Meeus 朔望算法（第 49 章）+ 中气求解
- DTO / 服务 / 路由层打通：`calendar=lunar` + 拆分字段或农历文本 → 换算成公历再排盘，  
  响应新增 `profile.solarDate`、`profile.lunar`，并新增 `/v1/lunar/months` 与  
  `/v1/lunar/convert` 两个查询接口

`serve.py` 复用后端 `bazi_paipan.interfaces.api.router` 这个**框架无关路由内核**  
（与 FastAPI 适配器、标准库服务器同一个内核），**没有复制任何业务逻辑**，  
因此三种入口的接口行为天然一致。

---

## 验证情况

| 项目                                                                         | 结果                                                      |
| -------------------------------------------------------------------------- | ------------------------------------------------------- |
| TypeScript 类型检查 `tsc --noEmit`                                             | 通过，0 错误                                                 |
| 前端生产构建 `npm run build`                                                     | 通过                                                      |
| 后端单元测试（411 项，含农历与回归）                                                       | 全部通过                                                    |
| 农历正确性（1900—2100 逐日比对 `lunardate` 零差异；朔时刻与 PyEphem 比对）                      | 通过                                                      |
| 生产模式：页面 / `GET /api/health` / `GET /api/v1/cities` / `POST /api/v1/charts` | 全部通过                                                    |
| 开发模式：经 Vite 代理调用上述接口                                                       | 全部通过                                                    |
| SPA 回退（`/paipan` → `index.html`）                                           | 200                                                     |
| 错误码透传（无法识别的出生地 → 422）                                                      | 正确                                                      |
| 真实浏览器端到端（公历输入 → 提交 → 结果渲染）                                                 | 通过，见 `docs/screenshot-paipan.png`（2026-10-14 随截图脚本重拍复核） |
| 真实浏览器端到端（农历输入：自动换算预选 → 月份表/闰月 → 排盘 → 双历回显）                                 | 通过，见 `docs/screenshot-lunar.png`（同上）                    |

排盘样例（`1990-05-20 14:30` / 女 / 杭州）经页面同款请求返回：

```
八字：庚午 辛巳 乙酉 癸未
日主：乙（木）
真太阳时：1990-05-20 13:34:09
农历：农历庚午年四月廿六
五行：木 14.4%  火 19.4%  土 13.1%  金 40.6%  水 12.5%
大运：10 步   流年：6 个（2025–2030，由后端「近期流年窗口」默认给出）
神煞：命中 10 处（接口仍返回，界面不展示，见上）
```

农历样例（`农历 2023 年闰二月十五 14:30` / 男 / 杭州）返回：

```
对应公历：2023-04-05（星期三）
八字：癸卯 丙辰 癸巳 己未
```

### 界面截图

| 文件                            | 说明                                                |
| ----------------------------- | ------------------------------------------------- |
| `docs/screenshot-paipan.png`  | 整页布局：出生信息在上、排盘结果在下（结果区上排两栏 + 大运流年各一整排）            |
| `docs/screenshot-pillars.png` | 结果区上排：左「四柱命盘、五行强弱」右「真太阳时 · 历法、命局简评」，同行卡片等高、上下边界齐平 |
| `docs/screenshot-lunar.png`   | 农历输入：三段式选择器（年 / 月含闰月 / 日）、即时公历回显                  |

**截图由脚本生成**（2026-10-14 重拍）：`scripts/screenshot.mjs` 用 CDP 驱动无头 Chrome，  
按固定样例（`1990-05-20 14:30` / 女 / 杭州；农历 `2023 闰二月十五`）走完表单交互后截取，  
保证三张图永远与当前构建一致。界面有改动后重跑即可，前置条件见脚本头注释。

---

## 常见问题

**页面显示「排盘引擎未连接」**  
后端没起来。用 `./start.sh`（自带后端）或先启动  
`cd ../../services/paipan && ../../.venv/bin/python -m bazi_paipan serve`。

**`cd web && npm run dev` 后接口 404**  
开发模式下前端请求要经 Vite 代理，请确认 `vite.config.ts` 的 `server.proxy['/api']`  
指向的端口与后端一致（可通过 `BAZI_PAIPAN_TARGET` 环境变量覆盖）。

**出生地提示无法识别**  
内置约 340 个中外城市，可按「城市名/别名/省份+城市」输入；  
未收录的城市直接用经纬度更精确（接口支持 `longitude`/`latitude`）。

**农历日期**  
直接切换「农历」输入即可：从公历切过去会自动换算预选同一天；  
月份表加载出闰月与月长后按需选择，选好后实时显示对应公历。  
农历区间与公历一致（1900—2100）。

---

## 相关文档

- 后端架构与算法细节：`services/paipan/README.md`、`services/paipan/docs/architecture.md`
- 后端精度验证方法：`services/paipan/README.md` 的「精度验证」章节
- 后端单元测试：`cd ../../services/paipan && ../../.venv/bin/python -m unittest discover -s tests`
