#!/usr/bin/env bash
# 打一个可直接在微信云托管控制台「新建版本 → 本地上传」的 zip。
#
# 用法：bash platform/deploy/<模块>/cloudrun/prepare-zip.sh
#
# 无需任何参数：后端的唯一源就是本仓库的 services/paipan，脚本从自身位置反推仓库根目录，
# 因此不可能出现「打包了另一份副本」的情况。
#
# 产物：
#   platform/deploy/<模块>/package/pkg/          Dockerfile + container.config.json + src/
#   platform/deploy/<模块>/package/bazi-paipan.zip  上传给云托管控制台的代码包
#
# 注意：云托管「本地上传」要求代码包 ≤ 2 MiB（当前约 130 KB，余量充足）。
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$HERE/../../../.." && pwd)"   # -> 仓库根
API_ROOT="$REPO_ROOT/services/paipan"
OUT="$REPO_ROOT/platform/deploy/paipan/package"

if [ ! -d "$API_ROOT/src/bazi_paipan" ]; then
  echo "错误：在 $API_ROOT 下找不到 src/bazi_paipan，脚本位置可能不对。" >&2
  exit 1
fi

# 在临时目录里组装，最后再覆盖到 platform/deploy/<模块>/package。
# 好处：脚本可重复执行，且不需要先删除已有产物。
STAGE="$(mktemp -d "${TMPDIR:-/tmp}/bazi_paipan-pkg.XXXXXX")"
trap 'rm -rf "$STAGE"' EXIT

mkdir -p "$STAGE/pkg"
cp -R "$API_ROOT/src" "$STAGE/pkg/src"

# 清理拷贝产物中的缓存与构建残留
find "$STAGE/pkg" -type d \( -name '__pycache__' -o -name '.pytest_cache' \
    -o -name '.ruff_cache' -o -name '.mypy_cache' -o -name '.venv' \
    -o -name '*.egg-info' \) -exec rm -rf {} + 2>/dev/null || true

# 部署物料
cp "$HERE/Dockerfile" "$HERE/container.config.json" "$STAGE/pkg/"

( cd "$STAGE/pkg" && zip -qr "$STAGE/bazi-paipan.zip" . )

# 落盘：zip 直接覆盖；pkg/ 供开发者工具「云托管」面板选目录用
mkdir -p "$OUT/pkg"
cp -f "$STAGE/bazi-paipan.zip" "$OUT/bazi-paipan.zip"
cp -R "$STAGE/pkg/." "$OUT/pkg/"

echo "已生成: $OUT/bazi-paipan.zip  ($(du -h "$OUT/bazi-paipan.zip" | cut -f1), 云托管上限 2 MiB)"
echo "同步更新: $OUT/pkg/  (开发者工具云托管面板可直接选此目录)"
