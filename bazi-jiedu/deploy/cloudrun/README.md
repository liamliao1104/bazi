# 微信云托管部署说明（bazi-jiedu）

解读后端可**原样**部署到微信云托管，免域名、免 ICP 备案，小程序端可直接调用。

> 这份物料属于**后端**，因此放在 `bazi-jiedu` 内，与 `bazi-api/deploy/cloudrun/` 同构。
> 小程序只需要一个服务地址（见 `bazi-miniapp/src/config/env.ts`），不需要后端源码。

```
bazi-jiedu/deploy/cloudrun/
├── Dockerfile            # 构建镜像（构建上下文 = bazi-jiedu 根目录）
├── container.config.json # 云托管服务配置（端口 / 扩缩容 / 日志）
├── prepare-zip.sh        # 打一个可直接在控制台「上传代码包」的 zip
└── README.md             # 本文件
```

**解读后端与排盘后端有三处关键差异**，因此这份配置**不是**照抄 `bazi-api` 的 ——
三处都写在下面「三个非默认取值」，上线前请务必过一遍。

---

## 一、三个非默认取值（最需要看的部分）

### 1. `minNum: 1` —— 不能缩容到 0

`bazi-api` 用 `minNum: 0`（无状态，每次请求重算，缩容到 0 只影响冷启动延迟）。
**解读后端不能这样**：它有三份状态在实例内存里，缩容到 0 等于把这三分东西一起清空：

| 状态 | 缩容到 0 的后果 |
| --- | --- |
| 报告缓存（TTL 6h / 容量 256） | **同一个命盘再来要重新生成，一次约 3 万 token** |
| 任务表（TTL 30min） | 用户拿着 taskId 回来轮询 → `404 TASK_NOT_FOUND` |
| 准入计数（限流窗口 / 当日 token 用量） | **额度被重置，限流与预算同时失效** |

第三条是致命的：**按需缩容恰好把账单闸门也一起缩掉了**。攻击者只要等实例空闲缩容，
配额就归零重新开始。

第一条则是反直觉的省钱账：闲置一个实例的代价，远低于因为缓存失效而重算一次解读
（一次 6 节解读实测 30297 tokens）。**为了省闲置实例的钱而丢掉缓存，是净亏的。**

### 2. `maxNum: 1` —— 不能给 5 个实例

`bazi-api` 用 `maxNum: 5`（0–5 实例自动扩容），因为它是无状态的纯计算服务。
**解读后端不能这样**：准入状态在进程内（与任务表同根因，ADR-14 已接受），

> **实际额度 = 配置值 × 实例数**

配 `maxNum: 5` 就是在配置上写「每小时 100 章节」，实际放出去「每小时 500 章节」——
账单闸门的作用被实例数直接乘掉，而且**现象上完全看不出来**：限流表报的是 100。

同理，任务表也会分裂：用户在实例 A 提交，轮询打到实例 B → 404。

**要扩容，先把状态外置**（把 `MemoryAdmissionController` 与 `MemoryTaskStore`
换成共享存储实现），再动这个数字。只改配置不改存储，等于把两个隐患同时放大。
端口已经预留好了：`AdmissionController` / `TaskStore` 都是 Protocol，
换实现不需要改调用方一行代码。

### 3. 镜像内置 `ENABLE_THINKING=false` 与 `AUTH_MODE=wx-openid`

写在 Dockerfile 的 `ENV` 里，而不是部署配置里 —— 因为这两项属于**镜像的固有属性**，
靠「部署时记得配」是不可靠的：

- **`ENABLE_THINKING=false`**：该配置默认不下发、沿用账号侧默认，而 `glm-4.6`
  账号侧默认**开启思维链**。实测同一节：开启时 completion 3583 tokens（占满 4096
  预算的 **87%**）、单节 105 秒；显式 `false` 后 789 tokens、27 秒。
  **忘配 = 默认烧掉 87% 的预算**，代价为零、收益最大，不给"忘"的机会。
- **`AUTH_MODE=wx-openid`**：默认值 `none` 等于对任何能访问到地址的人开放。
  这里默认收紧；需要放宽时按下面「Web 端接入」显式覆盖。
- `LLM=zhipu`：防止误把演示用的假模型烤进生产镜像。

这三项都可以被云托管控制台的服务级环境变量覆盖。

### 其余取值

| 字段 | 值 | 理由 |
| --- | --- | --- |
| `cpu` / `mem` | 1 / 2 | 解读是**等模型返回**的 I/O 等待型负载（单节 27 秒），平时不吃 CPU；但提示词组装与报告序列化是瞬时 CPU 峰值，0.25 核那类"零计算"规格会打满 CPU 进而被网关拒客（`-606001`） |
| `concurrency` | 10 | 提交立即返回 202、轮询查内存，HTTP 层都是**短请求**（长耗时的活在后台线程），因此可放宽；真正限制并发的是应用内的 `maxConcurrentTasks`，不是这一项 |
| `initialDelay` | 5 | 冷启动要 import 全部模块并加载 16 个章节定义；比 `bazi-api` 的 3 秒留更多余量，避免健康检查在启动完成前就判失败 |
| `envParams` | `{}` | 刻意留空：非敏感默认值已在 Dockerfile 的 `ENV` 里，敏感值走控制台。**避免同一项配置散在三处**——三处口径不一致是本项目已发生过的教训 |

---

## 二、部署步骤

**前置：开通云托管。** 仅支持「按量付费」的环境开通（预付费环境需先切换）。
入口：微信开发者工具「更多 → 云托管」（需 Nightly 版工具）或公众平台「设置 → 拓展功能」。

### 方式一：控制台上传代码包

1. 本地打包：

   ```bash
   cd bazi-jiedu
   bash deploy/cloudrun/prepare-zip.sh
   ```

   脚本会自检包内根目录含 `Dockerfile`、无 `egg-info`/`.DS_Store` 残留、体积 ≤ 2 MiB，
   任一不满足直接失败。可重复执行，直接覆盖旧包。

2. 「更多 → 云托管」→ **新建服务**，服务名填 `bazi-jiedu`
   （须与 `bazi-miniapp/src/config/env.ts` 的 `CLOUD_SERVICE` 一致，否则 `callContainer` 找不到）；
3. 进入该服务 → **新建版本** → 选「本地上传」，上传 `deploy/package/bazi-jiedu.zip`
   （zip 根目录必须直接含 `Dockerfile`）；
4. 在**创建版本页**填写下面「必配环境变量」；
5. 流量配置选 **「开启 100% 流量」**（选「稍后配置」则新版本不接流量）；
6. 点「详情 → 构建日志」确认构建成功，并确认监听端口为 **8080**。

### 方式二：开发者工具云托管面板

微信开发者工具 → 「云托管」面板 → 选择 `deploy/package/pkg/` 目录
→ 右键 `Dockerfile`「上传并部署」。

### 方式三：本地 docker build

```bash
cd bazi-jiedu
docker build -f deploy/cloudrun/Dockerfile -t bazi-jiedu .
docker run -p 8080:8080 -e PORT=8080 \
  -e BAZI_JIEDU_ZHIPU_API_KEY=xxxxxxxx.xxxxxxxx \
  bazi-jiedu
```

### 必配环境变量

在**云托管控制台 → 服务 → 环境变量**里配置（不要写进代码仓库）：

| 变量 | 必填 | 说明 |
| --- | --- | --- |
| `BAZI_JIEDU_ZHIPU_API_KEY` | ✅ | 智谱 API Key。**不配则所有生成请求返回 `503 CONFIGURATION_ERROR`**（服务本身能启动、`/health` 正常） |
| `BAZI_JIEDU_AUTH_TOKEN` | 仅 `AUTH_MODE=token` | 共享密钥，见下 |
| `BAZI_JIEDU_RATE_LIMIT_SECTION_UNITS` | 建议 | 每身份每窗口的章节额度。**建议起手值 100**（按默认 4–6 节算 ≈ 每小时 ≤ 20 次解读）；`0` = 不限 |
| `BAZI_JIEDU_RATE_LIMIT_WINDOW_SECONDS` | 建议 | 窗口长度，缺省 3600 |
| `BAZI_JIEDU_DAILY_TOKEN_BUDGET` | **强烈建议** | 全实例每日 token 预算，最后一道账单闸门。参考：一次 6 节解读约 3 万 token，日预算 3000 万 ≈ 1000 次解读。`0` = 不限 |
| `BAZI_JIEDU_MAX_CONCURRENCY` | 建议 | 同时生成的章节数，缺省 4。**它与容器规格是乘法关系**：4 节并发各等 27 秒，1 核 2G 足够；调高需同步升规格 |

> ⚠️ `DAILY_TOKEN_BUDGET=0`（默认）时 `tokensSpentToday` 恒为 0，从
> `/health` 读不到当日用量 —— 想先观测几天再定预算的话，这一项必须先设成非 0。

**上线前自检**：`GET /health` 应返回 `200`，且 `auth.mode` 是 `wx-openid` 而不是 `none`。

---

## 三、小程序端如何调用

与 `bazi-api` 完全相同的两种通道（详见 `bazi-api/deploy/cloudrun/README.md`）：

**A. `callContainer`（推荐）**
小程序走内网调用，不消耗公网流量，且微信侧会**自动注入 `X-WX-OPENID`**——
这正好是本服务默认鉴权模式所依赖的身份来源。生产构建默认即此通道。

**B. HTTP 直连（公网域名）**
需在服务设置里**开启公网访问**。此时必须同步改鉴权模式，见下节。

> **只给小程序调用时，建议关闭「公网访问」。** 这是云托管真正有效的访问控制手段——
> 云托管的网关**只注入 openid，不校验**，"靠网关挡住"是误解。

---

## 四、Web 端接入（与小程序的关键差异）

`bazi-web` 走**公网直连**，拿不到 `X-WX-OPENID`，因此在默认的 `wx-openid` 模式下
**所有请求都会 401**。三种处理方式：

| 方案 | 做法 | 代价 |
| --- | --- | --- |
| 改 `token` 模式 | 控制台设 `BAZI_JIEDU_AUTH_MODE=token` + `BAZI_JIEDU_AUTH_TOKEN=<密钥>`，前端带 `Authorization: Bearer <密钥>` | ⚠️ **所有 Web 用户共用一个额度桶**——`token` 模式下身份是密钥本身的哈希，无法区分到人。按身份限流退化成全局限流 |
| 加 BFF（推荐） | Web 只调你自己的 BFF，由 BFF 校验登录态后带用户身份转发 | 多一个薄层（云函数即可）。同时解决出生时间/地点的高敏输入边界问题 |
| 两个服务 | 小程序与 Web 各部署一个 jiedu 实例，分别用 `wx-openid` 与 `token` | 两份账单闸门要各自配置；额度不共享 |

> BFF 是 `bazi-jiedu/docs/miniprogram.md §9` 的既有建议，主要收益是**隐私边界**
> （出生时间与地点是本项目唯一的高敏输入，BFF 能把它收在自有边界内），
> 鉴权只是顺带。若同时服务小程序与 Web，BFF 也是唯一能同时做到
> 「小程序按 openid 独立额度」+「Web 按用户独立额度」的方案。

---

## 五、日常迭代

### 改了后端代码

```bash
cd bazi-jiedu && bash deploy/cloudrun/prepare-zip.sh
# 控制台 → 版本与发布 → 新建版本 → 上传代码包
```

> ⚠️ **发布新版本会让正在跑的任务丢失**（任务表在实例内存，ADR-14 已接受）。
> 滚动替换时，正在生成的任务会随旧实例销毁而消失，用户轮询会得到 404。
> 建议在低峰发布；把解读做到「一次 1–2 分钟完成」也在客观上缩小了这个窗口。

接口契约保持兼容时，两端前端都无需改动。若改了**报告 JSON 的形态**（加字段、改语义），
须同步升 `SECTION_SCHEMA_VERSION` 并更新 `docs/api-contract.md` —— 三处口径一致是本项目的硬要求。

### 只改了环境变量

控制台改完**重启服务**即可生效，不需要重新打包部署。

---

## 六、验证

```bash
# 健康检查（不需要凭据，永远匿名可访问）
curl https://<你的域名>/health
# → 200，且 auth.mode 应为 wx-openid；runtime.admission 里能看到当日用量
```

`/` 与 `/health` 刻意留在鉴权之外：健康检查若也要凭据，
「服务挂了」与「凭据配错了」会表现成同一个症状，运维连服务活没活都问不出来。

解读链路的完整冒烟请按 `docs/api-contract.md` 走一遍：提交 → 轮询 → 导出。

---

## 七、成本参考

| 项 | 说明 |
| --- | --- |
| 实例 | 1 核 2G × 1 实例**常驻**（`minNum: 1`）。这是为了让缓存、任务表、额度计数活下来，见第一节 |
| 模型 | 一次 6 节解读实测 **30297 tokens**（prompt 26435 / completion 3862）。关掉思维链后单节 completion 约 789 tokens |
| 缓存 | 同一命盘 6 小时内复用，不重复计费。缓存命中率直接等于账单折扣 |

**要压成本，优先级是**：`ENABLE_THINKING=false`（已内置）→ 缓存命中率 →
`DAILY_TOKEN_BUDGET` 硬熔断 → 收紧章节数与篇幅档。最后才是响应体积优化。
