#!/usr/bin/env bash
#
# 初始化 bazi 工作区的共享 Python 环境。
#
# 只做一件事：建一个根级虚拟环境，把 bazi-api 以「可编辑模式」装进去。
# 可编辑安装让 .venv 里的 bazi 包直接指向 bazi-api/src 的**同一份文件**，
# 因此后端永远只有一份源码，改完立即生效，不存在副本漂移。
#
#   ./bootstrap.sh
#
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV="$ROOT/.venv"
PYTHON_BIN="${PYTHON:-python3}"

if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  echo "错误：找不到 $PYTHON_BIN。请安装 Python ≥ 3.10，或用 PYTHON=/path/to/python3 指定。" >&2
  exit 1
fi

if [ ! -x "$VENV/bin/python" ]; then
  echo "[bazi] 创建虚拟环境 $VENV"
  "$PYTHON_BIN" -m venv "$VENV"
fi

echo "[bazi] 升级 pip / 安装构建后端"
"$VENV/bin/python" -m pip install -q --upgrade pip setuptools wheel

echo "[bazi] 以可编辑模式安装 bazi-api（唯一后端源）"
"$VENV/bin/python" -m pip install -q -e "$ROOT/bazi-api"

echo "[bazi] 完成，校验安装结果："
"$VENV/bin/python" - <<'PY'
import bazi
from bazi.interfaces.api.router import build_router

print(f"  bazi {bazi.__version__}  ->  {bazi.__file__}")
print(f"  路由 {len(build_router().routes)} 条")
PY
