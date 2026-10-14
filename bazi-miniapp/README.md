# bazi-miniapp

八字排盘微信小程序 —— 与 `bazi-web` 同源的移动端版本：前后端分离，后端复用同级目录
`../bazi-api` 的 Python 排盘引擎（四柱、五行强弱、十神神煞、大运流年、公农历互转、
真太阳时），前端页面风格与 web 版一致（深墨 + 鎏金 + 衬线字），按移动端单列卡片流重排。

> 本工程**不含任何后端源码**：排盘引擎的唯一源是 `../bazi-api`。
> 小程序只需要一个服务地址（见 `src/config/env.ts`），因此这里连后端副本都不需要。

技术栈：**Taro 4 + React 18 + TypeScript + Sass**，编译目标为微信小程序（weapp）。

---

## 目录结构

```
bazi-miniapp/
├── config/                  # Taro 编译配置（designWidth 750、环境变量注入）
├── docs/
│   ├── 鉴权与限流需求.md     # 交后端的上线前置项（解读服务无鉴权）
│   └── 解读功能对接说明.md   # 解读功能怎么接：时序、契约用法、渲染规则、踩过的坑
├── src/
│   ├── api/
│   │   ├── types.ts         # 与后端 to_dict() 逐字段对应的类型（与 web 版一致）
│   │   ├── client.ts        # 请求层：Taro.request / 云托管 callContainer 双通道，按服务路由
│   │   ├── jiedu.ts         # 解读接口层（提交 / 轮询 / 幂等 / 错误翻码）
│   │   ├── jiedu-types.ts   # 解读契约类型（按实测响应校正）
│   │   └── payment.ts       # 支付预留模块（purchasePlan 一站式入口）
│   ├── config/env.ts        # 读取 TARO_APP_* 环境变量（两套后端各一组）
│   ├── lib/
│   │   ├── element.ts       # 五行配色（金木水火土）
│   │   ├── interpret.ts     # 命局简评（由客观指标归纳，与 web 版逐行一致）
│   │   ├── readingSession.ts # 命盘跨页传递 + 解读结果会话内缓存
│   │   └── warmup.ts        # 后端预唤醒：启动时叫醒两个后端，把冷启动藏在填表期间
│   ├── components/
│   │   ├── BirthForm/       # 出生信息表单（含农历三段选择器、城市联想）
│   │   ├── ChartResult/     # 排盘结果（四柱/五行/简评/大运/流年；不含真太阳时历法、神煞空亡，见下）
│   │   ├── ReadingReport/   # 解读报告渲染（章节/断语/理由/反证/术语/免责声明）
│   │   └── AppFooter/       # 页脚
│   ├── pages/
│   │   ├── index/           # 首页（Hero + 示例命盘 + 排盘流程科普）
│   │   ├── paipan/          # 排盘页（核心工具页）
│   │   ├── reading/         # 解读页（非 tabBar 页，从排盘结果进入）
│   │   └── mine/            # 我的（登录 / 历史 / 支付预留位）
│   ├── app.tsx / app.config.ts / app.scss
│   └── assets/tab/          # tabBar 图标（scripts/gen-tab-icons.py 生成）
├── scripts/
│   ├── gen-tab-icons.py     # 生成 tabBar 图标
│   └── jiedu-selftest/      # 解读链路离线自测（npm run test:jiedu）
├── project.config.json      # 开发者工具项目配置（AppID 已填入）
└── package.json
```

> 没有 `deploy/` 目录：容器化部署物料属于后端，已归入 `../bazi-api/deploy/cloudrun/`。

---

## 快速开始

### 0. 前置

- Node.js ≥ 18、npm
- 微信开发者工具（导入项目时选择本目录，AppID 已配置在 `project.config.json`）

### 1. 安装依赖

```bash
npm install
# 网络不佳时用镜像：
npm install --registry=https://registry.npmmirror.com
```

### 2. 启动后端（开发联调）

```bash
# 二选一，都是同一份后端源码（../bazi-api）
cd ../bazi-web && ./dev.sh        # 顺带起前端，后端在 8000
# 或只要后端（用工作区共享环境 ../.venv，缺环境先跑一次 ../bootstrap.sh）：
cd ../bazi-api && ../.venv/bin/bazi serve --port 8000
```

> 后端命令统一走 `../.venv/bin/`（工作区根目录 `bootstrap.sh` 建的共享环境，
> 把 `bazi-api` 与 `bazi-jiedu` 都以**可编辑模式**装了进去）。这样不必 `activate`、
> 也不依赖系统 `python3` 里装没装依赖；改后端源码重启即生效。

小程序端的后端地址由**构建模式**决定：`npm run dev:weapp` 默认连本机
`http://127.0.0.1:8000`，`npm run build:weapp` 默认连微信云托管。需要交叉使用时
显式带 `TARO_APP_TRANSPORT` 覆盖即可。

### 3. 编译与预览

传输通道由构建模式决定（见 `config/index.ts` 与 `src/config/env.ts`）：

| 命令 | 构建模式 | 默认通道 |
| --- | --- | --- |
| `npm run dev:weapp` | dev（`--watch`） | **http** — 直连本机 `127.0.0.1:8000` |
| `npm run build:weapp` | build | **cloud** — 微信云托管 `callContainer` |

```bash
# 本机联调：dev 构建默认就是本机，后端跑在 8000 即可（见上一步）
npm run dev:weapp

# 开发时想直连线上云托管，显式覆盖
TARO_APP_TRANSPORT=cloud npm run dev:weapp
```

本机联调需在开发者工具「详情 → 本地设置」勾选「不校验合法域名」
（`project.config.json` 里 `urlCheck` 已预置为 false）；走云托管通道**不需要**，
因为 `callContainer` 不走 `wx.request`，没有域名校验。

微信开发者工具导入本目录后即可预览。

### 4. 生产构建

```bash
npm run build:weapp    # 产物在 dist/，用于开发者工具「上传」
npm run typecheck      # tsc --noEmit
```

---

## 后端接入方式（构建时注入，见 config/index.ts）

| 场景 | 命令 |
| --- | --- |
| 本地联调（后端在 `127.0.0.1:8000`） | `npm run dev:weapp` — dev 构建的默认值 |
| 云托管 callContainer（免域名免备案，推荐上线方式） | `npm run build:weapp` — build 构建的默认值 |
| 开发时直连线上云托管 | `TARO_APP_TRANSPORT=cloud npm run dev:weapp` |
| HTTP 直连（HTTPS 已备案域名 / 云托管公网域名） | `TARO_APP_TRANSPORT=http TARO_APP_API_BASE=https://api.example.com npm run build:weapp` |

> 默认值按构建模式注入：**dev → http，build → cloud**。这样「开发连本机、上线连云端」
> 就是默认行为，两侧不会互相误伤；任一侧想反过来，显式带 `TARO_APP_TRANSPORT` 即可。

云托管部署步骤见 `../bazi-api/deploy/cloudrun/README.md`。

---

## 与 web 版的对应关系

| web 版 | 小程序版 | 说明 |
| --- | --- | --- |
| `web/src/api/types.ts` | `src/api/types.ts` | 原样移植 |
| `web/src/api/client.ts` | `src/api/client.ts` | fetch → Taro.request，并支持云托管通道 |
| `web/src/lib/element.ts` `interpret.ts` | 同名同实现 | |
| `web/src/pages/Home.tsx` | `src/pages/index/` | Hero / 示例命盘 / 排盘流程 |
| `web/src/pages/Paipan.tsx` | `src/pages/paipan/` + `components/BirthForm` | 表单校验、农历预选、防抖联想等逻辑一致 |
| `web/src/components/ChartResult.tsx` | `src/components/ChartResult/` | 桌面双栏 → 移动单列；大运/流年改横向滚动 |
| `web/src/components/Footer.tsx` | `src/components/AppFooter/` | 措辞与署名一致 |

**两端一致的口径（2026-10-14 起）**：

- **品牌署名统一为「真我能量」**：web 版 `Footer.tsx` 与 `index.html` 的 `<title>`、
  小程序 `AppFooter/` 三处同口径（web 侧原为「乾坤学堂」）。
  页脚那句「一柱知命，八字观乾坤」里的「乾坤」是天地之意，与旧品牌名无关，两端口径一致、均未改动。
- **都不展示「神煞 · 空亡」**（产品决定）。接口照常返回
  `extras.shenSha` / `extras.kongWang`，只是不渲染；页面文案与「命局简评」
  （`lib/interpret.ts`）也已同步去掉神煞相关描述 —— 该文件与 web 版**逐行一致**，
  改动必须两侧同步。要恢复展示，把那段 JSX 加回 web 版 `ChartResult.tsx` 与
  小程序 `components/ChartResult/index.tsx` 的 `PillarBoard` 末尾（样式在 git 历史里），
  并把神煞归纳句一并加回两端。

**仍属刻意的差异**（都是产品决定，不是遗漏）：

- 小程序**接入了命理解读**（见下节），web 版不接
  （2026-10-13 项目 owner 决策，原因见 `../bazi-jiedu/deploy/cloudrun/README.md` 第四节）。
- **「真太阳时 · 历法」小程序不展示、web 保留**（2026-10-14 产品决定）。
  接口照常返回 `calendar` / `profile.lunar` 等字段，只是不渲染 ——
  小程序的 `CalendarCard` 与其专属样式（`.kv-*`）已移除，
  恢复方法见 `src/components/ChartResult/index.tsx` 头部注释。
  注意表单里的真太阳时提示（「经度每差 1° 真太阳时约差 4 分钟」）**保留**：
  引擎仍按真太阳时定盘，那句话说的是定盘依据，不是展示内容。

移动端交互适配：

- 日期 / 时辰选择改用 `<Picker>`（小程序无原生 date input）
- 城市联想改为内联列表（避免原生组件层级遮挡）
- 农历月份表仍由后端 `/v1/lunar/months` 提供，闰月与月长语义与 web 版完全一致

---

## 命理解读（已接入）

排盘完成后，结果区出现「生成解读报告」入口，进入 `pages/reading` 提交解读任务并展示报告。

| 项 | 说明 |
| --- | --- |
| 后端 | `../bazi-jiedu`，**独立部署**（默认 8001），与排盘服务是两个服务 |
| 交互模型 | **异步任务 + 轮询**：一份报告要 90～150 秒，而 `wx.request` 超时上限是 60 秒 |
| 前端入口 | `src/api/jiedu.ts`（接口层）、`src/pages/reading/`（页面）、`src/components/ReadingReport/`（渲染） |
| 契约权威 | `bazi-jiedu/docs/api-contract.md`；小程序专章 `bazi-jiedu/docs/miniprogram.md` |

配置（第二套地址，**别和排盘的混用**；覆盖方式同排盘，命令前带环境变量）：

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `TARO_APP_JIEDU_BASE` | `http://127.0.0.1:8001` | `http` 通道下解读服务地址 |
| `TARO_APP_JIEDU_SERVICE` | `bazi-jiedu` | `cloud` 通道下的云托管服务名（即 `X-WX-SERVICE`） |

本机联调需要同时起两个后端：

```bash
cd ../bazi-api   && ../.venv/bin/bazi       serve --port 8000
cd ../bazi-jiedu && ../.venv/bin/bazi-jiedu serve --port 8001
npm run dev:weapp
```

两个都用工作区共享环境 `../.venv`（建法见上一节）。解读侧首次要把
`bazi-jiedu/.env.example` 复制为 `bazi-jiedu/.env` 并填入
`BAZI_JIEDU_ZHIPU_API_KEY` —— **CLI 会自动读取项目根的 `.env`，不需要 `export`**；
缺密钥时服务照样能起，但生成请求返回 `503 CONFIGURATION_ERROR`。
**必须在 `bazi-jiedu/` 目录下启动**（`.env` 是从当前目录逐级向上找的）。

两处与解读侧共用、容易踩的约定：

- **流年窗口不用传了**：排盘接口默认就取「近期流年窗口」（当前年前后共 6 个，
  lookback=1 / lookahead=4），窗口常量只在 `bazi-api/domain/calculators/luck_cycle.py`
  定义一处。此前 Web / 小程序 / 解读后端各写一份、靠注释互相提醒同步，
  漏改一处就会「流年章节静默变空、接口仍返回 200」—— 这条路径已经从源头消除。
  需要确认当前口径时读 `GET /v1/meta` 的 `annualWindow`。
- **章节 key 不要写死**：三套章节集会随 `audience` 变，运行时用 `GET /v1/sections` 取。

> ✅ **鉴权已于后端落地**（2026-10-13 复核）：`bazi-jiedu` 现已实现三模式鉴权
> （含 `wx-openid`）、限流与每日 token 预算熔断，部署物料的默认环境变量也已收紧。
> 因此 `docs/鉴权与限流需求.md` 中「解读服务没有任何鉴权」的结论**已闭环**，
> 该文档留作需求留档；**上线前仍需在云托管控制台显式补齐额度与日预算**
> （`RATE_LIMIT_SECTION_UNITS` / `DAILY_TOKEN_BUDGET` 缺省为 0＝不限），
> 并确认 `AUTH_MODE=wx-openid` 在该环境生效。
>
> 功能层面的对接约定（调用顺序、轮询与幂等、章节状态语义、渲染规则）见
> `docs/解读功能对接说明.md`。

### 离线自测

解读链路里有一批「读代码看不出来」的性质 —— 轮询是否真的采用服务端给的间隔、
幂等键是否稳定、作废任务能否自动恢复、取消后会不会偷偷重开任务。这些用
`npm run test:jiedu` 一次性验完：

```bash
# 需要两个后端都在跑（见上一节）
npm run test:jiedu
```

它把**真实的 `src/` 代码**（`src/api/jiedu.ts`、`client.ts`、`ReadingReport/`）
打包后用 Node 执行，并由 `scripts/jiedu-selftest/taro-stub.ts` 顶替
`Taro.request` —— 所以验的是前端自己的逻辑，而不是"用 curl 手工试接口"。
`TARO_APP_*` 常量与 `config/index.ts` 同源注入，换后端地址的方式和跑 dev 一致。

两条使用注意：

- **这一跑会真的调用大模型**（脚本已压到 1 节 + `brief`，约 1 万 token）。
  不想产生费用就别跑，它不进 CI。
- 脚本每次用带时间戳的新幂等键。服务端的幂等表跨请求存活，
  复用旧键会拿到上次（可能已被 DELETE）的任务，结果不可信 —— 改脚本时别去掉时间戳。

打包用的 esbuild 目前由 Taro 间接提供；若上游哪天不再带它，
`npm i -D esbuild` 即可（运行器会给出这句提示）。

---

## 支付扩展（预留）

- 前端：`src/api/payment.ts` 已封装 `purchasePlan()` 一步式入口与订单类型，
  页面调用它即可，接入时无需改页面；`PAY_ENABLED = false` 时统一提示「即将上线」。
- 后端：按 `payment.ts` 头部注释的契约在 bazi-api 实现
  `POST /v1/pay/orders`、`GET /v1/pay/orders/:id`、`POST /v1/pay/notify`。
- 运营前置：企业主体 + 微信认证 + 微信支付商户号（详见 `payment.ts` 注释）。

---

## 其他

- **tabBar 图标**：`src/assets/tab/*.png` 由 `scripts/gen-tab-icons.py` 生成，改配色后重跑即可。
- **审核提示**：命理类目审核较严，本工程已按「传统文化学习参考」定位措辞（无留存、
  无主观断语），提审类目建议「生活服务-其他生活服务」，并准备类目说明。
