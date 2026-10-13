#!/usr/bin/env bash
#
# 初始化 bazi 工作区的共享 Python 环境。
#
# 做一件事：建一个根级虚拟环境，把**两个后端**都以「可编辑模式」装进去：
#
#   bazi-api      排盘引擎（唯一排盘后端源）
#   bazi-jiedu    解读引擎
#
# 可编辑安装让 .venv 里的包直接指向各自 src 的**同一份文件**，
# 因此后端永远只有一份源码，改完立即生效，不存在副本漂移。
#
# 两个后端完全解耦、可独立部署 —— bazi-jiedu 不 import bazi 包，
# 两者唯一的耦合面是一份 chart JSON。装进同一个 .venv 只是为了让
# Web 端一条命令就能同时拿到两者，不构成任何代码依赖。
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

for pkg in bazi-api bazi-jiedu; do
  if [ ! -f "$ROOT/$pkg/pyproject.toml" ]; then
    echo "错误：$ROOT/$pkg 不完整（缺 pyproject.toml），无法安装。" >&2
    exit 1
  fi
done

if [ ! -x "$VENV/bin/python" ]; then
  echo "[bazi] 创建虚拟环境 $VENV"
  "$PYTHON_BIN" -m venv "$VENV"
fi

echo "[bazi] 升级 pip / 安装构建后端"
"$VENV/bin/python" -m pip install -q --upgrade pip setuptools wheel

echo "[bazi] 以可编辑模式安装 bazi-api（唯一排盘后端源）"
"$VENV/bin/python" -m pip install -q -e "$ROOT/bazi-api"

echo "[bazi] 以可编辑模式安装 bazi-jiedu（解读后端）"
"$VENV/bin/python" -m pip install -q -e "$ROOT/bazi-jiedu"

echo "[bazi] 完成，校验安装结果："
"$VENV/bin/python" - <<'PY'
import bazi
from bazi.interfaces.api.router import build_router

print(f"  bazi        {bazi.__version__}  ->  {bazi.__file__}")
print(f"  排盘路由    {len(build_router().routes)} 条")

import bazi_jiedu
from bazi_jiedu.interfaces.api.router import ENDPOINTS

print(f"  bazi_jiedu  {bazi_jiedu.__version__}  ->  {bazi_jiedu.__file__}")
print(f"  解读端点    {len(ENDPOINTS)} 条")
PY

echo
echo "[bazi] 提示：解读后端要真正跑起来还需配置密钥（智谱 API Key）。"
echo "       密钥只写进 bazi-jiedu/.env（已被忽略），不要写进任何入库文件。"
echo "       模型型号是否可用请先预检：bazi-jiedu/tools/probe_models.py"
