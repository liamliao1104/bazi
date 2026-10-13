#!/usr/bin/env bash
# 打一个可直接在微信云托管控制台「上传代码包」的 zip。
#
# 用法：bash deploy/cloudrun/prepare-zip.sh
#
# 无需任何参数：后端的唯一源就是本仓库（bazi-api），脚本从自身位置反推仓库根目录，
# 因此不可能出现「打包了另一份副本」的情况。
#
# 产物：
#   deploy/package/pkg/          Dockerfile + container.config.json + src/
#   deploy/package/bazi-api.zip  上传给云托管控制台的代码包
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
API_ROOT="$(cd "$HERE/../.." && pwd)"   # -> bazi-api/
OUT="$API_ROOT/deploy/package"

if [ ! -d "$API_ROOT/src/bazi" ]; then
  echo "错误：在 $API_ROOT 下找不到 src/bazi，脚本位置可能不对。" >&2
  exit 1
fi

rm -rf "$OUT"
mkdir -p "$OUT/pkg"

# 拷贝后端源码（实体拷贝，供打包上传；不进入版本控制）
cp -R "$API_ROOT/src" "$OUT/pkg/src"

# 清理拷贝产物中的缓存与构建残留
find "$OUT/pkg" -type d \( -name '__pycache__' -o -name '.pytest_cache' \
    -o -name '.ruff_cache' -o -name '.mypy_cache' -o -name '.venv' \
    -o -name '*.egg-info' \) -exec rm -rf {} + 2>/dev/null || true

# 部署物料
cp "$HERE/Dockerfile" "$HERE/container.config.json" "$OUT/pkg/"

( cd "$OUT/pkg" && zip -qr ../bazi-api.zip . )
echo "已生成: $OUT/bazi-api.zip"
