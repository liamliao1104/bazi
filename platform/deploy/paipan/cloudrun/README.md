# 排盘服务云托管部署说明

排盘后端 `services/paipan` 是纯标准库实现，零第三方依赖，可原样部署到微信云托管。
线上服务名 `bazi-paipan` 是路由标识，与本仓库目录名无关。

```text
platform/deploy/paipan/cloudrun/
├── Dockerfile
├── container.config.json
├── prepare-zip.sh
└── README.md
```

## 打包与部署

```bash
bash platform/deploy/paipan/cloudrun/prepare-zip.sh
```

脚本从自身位置反推仓库根，唯一源是 `services/paipan/src`，不需要参数。
产物在 `platform/deploy/paipan/package/bazi-paipan.zip`（约 130 KB，上限 2 MiB）。

控制台路径：新建服务 → 服务名 `bazi-paipan` → 新建版本 → 本地上传该 zip →
流量选「开启 100%」→ 看构建日志确认成功。

⚠️ **创建版本页「监听端口」必须手填 `8080`**。云托管**不注入** `PORT`，
应用固定按缺省 8080 监听；平台探针打的是控制台这个输入框。
留默认 80 会 `probe connection refused` 判部署失败。包内
`container.config.json` 的 `listenPort` 不能替代该输入框。

其他部署方式：开发者工具云托管面板选 `platform/deploy/paipan/package/pkg/`；
或本机 `docker build -f platform/deploy/paipan/cloudrun/Dockerfile -t bazi-paipan .`。

## 扩缩容与冷启动

| 项 | 值 | 说明 |
| --- | --- | --- |
| `minNum` | 0 | 三服务统一不常驻；半小时无请求缩容到 0，下次请求冷启动 |
| `maxNum` | 5 | 排盘无状态、纯计算，可横向扩容 |
| `concurrency` | 4 | 排盘有一定计算量 |
| `initialDelay` | 2 | 应用启动实测 0.40 秒；该值是就绪时间下限，2 秒已是 5 倍余量 |

包内 `container.config.json` 的扩缩容字段**只在开发者工具 / CLI 部署时生效**。
本项目走控制台上传代码包，一律以「服务设置 → 实例数量」为准。
缩容期间请求可能报 `connect ECONNREFUSED` 或 `SERVICE_NOT_READY`，控制台显示
「0 个实例（自动暂停）」属预期。

小程序模块已移除，原先的启动预唤醒不再存在；Web 侧也没有预热。
冷启动大头是平台调度与拉镜像，不是应用代码。

## 验证

```bash
curl https://<域名或公网地址>/health
# → {"status":"ok","version":"..."}
```

## 日常迭代

改了 `services/paipan/src` 后重新打包上传即可。接口契约保持兼容时 Web 端无需改动；
若新增接口，需同步更新 `apps/web/src/api/` 下的 `client.ts` 与 `types.ts`
（目前手工维护，没有 codegen）。

支付接口 `/v1/pay/*` 尚未实现；将来实现时密钥只走控制台环境变量，不进代码仓库。
