#!/usr/bin/env bash
# 打一个可直接在微信云托管控制台「新建版本 → 本地上传」的 zip。
#
# 用法：bash platform/deploy/<模块>/cloudrun/prepare-zip.sh [--skip-build]
#
# 与 bazi-paipan / bazi-jiedu 的 prepare-zip.sh 同构，但多做两件事：
#   1. 打包前先构建前端（web/dist）—— 否则包里会是一份**旧页面**，
#      而症状是"部署成功但页面还是老样子"，极难归因；
#   2. 把**排盘引擎源码**一并装进包。唯一源仍是 services/paipan/src/bazi_paipan，
#      这里是**打包时的复制**、不是仓库里的第二份副本
#      （platform/deploy/*/package/ 已被 .gitignore 排除）。
#
# 产物：
#   platform/deploy/<模块>/package/pkg/            Dockerfile + serve.py + src/bazi_paipan + web/dist
#   platform/deploy/<模块>/package/bazi-web.zip    上传给云托管控制台的代码包
#
# 注意：云托管「本地上传」要求代码包 ≤ 2 MiB，且 zip 根目录必须**直接**含
# Dockerfile。本脚本对这两条都做了硬校验。
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$HERE/../../../.." && pwd)"   # -> 仓库根
WEB_ROOT="$REPO_ROOT/apps/web"
WORKSPACE="$REPO_ROOT"
API_SRC="$REPO_ROOT/services/paipan/src/bazi_paipan"  # 排盘引擎唯一源
OUT="$REPO_ROOT/platform/deploy/web/package"
ZIP_NAME="bazi-web.zip"
MAX_KB=2048                                 # 2 MiB

for path in "$WEB_ROOT/serve.py" "$API_SRC"; do
  if [ ! -e "$path" ]; then
    echo "错误：找不到 $path —— 脚本位置或仓库布局可能不对。" >&2
    echo "      （本脚本假定 apps/web 与 services/paipan 同处一个仓库）" >&2
    exit 1
  fi
done

# ---------------------------------------------------------------- 构建前端 --
# 默认**总是重建**：增量跳过的收益（几秒）远小于"打进去一份旧页面"的代价。
if [ "${1:-}" != "--skip-build" ]; then
  if ! command -v npm >/dev/null 2>&1; then
    echo "错误：未找到 npm。请先安装 Node.js ≥ 18，或用 --skip-build 复用已有产物。" >&2
    exit 1
  fi
  echo "[bazi-web] 构建前端产物…"
  ( cd "$WEB_ROOT" && npm run build )
fi

if [ ! -f "$WEB_ROOT/dist/index.html" ]; then
  echo "错误：$WEB_ROOT/dist/index.html 不存在，前端未构建成功。" >&2
  exit 1
fi

# ---------------------------------------------------------------- 组装 --
# 在临时目录里组装，最后再覆盖到 platform/deploy/<模块>/package。
# 好处：脚本可重复执行，且不需要先删除已有产物。
STAGE="$(mktemp -d "${TMPDIR:-/tmp}/web-pkg.XXXXXX")"
trap 'rm -rf "$STAGE"' EXIT

mkdir -p "$STAGE/pkg/src"
cp "$WEB_ROOT/serve.py" "$STAGE/pkg/serve.py"
cp -R "$API_SRC" "$STAGE/pkg/src/bazi_paipan"
cp -R "$WEB_ROOT/dist" "$STAGE/pkg/dist"

# 清理构建残留。egg-info 里记的是**本机路径**，打进镜像只会误导排障；
# .pyc / __pycache__ 则纯属噪音。
# 用 -exec rm 而不是 -delete：BSD find 的 -delete 隐含 -print，
# 清理动作会在正常输出里刷出一串文件名，看起来像出错了。
find "$STAGE/pkg" \( -name '__pycache__' -o -name '*.pyc' -o -name '*.egg-info' \
    -o -name '.DS_Store' \) -exec rm -rf {} + 2>/dev/null || true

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

# 校验 1：包内根目录必须有 Dockerfile（云托管的硬要求，缺了会提示不合法）
if ! grep -qx 'Dockerfile' "$MANIFEST"; then
  echo "错误：包内根目录缺少 Dockerfile，云托管会拒绝该代码包。" >&2
  echo "      包内顶层条目：" >&2
  head -20 "$MANIFEST" >&2
  exit 1
fi

# 校验 2：serve.py 与前端入口必须在位 —— 缺了的表现是容器能起来但页面 503，
#          属于"部署成功却不可用"，必须在打包阶段拦住。
if ! grep -qx 'serve.py' "$MANIFEST"; then
  echo "错误：包内根目录缺少 serve.py。" >&2
  exit 1
fi
if ! grep -qx 'dist/index.html' "$MANIFEST"; then
  echo "错误：包内缺少 dist/index.html（前端产物未打进包）。" >&2
  exit 1
fi

# 校验 3：不得混入构建残留
if grep -qE 'egg-info|\.DS_Store|__pycache__|\.pyc$' "$MANIFEST"; then
  echo "错误：包内混入了构建残留，请检查上面的清理步骤。" >&2
  grep -E 'egg-info|\.DS_Store|__pycache__|\.pyc$' "$MANIFEST" | head >&2
  exit 1
fi

# 校验 4：体积必须在上传上限之内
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
