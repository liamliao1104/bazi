# 八字解读后端容器镜像（微信云托管 / 任意容器平台通用）
#
# 构建上下文 = 本仓库 bazi-jiedu 目录本身（含 src/ 的那一层）：
#   docker build -f platform/deploy/jiedu/cloudrun/Dockerfile -t bazi-jiedu .
#
# 与 bazi-paipan 的镜像策略一致：**不装任何第三方包**。
# 核心用标准库 urllib 调模型（pyproject 的 dependencies 为空），
# HTTP 服务走标准库适配器。于是镜像体积≈基础镜像，构建只有 COPY ——
# 没有 pip 解析、没有版本解析冲突、没有供应链暴露面。
# （pyproject 的 [server] 可选依赖提供 FastAPI 版适配器，本项目未启用；
#   解读是异步任务+轮询模型，HTTP 请求都是立即返回的短请求，
#   长耗时的活在后台上作线程里，用不上异步框架。）

# 基础镜像**钉到摘要**，不用浮动 tag。
# 理由（2026-10-14 实测）：`python:3.12-slim` 是浮动 tag，上游一更新，平台侧缓存的
# 清单就可能与仓库里的 blob 对不上，推送阶段报
#   error from registry: blob unknown to registry - sha256:...
# 本次即踩此坑（08:54 失败、原样重试 09:03 成功）。钉摘要后基础层永远解析到同一份，
# 推送时稳定命中「Layer already exists」，这类"重试就好"的瞬时错误不再出现。
# 代价：不再自动吃到基础镜像的安全更新 —— 升级即改下面这行摘要，取值方法：
#   docker buildx imagetools inspect python:3.12-slim   → 取 Digest
FROM python:3.12-slim@sha256:a6e34c598f2467ed0e9a8d349809fcd8b5c603269512df273a0bb1784edc11b1

WORKDIR /app

COPY src/ /app/src/

# PYTHONDONTWRITEBYTECODE：容器文件系统不需要 .pyc，省一层写盘。
# BAZI_JIEDU_* 三项是**镜像的固有属性**，故意写在这里而不是部署配置里：
#   1. ENABLE_THINKING=false —— 成本闸门。该配置默认不下发、沿用账号侧默认，
#      而 glm-4.6 账号侧默认**开启思维链**：实测同一节 completion 3583 tokens
#      （占满 4096 预算的 87%）、单节 105 秒；显式关掉后 789 tokens、27 秒。
#      忘配就等于默认烧掉 87% 的预算，所以不给"忘"的机会。
#   2. LLM=zhipu —— 防止误把演示用的假模型烤进生产镜像。
#   3. AUTH_MODE=wx-openid —— 安全默认。默认值 none 等于对任何能访问到地址的人
#      开放，指望"部署时记得改"是不可靠的；这里默认收紧，需要放宽时显式覆盖
#      （Web 端接入见 README「Web 端接入」一节）。
# 这三项都可以被云托管控制台的服务级环境变量覆盖。
ENV PYTHONPATH=/app/src \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    BAZI_JIEDU_LLM=zhipu \
    BAZI_JIEDU_ENABLE_THINKING=false \
    BAZI_JIEDU_AUTH_MODE=wx-openid

# API Key 与 AUTH_TOKEN **不在此处**：它们通过云托管控制台的环境变量注入，
# 绝不写进镜像、更不写进代码仓库。镜像分层里能看到的一切等于公开。
EXPOSE 8080

# 监听端口缺省 8080。⚠️ 云托管**不会注入 PORT**，应用永远按缺省值监听；
# 而平台探针/网关打的是控制台「监听端口」配置，不会自动适配应用实际端口。
# 所以创建版本时「监听端口」必须手填 8080 —— 留默认 80 的后果是
# Liveness/Readiness probe connection refused，部署被判失败
# （2026-10-14 实测踩坑；详见 platform/deploy/jiedu/cloudrun/README.md 第八节）。
# --cors 取自 BAZI_JIEDU_CORS，缺省 *（CORS 不是访问控制，
# 访问控制由 AUTH_MODE 与"是否开放公网"两件事决定；如需收紧可在控制台设）。
#
# ⚠️ `"${BAZI_JIEDU_CORS:-*}"` 的**引号不能去掉**（2026-10-14 发现并修复）：
# 未加引号时 sh 会对展开结果做路径展开，而该变量在容器里未设置 → 得到裸 `*`
# → 在 WORKDIR /app 下被展开成目录 `src`，于是服务实际启动参数是 `--cors src`。
# 表现为：服务照常起来、日志无异常，但 CORS 只放行来源 "src"（等于配错）。
# 实测复现：mkdir src && sh -c 'echo ${X:-*}' → src；加引号 → *。
CMD ["sh", "-c", "python3 -m bazi_jiedu serve --host 0.0.0.0 --port ${PORT:-8080} --cors \"${BAZI_JIEDU_CORS:-*}\""]
