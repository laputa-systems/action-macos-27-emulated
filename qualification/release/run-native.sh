#!/bin/sh
# Execute the exact Linux-produced release artifact on the native Mac oracle host.
# Usage: sh run-native.sh <artifact-xsh> <workload.xsh> <workdir>
# Runs in a fresh temp dir under <workdir>, leaving stdout/stderr and hashes for evidence.
set -eu
artifact=${1:?usage: run-native.sh <artifact-xsh> <workload.xsh> <workdir>}
workload=${2:?usage: run-native.sh <artifact-xsh> <workload.xsh> <workdir>}
workdir=${3:?usage: run-native.sh <artifact-xsh> <workload.xsh> <workdir>}
uname -sm
test -f "$artifact"
file -b "$artifact"
shasum -a 256 "$artifact"
"$artifact" --version
rm -rf "$workdir"
mkdir -p "$workdir/out"
workdir=$(CDPATH= cd -- "$workdir" && pwd)
cp "$artifact" "$workdir/out/xsh"
cp "$workload" "$workdir/out/workload.xsh"
chmod 755 "$workdir/out/xsh"
shasum -a 256 "$workdir/out/workload.xsh"
cd "$workdir/out"
set +e
./xsh ./workload.xsh > "$workdir/workload.stdout" 2> "$workdir/workload.stderr"
rc=$?
set -e
echo "workload_rc=$rc"
shasum -a 256 "$workdir/workload.stdout" "$workdir/workload.stderr"
cat "$workdir/workload.stdout"
./xsh --startup > "$workdir/startup.stdout" 2> "$workdir/startup.stderr"
echo "startup_rc=$?"
shasum -a 256 "$workdir/startup.stdout" "$workdir/startup.stderr"
ln -sf xsh xshi
./xshi --no-config -c "echo ok" > "$workdir/xshi.stdout" 2> "$workdir/xshi.stderr"
echo "xshi_rc=$?"
cat "$workdir/xshi.stdout"
shasum -a 256 "$workdir/xshi.stdout" "$workdir/xshi.stderr"
