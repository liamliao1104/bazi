# 八字解读后端容器镜像（微信云托管 / 任意容器平台通用）
#
# 构建上下文 = 本仓库 bazi-jiedu 目录本身（含 src/ 的那一层）：
#   docker build -f deploy/cloudrun/Dockerfile -t bazi-jiedu .
#
# 与 bazi-api 的镜像策略一致：**不装任何第三方包**。
# 核心用标准库 urllib 调模型（pyproject 的 dependencies 为空），
# HTTP 服务走标准库适配器。于是镜像体积≈基础镜像，构建只有 COPY ——
# 没有 pip 解析、没有版本解析冲突、没有供应链暴露面。
# （pyproject 的 [server] 可选依赖提供 FastAPI 版适配器，本项目未启用；
#   解读是异步任务+轮询模型，HTTP 请求都是立即返回的短请求，
#   长耗时的活在后台上作线程里，用不上异步框架。）

FROM python:3.12-slim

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

# 云托管通过 PORT 环境变量告知监听端口，缺省 8080。
# --cors 取自 BAZI_JIEDU_CORS，缺省 *（CORS 不是访问控制，
# 访问控制由 AUTH_MODE 与"是否开放公网"两件事决定；如需收紧可在控制台设）。
CMD ["sh", "-c", "python3 -m bazi_jiedu serve --host 0.0.0.0 --port ${PORT:-8080} --cors ${BAZI_JIEDU_CORS:-*}"]
