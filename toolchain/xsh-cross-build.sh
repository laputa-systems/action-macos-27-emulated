#!/bin/sh
# Cross-build the pinned XSH release binary for aarch64-apple-darwin on a Linux arm64 host.
# Usage: sh toolchain/xsh-cross-build.sh <xsh-source-dir> <out-binary>
# Requires: toolchain/zigcc on ZIG (pinned Zig 0.17.1), rustup with the source's pinned
# nightly toolchain plus target aarch64-apple-darwin, and network access to the
# source's cargo registry mirror. The source tree must be a clean checkout of the pinned
# workload-xsh reference (campaign/references.tsv).
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
src=${1:?usage: xsh-cross-build.sh <xsh-source-dir> <out-binary>}
out=${2:?usage: xsh-cross-build.sh <xsh-source-dir> <out-binary>}
zigcc="$here/zigcc"
test -x "$zigcc" || { echo "missing $zigcc" >&2; exit 2; }
toolchain=$(awk -F '"' '/channel/ { print $2; exit }' "$src/rust-toolchain.toml")
test -n "$toolchain" || { echo "no rust-toolchain.toml channel in $src" >&2; exit 2; }
if command -v rustup >/dev/null 2>&1; then
    rustup toolchain install "$toolchain" --profile minimal --component rust-src
    rustup target add aarch64-apple-darwin --toolchain "$toolchain"
    cargo_bin=$(rustup which --toolchain "$toolchain" cargo)
    rustc_bin=$(rustup which --toolchain "$toolchain" rustc)
else
    echo "rustup is required to select the pinned nightly toolchain $toolchain" >&2
    exit 2
fi
cd "$src"
RUSTC_WRAPPER= RUSTC="$rustc_bin" \
CARGO_TARGET_AARCH64_APPLE_DARWIN_LINKER="$zigcc" \
CC_aarch64_apple_darwin="$zigcc" \
    "$cargo_bin" build --release --locked --target aarch64-apple-darwin -p xsh --bin xsh
built="$src/target/aarch64-apple-darwin/release/xsh"
test -f "$built" || { echo "xsh binary not produced at $built" >&2; exit 1; }
mkdir -p "$(dirname -- "$out")"
cp "$built" "$out"
echo "cross-built $out"
