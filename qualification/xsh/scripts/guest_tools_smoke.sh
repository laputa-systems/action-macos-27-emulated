#!/bin/sh
# Diagnostic: run the staged Darwin guest tools (stage_guest_tools.sh) through
# runtime/loader/loader.py and print what the guest reports (F4-15). Runs only
# when candidate_run.sh is asked for it: XSH_SUITE_EXTRA_ARGS=diag:<...>.
#
# Usage: sh qualification/xsh/scripts/guest_tools_smoke.sh <runtime-root> <root> <repo>
set -eu
runtime_root=${1:?usage: guest_tools_smoke.sh <runtime-root> <root> <repo>}
root=${2:?}
repo=${3:?}
case_dir="$root/smoke"
rm -rf "$case_dir"
mkdir -p "$case_dir/bin" "$case_dir/lib" "$case_dir/.home" "$case_dir/.tmp"
zig_tmp=${RUNNER_TEMP:-/tmp}/zig
zig_bin=$(command -v zig || ls -d "$zig_tmp"/zig-aarch64-linux-*/zig 2>/dev/null | head -1)
test -n "$zig_bin" || { echo "smoke: no zig on PATH"; exit 2; }
"$zig_bin" cc -target aarch64-macos.27.0 -O1 -o "$case_dir/bin/guest_shell" "$repo/qualification/usr/guest_shell.c"
chmod 755 "$case_dir/bin/guest_shell"

# Minimal @loader_path rpath fixture: libprobe.dylib in the case dir, the
# executable in bin/ with rpath @loader_path/../lib.
cat > "$case_dir/probe_lib.c" <<'EOF'
int probe_answer(void) { return 42; }
EOF
cat > "$case_dir/probe_main.c" <<'EOF'
#include <stdio.h>
int probe_answer(void);
int main(void) { printf("probe=%d\n", probe_answer()); return 0; }
EOF
"$zig_bin" cc -target aarch64-macos.27.0 -O1 -dynamiclib -o "$case_dir/lib/libprobe.dylib" "$case_dir/probe_lib.c"
"$zig_bin" cc -target aarch64-macos.27.0 -O1 -o "$case_dir/bin/lp_probe" "$case_dir/probe_main.c" \
    -L"$case_dir/lib" -lprobe -Wl,-rpath,@loader_path/../lib
"$zig_bin" cc -target aarch64-macos.27.0 -O1 -o "$case_dir/bin/ep_probe" "$case_dir/probe_main.c" \
    -L"$case_dir/lib" -lprobe -Wl,-rpath,@executable_path/../lib

# Copy of the staged CPython with the rpath rewritten from @loader_path/../lib
# to @executable_path/.. and libpython placed one directory up.
if [ -d "$root/tools/python" ]; then
    rm -rf "$root/tools/python-ep"
    cp -R "$root/tools/python" "$root/tools/python-ep"
    cp "$root/tools/python/lib/libpython3.15.dylib" "$root/tools/python-ep/libpython3.15.dylib"
    python3 - "$root/tools/python-ep/bin/python3.15" <<'PY'
import sys
path = sys.argv[1]
data = bytearray(open(path, "rb").read())
old = b"@loader_path/../lib\x00"
new = b"@executable_path/..\x00\x00"
index = data.find(old)
if index < 0:
    raise SystemExit("rpath string not found in " + path)
data[index:index + len(old)] = new
open(path, "wb").write(data)
PY
    chmod 755 "$root/tools/python-ep/bin/python3.15"
fi

guest_tools="/Volumes/SystemRoot$root/tools"
script="export PATH=$guest_tools/bin:/usr/bin:/bin:/usr/sbin:/sbin:/usr/local/bin
echo '== which'
command -v python3 git cargo rustc pgrep || true
echo '== python3 --version'
python3 --version 2>&1; echo python_version_rc=\$?
echo '== python3 without compat'
env -u DYLD_INSERT_LIBRARIES -u DYLD_FORCE_FLAT_NAMESPACE $guest_tools/python/bin/python3.15 --version 2>&1; echo python_nocompat_rc=\$?
echo '== python3 with executable_path rpath'
$guest_tools/python-ep/bin/python3.15 --version 2>&1; echo python_ep_rc=\$?
echo '== rpath probes'
./bin/lp_probe 2>&1; echo lp_probe_rc=\$?
./bin/ep_probe 2>&1; echo ep_probe_rc=\$?
echo '== git --version'
git --version 2>&1; echo git_rc=\$?
echo '== cargo --version'
cargo --version 2>&1; echo cargo_version_rc=\$?
echo '== cargo metadata (xsh-src)'
cargo metadata --locked --format-version=1 --manifest-path /Volumes/SystemRoot/tmp/f4-01/xsh-src/Cargo.toml > \"\$PWD/.home/meta.json\" 2> \"\$PWD/.home/meta.err\"; echo cargo_metadata_rc=\$?
head -c 400 \"\$PWD/.home/meta.err\"; echo; wc -c \"\$PWD/.home/meta.json\"
echo '== ulimit'
/bin/sh -c 'ulimit -S -s 256; echo ulimit_rc=\$?; ulimit -S -s'
XSH=/Volumes/SystemRoot/tmp/f4-01/xsh-src/target/aarch64-apple-darwin/verification/xsh
if [ -x \"\$XSH\" ]; then
\"\$XSH\" --version 2>&1; echo xsh_version_rc=\$?
/bin/sh -c 'ulimit -S -s 256 || exit 99; exec \"\$@\"' small-stack \"\$XSH\" --version 2>&1; echo ulimit_xsh_rc=\$?
printf 'print 41+1\\n' > \"\$PWD/.home/stack.xsh\"
/bin/sh -c 'ulimit -S -s 256 || exit 99; exec \"\$@\"' small-stack \"\$XSH\" \"\$PWD/.home/stack.xsh\" 2>&1; echo ulimit_xsh_script_rc=\$?
# the frozen small-eval-stack script: 40 nested parens, cold XDG_CACHE_HOME
mkdir -p \"\$PWD/.home/cold-cache\"
XDG_CACHE_HOME=\"\$PWD/.home/cold-cache\" /bin/sh -c 'ulimit -S -s 256 || exit 99; exec \"\$@\"' small-stack \"\$XSH\" /Volumes/SystemRoot$case_dir/nested.xsh 2>&1; echo ulimit_nested_rc=\$?
else
echo 'ulimit_xsh skipped: xsh not visible'
fi
echo '== pgrep'
sleep 20 &
child=\$!
sleep 0.2
echo pgrep_child=\$child listed=[\$(pgrep -P \$\$ | tr '\n' ' ')]
kill \$child 2>/dev/null || true
echo '== end'"
python3 -c 'import sys; n = 40; opens = "".join("1 + (" for _ in range(n)); open(sys.argv[1], "w").write("let value = " + opens + "1 + 1" + ")" * n + "\nprint ${value}\n")' "$case_dir/nested.xsh"
cd "$case_dir"
python3 "$repo/runtime/loader/loader.py" --runtime-root "$runtime_root" --case-dir "$case_dir" \
    --timeout 180 --mode nonroot -- ./bin/guest_shell -c "$script"
echo "smoke loader rc=$?"
