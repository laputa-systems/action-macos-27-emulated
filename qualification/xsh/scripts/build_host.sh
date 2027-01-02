#!/bin/sh
# Cross-build the XSH verification-profile products and test executables for
# aarch64-apple-darwin on a Linux arm64 host, and write Cargo's
# --message-format=json compiler-artifact stream for run_suite.py.
#
# Usage: sh qualification/xsh/scripts/build_host.sh <xsh-source-dir> <out-dir> [zigcc]
#
# <xsh-source-dir> is an extracted campaign/cases/fixtures/buildxsh/xsh-src.tar.gz
# at the pin (laputa-systems/xsh@c7b60060). The source and target directories
# must live under the short guest-visible root /tmp/f4-01/xsh-src so that the
# absolute paths Cargo bakes into the test executables (CARGO_MANIFEST_DIR and
# CARGO_BIN_EXE_*) resolve in the Darling guest, whose /tmp is the prefix's
# private tmp and whose /Volumes/SystemRoot maps the host root. Pass
# --guest-source-root with another value to run_suite.py if you stage elsewhere.
#
# Produces:
#   <out-dir>/artifacts.jsonl            Cargo compiler-artifact messages
#   <source>/target/aarch64-apple-darwin/verification/{xsh,xsht,xsh-test-helper}
set -eu
src=${1:?usage: build_host.sh <xsh-source-dir> <out-dir> [zigcc]}
out=${2:?usage: build_host.sh <xsh-source-dir> <out-dir> [zigcc]}
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
repo=$(CDPATH= cd -- "$here/../../.." && pwd)
zigcc=${3:-${ZIGCC:-"$repo/toolchain/zigcc"}}
test -x "$zigcc" || { echo "missing zigcc wrapper: $zigcc" >&2; exit 2; }
toolchain=$(awk -F '"' '/channel/ { print $2; exit }' "$src/rust-toolchain.toml")
test -n "$toolchain" || { echo "no rust-toolchain.toml channel in $src" >&2; exit 2; }
if command -v rustup >/dev/null 2>&1; then
    cargo_bin=$(rustup which --toolchain "$toolchain" cargo)
    rustc_bin=$(rustup which --toolchain "$toolchain" rustc)
else
    cargo_bin=${CARGO:-cargo}
    rustc_bin=${RUSTC:-rustc}
fi
test -n "${CARGO_HOME:-}" || export CARGO_HOME="$HOME/.cargo"
test -n "${RUSTUP_HOME:-}" || export RUSTUP_HOME="$HOME/.rustup"
export RUSTC_WRAPPER=
export MACOSX_DEPLOYMENT_TARGET=${MACOSX_DEPLOYMENT_TARGET:-27.0}
export CARGO_TARGET_AARCH64_APPLE_DARWIN_LINKER="$zigcc"
export CC_aarch64_apple_darwin="$zigcc"
export AR_aarch64_apple_darwin=${AR_aarch64_apple_darwin:-/usr/bin/ar}
export CARGO_TARGET_DIR="$src/target"
mkdir -p "$out"
cd "$src"
RUSTC="$rustc_bin" "$cargo_bin" build --locked --profile verification --target aarch64-apple-darwin -p xsh --bins
RUSTC="$rustc_bin" "$cargo_bin" build --locked --profile verification --target aarch64-apple-darwin -p xsht --bin xsht
RUSTC="$rustc_bin" "$cargo_bin" test --no-run --locked --profile verification --target aarch64-apple-darwin \
    -p xsh -p xsh-allocator -p xsh-archive -p xsh-fs -p xsh-fuzz -p xsh-net \
    -p graviola-cpu -p xsh-registry -p oxish-client -p xsh-root -p xshi -p xsht \
    --lib --bins --tests --message-format=json > "$out/artifacts.jsonl"
echo "built products and test executables from $src"
