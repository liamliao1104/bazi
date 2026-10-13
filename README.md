# 八字排盘工作区（bazi）

本目录把排盘项目从「三个各自内嵌后端的仓库」收拢为「一个工作区、后端只有一份」。
本目录是**新的、唯一的开发落点**；此前散落在各会话目录里的项目保持原样、不再改动。

## 唯一后端源原则

```
bazi-api  ←── 后端源码只在这里（唯一真相）
   ▲   ▲
   │   └── bazi-miniapp  只消费一个服务地址，不需要后端源码
   └────── bazi-web      通过 editable 安装消费同一个包
```

`bazi-web` 与 `bazi-miniapp` 内**不存在任何后端代码副本**。
Web 端的 Python 进程通过根级共享虚拟环境 `.venv` 里的可编辑安装拿到 `bazi` 包，
该安装直接指向 `bazi-api/src` 的同一份文件——改一次，两边同时生效。

## 目录结构

```
bazi/
├── bootstrap.sh            # 一次性初始化：建 .venv 并 editable 安装 bazi-api
├── .venv/                  # 根级共享 Python 环境（bootstrap.sh 生成，不入版本控制）
│
├── bazi-api/               # ★ 唯一后端：排盘引擎（Python ≥ 3.10，核心零第三方依赖）
│   ├── src/bazi/           #   domain / application / infrastructure / interfaces 分层
│   ├── tests/ tools/ docs/ #   单元测试、节气精度验证脚本、架构文档
│   ├── pyproject.toml      #   version 是唯一的版本真相来源
│   └── deploy/cloudrun/    #   容器化部署物料（Dockerfile / 云托管配置 / 打包脚本）
│
├── bazi-web/               # Web 前端 + 一体化服务（React 18 + Vite + TypeScript）
│   ├── web/                #   前端工程（原 bazi-app）
│   ├── serve.py            #   一个端口同时提供页面与 REST API
│   ├── dev.sh / start.sh   #   开发 / 生产一键启动（自动初始化共享环境）
│   └── requirements.txt    #   -e ../bazi-api
│
└── bazi-miniapp/           # 微信小程序（Taro 4 + React 18 + TypeScript）
    ├── src/ config/        #   页面、请求层、构建期环境变量注入
    └── package.json        #   deploy:zip 转发到 ../bazi-api/deploy/cloudrun
```

## 快速开始

```bash
# 一次性：初始化共享 Python 环境（建 .venv，以 editable 模式安装 bazi-api）
./bootstrap.sh

# 跑 Web 版（单端口，浏览器打开 http://127.0.0.1:8000）
cd bazi-web && ./start.sh

# 跑 Web 开发模式（后端 8000 + 前端 5173 热更新）
cd bazi-web && ./dev.sh

# 跑小程序（需微信开发者工具，AppID 已在 project.config.json 里）
cd bazi-miniapp && npm install && npm run dev:weapp
```

单独起后端（供小程序联调、或只调 API）：

```bash
cd bazi-api && ../.venv/bin/python -m bazi serve --port 8000
# 或安装了控制台入口后：bazi serve --port 8000
```

## 改代码时各改哪里

| 想改的东西 | 改哪里 | 生效方式 |
| --- | --- | --- |
| 排盘算法 / 接口契约 | `bazi-api/src/` | Web 端可编辑安装**立即生效**（重启服务即可）；小程序端需重新部署云托管 |
| Web 页面 | `bazi-web/web/src/` | Vite 热更新 |
| 小程序页面 | `bazi-miniapp/src/` | `npm run dev:weapp` 监听重编 |
| 容器镜像 / 云托管 | `bazi-api/deploy/cloudrun/` | 重新打包部署 |

新增接口时，改动仍是「一处后端 + 两处前端」：`bazi-api` 加路由，
再同步 `bazi-web/web/src/api/` 与 `bazi-miniapp/src/api/` 下的 `client.ts` + `types.ts`。

## 版本与防漂移

- 后端版本号只有一处：`bazi-api/pyproject.toml` 的 `version`。
- 本地开发用可编辑安装，改后端不必重装；`.venv` 里的 `bazi` 指回源码目录。
- 需要交付/跨机同步时，把 `bazi-api` 打成 wheel 或按 git tag 引用即可，
  例如 `pip install bazi-api==0.1.0`。消费方要新功能就显式改依赖里的版本号——
  漂移从隐性事故变成显式差异。
- 唯一要求：**不要在 `bazi-web` 或 `bazi-miniapp` 里复制 `bazi-api/src`**。
  只要不复制，就不存在漂移。

## 与原目录的关系

`bazi-api` / `bazi-web` / `bazi-miniapp` 的旧副本仍留在原先的会话目录中，
仅作历史留档，不再修改；后续开发都在本目录进行。
