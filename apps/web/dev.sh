#!/usr/bin/env bash
#
# bazi-web 开发模式启动：后端 8000 + 前端 5173（Vite 热更新，/api 自动代理到后端）。
#
#   ./dev.sh                    # 前端 http://127.0.0.1:5173
#   API_PORT=9000 ./dev.sh      # 指定后端端口
#
# 后端源码在 services/paipan（唯一源），已可编辑安装进仓库根 .venv，
# 改后端代码重启本脚本即生效；改前端代码由 Vite 热更新即时生效。
#
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORKSPACE="$(cd "$ROOT/../.." && pwd)"
VENV="$WORKSPACE/.venv"
API_PORT="${API_PORT:-8000}"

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

echo "[bazi-web] 启动后端 API: http://127.0.0.1:${API_PORT}  (后端源: services/paipan)"
"$PYTHON" -m bazi_paipan serve --host 127.0.0.1 --port "$API_PORT" &
API_PID=$!

cleanup() {
  echo ""
  echo "[bazi-web] 关闭后端 API（pid $API_PID）"
  kill "$API_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

echo "[bazi-web] 启动前端开发服务器…"
BAZI_PAIPAN_TARGET="http://127.0.0.1:${API_PORT}" npm run dev
