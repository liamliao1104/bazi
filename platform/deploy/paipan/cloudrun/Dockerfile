# 八字排盘后端容器镜像（微信云托管 / 任意容器平台通用）
#
# 构建上下文 = 本仓库 bazi-paipan 目录本身（含 src/ 的那一层）：
#   docker build -f platform/deploy/paipan/cloudrun/Dockerfile -t bazi-paipan .
#
# 后端为纯 Python 标准库实现，无 pip 依赖，镜像体积约等于基础镜像。

FROM python:3.12-slim

WORKDIR /app

COPY src/ /app/src/

ENV PYTHONPATH=/app/src \
    PYTHONUNBUFFERED=1

EXPOSE 8080

# 云托管**不注入** PORT；应用固定按缺省 8080 监听。
CMD ["sh", "-c", "python3 -m bazi_paipan serve --host 0.0.0.0 --port ${PORT:-8080}"]
