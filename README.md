# 八字工作区（bazi_paipan）

本目录把八字项目从「三个各自内嵌后端的仓库」收拢为「一个工作区、两个后端各只有一份源码」。
本目录是**新的、唯一的开发落点**；此前散落在各会话目录里的项目保持原样、不再改动。

两个后端**同级、完全解耦、可独立部署**，唯一的耦合面是一份 chart JSON：

| 后端 | 职责 | 一句话 |
| --- | --- | --- |
| `bazi-paipan` | **算得准** | 排盘引擎：由出生信息推出命盘（干支、节气、十神、藏干…） |
| `bazi-jiedu` | **讲得清** | 解读引擎：消费命盘，确定性推导依据 + 大模型产出可追溯报告 |

`bazi-jiedu` **不 import `bazi_paipan` 包**，两者之间只传递一份 chart JSON。

## 唯一后端源原则

```
bazi-paipan   ←── 排盘源码只在这里（唯一真相）
bazi-jiedu ←── 解读源码只在这里（唯一真相）
   ▲   ▲
   │   └── bazi-miniapp  只消费服务地址，不需要任何后端源码
   └────── bazi-web      通过 editable 安装消费同一份后端
```

`bazi-web` 与 `bazi-miniapp` 内**不存在任何后端代码副本**。
Web 端的 Python 进程通过根级共享虚拟环境 `.venv` 里的可编辑安装拿到后端包，
该安装直接指向各后端 `src/` 的同一份文件——改一次，立即生效。

## 目录结构

```
bazi_paipan/
├── bootstrap.sh            # 一次性初始化：建 .venv 并 editable 安装两个后端
│                           #   ./bootstrap.sh        只装运行时
│                           #   ./bootstrap.sh --dev  额外装自检工具链
├── requirements-dev.txt    # 自检工具链（pytest / ruff / mypy），版本写死＝基线可复现
├── scripts/check.sh        # ★ 改动后自检基线：四个模块 + 跨项目契约 + 离线城市库校验
├── .venv/                  # 根级共享 Python 环境（bootstrap.sh 生成，不入版本控制）
│
├── bazi-paipan/               # ★ 排盘后端（Python ≥ 3.10，核心零第三方依赖）
│   ├── src/bazi_paipan/           #   domain / application / infrastructure / interfaces 分层
│   ├── tests/ tools/ docs/ #   单元测试、节气精度验证脚本、架构文档
│   ├── pyproject.toml      #   version 是排盘后端的版本真相来源
│   └── deploy/cloudrun/    #   容器化部署物料（Dockerfile / 云托管配置 / 打包脚本）
│
├── bazi-jiedu/             # ★ 解读后端（Python ≥ 3.10，核心零第三方依赖）
│   ├── src/bazi_jiedu/     #   四层结构：domain / application / infrastructure / interfaces
│   ├── tests/ tools/       #   434 项测试、模型可用性预检脚本（tools/probe_models.py）
│   ├── docs/               #   需求 / 架构 / 接口契约（api-contract.md 为契约唯一来源）
│   ├── examples/           #   小程序接入参考实现（客户端 + 页面 + 离线自测）
│   ├── .env.example        #   配置模板（只含占位符，密钥只写进 .env）
│   └── pyproject.toml      #   version 是解读后端的版本真相来源
│
├── bazi-web/               # Web 前端 + 一体化服务（React 18 + Vite + TypeScript）
│   ├── web/                #   前端工程
│   ├── serve.py            #   一个端口同时提供页面与 REST API
│   ├── dev.sh / start.sh   #   开发 / 生产一键启动（自动初始化共享环境）
│   └── requirements.txt    #   -e ../bazi-paipan
│
└── bazi-miniapp/           # 微信小程序（Taro 4 + React 18 + TypeScript）
    ├── src/ config/        #   页面、请求层、构建期环境变量注入
    └── package.json        #   deploy:zip 转发到 ../bazi-paipan/deploy/cloudrun
```

## 快速开始

```bash
# 一次性：初始化共享 Python 环境（建 .venv，editable 安装两个后端）
./bootstrap.sh

# 开发用：额外装自检工具链（pytest / ruff / mypy）
./bootstrap.sh --dev

# 改动后自检基线：一条命令跑完两个后端 + 两个前端 + 跨项目契约校验
./scripts/check.sh

# 跑 Web 版（单端口，浏览器打开 http://127.0.0.1:8000）
cd bazi-web && ./start.sh

# 跑 Web 开发模式（后端 8000 + 前端 5173 热更新）
cd bazi-web && ./dev.sh

# 跑小程序（需微信开发者工具，AppID 已在 project.config.json 里）
cd bazi-miniapp && npm install && npm run dev:weapp
```

分别起两个后端（供联调、或只调 API）：

```bash
# 排盘后端（默认 8000）
cd bazi-paipan && ../.venv/bin/python -m bazi_paipan serve --port 8000

# 解读后端（默认 8001）——首次使用需先配置密钥，见下
cd bazi-jiedu && ../.venv/bin/python -m bazi_jiedu serve --port 8001
# 或安装了控制台入口后：bazi-jiedu serve --port 8001
```

### 解读后端的前置配置

`bazi-jiedu` 要真正跑起来必须配置智谱 API Key：

```bash
cd bazi-jiedu
cp .env.example .env      # 然后在 .env 里填入真实 Key
../.venv/bin/python tools/probe_models.py   # 预检账号可用模型（强烈建议先跑）
```

- 密钥**只写进 `.env`**（已被忽略）。`.env.example` 是入库模板，只含占位符，**不要填真 Key**。
- 部署到云托管前，务必显式设置 `BAZI_JIEDU_ENABLE_THINKING=false`：
  该配置留空会沿用账号侧默认（开启思维链），实测同一次生成会多消耗约 87% 的输出预算。

## 改代码时各改哪里

| 想改的东西 | 改哪里 | 生效方式 |
| --- | --- | --- |
| 排盘算法 / 排盘接口契约 | `bazi-paipan/src/` | Web 端可编辑安装**立即生效**（重启服务即可）；小程序端需重新部署云托管 |
| 解读逻辑 / 报告形态 | `bazi-jiedu/src/` | 同上；改动报告 JSON 形态须同步升 `SECTION_SCHEMA_VERSION` 并更新 `docs/api-contract.md` |
| 解读提示词 / 章节集 | `bazi-jiedu/src/bazi_jiedu/application/` | 同上 |
| Web 页面 | `bazi-web/web/src/` | Vite 热更新 |
| 小程序页面 | `bazi-miniapp/src/` | `npm run dev:weapp` 监听重编 |
| 容器镜像 / 云托管 | `bazi-paipan/deploy/cloudrun/` | 重新打包部署 |

新增接口时，改动仍是「一处后端 + 两处前端」：在对应后端加路由，
再同步 `bazi-web/web/src/api/` 与 `bazi-miniapp/src/api/` 下的 `client.ts` + `types.ts`。

## 改动后自检基线

四个模块的质量门由一条命令统一执行：

```bash
./bootstrap.sh --dev      # 只做一次：装 pytest / ruff / mypy（版本见 requirements-dev.txt）
./scripts/check.sh        # 每次改动后跑
```

| 模块 | 检查 | 基线（2026-10-13 实测） |
| --- | --- | --- |
| `bazi-paipan` | `ruff check` / `mypy --strict` / `pytest` | ruff 零告警、mypy 零错误、**411 通过**（+13 subtests） |
| `bazi-jiedu` | 同上 | ruff 零告警、mypy 零错误、**434 通过**（+640 subtests） |
| `bazi-web` | `tsc --noEmit` | 零错误 |
| `bazi-miniapp` | `tsc --noEmit` | 零错误 |
| 跨项目契约 | 两后端的「近期流年窗口」常量必须一致 | 一致（lookback=1 / lookahead=4） |
| 离线城市库 | Web 侧 JSON 必须由 `bazi-paipan` 城市数据导出 | 344 条一致（`scripts/export_cities.py --check`） |

判定规则：**低于上面的数字、或出现失败，即判回归**。数字变大通常说明用例增加了 ——
把新数字同步到本节与 `.workbuddy/briefing-history.md`，别让基线悄悄漂走。

**为什么非要这个脚本**：`bootstrap.sh` 只装两个后端包（两者核心都是零第三方依赖），
pytest / ruff / mypy 并不在其中。此前文档让人「改动后跑一遍自检基线」，
但照文档根本复现不出来 —— 工具链只存在于某个外部环境里。现在它是显式依赖。

**关于 CI（台账 D5）**：本仓库当前**没有 git remote**，CI 没有落脚点，故**暂不引入**。
质量门已收敛为 `scripts/check.sh` 单一入口，将来有了远程仓库直接挂一条 job 即可，无需改写脚本。

## 版本与防漂移

- 后端版本号有两处，各自独立：`bazi-paipan/pyproject.toml` 与 `bazi-jiedu/pyproject.toml` 的 `version`。
- 本地开发用可编辑安装，改后端不必重装；`.venv` 里的包指回各自源码目录。
- 需要交付/跨机同步时，把对应后端打成 wheel 或按 git tag 引用即可，
  例如 `pip install bazi-paipan==0.1.0`。消费方要新功能就显式改依赖里的版本号——
  漂移从隐性事故变成显式差异。
- 唯一要求：**不要在 `bazi-web` 或 `bazi-miniapp` 里复制任何后端的 `src`**。
  只要不复制，就不存在漂移。

## 与原目录的关系

`bazi-paipan` / `bazi-jiedu` / `bazi-web` / `bazi-miniapp` 的旧副本若仍留在原先的会话目录中，
仅作历史留档，不再修改；后续开发都在本目录进行。
