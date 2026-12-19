# 解读服务云托管部署说明

解读后端 `services/jiedu` 零第三方依赖（模型调用用标准库 urllib），可原样部署到微信云托管。
线上服务名 `bazi-jiedu` 是路由标识。**Web 端当前不接解读**，因此该服务目前没有前端消费者。

```text
platform/deploy/jiedu/cloudrun/
├── Dockerfile
├── container.config.json
├── prepare-zip.sh
└── README.md
```

## 三个关键取值

| 项 | 值 | 理由 |
| --- | --- | --- |
| `minNum` | 0 | 不常驻。代价：报告缓存 TTL 实际退化为 ≤30 分钟；任务表与额度计数随缩容清空 |
| `maxNum` | 1 | 准入计数与任务表都在实例内存。多实例会让额度按实例数翻倍、任务表分裂 |
| `initialDelay` | 2 | 应用启动实测 0.67 秒；原 5 秒里约 4.3 秒是纯等待 |
| `cpu` / `mem` | 1 / 2 | 等模型返回是 I/O 等待；但提示词组装与报告序列化有瞬时 CPU 峰值 |
| `concurrency` | 10 | HTTP 层都是短请求（提交 202、轮询查内存），长耗时活在后台线程 |

包内 `container.config.json` 的扩缩容字段**只在开发者工具 / CLI 部署时生效**。
本项目走控制台上传代码包，以「服务设置 → 实例数量」为准。

什么时候该把 `minNum` 改回 1：出现稳定日活、收到恶意刷量，或缓存命中率明显下降。
不要用「定时保活」模拟常驻——那与常驻等价，却多一个会失效的环节。

## 镜像内置的三项

写在 Dockerfile 的 `ENV` 里，控制台可覆盖：

- `BAZI_JIEDU_LLM=zhipu`：防止把演示假模型烤进生产镜像。
- `BAZI_JIEDU_ENABLE_THINKING=false`：成本闸门。实测同一节开启思维链时 completion
  3583 tokens（占满 4096 预算的 87%）、单节 105 秒；关掉后 789 tokens、27 秒。
- `BAZI_JIEDU_AUTH_MODE=wx-openid`：安全默认。`none` 等于对任何能访问地址的人开放。

API Key 与 AUTH_TOKEN **不进镜像**，只走控制台环境变量。
基础镜像已钉到摘要，避免浮动 tag 漂移导致的 `blob unknown to registry`。

## 部署

```bash
bash platform/deploy/jiedu/cloudrun/prepare-zip.sh
```

脚本硬校验包根含 `Dockerfile`、无 `egg-info`/`.DS_Store`、体积 ≤ 2 MiB。
产物在 `platform/deploy/jiedu/package/bazi-jiedu.zip`。

控制台：新建服务 `bazi-jiedu` → 新建版本 → 本地上传 → 流量 100% →
**监听端口手填 `8080`** → 看构建日志。云托管不注入 `PORT`，应用固定监听 8080；
留默认 80 会 `probe connection refused`。包内 `listenPort` 不能替代该输入框。

### 必配环境变量

| 变量 | 说明 |
| --- | --- |
| `BAZI_JIEDU_ZHIPU_API_KEY` | 不配则生成请求全部 `503 CONFIGURATION_ERROR`，但服务能启动、`/health` 仍 200 |
| `BAZI_JIEDU_RATE_LIMIT_SECTION_UNITS` | 建议 100（≈每小时 ≤20 次解读）；`0` = 不限 |
| `BAZI_JIEDU_RATE_LIMIT_WINDOW_SECONDS` | 缺省 3600 |
| `BAZI_JIEDU_DAILY_TOKEN_BUDGET` | 建议 30000000（≈1000 次解读）；`0` = 不限。最后一道账单闸门 |
| `BAZI_JIEDU_MAX_CONCURRENCY` | 缺省 4；与容器规格是乘法关系 |
| `BAZI_JIEDU_AUTH_TOKEN` | 仅 `AUTH_MODE=token` 时需要 |

## Web 端接入（当前不接入）

`bazi-web` 走公网，拿不到 `X-WX-OPENID`，在默认 `wx-openid` 模式下会全部 401。
若将来要接，三种方案：

| 方案 | 做法 | 代价 |
| --- | --- | --- |
| 改 `token` 模式 | 控制台设 `AUTH_MODE=token` + AUTH_TOKEN | 所有 Web 用户共用一个额度桶，按身份限流退化为全局限流 |
| 加 BFF（推荐） | Web 只调自有 BFF，校验登录态后带用户身份转发 | 多一个薄层；同时把出生时间/地点的高敏输入收在自有边界内 |
| 两个服务 | Web 与微信侧各部署一个实例 | 两份账单闸门各自配置，额度不共享 |

决策（2026-10-13）：Web 暂不接入。其「解读」目前是
`apps/web/src/lib/interpret.ts` 的本地规则串词，与 LLM 报告是两套口径，
界面文案不得暗示二者等同。

## 验证与排障

```bash
curl https://<域名>/health
# → 200，auth.mode 应为 wx-openid；runtime.admission 里能看到当日用量
```

`/` 与 `/health` 刻意免鉴权：否则「服务挂了」与「凭据错了」会表现成同一个症状。

- `Liveness/Readiness probe failed: ...:80: connection refused` → 控制台「监听端口」改成 8080。
- `error from registry: blob unknown to registry` → 构建/推送阶段的瞬时错误，**先原样重试**。
  日志最后一行若是 `Image pushed successfully.`，故障在拉取阶段，与代码包无关。
- `SecretsUsedInArgOrEnv (ENV "BAZI_JIEDU_AUTH_MODE")` → Docker 误报，模式开关不是凭据。
- `Image pushed successfully.` 但服务起不来 → 去控制台看「运行/发布」日志，构建日志里没有线索。

## 日常迭代

改了后端代码：重新打包上传。⚠️ 发布新版本会让正在跑的任务丢失（任务表在内存，ADR-14 已接受），
建议低峰发布。

改了报告 JSON 形态：须同步升 `SECTION_SCHEMA_VERSION` 并更新
`services/jiedu/docs/api-contract.md`。

成本参考：一次 6 节解读实测约 30297 tokens；缓存命中率直接等于账单折扣。
压成本优先级：`ENABLE_THINKING=false`（已内置）→ 缓存命中率 → 日预算硬熔断 → 收紧章节数。
