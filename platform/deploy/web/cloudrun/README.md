# Web 服务云托管部署说明

`apps/web` 是浏览器直接访问的公网站点：同一端口提供前端静态资源与排盘 API
（`serve.py` 复用 `bazi_paipan` 的路由内核）。线上服务名 `bazi-web`。

```text
platform/deploy/web/cloudrun/
├── Dockerfile
├── container.config.json
├── prepare-zip.sh
└── README.md
```

## 与两个后端的关键区别

这是**公网站点**，必须开启公网访问并绑定**已 ICP 备案的自定义域名**。
云托管默认域名只适合开发测试（访问频率限制、访问提示中间页）。
备案通常 7—20 个工作日，建议与开发并行启动。

另外两个后端是内网/API 服务，建议关闭公网访问；本服务相反。

## 打包

```bash
bash platform/deploy/web/cloudrun/prepare-zip.sh
```

脚本会先 `npm run build`，再把 `apps/web/dist`、`serve.py` 与排盘引擎源码
（唯一源 `services/paipan/src/bazi_paipan`，打包时复制）组装进包，最后硬校验：
包根含 `Dockerfile`、含 `serve.py` 与 `dist/index.html`、无构建残留、体积 ≤ 2 MiB。

已有最新产物想跳过构建：`bash platform/deploy/web/cloudrun/prepare-zip.sh --skip-build`。

产物在 `platform/deploy/web/package/bazi-web.zip`。

## 部署

控制台：新建服务 `bazi-web` → 新建版本 → 本地上传该 zip → 流量 100% →
**监听端口手填 `8080`** → 看构建日志。

⚠️ 云托管不注入 `PORT`，应用固定监听 8080；平台探针打的是控制台这个输入框。
留默认 80 会 `probe connection refused`。包内 `listenPort` 不能替代它。

扩缩容取值：

| 项 | 值 | 理由 |
| --- | --- | --- |
| `minNum` / `maxNum` | 0 / 3 | 不常驻；无状态可横向扩容（与 jiedu 的 `maxNum: 1` 不同） |
| `concurrency` | 10 | 首屏并发拉静态资源 + 排盘请求 |
| `cpu` / `mem` | 0.5 / 1 | 排盘负载与后端同源，起手够用 |
| `initialDelay` | 2 | 应用启动实测 0.4 秒 |

包内扩缩容字段只在开发者工具 / CLI 部署时生效；控制台路径以「服务设置」为准。

## 环境变量

**没有必填环境变量**。排盘引擎零第三方依赖、不调外部服务、无密钥。
将来若要接解读，需先补 BFF，见 `platform/deploy/jiedu/cloudrun/README.md`。

## 验证

```bash
curl https://<默认域名>/health          # → 200
curl https://<默认域名>/                # → 200 text/html
curl -X POST https://你的域名/api/v1/charts \
  -H 'content-type: application/json' \
  -d '{"birthTime":"1990-05-20 14:30","gender":"女","city":"杭州"}'
```

前端请求走同源 `/api` 前缀，`serve.py` 剥掉前缀后交给路由内核；
绑定域名后前端无需改动、无需重新构建。

| 项 | 期望 |
| --- | --- |
| 页面 | 首页渲染，页脚显示「引擎已连接」 |
| 排盘 | 四柱 / 五行 / 真太阳时 / 大运流年正常 |
| 农历 | 月份表含闰月与月长，选完即时回显公历 |
| SPA 回退 | 直接访问 `/#/paipan` 正常（HashRouter） |
| 静态缓存 | `index.html` 为 `no-cache`，`assets/*.js` 为 `immutable` |

## 日常迭代

改前端：重新跑 `prepare-zip.sh`（会自动 build）→ 上传新版本。

改 `services/paipan/src`：本服务要一起重新打包（包内自带一份排盘引擎，
是打包时的一次性复制，不是仓库里的第二份源码）。
若改了输出结构，`bazi-web` 与 `bazi-paipan` 两个服务的包都要重新部署，
否则会出现字段对不上。

构建/推送类报错（端口、`blob unknown to registry`、镜像已推送但服务起不来、
`SecretsUsedInArgOrEnv` 误报）与另外两个服务同类，见
`platform/deploy/jiedu/cloudrun/README.md`。

本服务特有：

| 症状 | 原因 | 处理 |
| --- | --- | --- |
| 页面返回 `503 STATIC_MISSING` | 前端产物没打进包 | 用 `prepare-zip.sh` 重新打包，不要手工 zip。`serve.py` 刻意宁可明确报错也不返回空页面 |
| 域名能打开但接口 404 | 请求没走同源路径 | 确认访问的是绑定的域名；`/api` 由 `serve.py` 处理，无需反代 |
