#!/usr/bin/env bash
# 打一个可直接在微信云托管控制台「新建版本 → 本地上传」的 zip。
#
# 用法：bash platform/deploy/<模块>/cloudrun/prepare-zip.sh
#
# 无需任何参数：解读后端的唯一源就是本仓库的 services/jiedu，脚本从自身位置反推根目录，
# 因此不可能出现「打包了另一份副本」的情况。
#
# 产物：
#   platform/deploy/<模块>/package/pkg/            Dockerfile + container.config.json + src/
#   platform/deploy/<模块>/package/bazi-jiedu.zip  上传给云托管控制台的代码包
#
# 注意：云托管「本地上传」要求代码包 ≤ 2 MiB，且 zip 根目录必须**直接**含 Dockerfile。
# 本脚本对这两条都做了硬校验 —— 前一条容易踩，因为 src/ 下混着 editable 安装
# 留下的 bazi_jiedu.egg-info/（记录的是本机路径，打进镜像只会误导）。
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$HERE/../../../.." && pwd)"   # -> 仓库根
JIEDU_ROOT="$REPO_ROOT/services/jiedu"
OUT="$REPO_ROOT/platform/deploy/jiedu/package"
ZIP_NAME="bazi-jiedu.zip"
MAX_KB=2048                               # 2 MiB

if [ ! -d "$JIEDU_ROOT/src/bazi_jiedu" ]; then
  echo "错误：在 $JIEDU_ROOT 下找不到 src/bazi_jiedu，脚本位置可能不对。" >&2
  exit 1
fi

# 在临时目录里组装，最后再覆盖到 platform/deploy/<模块>/package。
# 好处：脚本可重复执行，且不需要先删除已有产物。
STAGE="$(mktemp -d "${TMPDIR:-/tmp}/jiedu-pkg.XXXXXX")"
trap 'rm -rf "$STAGE"' EXIT

mkdir -p "$STAGE/pkg"
cp -R "$JIEDU_ROOT/src" "$STAGE/pkg/src"

# 清理拷贝产物中的缓存与构建残留
find "$STAGE/pkg" \( -name '__pycache__' -o -name '.pytest_cache' \
    -o -name '.ruff_cache' -o -name '.mypy_cache' -o -name '.venv' \
    -o -name '*.egg-info' \) -exec rm -rf {} + 2>/dev/null || true

# macOS 的 .DS_Store 会跟着 src/ 一起被拷进来，镜像里没有它存在的理由。
# 用 -exec rm 而不是 -delete：BSD find 的 -delete 会隐含 -print，
# 于是清理动作会在正常输出里刷出一串文件名，看起来像出错了。
find "$STAGE/pkg" -name '.DS_Store' -exec rm -f {} + 2>/dev/null || true

# 部署物料
cp "$HERE/Dockerfile" "$HERE/container.config.json" "$STAGE/pkg/"

( cd "$STAGE/pkg" && zip -qr "$STAGE/$ZIP_NAME" . )

# ---------------------------------------------------------------- 硬校验 --
# 先把文件名清单落盘再判，**不走管道**。这不是洁癖：
# `unzip -l ... | grep -q ...` 在 `set -o pipefail` 下会间歇性误报 ——
# grep 匹配到就立即退出并关掉 stdin，unzip 随后的写入收到 SIGPIPE（退出码 141），
# pipefail 于是把整条管道判为失败，"校验通过"被当成"校验不通过"。
# 包越大越容易撞上（同一份包可能这次过、下次不过），排障时极难复现。
MANIFEST="$STAGE/manifest.txt"
unzip -Z1 "$STAGE/$ZIP_NAME" > "$MANIFEST"

# 校验 1：包内根目录必须有 Dockerfile（云托管的硬要求，缺了会直接提示不合法）
if ! grep -qx 'Dockerfile' "$MANIFEST"; then
  echo "错误：包内根目录缺少 Dockerfile，云托管会拒绝该代码包。" >&2
  echo "      包内顶层条目：" >&2
  head -20 "$MANIFEST" >&2
  exit 1
fi

# 校验 2：不得混入构建残留（体积小但会误导排障：egg-info 里写的是本机路径）
if grep -qE 'egg-info|\.DS_Store|__pycache__|\.pyc$' "$MANIFEST"; then
  echo "错误：包内混入了构建残留，请检查上面的清理步骤。" >&2
  grep -E 'egg-info|\.DS_Store|__pycache__|\.pyc$' "$MANIFEST" | head >&2
  exit 1
fi

# 校验 3：体积必须在上传上限之内
SIZE_KB=$(du -k "$STAGE/$ZIP_NAME" | cut -f1)
if [ "$SIZE_KB" -gt "$MAX_KB" ]; then
  echo "错误：包体 ${SIZE_KB} KB 超过云托管本地上传上限 ${MAX_KB} KB。" >&2
  exit 1
fi

# ------------------------------------------------------------------ 落盘 --
mkdir -p "$OUT/pkg"
cp -f "$STAGE/$ZIP_NAME" "$OUT/$ZIP_NAME"
# 先清空 pkg/ 再拷贝，避免上一次的残留文件留在里面被开发者工具一并上传
rm -rf "$OUT/pkg"
mkdir -p "$OUT/pkg"
cp -R "$STAGE/pkg/." "$OUT/pkg/"

echo "已生成: $OUT/$ZIP_NAME  ($(du -h "$OUT/$ZIP_NAME" | cut -f1), 云托管上限 2 MiB)"
echo "同步更新: $OUT/pkg/  (开发者工具云托管面板可直接选此目录)"
echo "包内文件数: $(grep -vc '/$' "$MANIFEST")  (目录条目已排除)"
