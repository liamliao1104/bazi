# 微信云托管部署说明

排盘后端（本仓库 `bazi-paipan`，纯标准库、零第三方依赖）可**原样**部署到微信云托管，
免域名、免 ICP 备案，小程序端可直接调用。

> 这份物料属于**后端**，因此放在 `bazi-paipan` 内，而不是小程序工程里。
> 小程序只需要一个服务地址（见 `bazi-miniapp/src/config/env.ts`），不需要后端源码。

```
bazi-paipan/deploy/cloudrun/
├── Dockerfile            # 构建镜像（构建上下文 = bazi-paipan 根目录）
├── container.config.json # 云托管服务配置（端口 / 扩缩容 / 日志）
└── prepare-zip.sh        # 打一个可直接在云托管控制台「上传代码包」的 zip
```

## 方式一：控制台上传代码包（最快）

**前置：开通云托管。** 云托管**仅支持「按量付费」的环境**开通：

- 环境付费模式已是按量付费 → 默认已拥有云托管功能；
- 若是预付费（包年包月）→ 需在「设置 → 支持按量付费 → 切换」改为按量付费，或新建一个按量付费环境。

入口两处：微信开发者工具「更多 → 云托管」（开通需用 Nightly 版工具），或公众平台「设置 → 拓展功能」。
需云开发管理员或小程序管理员权限。新开通有试用额度，之后按量计费（有免费额度日历，按 CPU/内存/构建时长计）。

1. 本地打包（生成 `deploy/package/bazi-paipan.zip`）：

   ```bash
   cd bazi-paipan
   bash deploy/cloudrun/prepare-zip.sh
   ```

   > 无需参数——脚本从自身位置反推仓库根目录，后端的唯一源就是本仓库。
   > 脚本可重复执行，会直接覆盖旧包。包体约 130 KB，云托管「本地上传」上限为 **2 MiB**，余量充足。

2. 「更多 → 云托管」进入云托管内容页 → **新建服务**，服务名填 `bazi-paipan`
   （必须与 `bazi-miniapp/src/config/env.ts` 的 `CLOUD_SERVICE` 一致，否则 callContainer 会找不到服务）；
3. 进入该服务 → **新建版本** → 选「本地上传」，上传上一步的 `bazi-paipan.zip`
   （zip 根目录必须直接含 `Dockerfile`，否则会提示 Dockerfile 不合法）；
4. 流量配置选 **「开启 100% 流量」**（选「稍后配置」则新版本不接流量，请求会打到旧版本或 404）；
5. 在该版本右侧点「详情」→ **构建日志**确认构建成功（失败可就地点「重新构建」）；
6. **在创建版本页把「监听端口」手填为 `8080`**（这是必须的一步，见下方说明）。

   > ⚠️ 此处原写「容器内由 `PORT` 环境变量传入」，**与实测矛盾，已更正**：
   > `Dockerfile` 的 `CMD` 是 `${PORT:-8080}`，而云托管**不会注入 `PORT`**，
   > 所以应用永远按缺省 8080 监听；平台探针与网关打的是**控制台「监听端口」输入框**。
   > 留默认 80 就是 `Liveness/Readiness probe failed: connection refused`，部署被判失败
   > （2026-10-14 在 `bazi-jiedu` 上实测踩过，同类服务通病）。
   > 包内 `container.config.json` 的 `listenPort` **不能替代**该输入框。

> **只给小程序调用时，建议在该服务设置里关闭「公网访问」。** 小程序走 `callContainer` 是内网调用，
> 不消耗公网流量、且只有授权的小程序/公众号能访问；开着公网反而多一份暴露面和流量费。

## 扩缩容与冷启动（2026-10-14 实测补充）

**先说结论：本服务包内 `minNum: 0`——半小时无请求会缩容到 0、服务自动暂停，
下次请求冷启动。这是刻意的取舍（无状态、每次请求重算），不是故障。**
2026-10-14 需求方进一步确认：**两个后端都不常驻**（`bazi-jiedu` 也一并改为 `0`），
所以冷启动是**每次都要付**的固定成本，下面的优化因此更重要。
官方原文：「服务设置」中实例副本数最小值为 0 时，半小时无请求服务将缩容到 0，
服务自动暂停；再次请求时将重启服务，扩容新的实例。重启过程中的请求会报错
`connect ECONNREFUSED` 或 `SERVICE_NOT_READY`，控制台服务状态显示「服务启动中」。

⚠️ **但有一个必须核对的点**：包内 `container.config.json` 的扩缩容字段
（`minNum` / `maxNum` / `initialDelay`）**只在「微信开发者工具 → 云托管」或 CLI 部署时被读取**。
本项目走的是**控制台上传代码包**，这条路径下它们**以控制台「服务设置」里的值为准**，
包内文件不生效（与上一步「监听端口必须手填」同源）。
**所以改包内 `minNum` 不会有任何效果——要去「服务设置 → 实例数量」改。**

冷启动耗时拆解（本机实测，"容器启动之后"的部分）：

| 段 | 耗时 | 说明 |
| --- | --- | --- |
| 平台侧：调度 / 拉镜像 / 建容器 | **未知** | 节点无镜像缓存时最慢；控制台日志的时间戳可测 |
| 应用启动（进程 → `/health` 200） | **0.40 秒** | 实测，代码不是瓶颈 |
| `initialDelay` 空等 | **原约 2.6 秒 → 现约 1.6 秒** | 探针最早到第 N 秒才开始探，这是**就绪时间的下限**；应用 0.4 秒就绪，所以 `initialDelay: 3` 是空等 |

要让首次调用不慢：

1. **前端预唤醒 —— 已实现**（`bazi-miniapp/src/lib/warmup.ts`，2026-10-14）：
   小程序启动时（`app.tsx` 的 `useLaunch`）**并行**打一发给**两个**服务的 `/health`，
   把冷启动藏在用户填生辰的时间里——排盘前用户必然要填表，那几十秒足够实例起来。
   既然已决定不常驻，这是唯一"不花钱又能掩盖冷启动"的手段。
   （用 `/health` 是因为它最轻、免鉴权、且不调用模型 → 零 token 成本；
   预热只关心请求是否**送达**平台，不关心响应，故 15 秒超时失败也属预期。）
2. **`initialDelay` 已由 3 降到 2**（省约 1 秒）：应用 0.4 秒就绪，留 2 秒已是 5 倍余量。
3. ~~`minNum` 改 1~~：2026-10-14 需求方决定**不常驻**，此项不做。
   若将来因缓存命中率或恶意刷量需要改回，`0.5 核 1G ≈ 43 元/月` 是参考价。

## 方式二：开发者工具云托管面板部署

微信开发者工具 → 「云托管」面板 → 选择 `deploy/package/pkg/` 目录（该目录由
`prepare-zip.sh` 生成，里面 `Dockerfile` 与 `src/` 同级）→ 右键 Dockerfile「上传并部署」。

## 方式三：本地 docker build（与 CI 通用）

```bash
cd bazi-paipan
docker build -f deploy/cloudrun/Dockerfile -t bazi-paipan .
docker run -p 8080:8080 -e PORT=8080 bazi-paipan
```

## 小程序端如何调用（二选一）

**A. callContainer（推荐，免域名免备案）**

前置条件：调试基础库 **≥ 2.13.1**（开发者工具 → 详情 → 本地设置 可查看），
且小程序与目标云开发环境**同主体并已关联**（callContainer 默认不支持跨环境）。

环境 ID 与服务名已作为默认值写进 `bazi-miniapp/config/index.ts` 与
`src/config/env.ts`（当前：环境 `cloud1-d4gz3iv6k75fdd04c`、服务 `bazi-paipan`），
因此**生产构建（`npm run build:weapp`）默认即为云托管通道**：

> 这里的「环境 ID」就是**云开发环境 ID**（云托管服务部署在某个云开发环境之下，共用同一套环境 ID）。
> 若开通云托管时换了环境，需同步改 `src/config/env.ts` 的 `CLOUD_ENV` 默认值，或构建时传 `TARO_APP_CLOUD_ENV`。

```bash
cd bazi-miniapp && npm run build:weapp
```

换环境时才需要显式覆盖：

```bash
TARO_APP_TRANSPORT=cloud \
TARO_APP_CLOUD_ENV=你的环境ID \
TARO_APP_CLOUD_SERVICE=bazi-paipan \
npm run build:weapp
```

代码路径见 `bazi-miniapp/src/api/client.ts` 的 `cloudRequest()`，走 `wx.cloud.callContainer`。

**B. HTTP 直连（公网域名）**

云托管服务开启「公网访问」后会得到一个默认的 HTTPS 域名（或绑定自有已备案域名），
构建时注入：

```bash
TARO_APP_TRANSPORT=http TARO_APP_API_BASE=https://你的域名 npm run build:weapp
```

> 本机联调：跑 `cd bazi-web && ./dev.sh`（或独立起后端 `cd bazi-paipan && python3 -m bazi_paipan serve --port 8000`），
> 然后 `npm run dev:weapp`（**dev 构建默认连本机** `127.0.0.1:8000`），
> 并在开发者工具详情里勾选「不校验合法域名」。

## 日常迭代：改完代码怎么更新？

### 后端（改 `bazi-paipan/src`）

改完后重新打包部署，**Web 端与小程序端都不需要改动**（Web 端若用同一台机器开发，
改动因可编辑安装而立即生效，连重启都不是必须的）：

```bash
# 1. 重新打包
cd bazi-paipan && bash deploy/cloudrun/prepare-zip.sh

# 2. 云托管控制台 → 你的服务 → 「版本与发布」→ 新建版本 → 上传代码包
#    （或开发者工具「云托管」面板右键 Dockerfile → 上传并部署）
```

新版发布后实例会自动滚动替换；线上出问题时可在控制台一键**回滚到上一个版本**。
接口契约（路径 / 请求体 / 响应体）保持兼容时，两端前端都无需操作。
若新增了接口，需同步更新 `bazi-web/web/src/api/` 与 `bazi-miniapp/src/api/`
下的 `client.ts` + `types.ts` 并重新构建前端。

### 小程序前端（改 `bazi-miniapp/src`）

**不需要重新部署云托管**，只更新小程序代码包：

```bash
cd bazi-miniapp
npm run dev:weapp                            # 开发调试：挂 watch，默认连本机后端
TARO_APP_TRANSPORT=cloud npm run dev:weapp   # 开发时想看线上云托管
npm run build:weapp                          # 提审/发布：云托管通道的生产包
```

发布路径：微信开发者工具 → 「上传」→ 公众平台「版本管理」→ 提交审核 → 审核通过后「发布」。
（发布前可在「体验版」扫码自测。）

### 只改了地址/环境

改 `bazi-miniapp/src/config/env.ts` 默认值（或构建时用 `TARO_APP_*` 环境变量覆盖）
→ `npm run build:weapp` 重新构建即可，后端不用动。

## 验证

部署成功后访问 `<域名或公网地址>/health`，应返回：

```json
{ "status": "ok", "version": "..." }
```

## 支付预留

接入微信支付时，在 `bazi-paipan/src/bazi_paipan/interfaces/api/` 内按
`bazi-miniapp/src/api/payment.ts` 头部注释的契约实现
`/v1/pay/orders`、`/v1/pay/orders/:id`、`/v1/pay/notify` 即可，容器部署方式不变；
商户私钥 / APIv3 密钥通过云托管「环境变量」注入，不要写入代码仓库。
