# 微信云托管部署说明

排盘后端（本仓库 `bazi-api`，纯标准库、零第三方依赖）可**原样**部署到微信云托管，
免域名、免 ICP 备案，小程序端可直接调用。

> 这份物料属于**后端**，因此放在 `bazi-api` 内，而不是小程序工程里。
> 小程序只需要一个服务地址（见 `bazi-miniapp/src/config/env.ts`），不需要后端源码。

```
bazi-api/deploy/cloudrun/
├── Dockerfile            # 构建镜像（构建上下文 = bazi-api 根目录）
├── container.config.json # 云托管服务配置（端口 / 扩缩容 / 日志）
└── prepare-zip.sh        # 打一个可直接在云托管控制台「上传代码包」的 zip
```

## 方式一：控制台上传代码包（最快）

1. 本地打包（生成 `deploy/package/bazi-api.zip`）：

   ```bash
   cd bazi-api
   bash deploy/cloudrun/prepare-zip.sh
   ```

   > 无需参数——脚本从自身位置反推仓库根目录，后端的唯一源就是本仓库。

2. 打开微信公众平台 → 「云托管」→ 创建环境（首次需开通，有免费额度）；
3. 在环境内新建服务，名称建议 `bazi-api`；
4. 服务详情 → 「版本与发布」→「上传代码包」，选择上一步的 zip，配置沿用 `container.config.json`；
5. 发布完成后，在服务设置里确认监听端口为 **8080**。

## 方式二：开发者工具云托管面板部署

微信开发者工具 → 「云托管」面板 → 选择 `deploy/package/pkg/` 目录（该目录由
`prepare-zip.sh` 生成，里面 `Dockerfile` 与 `src/` 同级）→ 右键 Dockerfile「上传并部署」。

## 方式三：本地 docker build（与 CI 通用）

```bash
cd bazi-api
docker build -f deploy/cloudrun/Dockerfile -t bazi-api .
docker run -p 8080:8080 -e PORT=8080 bazi-api
```

## 小程序端如何调用（二选一）

**A. callContainer（推荐，免域名免备案）**

环境 ID 与服务名已作为默认值写进 `bazi-miniapp/config/index.ts` 与
`src/config/env.ts`（当前：环境 `cloud1-d4gz3iv6k75fdd04c`、服务 `bazi-api`），
因此**普通构建即为云托管通道**：

```bash
cd bazi-miniapp && npm run build:weapp
```

换环境时才需要显式覆盖：

```bash
TARO_APP_TRANSPORT=cloud \
TARO_APP_CLOUD_ENV=你的环境ID \
TARO_APP_CLOUD_SERVICE=bazi-api \
npm run build:weapp
```

代码路径见 `bazi-miniapp/src/api/client.ts` 的 `cloudRequest()`，走 `wx.cloud.callContainer`。

**B. HTTP 直连（公网域名）**

云托管服务开启「公网访问」后会得到一个默认的 HTTPS 域名（或绑定自有已备案域名），
构建时注入：

```bash
TARO_APP_TRANSPORT=http TARO_APP_API_BASE=https://你的域名 npm run build:weapp
```

> 本机联调：跑 `cd bazi-web && ./dev.sh`（或独立起后端 `cd bazi-api && python3 -m bazi serve --port 8000`），
> 然后 `TARO_APP_TRANSPORT=http npm run build:weapp` 切回直连 `127.0.0.1:8000`，
> 并在开发者工具详情里勾选「不校验合法域名」。

## 日常迭代：改完代码怎么更新？

### 后端（改 `bazi-api/src`）

改完后重新打包部署，**Web 端与小程序端都不需要改动**（Web 端若用同一台机器开发，
改动因可编辑安装而立即生效，连重启都不是必须的）：

```bash
# 1. 重新打包
cd bazi-api && bash deploy/cloudrun/prepare-zip.sh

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
npm run dev:weapp      # 开发调试：挂 watch，改完自动重编
npm run build:weapp    # 提审/发布：产出压缩后的生产包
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

接入微信支付时，在 `bazi-api/src/bazi/interfaces/api/` 内按
`bazi-miniapp/src/api/payment.ts` 头部注释的契约实现
`/v1/pay/orders`、`/v1/pay/orders/:id`、`/v1/pay/notify` 即可，容器部署方式不变；
商户私钥 / APIv3 密钥通过云托管「环境变量」注入，不要写入代码仓库。
