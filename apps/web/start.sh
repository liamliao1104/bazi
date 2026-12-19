#!/usr/bin/env bash
#
# bazi-web 生产模式启动：单端口同时提供前端页面与 REST API。
#
#   ./start.sh                  # 默认 http://127.0.0.1:8000
#   PORT=9000 ./start.sh        # 指定端口
#   REBUILD=1 ./start.sh        # 强制重新构建前端
#
# 后端源码在 services/paipan（唯一源），可编辑安装进仓库根 .venv。
#
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORKSPACE="$(cd "$ROOT/../.." && pwd)"
VENV="$WORKSPACE/.venv"
HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8000}"

# 确保共享环境存在且装好了 bazi-paipan（唯一后端源）
PYTHON="${PYTHON:-$VENV/bin/python}"
if [ ! -x "$PYTHON" ] || ! "$PYTHON" -c 'import bazi_paipan' >/dev/null 2>&1; then
  echo "[bazi-web] 初始化共享 Python 环境（editable 安装 services/paipan）…"
  bash "$WORKSPACE/bootstrap.sh"
  PYTHON="$VENV/bin/python"
fi

cd "$ROOT"
if [ ! -d node_modules ]; then
  echo "[bazi-web] 首次运行，安装前端依赖…"
  npm install
fi
if [ ! -d dist ] || [ "${REBUILD:-0}" = "1" ]; then
  echo "[bazi-web] 构建前端产物…"
  npm run build
fi

cd "$ROOT"
exec "$PYTHON" serve.py --host "$HOST" --port "$PORT" "$@"
