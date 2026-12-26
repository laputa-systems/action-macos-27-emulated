#!/bin/sh
# Build the Darwin 27 compatibility dylib on the macOS oracle host.
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
src="$here/src"
bin="$here/bin"
cc=${CC:-clang}
target=${TARGET:-arm64-apple-macos27.0}
mkdir -p "$bin"
out="$bin/libdarwin27compat.dylib"
tmp="$out.tmp"
"$cc" -target "$target" -O2 -Wall -Wextra -dynamiclib -o "$tmp" \
    "$src/identity.c" "$src/termios.c" "$src/pagesize.c"
mv "$tmp" "$out"
(cd "$bin" && shasum -a 256 libdarwin27compat.dylib > ../binary.sha256)
cat "$here/binary.sha256"
