#!/usr/bin/env bash
#
# 改动后自检基线 —— 一条命令跑完四个模块 + 一项跨项目契约校验。
#
# 为什么需要它：此前 README 让人「改动后跑一遍自检基线」，但 bootstrap.sh 只装
# 两个后端包，pytest / ruff / mypy 根本不在环境里 —— 那条基线无法照文档复现，
# 只能碰运气。现在：`./bootstrap.sh --dev` 装工具链，本脚本负责跑。
#
# 覆盖范围：
#     bazi-api      ruff / mypy --strict / pytest
#     bazi-jiedu    ruff / mypy --strict / pytest
#     bazi-web      tsc --noEmit
#     bazi-miniapp  tsc --noEmit
#     跨项目契约     两个后端的「近期流年窗口」常量必须一致
#
# 关于 CI（台账 D5）：本仓库当前**没有 git remote**，CI 没有落脚点，故暂不引入。
# 等有了远程仓库，直接把本脚本挂成一条 job 即可，不必改写脚本。
#
# 用法：
#     ./scripts/check.sh
#     CHECK_PYTHON=/path/to/python ./scripts/check.sh   # 指定装好工具链的解释器
#
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FAIL_COUNT=0

section() { printf '\n== %s ==\n' "$1"; }

ok()   { printf '   ✓ %s\n' "$1"; }
bad()  { printf '   ✗ %s\n' "$1"; FAIL_COUNT=$((FAIL_COUNT + 1)); }

# 在指定目录里跑一条命令，成功/失败都记下来但不中断整轮自检。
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
  printf '跑 ./bootstrap.sh --dev 安装，或用 CHECK_PYTHON=/path/to/python 指定一个装好工具链的解释器。\n' >&2
  exit 2
fi

printf '解释器：%s\n' "$("$PY" -c 'import sys; print(sys.executable)')"
printf '工具链：%s | %s | %s\n' \
  "$("$PY" -m pytest --version 2>&1 | head -1)" \
  "$("$PY" -m ruff --version 2>&1 | head -1)" \
  "$("$PY" -m mypy --version 2>&1 | head -1)"

# ------------------------------------------------------------------ 两个后端 --
for pkg in bazi-api bazi-jiedu; do
  section "$pkg"
  run_in "$ROOT/$pkg" "$pkg: ruff check"      "$PY" -m ruff check .
  run_in "$ROOT/$pkg" "$pkg: mypy --strict"   "$PY" -m mypy
  run_in "$ROOT/$pkg" "$pkg: pytest"          "$PY" -m pytest -q -p no:warnings
done

# ------------------------------------------------------------------ 两个前端 --
check_tsc() {
  local dir="$1" name="$2"
  section "$name"
  if [ -x "$dir/node_modules/.bin/tsc" ]; then
    run_in "$dir" "$name: tsc --noEmit" ./node_modules/.bin/tsc --noEmit
  else
    printf '   ! 跳过：未安装 node_modules（先 cd %s && npm install）\n' \
      "${dir#"$ROOT/"}"
  fi
}

check_tsc "$ROOT/bazi-web/web" "bazi-web"
check_tsc "$ROOT/bazi-miniapp" "bazi-miniapp"

# -------------------------------------------------------------- 跨项目契约 --
section "跨项目契约"
run_in "$ROOT" "近期流年窗口一致性" "$PY" scripts/check_annual_window_parity.py

# -------------------------------------------------------------------- 汇总 --
printf '\n'
if [ "$FAIL_COUNT" -eq 0 ]; then
  printf '自检基线：全部通过。\n'
  exit 0
fi
printf '自检基线：有 %d 项未通过。\n' "$FAIL_COUNT"
exit 1
