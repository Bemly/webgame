#!/usr/bin/env bash
# 从当前（改过的）submodule 重新导出补丁。维护者用：改完引擎后跑它刷新 patches/。
#
# 只导出下面显式列出的路径：submodule 工作区里还有 .bat 的行尾抖动（上游
# .gitattributes 是 `* text=auto eol=crlf`，构建过程会碰 third_party/ruby/win32），
# 那些不是本地改动，进来会把补丁污染成 600 行噪音。
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SUB="$HERE/../upstream/urge"
OUT="$HERE/../patches/urge"

mkdir -p "$OUT"

# softpal 那边踩过：脚本只重生成它认识的编号，却先 rm 掉全部补丁，
# 手工加的 0002+ 会被静默删掉。这里先校验，认得的编号之外一律拒绝。
KNOWN=(0001-avif-decode.patch)
for existing in "$OUT"/*.patch; do
  [[ -e "$existing" ]] || continue
  base="$(basename "$existing")"
  for k in "${KNOWN[@]}"; do
    [[ "$base" == "$k" ]] && continue 2
  done
  echo "错误：$base 不在本脚本的导出清单里，跑它会被删掉。要么把它加进 emit，要么手工维护时别跑本脚本。" >&2
  exit 1
done

rm -f "$OUT"/*.patch

# 新增文件要先登记（intent-to-add），否则不会出现在 diff 里
git -C "$SUB" add -N $(git -C "$SUB" ls-files --others --exclude-standard \
  | grep -E '^core/|^third_party/cmake/' | tr '\n' ' ') 2>/dev/null || true

emit() {
  local name="$1"; shift
  local paths=("$@")
  git -C "$SUB" diff --binary --no-color -- "${paths[@]}" > "$OUT/$name"
  printf '%-30s %s 行\n' "$name" "$(wc -l < "$OUT/$name" | tr -d ' ')"
}

emit 0001-avif-decode.patch \
  core/CMakeLists.txt core/canvas/bitmap.cc core/canvas/image.cc \
  core/canvas/avif_loader.cc core/canvas/avif_loader.h \
  third_party/CMakeLists.txt third_party/cmake/libavif.cmake

echo "已写入 $OUT"
