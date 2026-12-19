# 八字排盘 Web 端容器镜像（微信云托管 / 任意容器平台通用）
#
# 构建上下文 = platform/deploy/web/package/pkg/（由 platform/deploy/web/cloudrun/prepare-zip.sh 组装）：
#   pkg/
#   ├── Dockerfile               # 本文件
#   ├── container.config.json
#   ├── serve.py                 # 一体化服务：同一端口提供 API 与前端静态资源
#   ├── src/bazi_paipan/                # 排盘引擎（唯一源 = ../services/paipan/src/bazi_paipan，打包时复制）
#   └── web/dist/                # 前端构建产物（打包前由 npm run build 生成）
#
# 为什么把前端产物打进来、而不在镜像里构建：
#   体积实测 —— dist 208 KB、后端源码 888 KB，压缩后整包远低于云托管 2 MiB 上限；
#   而多阶段 Node 构建会让镜像从约 150 MB 涨到约 1 GB、构建耗时从数秒涨到数分钟，
#   换来的只是"不必在本地装 node"。不值当。
#
# 与前两个后端的关系：本服务**自包含排盘 API**。
# serve.py 复用 bazi_paipan.interfaces.api.router 这个框架无关的路由内核（与
# bazi-paipan / bazi-jiedu 是同一份代码），因此容器内不需要、也不访问云托管上的
# bazi-paipan 服务 —— 无需服务间互访，也无需给 bazi-paipan 开公网。
#
# 本服务与前两者的最大区别：**它是给浏览器访问的公网站点**，
# 因此必须「开启公网访问」并绑定**已 ICP 备案的自定义域名**（见 README）。

# 基础镜像**钉到摘要**，与 bazi-paipan / bazi-jiedu 使用同一摘要，基础层缓存可复用。
# 理由见 platform/deploy/jiedu/cloudrun/Dockerfile 注释：浮动 tag 的上游更新会让
# 平台缓存清单与仓库 blob 对不上，推送阶段报 blob unknown to registry
# （2026-10-14 实测踩过，原样重试即过）。
FROM python:3.12-slim@sha256:a6e34c598f2467ed0e9a8d349809fcd8b5c603269512df273a0bb1784edc11b1

WORKDIR /app

# 三段 COPY 对应 serve.py 的三处硬约束，缺一不可：
#   src/       —— serve.py 顶部 `from bazi_paipan.interfaces.api.router import ...`
#   serve.py   —— 入口；其 ROOT = /app，故静态目录解析为 /app/dist
#   dist/      —— 前端产物；缺失时 serve.py 对页面请求回 503 STATIC_MISSING
#                 （这是**故意**的：宁可明确报错，也不返回一个空页面）
COPY src/ /app/src/
COPY serve.py /app/serve.py
COPY dist/ /app/dist/

# 纯标准库、零第三方依赖 —— 没有 pip 安装步骤，镜像体积≈基础镜像。
# PYTHONPATH 让 serve.py 找得到 src/bazi_paipan；PYTHONDONTWRITEBYTECODE 省一层写盘。
ENV PYTHONPATH=/app/src \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

EXPOSE 8080

# 监听端口缺省 8080。⚠️ 云托管**不会注入 PORT**，应用永远按缺省值监听；
# 而平台探针与网关打的是控制台「监听端口」配置，不会自动适配应用实际端口。
# 所以创建版本时该输入框**必须手填 8080** —— 留默认 80 的后果是
# Liveness/Readiness probe connection refused、部署被判失败
# （2026-10-14 在 bazi-jiedu 上实测踩过）。包内 container.config.json 的
# listenPort **不能替代**那个输入框。
#
# 注意这里**不是** apps/web/start.sh：那个脚本会在启动时 npm install + build，
# 而镜像里没有 node，也不该把构建放进启动路径。
CMD ["sh", "-c", "python3 serve.py --host 0.0.0.0 --port ${PORT:-8080}"]
