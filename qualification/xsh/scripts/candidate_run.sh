#!/bin/sh
# Linux runner (candidate) execution for one frozen XSH suite case (F4-01).
#
# Usage: sh qualification/xsh/scripts/candidate_run.sh <case_id> <outdir> [products-out-dir]
#
# Runs on the Linux arm64 runner from the repository root, after the composite
# action installed the Darling runtime (MACOS27_RUNTIME_ROOT, default
# /opt/darling) and toolchain/setup_cross.sh installed the pinned toolchains.
# Stages the pinned XSH source at the short guest-visible root /tmp/f4-01/xsh-src
# (the guest reaches it as /Volumes/SystemRoot/tmp/f4-01/xsh-src), cross-builds
# the verification-profile products and test executables with toolchain/zigcc,
# and runs exactly the requested case inside the Darling guest through
# runtime/loader/loader.py. Writes <outdir>/<case_id>.json.
set -eu
case_id=${1:?usage: candidate_run.sh <case_id> <outdir> [products-out-dir]}
outdir=${2:?usage: candidate_run.sh <case_id> <outdir> [products-out-dir]}
repo=$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)
root=/tmp/f4-01
src="$root/xsh-src"
archive="$repo/campaign/cases/fixtures/buildxsh/xsh-src.tar.gz"
expected_sha=43a97c37c7e0c49b2642a789bdf7c8f6d4c87e14df5ad869688a38279cc40fca
runtime_root=${MACOS27_RUNTIME_ROOT:-${MACOS27_RUNTIME:-/opt/darling}}
loader="$repo/runtime/loader/loader.py"
mkdir -p "$root" "$outdir" "$root/runs"
actual_sha=$(sha256sum "$archive" | awk '{print $1}')
if [ "$actual_sha" != "$expected_sha" ]; then
    echo "xsh source archive hash mismatch: $actual_sha" >&2
    exit 1
fi
if [ ! -f "$src/Cargo.toml" ]; then
    rm -rf "$src"
    mkdir -p "$src"
    tar -xzf "$archive" -C "$src"
fi
mkdir -p "$src/.work/tmp" "$src/.git"
# Guest environment tools for the cases that need them; every other case
# keeps the plain guest environment. Integration/scripts.top stage the full
# tool set (cargo, python3, git, pgrep) before the build so the cargo metadata
# prefetch shares the build's registry; crate.xsh needs only the python tree
# for the guest shim's /usr/bin/python3 wrapper.
case "$case_id" in
    xsh.suite.rust.integration.v1|xsh.suite.scripts.top.v1)
        python3 "$repo/qualification/xsh/scripts/run_suite.py" --stage-guest-tools --source "$src" --repo-root "$repo"
        ;;
    xsh.suite.crate.xsh.v1)
        python3 "$repo/qualification/xsh/scripts/run_suite.py" --stage-guest-python --source "$src" --repo-root "$repo"
        ;;
esac
# Diagnostic only (XSH_SUITE_EXTRA_ARGS=diag:..., never set by the evaluator).
case "${XSH_SUITE_EXTRA_ARGS:-}" in
    diag:*)
        python3 "$repo/qualification/xsh/scripts/run_suite.py" --guest-tools-smoke --runtime-root "$runtime_root" --source "$src" --repo-root "$repo"
        exit $?
        ;;
esac
artifacts="$root/artifacts.jsonl"
products="$src/target/aarch64-apple-darwin/verification"
if [ ! -s "$artifacts" ] || [ ! -x "$products/xsht" ] || [ ! -x "$products/xsh" ]; then
    sh "$repo/qualification/xsh/scripts/build_host.sh" "$src" "$root"
fi
if [ "$case_id" = "build" ]; then
    echo "xsh verification products ready: $products"
    exit 0
fi
cd "$repo"
exec python3 qualification/xsh/scripts/run_suite.py \
    --mode guest \
    --source "$src" \
    --artifacts "$artifacts" \
    --xsht "$products/xsht" \
    --xsh "$products/xsh" \
    --products-dir "$products" \
    --manifests "$repo/qualification/xsh/manifests" \
    --out "$outdir" \
    --loader "$loader" \
    --runtime-root "$runtime_root" \
    --case-dir-root "$root/runs" \
    --guest-tools "$root/tools" \
    --only "$case_id"
