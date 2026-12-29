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
mkdir -p "$case_dir/bin" "$case_dir/.home" "$case_dir/.tmp"
zig_tmp=${RUNNER_TEMP:-/tmp}/zig
zig_bin=$(command -v zig || ls -d "$zig_tmp"/zig-aarch64-linux-*/zig 2>/dev/null | head -1)
test -n "$zig_bin" || { echo "smoke: no zig on PATH"; exit 2; }
"$zig_bin" cc -target aarch64-macos.27.0 -O1 -o "$case_dir/bin/guest_shell" "$repo/qualification/usr/guest_shell.c"
chmod 755 "$case_dir/bin/guest_shell"
guest_bin="/Volumes/SystemRoot$root/tools/bin"
script="export PATH=$guest_bin:/usr/bin:/bin:/usr/sbin:/sbin:/usr/local/bin
echo == which
command -v python3 git cargo rustc pgrep || true
echo == python3 --version
python3 --version; echo python_version_rc=\$?
echo == python3 print
python3 -c 'print(1+1)'; echo python_print_rc=\$?
echo == python3 setsid
M=\$PWD/.home/marks; mkdir -p \"\$M\"
python3 -c 'import os,sys; os.setsid(); open(sys.argv[1],\"w\").close(); os.execlp(\"sleep\",\"sleep\",\"0.3\")' \"\$M/detached\"; echo python_setsid_rc=\$?
ls -la \"\$M\"
echo == git --version
git --version; echo git_rc=\$?
echo == cargo --version
cargo --version; echo cargo_version_rc=\$?
echo == cargo metadata (xsh-src)
cargo metadata --format-version=1 --manifest-path /tmp/f4-01/xsh-src/Cargo.toml > \"\$PWD/.home/meta.json\" 2> \"\$PWD/.home/meta.err\"; echo cargo_metadata_rc=\$?
head -c 400 \"\$PWD/.home/meta.err\"; echo; wc -c \"\$PWD/.home/meta.json\"
echo == ulimit
/bin/sh -c 'ulimit -S -s 256; echo ulimit_rc=$?; ulimit -S -s'
/bin/sh -c 'ulimit -S -s 256 || exit 99; exec "$@"' small-stack /Volumes/SystemRoot/tmp/f4-01/xsh-src/target/aarch64-apple-darwin/verification/xsh --version; echo ulimit_xsh_rc=$?
echo == pgrep
sleep 20 &
child=\$!
echo pgrep_child=\$child listed=\$(pgrep -P \$\$ | tr '\n' ' ')
kill \$child 2>/dev/null || true
echo == end"
cd "$case_dir"
python3 "$repo/runtime/loader/loader.py" --runtime-root "$runtime_root" --case-dir "$case_dir" \
    --timeout 180 --mode nonroot -- ./bin/guest_shell -c "$script"
echo "smoke loader rc=$?"
