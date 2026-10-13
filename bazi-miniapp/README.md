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
├── src/
│   ├── api/
│   │   ├── types.ts         # 与后端 to_dict() 逐字段对应的类型（与 web 版一致）
│   │   ├── client.ts        # 请求层：Taro.request / 云托管 callContainer 双通道
│   │   └── payment.ts       # 支付预留模块（purchasePlan 一站式入口）
│   ├── config/env.ts        # 读取 TARO_APP_* 环境变量
│   ├── lib/
│   │   ├── element.ts       # 五行配色（金木水火土）
│   │   └── interpret.ts     # 命局简评（由客观指标归纳，与 web 版逐行一致）
│   ├── components/
│   │   ├── BirthForm/       # 出生信息表单（含农历三段选择器、城市联想）
│   │   ├── ChartResult/     # 排盘结果（四柱/神煞/五行/真太阳时/简评/大运/流年）
│   │   └── AppFooter/       # 页脚
│   ├── pages/
│   │   ├── index/           # 首页（Hero + 示例命盘 + 排盘流程科普）
│   │   ├── paipan/          # 排盘页（核心工具页）
│   │   └── mine/            # 我的（登录 / 历史 / 支付预留位）
│   ├── app.tsx / app.config.ts / app.scss
│   └── assets/tab/          # tabBar 图标（scripts/gen-tab-icons.py 生成）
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
# 或只要后端：
cd ../bazi-api && python3 -m bazi serve --port 8000
```

小程序端默认请求 `http://127.0.0.1:8000`。

### 3. 编译与预览

```bash
npm run dev:weapp      # 监听模式，产物写入 dist/
```

微信开发者工具导入本目录后即可预览。真机预览需在开发者工具里勾选
「详情 → 本地设置 → 不校验合法域名」（仅开发期有效）。

### 4. 生产构建

```bash
npm run build:weapp    # 产物在 dist/，用于开发者工具「上传」
npm run typecheck      # tsc --noEmit
```

---

## 后端接入方式（构建时注入，见 config/index.ts）

| 场景 | 命令 |
| --- | --- |
| 本地联调（默认） | `npm run dev:weapp` |
| 云托管 callContainer（免域名免备案，推荐上线方式） | `TARO_APP_TRANSPORT=cloud TARO_APP_CLOUD_ENV=环境ID TARO_APP_CLOUD_SERVICE=bazi-api npm run build:weapp` |
| HTTP 直连（HTTPS 已备案域名 / 云托管公网域名） | `TARO_APP_TRANSPORT=http TARO_APP_API_BASE=https://api.example.com npm run build:weapp` |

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

移动端交互适配：

- 日期 / 时辰选择改用 `<Picker>`（小程序无原生 date input）
- 城市联想改为内联列表（避免原生组件层级遮挡）
- 农历月份表仍由后端 `/v1/lunar/months` 提供，闰月与月长语义与 web 版完全一致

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
