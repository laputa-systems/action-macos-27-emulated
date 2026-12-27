#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
out=${1:-"$here/out/buildrust"}
cc=${CC:-cc}
rust_target=aarch64-apple-darwin
cargo_bin=${CARGO:-}
rustc_bin=${RUSTC:-}
if [ -z "$cargo_bin" ] || [ -z "$rustc_bin" ]; then
    if command -v rustup >/dev/null 2>&1; then
        toolchain=$(rustup toolchain list 2>/dev/null | awk '$1 ~ /^1\.100\.1-/ { print $1; exit }')
        if [ -n "$toolchain" ]; then
            cargo_bin=${cargo_bin:-$(rustup which --toolchain "$toolchain" cargo)}
            rustc_bin=${rustc_bin:-$(rustup which --toolchain "$toolchain" rustc)}
        fi
    fi
fi
cargo_bin=${cargo_bin:-cargo}
rustc_bin=${rustc_bin:-rustc}
cd "$here"
RUSTC_WRAPPER= RUSTC="$rustc_bin" \
CARGO_TARGET_AARCH64_APPLE_DARWIN_LINKER="$cc" \
CC_aarch64_apple_darwin="$cc" \
    "$cargo_bin" build --release --locked --offline --target "$rust_target" -p buildrust --bin buildrust
mkdir -p "$(dirname -- "$out")"
cp "target/$rust_target/release/buildrust" "$out"
