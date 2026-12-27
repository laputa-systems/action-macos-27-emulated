#!/bin/sh
# Download the pinned Zig tarball for an architecture, verify its SHA-256 against
# toolchain/zig.lock.tsv, and extract it into the target directory.
# Usage: sh toolchain/verify_zig.sh <arch> <dest-dir>
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
arch=${1:?usage: verify_zig.sh aarch64-linux|aarch64-macos <dest-dir>}
dest=${2:?usage: verify_zig.sh aarch64-linux|aarch64-macos <dest-dir>}
row=$(awk -F '\t' -v a="$arch" 'NR > 1 && $1 == a { print; exit }' "$here/zig.lock.tsv")
[ -n "$row" ] || { echo "no zig.lock.tsv row for $arch" >&2; exit 2; }
version=$(printf '%s' "$row" | cut -f2)
url=$(printf '%s' "$row" | cut -f4)
expected=$(printf '%s' "$row" | cut -f5)
size=$(printf '%s' "$row" | cut -f6)
mkdir -p "$dest"
tmp="$dest/zig-$arch-$version.tar.xz.tmp"
curl -fsSL --retry 3 -o "$tmp" "$url"
actual_size=$(wc -c < "$tmp" | tr -d ' ')
actual=$(shasum -a 256 "$tmp" | cut -d ' ' -f1)
if [ "$actual" != "$expected" ] || [ "$actual_size" != "$size" ]; then
    echo "zig $version $arch provenance mismatch: size=$actual_size sha256=$actual" >&2
    exit 1
fi
tar -xJf "$tmp" -C "$dest"
rm -f "$tmp"
echo "verified zig $version $arch sha256=$actual size=$actual_size -> $dest/zig-$arch-$version"
