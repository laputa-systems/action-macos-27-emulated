#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
out=${1:-"$here/out/hello_build"}
cc=${CC:-clang}
target=${TARGET:-arm64-apple-macos27.0}
sdk=${SDKROOT:-}
mkdir -p "$(dirname -- "$out")"
if [ -n "$sdk" ]; then
    "$cc" -target "$target" -isysroot "$sdk" -O2 -o "$out" "$here/main.c" "$here/util.c"
else
    "$cc" -target "$target" -O2 -o "$out" "$here/main.c" "$here/util.c"
fi
