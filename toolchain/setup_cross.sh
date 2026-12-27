#!/bin/sh
# Install the pinned cross toolchain on the Linux arm64 runner: Zig 0.17.1 (verified against
# toolchain/zig.lock.tsv) and the Rust targets used by the cross-profile cases
# (stable 1.100.1 and the XSH-pinned nightly-2026-11-09, both with aarch64-apple-darwin).
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
zig_root=${RUNNER_TEMP:-/tmp}/zig
mkdir -p "$zig_root"
sh "$here/verify_zig.sh" aarch64-linux "$zig_root" >/dev/null
zig_dir=$(ls -d "$zig_root"/zig-aarch64-linux-* | head -1)
if [ -n "${GITHUB_PATH:-}" ]; then
    printf '%s\n' "$zig_dir" >> "$GITHUB_PATH"
fi
export PATH="$zig_dir:$PATH"
if [ -d "$HOME/.cargo/bin" ]; then
    export PATH="$HOME/.cargo/bin:$PATH"
fi
if ! command -v rustup >/dev/null 2>&1; then
    curl -fsSL https://sh.rustup.rs -o /tmp/rustup-init.sh
    sh /tmp/rustup-init.sh -y --no-modify-path --default-toolchain 1.100.1 --profile minimal
    export PATH="$HOME/.cargo/bin:$PATH"
    if [ -n "${GITHUB_PATH:-}" ]; then
        printf '%s\n' "$HOME/.cargo/bin" >> "$GITHUB_PATH"
    fi
fi
rustup toolchain install 1.100.1 --profile minimal
rustup target add aarch64-apple-darwin --toolchain 1.100.1
rustup toolchain install nightly-2026-11-09 --profile minimal --component rust-src
rustup target add aarch64-apple-darwin --toolchain nightly-2026-11-09
rustup default 1.100.1
printf 'cross toolchain ready: zig %s rustc %s\n' "$(zig version)" "$(rustc --version)"
