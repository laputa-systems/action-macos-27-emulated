#!/bin/sh
# Native macOS oracle runner for one frozen XSH suite case (F4-01).
#
# Usage: sh qualification/xsh/scripts/oracle_run.sh <case_id> <outdir> [work-root]
#
# Runs on the macOS oracle host from the repository root. The pinned source is
# extracted and built at a short canonical path (default /private/tmp/xsh-oracle/src):
# the upstream tests run with cwd inside the checkout, create unix sockets under
# relative `.work/tmp`, and compare generated files against the checkout root,
# so the checkout path must be short and canonical and cwd must equal it.
# TMPDIR defaults to a short directory under $HOME because APFS keeps a
# directory's setgid bit only when its group is one the user belongs to.
# Writes <outdir>/<case_id>.json (schema action-macos-27.xsh-suite-result.v1).
set -eu
case_id=${1:?usage: oracle_run.sh <case_id> <outdir> [work-root]}
outdir=${2:?usage: oracle_run.sh <case_id> <outdir> [work-root]}
root=${3:-/private/tmp/xsh-oracle}
tmp=${XSH_ORACLE_TMPDIR:-$HOME/xsh-ot}
repo=$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)
archive="$repo/campaign/cases/fixtures/buildxsh/xsh-src.tar.gz"
expected_sha=8786d24b3b0d3221812372c4093e9c28d6e6aa33ef24c9bb3b2a24b26ecea89a
src="$root/src"
mkdir -p "$root" "$outdir" "$tmp"
chmod 700 "$tmp" 2>/dev/null || true
actual_sha=$(shasum -a 256 "$archive" | awk '{print $1}')
if [ "$actual_sha" != "$expected_sha" ]; then
    echo "xsh source archive hash mismatch: $actual_sha" >&2
    exit 1
fi
if [ ! -f "$src/Cargo.toml" ]; then
    rm -rf "$src"
    mkdir -p "$src"
    tar -xzf "$archive" -C "$src"
fi
# The in-tree scratch must live in a group the user belongs to: macOS strips
# S_ISGID on chmod of a directory whose group is not in the user's groups, and
# an upstream xsht test creates an S_ISGID directory under the checkout's
# .work/tmp (same property as the TMPDIR requirement below).
mkdir -p "$src/.work/tmp"
chgrp "$(id -gn)" "$src/.work/tmp" 2>/dev/null || true
chmod g+s "$src/.work/tmp" 2>/dev/null || true
if [ ! -d "$src/.git" ]; then mkdir -p "$src/.git"; fi
toolchain=$(awk -F '"' '/channel/ { print $2; exit }' "$src/rust-toolchain.toml")
if command -v rustup >/dev/null 2>&1; then
    cargo_bin=$(rustup which --toolchain "$toolchain" cargo)
    rustc_bin=$(rustup which --toolchain "$toolchain" rustc)
else
    cargo_bin=${CARGO:-cargo}
    rustc_bin=${RUSTC:-rustc}
fi
artifacts="$root/artifacts.jsonl"
products="$src/target/verification"
if [ ! -s "$artifacts" ] || [ ! -x "$products/xsht" ] || [ ! -x "$products/xsh" ]; then
    cd "$src"
    export RUSTC_WRAPPER= MACOSX_DEPLOYMENT_TARGET=${MACOSX_DEPLOYMENT_TARGET:-27.0}
    export CARGO_TARGET_DIR="$src/target"
    RUSTC="$rustc_bin" "$cargo_bin" build --locked --profile verification -p xsh --bins
    RUSTC="$rustc_bin" "$cargo_bin" build --locked --profile verification -p xsht --bin xsht
    RUSTC="$rustc_bin" "$cargo_bin" test --no-run --locked --profile verification \
        -p xsh -p xsh-allocator -p xsh-archive -p xsh-fs -p xsh-fuzz -p xsh-net \
        -p graviola-cpu -p xsh-registry -p oxish-client -p xsh-root -p xshi -p xsht \
        --lib --bins --tests --message-format=json > "$artifacts"
fi
cd "$src"
export TMPDIR="$tmp"
exec python3 "$repo/qualification/xsh/scripts/run_suite.py" \
    --mode host \
    --source "$src" \
    --artifacts "$artifacts" \
    --xsht "$products/xsht" \
    --xsh "$products/xsh" \
    --manifests "$repo/qualification/xsh/manifests" \
    --out "$outdir" \
    --tmpdir "$tmp" \
    --only "$case_id"
