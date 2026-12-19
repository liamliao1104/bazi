#!/usr/bin/env bash
#
# 初始化 bazi 工作区的共享 Python 环境。
#
# 做一件事：建一个根级虚拟环境，把**两个后端**都以「可编辑模式」装进去：
#
#   bazi-paipan      排盘引擎（唯一排盘后端源）
#   bazi-jiedu    解读引擎
#
# 可编辑安装让 .venv 里的包直接指向各自 src 的**同一份文件**，
# 因此后端永远只有一份源码，改完立即生效，不存在副本漂移。
#
# 两个后端完全解耦、可独立部署 —— bazi-jiedu 不 import bazi_paipan 包，
# 两者唯一的耦合面是一份 chart JSON。装进同一个 .venv 只是为了让
# Web 端一条命令就能同时拿到两者，不构成任何代码依赖。
#
#   ./bootstrap.sh            # 只装运行时（两个后端包）
#   ./bootstrap.sh --dev      # 额外装自检工具链（pytest / ruff / mypy）
#
# 为什么要分两档：两个后端的核心都是**零第三方依赖**，跑起来并不需要测试工具；
# 但「改动后自检基线」需要。分开装，则 `.venv` 既能当纯运行时环境，
# 也能一键变成开发环境：装完 --dev 后跑 `./platform/scripts/check.sh`。
#
set -euo pipefail

DEV=0
for arg in "$@"; do
  case "$arg" in
    --dev) DEV=1 ;;
    -h|--help)
      sed -n '2,20p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *)
      echo "错误：未知参数 $arg（可用：--dev）" >&2
      exit 1
      ;;
  esac
done

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV="$ROOT/.venv"
PYTHON_BIN="${PYTHON:-python3}"

if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  echo "错误：找不到 $PYTHON_BIN。请安装 Python ≥ 3.10，或用 PYTHON=/path/to/python3 指定。" >&2
  exit 1
fi

for pkg in services/paipan services/jiedu; do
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

echo "[bazi] 以可编辑模式安装 bazi-paipan（唯一排盘后端源）"
"$VENV/bin/python" -m pip install -q -e "$ROOT/services/paipan"

echo "[bazi] 以可编辑模式安装 bazi-jiedu（解读后端）"
"$VENV/bin/python" -m pip install -q -e "$ROOT/services/jiedu"

if [ "$DEV" -eq 1 ]; then
  echo "[bazi] --dev：安装自检工具链（pytest / ruff / mypy，见 requirements-dev.txt）"
  "$VENV/bin/python" -m pip install -q -r "$ROOT/requirements-dev.txt"

  # 还要装两个包自己的 dev 可选依赖（fastapi / uvicorn / httpx）。
  # 理由：mypy --strict 会检查 interfaces/api/fastapi_app.py —— 那是 FastAPI 适配器，
  # 生产镜像刻意不用它（核心零第三方依赖），但源码在仓库里，就得被类型检查覆盖。
  # 不装 fastapi 时该文件会报 import-not-found + unused-ignore + untyped-decorator，
  # 于是「mypy --strict 零错误」这条基线按文档流程**复现不出来**。
  # 依赖清单不在这里另写一份：直接复用两个 pyproject 已声明的 [dev] 额外项。
  echo "[bazi] --dev：安装 dev 可选依赖（fastapi / uvicorn / httpx）"
  "$VENV/bin/python" -m pip install -q -e "$ROOT/services/paipan[dev]" -e "$ROOT/services/jiedu[dev]"
fi

echo "[bazi] 完成，校验安装结果："
"$VENV/bin/python" - <<'PY'
import bazi_paipan
from bazi_paipan.interfaces.api.router import build_router

print(f"  bazi_paipan        {bazi_paipan.__version__}  ->  {bazi_paipan.__file__}")
print(f"  排盘路由    {len(build_router().routes)} 条")

import bazi_jiedu
from bazi_jiedu.interfaces.api.router import ENDPOINTS

print(f"  bazi_jiedu  {bazi_jiedu.__version__}  ->  {bazi_jiedu.__file__}")
print(f"  解读端点    {len(ENDPOINTS)} 条")
PY

echo
if [ "$DEV" -eq 1 ]; then
  echo "[bazi] 自检基线已就绪，一条命令跑完三个模块：./platform/scripts/check.sh"
else
  echo "[bazi] 需要「改动后自检基线」时：./bootstrap.sh --dev 装工具链，再跑 ./platform/scripts/check.sh"
fi
echo "[bazi] 提示：解读后端要真正跑起来还需配置密钥（智谱 API Key）。"
echo "       密钥只写进 services/jiedu/.env（已被忽略），不要写进任何入库文件。"
echo "       模型型号是否可用请先预检：services/jiedu/tools/probe_models.py"
