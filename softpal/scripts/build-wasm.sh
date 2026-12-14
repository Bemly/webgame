#!/usr/bin/env bash
# 编译引擎 wasm 并生成 frontend/pkg 下的 JS 胶水。
#
#   ./scripts/build-wasm.sh              # release（出成品用：体积小、跑得快）
#   ./scripts/build-wasm.sh --debug      # debug（调试用：溢出检查 + 调试符号 + 详细日志）
#
# debug 版只给本地排查用，别拿它打成品包：体积会大好几倍、帧率也低。
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SUB="$HERE/../upstream/softpal-rs"
OUT="$HERE/../frontend/pkg"
BINDGEN="${WASM_BINDGEN:-wasm-bindgen}"

PROFILE="release"
CARGO_FLAGS=(--release)
BINDGEN_FLAGS=()
for arg in "$@"; do
  case "$arg" in
    --debug|-d)
      PROFILE="debug"
      CARGO_FLAGS=()
      BINDGEN_FLAGS=(--debug)
      ;;
    --release|-r)
      PROFILE="release"
      CARGO_FLAGS=(--release)
      BINDGEN_FLAGS=()
      ;;
    *)
      echo "未知参数: $arg（可选 --debug / --release）" >&2
      exit 2
      ;;
  esac
done

# cpal 需要改 WebAudio 后端的预排深度，crates.io 版本改不了，
# 仓库里放一份副本（vendor/cpal），编译前铺进 submodule。
if [[ -d "$HERE/../vendor/cpal" ]]; then
  rm -rf "$SUB/vendor/cpal"
  cp -R "$HERE/../vendor/cpal" "$SUB/vendor/cpal"
fi

echo "[build] profile=$PROFILE"
cargo build "${CARGO_FLAGS[@]}" --no-default-features --features device-audio \
  --target wasm32-unknown-unknown \
  --manifest-path "$SUB/Cargo.toml" -p pal-vm

WASM="$SUB/target/wasm32-unknown-unknown/$PROFILE/pal_vm.wasm"
if [[ ! -f "$WASM" ]]; then
  echo "找不到 $WASM" >&2
  exit 1
fi

mkdir -p "$OUT"

# wasm-bindgen 由 rustup 装在 ~/.cargo/bin,但非交互 shell 常常没把
# ~/.cargo/bin 放进 PATH —— 找不到时回退到固定位置,再不行就报错退出。
if ! command -v "$BINDGEN" >/dev/null 2>&1; then
  if [[ -x "$HOME/.cargo/bin/wasm-bindgen" ]]; then
    BINDGEN="$HOME/.cargo/bin/wasm-bindgen"
  else
    echo "找不到 wasm-bindgen(请 cargo install wasm-bindgen-cli 或设 WASM_BINDGEN)" >&2
    exit 1
  fi
fi

"$BINDGEN" --target web --out-dir "$OUT" "${BINDGEN_FLAGS[@]}" "$WASM"

RAW_BYTES=$(wc -c < "$OUT/pal_vm_bg.wasm" | tr -d ' ')
echo "[build] wasm (bindgen): $RAW_BYTES 字节 → $OUT/pal_vm_bg.wasm ($PROFILE)"

if [[ "$PROFILE" == "release" ]] && command -v wasm-opt >/dev/null 2>&1; then
  TMP_OPT="$OUT/pal_vm_bg.opt.wasm"
  wasm-opt -Os --strip-debug --strip-producers --enable-bulk-memory \
    --enable-nontrapping-float-to-int --enable-sign-ext --enable-mutable-globals \
    "$OUT/pal_vm_bg.wasm" -o "$TMP_OPT"
  mv "$TMP_OPT" "$OUT/pal_vm_bg.wasm"
  OPT_BYTES=$(wc -c < "$OUT/pal_vm_bg.wasm" | tr -d ' ')
  echo "[build] wasm (wasm-opt): $OPT_BYTES 字节"
fi

if [[ "$PROFILE" == "release" ]] && command -v brotli >/dev/null 2>&1; then
  brotli -q 11 -f -o "$OUT/pal_vm_bg.wasm.br" "$OUT/pal_vm_bg.wasm"
  brotli -q 11 -f -o "$OUT/pal_vm.js.br" "$OUT/pal_vm.js"
  BR_BYTES=$(wc -c < "$OUT/pal_vm_bg.wasm.br" | tr -d ' ')
  echo "[build] wasm (brotli):   $BR_BYTES 字节 → $OUT/pal_vm_bg.wasm.br"
fi
