#!/usr/bin/env bash
# 编译引擎 wasm 并生成 frontend/pkg 下的 JS 胶水。
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SUB="$HERE/../upstream/softpal-rs"
OUT="$HERE/../frontend/pkg"
BINDGEN="${WASM_BINDGEN:-wasm-bindgen}"

# cpal 需要改 WebAudio 后端的预排深度，crates.io 版本改不了，
# 仓库里放一份副本（vendor/cpal），编译前铺进 submodule。
if [[ -d "$HERE/../vendor/cpal" ]]; then
  rm -rf "$SUB/vendor/cpal"
  cp -R "$HERE/../vendor/cpal" "$SUB/vendor/cpal"
fi

cargo build --release --target wasm32-unknown-unknown --manifest-path "$SUB/Cargo.toml" -p pal-vm
mkdir -p "$OUT"
"$BINDGEN" --target web --out-dir "$OUT" \
  "$SUB/target/wasm32-unknown-unknown/release/pal_vm.wasm"

echo "wasm: $(wc -c < "$OUT/pal_vm_bg.wasm" | tr -d ' ') 字节 → $OUT/pal_vm_bg.wasm"
