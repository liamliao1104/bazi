# 八字项目工作区

本仓库把三个可独立交付的部分收拢在一个工程骨架里：排盘后端、解读后端、Web 前端。  
两个后端**同级、完全解耦**，唯一的耦合面是一份 chart JSON：`bazi-jiedu` 不 import  
排盘包，只消费 `bazi-paipan` 的排盘结果。

当前产品口径：

- Web 端**不接解读**（2026-10-13 决策）；`bazi-jiedu` 目前没有前端消费者。
- 小程序模块已移除；登录、会员、支付等尚未引入，后续需要时再调整结构。

## 目录结构

```text
bazi/
├── apps/web/                  Web 前端 + 一体化服务（React 18 + Vite + TypeScript）
│   ├── src/                   前端源码（含本地离线城市库数据）
│   ├── serve.py               单端口同时托管前端与排盘 API
│   ├── start.sh / dev.sh      生产 / 开发启动
│   └── requirements.txt       -e ../../services/paipan
│
├── services/
│   ├── paipan/                排盘后端（Python ≥3.10，核心零第三方依赖）
│   │   ├── src/bazi_paipan/   历法天文、四柱、十神、大运流年
│   │   └── tests/ tools/ docs/
│   └── jiedu/                 解读后端（Python ≥3.10，核心零第三方依赖）
│       ├── src/bazi_jiedu/    确定性事实推导 + LLM 断语（带事实 ID 引用）
│       └── tests/ tools/ docs/
│
├── platform/
│   ├── scripts/               check.sh / export_cities.py / 窗口一致性校验
│   ├── deploy/                三服务的云托管物料与打包脚本
│   │   ├── paipan/cloudrun/
│   │   ├── jiedu/cloudrun/
│   │   └── web/cloudrun/
│   └── docs/                  上线检查清单等跨模块文档
│
├── bootstrap.sh               建根级 .venv 并 editable 安装两个后端
└── requirements-dev.txt       pytest / ruff / mypy 版本锁定
```

依赖方向严格单向：`interfaces → application → domain ← infrastructure`。  
唯一组合根是各后端的 `create_default_service()`。

## 快速开始

```bash
# 一次性：建 .venv，editable 安装两个后端
./bootstrap.sh

# 开发：额外装自检工具链
./bootstrap.sh --dev

# 改动后自检基线
./platform/scripts/check.sh

# 起 Web（单端口 8000，页面与 API 同源）
cd apps/web && ./start.sh

# 开发模式（API 8000 + Vite 5173 热更新）
cd apps/web && ./dev.sh

# 分别起两个后端
cd services/paipan && ../.venv/bin/python -m bazi_paipan serve --port 8000
cd services/jiedu  && ../.venv/bin/python -m bazi_jiedu  serve --port 8001
```

`bazi-jiedu` 要真正生成报告必须配置智谱 API Key：密钥只写进 `services/jiedu/.env`  
（已被忽略），模板见 `.env.example`；`tools/probe_models.py` 可预检账号可用模型。

## 改动后自检基线

```bash
./bootstrap.sh --dev
./platform/scripts/check.sh
```

| 检查项               | 基线                                                       |
| ----------------- | -------------------------------------------------------- |
| `services/paipan` | ruff 零告警 / mypy --strict 零错误 / **411 用例**（+13 subtests）  |
| `services/jiedu`  | ruff 零告警 / mypy --strict 零错误 / **434 用例**（+640 subtests） |
| `apps/web`        | `tsc --noEmit` 零错误                                       |
| 跨项目契约             | 两后端近期流年窗口一致（lookback=1 / lookahead=4）                    |
| 城市库               | 前端 `cities.json` 由后端导出，344 条一致                           |

低于上述数字或出现失败即判回归。数字变大时同步更新本节。

## 修改代码时改哪里

| 需求            | 位置                                                                                       |
| ------------- | ---------------------------------------------------------------------------------------- |
| 排盘算法 / 排盘接口契约 | `services/paipan/src/`                                                                   |
| 解读逻辑 / 报告形态   | `services/jiedu/src/`；报告 JSON 形态变更须升 `SECTION_SCHEMA_VERSION` 并更新 `docs/api-contract.md` |
| Web 页面        | `apps/web/src/`                                                                          |
| 云托管部署物料       | `platform/deploy/<模块>/cloudrun/`                                                         |

新增接口仍需「一处后端 + 一处前端类型」同步；目前前端契约类型是手工维护的，  
没有 codegen。

## 部署

三个服务各自独立打包，入口在 `platform/deploy/<模块>/cloudrun/prepare-zip.sh`。  
云托管「本地上传」要求包根直接含 `Dockerfile` 且 ≤ 2 MiB，脚本已做硬校验。  
上线前逐条动作见 `platform/docs/上线检查清单.md`。

⚠️ 创建版本时「监听端口」必须手填 `8080`；包内 `container.config.json` 的  
`listenPort` 不能替代这个输入框。

## 版本与防漂移

- 两个后端版本真相各自独立：`services/paipan/pyproject.toml` 与  
  `services/jiedu/pyproject.toml` 的 `version`。
- 本地用 editable 安装；`.venv` 里的包指回各自 `src/`，改后端立即生效。
- **不要在 `apps/web` 内复制任何后端源码**。Web 部署包里出现 `src/bazi_paipan/`  
  只是打包时的一次性复制，不是仓库里的第二份源码。
- 云托管服务名 `bazi-paipan` / `bazi-jiedu` / `bazi-web` 是线上路由标识，  
  与目录名解耦，改目录不影响线上。
- API Key 只从环境变量或 `.env` 读取，绝不写入代码、配置、文档、测试或日志。

## 关于 CI

仓库当前没有 git remote，CI 没有落脚点，暂不引入。质量门已收敛为  
`platform/scripts/check.sh` 单一入口，将来有远程仓库直接挂一条 job 即可。
