#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
out=${1:-"$here/out/xsh"}
cc=${CC:-cc}
archive="$here/xsh-src.tar.gz"
expected=43a97c37c7e0c49b2642a789bdf7c8f6d4c87e14df5ad869688a38279cc40fca
actual=$(python3 -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "$archive")
if [ "$actual" != "$expected" ]; then
    echo "xsh source archive hash mismatch: $actual" >&2
    exit 1
fi
if [ -n "${XSH_BUILD_WORK:-}" ]; then
    work="$XSH_BUILD_WORK"
    mkdir -p "$work"
    trap ':' EXIT
else
    work=$(mktemp -d "${TMPDIR:-/tmp}/xshbuild.XXXXXX")
    trap 'rm -rf "$work"' EXIT
fi
tar -xzf "$archive" -C "$work"
cd "$work"
channel=$(awk -F '"' '/channel/ { print $2; exit }' rust-toolchain.toml)
cargo_bin=${CARGO:-}
rustc_bin=${RUSTC:-}
if [ -z "$cargo_bin" ] || [ -z "$rustc_bin" ]; then
    if command -v rustup >/dev/null 2>&1; then
        cargo_bin=${cargo_bin:-$(rustup which --toolchain "$channel" cargo)}
        rustc_bin=${rustc_bin:-$(rustup which --toolchain "$channel" rustc)}
    fi
fi
cargo_bin=${cargo_bin:-cargo}
rustc_bin=${rustc_bin:-rustc}
RUSTC_WRAPPER= RUSTC="$rustc_bin" \
CARGO_TARGET_AARCH64_APPLE_DARWIN_LINKER="$cc" \
CC_aarch64_apple_darwin="$cc" \
    "$cargo_bin" build --release --locked --target aarch64-apple-darwin -p xsh --bin xsh
mkdir -p "$(dirname -- "$out")"
cp target/aarch64-apple-darwin/release/xsh "$out"
cp "$here/workload.xsh" "$(dirname -- "$out")/workload.xsh"
