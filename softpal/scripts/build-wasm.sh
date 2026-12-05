#!/usr/bin/env bash
# 编译引擎 wasm 并生成 frontend/pkg 下的 JS 胶水。
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SUB="$HERE/../upstream/softpal-rs"
OUT="$HERE/../frontend/pkg"
BINDGEN="${WASM_BINDGEN:-wasm-bindgen}"

# cpal 需要改 WebAudio 后端的预排深度，crates.io 版本改不了，
# 仓库里放一份副本（vendor/cpal），编译前铺进 submodule。
# 旧目录整体移到临时区而不是 rm（保留现场，避免误删）。
if [[ -d "$HERE/../vendor/cpal" ]]; then
  if [[ -d "$SUB/vendor/cpal" ]]; then
    stale="$SUB/vendor/cpal.$(date +%s).old"
    mv "$SUB/vendor/cpal" "$stale"
    echo "stale vendor/cpal -> $stale"
  fi
  cp -R "$HERE/../vendor/cpal" "$SUB/vendor/cpal"
fi

cargo build --release --target wasm32-unknown-unknown --manifest-path "$SUB/Cargo.toml" -p pal-vm
mkdir -p "$OUT"
"$BINDGEN" --target web --out-dir "$OUT" \
  "$SUB/target/wasm32-unknown-unknown/release/pal_vm.wasm"

echo "wasm: $(wc -c < "$OUT/pal_vm_bg.wasm" | tr -d ' ') 字节 → $OUT/pal_vm_bg.wasm"
