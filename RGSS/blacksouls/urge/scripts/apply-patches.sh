#!/usr/bin/env bash
# 把 patches/urge/*.patch 按序号应用到 submodule。
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SUB="$HERE/../upstream/urge"

if [[ ! -d "$SUB/.git" && ! -f "$SUB/.git" ]]; then
  echo "错误：submodule 未初始化，先运行 git submodule update --init RGSS/blacksouls/urge/upstream/urge" >&2
  exit 1
fi

shopt -s nullglob
for patch in "$HERE"/../patches/urge/*.patch; do
  name="$(basename "$patch")"
  if git -C "$SUB" apply --reverse --check "$patch" >/dev/null 2>&1; then
    echo "skip     $name（已应用）"
    continue
  fi
  git -C "$SUB" apply --check "$patch"
  git -C "$SUB" apply "$patch"
  echo "applied  $name"
done

if [[ ! -f "$SUB/third_party/libavif/include/avif/avif.h" ]]; then
  echo "提示：0001 需要 third_party/libavif（v1.2.1），见 patches/urge/README.md" >&2
fi
