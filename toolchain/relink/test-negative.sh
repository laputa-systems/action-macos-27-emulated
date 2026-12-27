#!/bin/sh
# Positive and negative controls for the strict Darwin symbol closure.
# Requires zig 0.17.1 on PATH (or ZIG=<path>).
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
strictcc="$here/strictcc"
symbol=$(awk '/^[^#[:space:]]/ { print; exit }' "$here/symbols/Security.txt")
test -n "$symbol" || { echo "no allowlisted Security symbol" >&2; exit 2; }
unmangled=${symbol#_}

work=$(mktemp -d "${TMPDIR:-/tmp}/relink-test.XXXXXX")
trap 'rm -rf "$work"' EXIT

cat > "$work/allowlisted.c" <<EOF
extern void $unmangled(void);
int main(void) { $unmangled(); return 0; }
EOF
cat > "$work/missing.c" <<'EOF'
extern void strict_missing_probe(void);
int main(void) { strict_missing_probe(); return 0; }
EOF

echo "[relink] allowlisted symbol $symbol links with -undefined,error"
"$strictcc" -F "$here/stubs/System/Library/Frameworks" "$work/allowlisted.c" \
    -framework Security -o "$work/allowlisted" 2> "$work/allowlisted.err" || {
    cat "$work/allowlisted.err" >&2
    echo "FAIL: allowlisted symbol did not link" >&2
    exit 1
}
file "$work/allowlisted"

echo "[relink] non-allowlisted symbol fails to link"
if "$strictcc" -F "$here/stubs/System/Library/Frameworks" "$work/missing.c" \
    -framework Security -o "$work/missing" 2> "$work/missing.err"; then
    echo "FAIL: missing symbol linked" >&2
    exit 1
fi
grep -q "undefined symbol: _strict_missing_probe" "$work/missing.err" || {
    cat "$work/missing.err" >&2
    echo "FAIL: expected undefined symbol diagnostic" >&2
    exit 1
}
cat "$work/missing.err"

echo "[relink] removing $symbol from the stub makes the allowlisted program fail"
cp -R "$here/stubs" "$work/stubs"
python3 - "$work/stubs/System/Library/Frameworks/Security.framework/Security.tbd" "$symbol" <<'PY'
import pathlib, sys
path = pathlib.Path(sys.argv[1])
symbol = sys.argv[2]
text = path.read_text()
needle = f"{symbol}, "
if needle in text:
    text = text.replace(needle, "", 1)
elif f", {symbol}" in text:
    text = text.replace(f", {symbol}", "", 1)
elif symbol in text:
    text = text.replace(symbol, " ", 1)
else:
    raise SystemExit("symbol absent from stub")
path.write_text(text)
PY
if RELINK_STUBS="$work/stubs" "$strictcc" -F "$work/stubs/System/Library/Frameworks" \
    "$work/allowlisted.c" -framework Security -o "$work/allowlisted-removed" 2> "$work/removed.err"; then
    echo "FAIL: program linked after removing $symbol from the allowlist" >&2
    exit 1
fi
grep -q "undefined symbol: $symbol" "$work/removed.err" || {
    cat "$work/removed.err" >&2
    echo "FAIL: expected undefined symbol diagnostic after allowlist removal" >&2
    exit 1
}
cat "$work/removed.err"

echo "[relink] permissive -Wl,-undefined,dynamic_lookup is refused"
if "$strictcc" "$work/allowlisted.c" -Wl,-undefined,dynamic_lookup -framework Security \
    -o "$work/permissive" 2> "$work/permissive.err"; then
    echo "FAIL: strictcc accepted dynamic_lookup" >&2
    exit 1
fi
grep -q "refusing permissive undefined-symbol option" "$work/permissive.err" || {
    cat "$work/permissive.err" >&2
    echo "FAIL: expected refusal diagnostic" >&2
    exit 1
}
cat "$work/permissive.err"

echo "[relink] all controls passed"
