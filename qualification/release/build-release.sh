#!/bin/sh
# XSH release distribution build for aarch64-apple-darwin from a Linux arm64 host,
# matching laputa-systems/xsh@c7b60060 dev/dist.xsh native_dist + dev/targets.xsh
# policy, with the strict-symbol-closure Zig linker (toolchain/relink/strictcc).
#
# Usage: sh build-release.sh <xsh-source-dir> <relink-dir>
# Environment: Rust toolchain from the source's rust-toolchain.toml (nightly-2026-11-09),
# RUSTUP_HOME/CARGO_HOME/PATH must select it.
set -eu
src=${1:?usage: build-release.sh <xsh-source-dir> <relink-dir>}
relink=${2:?usage: build-release.sh <xsh-source-dir> <relink-dir>}
relink=$(CDPATH= cd -- "$relink" && pwd)
src=$(CDPATH= cd -- "$src" && pwd)
strictcc="$relink/strictcc"
test -x "$strictcc" || { echo "missing $strictcc" >&2; exit 2; }
cd "$src"

# dev/targets.xsh distribution_env for aarch64-apple-darwin, with the release workflow's
# inherited CFLAGS_aarch64_apple_darwin (-mcpu=apple-m1):
#   MACOSX_DEPLOYMENT_TARGET = DARWIN_DEPLOYMENT_TARGET default 27.0
#   CFLAGS_aarch64_apple_darwin = "-mcpu=apple-m1 -mcpu=apple-m1"
#   CARGO_TARGET_AARCH64_APPLE_DARWIN_RUSTFLAGS =
#     -Zlocation-detail=none -Zunstable-options -Cpanic=immediate-abort -C target-cpu=apple-m1
export MACOSX_DEPLOYMENT_TARGET=27.0
export CFLAGS_aarch64_apple_darwin='-mcpu=apple-m1 -mcpu=apple-m1'
export CARGO_TARGET_AARCH64_APPLE_DARWIN_RUSTFLAGS='-Zlocation-detail=none -Zunstable-options -Cpanic=immediate-abort -C target-cpu=apple-m1'
export CARGO_INCREMENTAL=0
export XSH_CODEGEN=llvm
export CARGO_TARGET_AARCH64_APPLE_DARWIN_LINKER="$strictcc"
export CC_aarch64_apple_darwin="$strictcc"

build_std='-Z build-std=std -Z build-std-features=optimize_for_size'
distribution_features='xsh/net xsh/ssh xsh/tools xsh/allocator-bun'
distribution_test_features='xsht/native-tests,xsht/allocator-bun'

echo "[dist-build] cargo build --locked --profile dist $build_std --target aarch64-apple-darwin -p xsh --no-default-features --features '$distribution_features' --bin xsh"
# shellcheck disable=SC2086
cargo build --locked --profile dist $build_std --target aarch64-apple-darwin \
    -p xsh --no-default-features --features "$distribution_features" --bin xsh

echo "[dist-test-tool-build] cargo build --locked --profile dist $build_std --target aarch64-apple-darwin -p xsht --no-default-features --features '$distribution_test_features' --bin xsht"
# shellcheck disable=SC2086
cargo build --locked --profile dist $build_std --target aarch64-apple-darwin \
    -p xsht --no-default-features --features "$distribution_test_features" --bin xsht

ln -sf xsh target/aarch64-apple-darwin/dist/xshi

echo "[dist-test-helper-build] cargo build --locked --profile dist $build_std --target aarch64-apple-darwin -p xsh --no-default-features --features '$distribution_features' --bin xsh-test-helper"
# shellcheck disable=SC2086
cargo build --locked --profile dist $build_std --target aarch64-apple-darwin \
    -p xsh --no-default-features --features "$distribution_features" --bin xsh-test-helper

for product in xsh xsht xshi; do
    description=$(file -bL "target/aarch64-apple-darwin/dist/$product")
    case "$description" in
        *Mach-O*arm64*) echo "[verify-format] $product: $description" ;;
        *) echo "[verify-format] $product: wrong executable format: $description" >&2; exit 1 ;;
    esac
done
