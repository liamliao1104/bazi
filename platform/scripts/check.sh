#!/usr/bin/env bash
#
# 改动后自检基线 —— 一条命令跑完三个模块 + 两项跨项目契约校验。
#
# 用法：
#     ./platform/scripts/check.sh
#     CHECK_PYTHON=/path/to/python ./platform/scripts/check.sh
#
# 覆盖范围：
#     services/paipan   ruff / mypy --strict / pytest
#     services/jiedu    ruff / mypy --strict / pytest
#     apps/web          tsc --noEmit
#     跨项目契约        两个后端的「近期流年窗口」常量必须一致
#     城市库            前端 cities.json 必须由排盘后端数据导出
#
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
FAIL_COUNT=0

section() { printf '\n== %s ==\n' "$1"; }
ok()   { printf '   ✓ %s\n' "$1"; }
bad()  { printf '   ✗ %s\n' "$1"; FAIL_COUNT=$((FAIL_COUNT + 1)); }

run_in() {
  local dir="$1" name="$2"
  shift 2
  if ( cd "$dir" && "$@" ); then
    ok "$name"
  else
    bad "$name"
  fi
}

# --------------------------------------------------------------- Python 工具链 --
PY="${CHECK_PYTHON:-$ROOT/.venv/bin/python}"

if [ ! -x "$PY" ]; then
  printf '找不到 Python 解释器：%s\n' "$PY" >&2
  printf '先跑 ./bootstrap.sh --dev 建好 .venv，或用 CHECK_PYTHON=/path/to/python 指定。\n' >&2
  exit 2
fi

if ! "$PY" -c 'import pytest, ruff, mypy' >/dev/null 2>&1; then
  printf '解释器缺少 pytest / ruff / mypy：%s\n' "$PY" >&2
  printf '跑 ./bootstrap.sh --dev 安装。\n' >&2
  exit 2
fi

printf '解释器：%s\n' "$("$PY" -c 'import sys; print(sys.executable)')"
printf '工具链：%s | %s | %s\n' \
  "$("$PY" -m pytest --version 2>&1 | head -1)" \
  "$("$PY" -m ruff --version 2>&1 | head -1)" \
  "$("$PY" -m mypy --version 2>&1 | head -1)"

# ------------------------------------------------------------------ 两个后端 --
for pkg in paipan jiedu; do
  section "services/$pkg"
  run_in "$ROOT/services/$pkg" "$pkg: ruff check"      "$PY" -m ruff check .
  run_in "$ROOT/services/$pkg" "$pkg: mypy --strict"   "$PY" -m mypy
  run_in "$ROOT/services/$pkg" "$pkg: pytest"          "$PY" -m pytest -q -p no:warnings
done

# ------------------------------------------------------------------ 前端 --
section 'apps/web'
WEB="$ROOT/apps/web"
if [ -x "$WEB/node_modules/.bin/tsc" ]; then
  run_in "$WEB" 'web: tsc --noEmit' ./node_modules/.bin/tsc --noEmit
else
  printf '   ! 跳过：未安装 node_modules（先 cd apps/web && npm install）\n'
fi

# -------------------------------------------------------------- 跨项目契约 --
section '跨项目契约'
run_in "$ROOT" '近期流年窗口一致性' "$PY" platform/scripts/check_annual_window_parity.py
run_in "$ROOT" 'Web 离线城市库一致性' "$PY" platform/scripts/export_cities.py --check

# -------------------------------------------------------------------- 汇总 --
printf '\n'
if [ "$FAIL_COUNT" -eq 0 ]; then
  printf '自检基线：全部通过。\n'
  exit 0
fi
printf '自检基线：有 %d 项未通过。\n' "$FAIL_COUNT"
exit 1
