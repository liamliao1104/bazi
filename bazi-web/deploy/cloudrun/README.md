# 微信云托管部署说明（bazi-web）

八字排盘 **Web 端**（一体化服务：同一端口提供前端页面与排盘 API）的容器部署物料。

> 这份物料属于**前端工程**，因此放在 `bazi-web` 内，与
> `bazi-paipan/deploy/cloudrun/`、`bazi-jiedu/deploy/cloudrun/` 同构。

```
bazi-web/deploy/cloudrun/
├── Dockerfile            # 构建镜像（构建上下文 = prepare-zip.sh 组装出的 pkg/）
├── container.config.json # 云托管服务配置（端口 / 扩缩容 / 日志）
├── prepare-zip.sh        # 构建前端 → 组装 → 打一个可上传的 zip
└── README.md             # 本文件
```

---

## 一、与前两个后端最根本的区别：这是**公网站点**

`bazi-paipan` 与 `bazi-jiedu` 只服务微信小程序，走 `callContainer` **内网调用**，
免域名、免 ICP 备案。**`bazi-web` 不是** —— 它由**浏览器**直接访问，
必须走公网，因而受一条硬约束（腾讯云开发官方文档原文）：

> 如需使用浏览器直接访问（不包括接口访问和图片等资源访问）静态网站托管、
> 云托管、HTTP 网关，在**生产环境则必须使用自定义域名**。
> 默认域名仅适用于开发测试阶段：访问频率限制、部分高级功能不可用、
> 可能存在稳定性风险。（2025-10-09 之后创建的环境还会多一个「访问提示中间页」）

**结论：上生产必须有已 ICP 备案的自定义域名。** 云托管的默认域名只能拿来做内部联调。
备案通常需 7—20 个工作日，**建议与开发并行启动**，不要等物料做完才开始备案。

---

## 二、三处非默认取值（上线前务必过一遍）

### 1. `minNum: 0` / `maxNum: 3` —— 横向可扩，但不常驻

2026-10-14 需求方决定**三个服务都不常驻**（`bazi-jiedu` 也由 `minNum: 1` 改为 `0`），
所以这一项上三者一致；差异只剩 `maxNum`：

- **`bazi-jiedu` 必须 `maxNum: 1`**：它有三份状态活在实例内存里（报告缓存、任务表、
  限流计数），多实例会让额度按实例数翻倍、任务表还会分裂。
- **`serve.py` 没有这些状态**：它只是无状态的路由分发 + 静态文件服务，每个请求独立，
  排盘是纯计算、不落任何跨请求状态 —— 因此**可以横向扩容**（`maxNum: 3`）。

`minNum: 0` 的代价是**冷启动延迟**：无流量时实例被回收，下一位访客要等实例起来。
本机实测**应用启动只要 0.4 秒**，大头在平台侧调度与镜像拉取；应用侧
`initialDelay: 2` 是**就绪时间的下限**（探针到点才开始探），所以它已调到最小可用值。
对公网站点而言这是首屏体验的取舍 —— 想消除它就把 `minNum` 改成 `1`（有常驻成本）。

> ⚠️ 包内 `container.config.json` 的扩缩容字段**只在「开发者工具 / CLI」部署时生效**；
> 本项目走控制台上传代码包，这些值须在「服务设置 → 实例数量」手填。

### 2. 必须**开启公网访问**，并绑定备案域名

与另外两个服务相反（那两者建议**关闭**公网访问，因为只服务小程序内网调用）。
本服务不开公网 = 浏览器根本打不开。

### 3. `concurrency: 10`

`bazi-paipan` 用 4（排盘是有点分量的纯计算）。本服务同时承载**静态资源**请求
（首屏会并发拉 index.html + JS + CSS）与排盘请求，静态那部分极轻，
放宽到 10 可以让首屏不必排队。

其余取值：`cpu 0.5 / mem 1`（排盘负载与 `bazi-paipan` 同源，起手够用，
不够再升）；`initialDelay 5`（冷启动要 import 引擎并挂载静态目录）；
`envParams: {}`（本服务**没有**必须注入的环境变量，见下节）。

---

## 三、部署步骤

**前置**：已开通云托管（仅支持「按量付费」环境）；已有**已备案**的自定义域名。

### 1. 本地打包

```bash
cd bazi-web
bash deploy/cloudrun/prepare-zip.sh
```

脚本会**先构建前端**（`web/` 下 `npm run build`），再把 `dist`、`serve.py` 与
**排盘引擎源码**（`../bazi-paipan/src/bazi_paipan`，唯一源）一起组装进包，
最后自检：根目录含 `Dockerfile`、含 `serve.py` 与 `web/dist/index.html`、
无构建残留、体积 ≤ 2 MiB。任一不满足直接失败。

> 已有最新产物、想跳过构建：`bash deploy/cloudrun/prepare-zip.sh --skip-build`

### 2. 新建云托管服务

控制台 → 云托管 → **新建服务**，服务名建议 `bazi-web`。

> 与小程序不同，这个服务名**不需要**和 `bazi-miniapp/src/config/env.ts` 一致 ——
> 小程序不调用它（Web 端也不接解读，见 `bazi-jiedu/deploy/cloudrun/README.md` 第四节）。

### 3. 新建版本

选「本地上传」，上传上一步的 `deploy/package/bazi-web.zip`。

在**创建版本页**：**「监听端口」必须手填 `8080`**。

> ⚠️ 平台探针与网关打的是这个输入框，不会自动适配应用实际监听的端口。
> 留默认 80 就是 `Liveness/Readiness probe failed: connection refused`，
> 部署被判失败（2026-10-14 在 `bazi-jiedu` 上实测踩过）。
> 包内 `container.config.json` 虽然声明了 `listenPort: 8080`，
> 但**不能替代**这个输入框。

流量配置选 **「开启 100% 流量」**（选「稍后配置」则新版本不接流量）。

### 4. 验证（先用默认域名）

```bash
curl https://<云托管分配的默认域名>/health
# → 200 {"status":"ok", ...}
curl -I https://<默认域名>/            # → 200 text/html
```

浏览器打开默认域名，页面能排盘即算通。**此时还不能对外**（默认域名有限制）。

### 5. 绑定已备案域名

控制台 → 该服务 → **「自定义域名」** → 添加域名 → 按提示到 DNS 服务商配置 CNAME。

绑定完成后：

```bash
curl -I https://你的域名/               # → 200
curl -X POST https://你的域名/api/v1/charts \
  -H 'content-type: application/json' \
  -d '{"calendar":"solar","birthTime":"1990-05-20 14:30","gender":"女","city":"杭州"}'
```

前端请求走**同源** `/api` 前缀（`serve.py` 会剥掉该前缀再交给路由内核），
所以**绑定域名后前端无需任何改动、无需重新构建**。

---

## 四、环境变量

**本服务不需要任何必填环境变量** —— 排盘引擎零第三方依赖、不调外部服务、
无密钥。这与其他两个服务不同（`bazi-jiedu` 必须配 `BAZI_JIEDU_ZHIPU_API_KEY`）。
容器配置里的 `envParams` 因此刻意留空。

将来若要接解读（需先补 BFF，见 `bazi-jiedu/deploy/cloudrun/README.md` 第四节），
再按那份文档注入对应变量。

---

## 五、验证清单

| 项 | 命令 / 动作 | 期望 |
| --- | --- | --- |
| 健康检查 | `curl https://你的域名/health` | 200 |
| 页面 | 浏览器打开域名 | 首页渲染，页脚显示「引擎已连接」 |
| 排盘 | 填出生信息提交 | 四柱 / 五行 / 真太阳时 / 大运流年正常 |
| 农历 | 切「农历」输入 | 月份表加载出闰月与月长，选完即时回显公历 |
| SPA 回退 | 直接访问 `https://你的域名/#/paipan` | 页面正常（HashRouter） |
| 静态缓存 | 看 `index.html` 与 `assets/*.js` 的响应头 | 前者 `no-cache`、后者 `immutable` |

---

## 六、日常迭代

### 改了前端

```bash
cd bazi-web
bash deploy/cloudrun/prepare-zip.sh     # 会自动重新 build
# 控制台 → 版本与发布 → 新建版本 → 上传代码包
```

### 改了排盘后端（`bazi-paipan/src`）

**本服务要一起重新打包**（它自带一份排盘引擎，是打包时复制的）。
但**小程序侧不用动** —— 那是另一份独立部署的 `bazi-paipan` 服务。

```bash
cd bazi-web && bash deploy/cloudrun/prepare-zip.sh
```

> ⚠️ **两处口径必须同步**：Web 容器内的排盘引擎与云托管上的 `bazi-paipan` 服务
> 是**同一份源码的两个部署**。接口契约（路径 / 请求体 / 响应体）保持兼容时无影响；
> 若改了输出结构，**两个服务的包都要重新部署**，否则会出现
> 「小程序正常、Web 端字段对不上」这类跨端不一致。

### 只改了 URL / 域名

不用重新部署，控制台改域名绑定即可。

---

## 七、常见部署报错

构建与推送阶段的问题（`blob unknown to registry`、探针端口、
`Image pushed successfully.` 但服务起不来、`SecretsUsedInArgOrEnv` 误报）
与另外两个服务**完全同类**，处理方式见
`bazi-jiedu/deploy/cloudrun/README.md` 第八节，此处不重复。

本服务特有的两类：

| 症状 | 原因 | 处理 |
| --- | --- | --- |
| 页面请求返回 `503 STATIC_MISSING` | 前端产物没打进包 | 用 `prepare-zip.sh` 重新打包（**不要**手工 zip）。这是 `serve.py` 的刻意设计：宁可明确报错，也不返回空页面 |
| 域名能打开、但接口 404 | 前端请求没走同源路径 | 确认访问的是**我们绑定的域名**而不是别的服务；`/api` 前缀由 `serve.py` 处理，不需要额外配置反向代理 |
