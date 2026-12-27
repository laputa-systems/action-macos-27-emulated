#!/bin/sh
# Stage the pinned upstream Rust 1.100.1 toolchain for host aarch64-apple-darwin
# (the toolchain in usr's tools/usr-hook/rust-toolchain.toml, installed via the
# rustup distribution as a cross-host toolchain) for usr.suite.hook_notices.v1,
# which runs `cargo tree` / `cargo metadata` inside the Darling guest.
# Usage: sh qualification/usr/fetch-darwin-cargo.sh <out-dir>
set -eu
out=${1:?usage: fetch-darwin-cargo.sh <out-dir>}
toolchain=1.100.1-aarch64-apple-darwin
rustup toolchain install "$toolchain" --profile minimal --no-self-update --force-non-host >/dev/null
dir="${RUSTUP_HOME:-$HOME/.rustup}/toolchains/$toolchain"
test -x "$dir/bin/cargo" || { echo "missing $dir/bin/cargo" >&2; exit 1; }
test -x "$dir/bin/rustc" || { echo "missing $dir/bin/rustc" >&2; exit 1; }
mkdir -p "$out"
ln -sfn "$dir/bin/cargo" "$out/cargo"
ln -sfn "$dir/bin/rustc" "$out/rustc"
echo "staged pinned Darwin toolchain: $dir"
