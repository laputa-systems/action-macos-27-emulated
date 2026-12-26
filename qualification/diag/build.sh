#!/bin/sh
# Build the hosted-runner fd diagnostic probe on the macOS oracle host.
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cc=${CC:-clang}
target=${TARGET:-arm64-apple-macos27.0}
out="$here/mactty_probe"
tmp="$out.tmp"
"$cc" -target "$target" -O2 -Wall -Wextra -o "$tmp" "$here/mactty_probe.c"
mv "$tmp" "$out"
