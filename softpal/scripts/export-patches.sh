#!/usr/bin/env bash
# 从当前（改过的）submodule 重新导出补丁。维护者用：改完引擎后跑它刷新 patches/。
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SUB="$HERE/../upstream/softpal-rs"
OUT="$HERE/../patches/softpal-rs"

mkdir -p "$OUT"
rm -f "$OUT"/*.patch

# 新增文件要先登记，否则不会出现在 diff 里
git -C "$SUB" add -N $(git -C "$SUB" ls-files --others --exclude-standard | tr '\n' ' ') 2>/dev/null || true

emit() {
  local name="$1"; shift
  local paths=("$@")
  git -C "$SUB" diff --binary --no-color -- "${paths[@]}" > "$OUT/$name"
  printf '%-30s %s 行\n' "$name" "$(wc -l < "$OUT/$name" | tr -d ' ')"
}

emit 0001-host-vfs.patch \
  Cargo.toml Cargo.lock crates/pal-vm/Cargo.toml \
  crates/pal-asset/src/decrypt.rs crates/pal-asset/src/resource.rs \
  crates/pal-vm/src/lib.rs crates/pal-vm/src/assets.rs crates/pal-vm/src/host_fs.rs

emit 0002-image-video.patch \
  crates/pal-vm/src/image.rs crates/pal-vm/src/msprite.rs \
  crates/pal-vm/src/msprite/mpeg.rs crates/pal-vm/src/alloc_guard.rs \
  crates/pal-vm/src/avfd_export.rs crates/pal-vm/src/pgd_export_rgba.rs \
  crates/pal-vm/src/pgd_jpegify.rs

emit 0003-runtime-extcalls.patch \
  crates/pal-vm/src/runtime.rs crates/pal-vm/src/engine.rs \
  crates/pal-vm/src/scene.rs crates/pal-vm/src/text_tunnel.rs \
  crates/pal-vm/src/uif_substitution.rs \
  crates/pal-vm/src/runtime/bgv.rs crates/pal-vm/src/runtime/buttons.rs \
  crates/pal-vm/src/runtime/favoice.rs \
  crates/pal-vm/src/runtime/history_navigation.rs \
  crates/pal-vm/src/runtime/history_query.rs \
  crates/pal-vm/src/runtime/input_control.rs \
  crates/pal-vm/src/runtime/movies.rs \
  crates/pal-vm/src/runtime/registered_images.rs \
  crates/pal-vm/src/runtime/select.rs crates/pal-vm/src/runtime/tips.rs

emit 0004-font-render.patch \
  crates/pal-vm/src/font.rs crates/pal-vm/src/font/raster.rs \
  crates/pal-vm/src/renderer/mod.rs crates/pal-vm/src/renderer/raster_tests.rs \
  crates/pal-vm/src/runtime/font_resource.rs

emit 0005-wasm-entry.patch \
  crates/pal-vm/src/wasm_entry.rs \
  crates/pal-vm/tests/operand_fixture.rs \
  crates/pal-vm/tests/runtime_fixture.rs \
  crates/pal-vm/tests/save_semantics_fixture.rs \
  crates/pal-script/examples/dump_ext.rs crates/pal-script/examples/dump_region.rs

echo "已写入 $OUT"
