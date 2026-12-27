#!/bin/sh
# Fetch the pinned upstream Rust cargo for aarch64-apple-darwin (1.100.1, the
# toolchain in usr's tools/usr-hook/rust-toolchain.toml) for usr.suite.hook_notices.v1.
# Provenance: https://static.rust-lang.org/dist/channel-rust-1.100.1.toml,
# [pkg.cargo.target.aarch64-apple-darwin] xz_hash and binary sha256.
# Usage: sh qualification/usr/fetch-darwin-cargo.sh <out-dir>
set -eu
out=${1:?usage: fetch-darwin-cargo.sh <out-dir>}
url=https://static.rust-lang.org/dist/2026-11-27/cargo-1.100.1-aarch64-apple-darwin.tar.xz
xz_hash=cac3f5071773bce283547d7077c6503762d416f30eaf6cfdb0fca7664bd1887f
binary_sha=432da83b271c72c79fcb29a09d71a29f1fc6e7ccb09253545b7b0e1175908808
mkdir -p "$out"
if [ -f "$out/cargo" ] && [ "$(sha256sum "$out/cargo" | awk '{print $1}')" = "$binary_sha" ]; then
    echo "cargo already present: $out/cargo"
    exit 0
fi
tmp=$(mktemp -d "${TMPDIR:-/tmp}/cargo-darwin.XXXXXX")
trap 'rm -rf "$tmp"' 0
curl -fsSL --max-time 180 -o "$tmp/cargo.tar.xz" "$url"
actual=$(sha256sum "$tmp/cargo.tar.xz" | awk '{print $1}')
[ "$actual" = "$xz_hash" ] || { echo "cargo tarball sha256 mismatch: $actual" >&2; exit 1; }
tar -xJf "$tmp/cargo.tar.xz" -C "$tmp" cargo-1.100.1-aarch64-apple-darwin/cargo/bin/cargo
cp "$tmp/cargo-1.100.1-aarch64-apple-darwin/cargo/bin/cargo" "$out/cargo"
chmod 755 "$out/cargo"
actual=$(sha256sum "$out/cargo" | awk '{print $1}')
[ "$actual" = "$binary_sha" ] || { echo "cargo binary sha256 mismatch: $actual" >&2; exit 1; }
echo "staged pinned Darwin cargo: $out/cargo"
