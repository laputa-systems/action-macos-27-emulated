#!/usr/bin/env python3
"""Run the frozen XSH suite cases on the host (oracle) or through the Darling
guest loader, recording a per-test-ID result map for every case."""

from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cases  # noqa: E402

RESULT_SCHEMA = "action-macos-27.xsh-suite-result.v1"
UPSTREAM_TEST_ENV = {"XSH_CODEGEN": "llvm", "XSH_DEV_LINKER": "system"}
GUEST_TRUST_BUNDLE = "/etc/ssl/cert.pem"
LIBTEST_LINE = re.compile(r"^test (.+?) \.\.\. (ok|FAILED|ignored.*)$")
XSHT_LINE = re.compile(r"^(.+) \.\.\. (ok|FAILED|TIMEOUT|CANCELLED|skipped.*?) (?:\d+(?:\.\d+)?(?:ms|s|m\d+s|h\d+m))\s*$")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def canonical_ids_digest(test_ids):
    blob = ("\n".join(test_ids) + "\n").encode("utf-8") if test_ids else b""
    return sha256_bytes(blob)


def load_artifacts(path):
    artifacts = {}
    with open(path, "r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            if msg.get("reason") != "compiler-artifact":
                continue
            target = msg.get("target") or {}
            executable = msg.get("executable")
            if not executable:
                continue
            kinds = target.get("kind") or []
            if "lib" in kinds:
                kind = "lib"
            elif "bin" in kinds:
                kind = "bin"
            elif "test" in kinds:
                kind = "test"
            elif kinds:
                kind = kinds[0]
            else:
                kind = "other"
            tail = msg.get("package_id", "").rsplit("#", 1)[-1]
            package = None
            manifest_path = msg.get("manifest_path", "")
            try:
                with open(manifest_path, "r", encoding="utf-8") as manifest_handle:
                    for mline in manifest_handle:
                        stripped = mline.strip()
                        if stripped.startswith("name =") or stripped.startswith("name="):
                            package = stripped.split("=", 1)[1].strip().strip('"')
                            break
            except OSError:
                package = None
            package = package or tail.split("@", 1)[0]
            key = package if kind == "lib" else target.get("name")
            package_dir = os.path.dirname(manifest_path)
            artifacts[(package, kind, key)] = {"executable": executable, "package_dir": package_dir}
    return artifacts


def parse_libtest(text, key):
    per_test = {}
    for line in text.splitlines():
        m = LIBTEST_LINE.match(line)
        if not m:
            continue
        name, status = m.group(1), m.group(2)
        if name.endswith(" - should panic"):
            name = name[: -len(" - should panic")]
        if status == "ok":
            mapped = "passed"
        elif status == "FAILED":
            mapped = "failed"
        else:
            mapped = "skipped"
        per_test[f"{key}::{name}"] = mapped
    return per_test


def parse_xsht_stdout(text):
    per_test = {}
    for line in text.splitlines():
        m = XSHT_LINE.match(line)
        if not m:
            continue
        test_id, status = m.group(1), m.group(2)
        if status == "ok":
            mapped = "passed"
        elif status == "FAILED":
            mapped = "failed"
        elif status == "TIMEOUT":
            mapped = "timed_out"
        elif status == "CANCELLED":
            mapped = "cancelled"
        else:
            mapped = "skipped"
        per_test[test_id] = mapped
    return per_test


def parse_events_file(path):
    per_test = {}
    skipped_reasons = {}
    summary = None
    if not os.path.isfile(path):
        return None, {}, None
    outcome_map = {
        "passed": "passed",
        "failed": "failed",
        "skipped": "skipped",
        "timed_out": "timed_out",
        "cancelled": "cancelled",
        "not_executed": "not_executed",
    }
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            kind = event.get("event")
            if kind == "case_finished":
                case_id = event.get("case_id")
                outcome = outcome_map.get(event.get("outcome"), event.get("outcome"))
                per_test[case_id] = outcome
                reason = event.get("reason")
                if outcome == "skipped" and isinstance(reason, dict):
                    skipped_reasons[case_id] = str(reason.get("detail") or reason.get("kind") or "")
            elif kind == "run_finished":
                summary = event
    if not per_test:
        return None, {}, summary
    return per_test, skipped_reasons, summary


def read_manifest(path):
    with open(path, "r", encoding="utf-8") as handle:
        doc = json.load(handle)
    return doc, sha256_file(path)


GUEST_SOURCE_ROOT = "/tmp/f4-01/xsh-src"
GUEST_VISIBLE_HOST_ROOT = "/Volumes/SystemRoot"
GUEST_TOOLS_ROOT = "/tmp/f4-01/tools"
GUEST_DEFAULT_PATH = "/usr/bin:/bin:/usr/sbin:/sbin:/usr/local/bin"
# Cases whose guest run needs the staged Darwin tools (run_suite.py --stage-guest-tools):
# integration runs `cargo metadata` (libc_hygiene) and `python3` (signal_storm);
# scripts.top runs `git --version` (checker-modules) and `pgrep -P`
# (process-failure-ownership). Only these cases get the full tool set.
GUEST_TOOLS_CASES = ("xsh.suite.rust.integration.v1", "xsh.suite.scripts.top.v1")
# Cases whose guest run needs the pinned Darwin Git distribution under
# <tools>/git: scripts.stdlib runs it through the PATH wrapper below, and
# xshi_parity reaches it through the guest /usr/bin/git the guest shim installs
# (the PTY parity harness starts shells with PATH=/usr/bin:/bin:/usr/sbin:/sbin).
GUEST_GIT_CASES = ("xsh.suite.rust.xshi_parity.v1", "xsh.suite.scripts.stdlib.v1")
# crate.xsh's runtime::process test spawns the absolute /usr/bin/python3, which
# the guest image does not ship; the guest shim installs a wrapper over the
# pinned Darwin CPython tree when it is staged under <tools>/python (F4-46).
GUEST_PYTHON_CASES = ("xsh.suite.crate.xsh.v1",)
# stdlib's fs_durability.xsh compiles a Darwin interposer dylib with the guest
# `cc`; the guest image ships only Darwin's xcrun shims (no CLT or compiler),
# so the runner stages a cc wrapper over its pinned Zig cross-compiler.
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
GUEST_CC_SCRIPT = """#!/bin/sh
# Guest cc staged by run_suite.py for xsh.suite.scripts.stdlib.v1: forwards to
# the runner's pinned Zig cross-compiler (aarch64-macos.27.0). The arguments
# name guest paths; the host compiler needs their host paths.
set -eu
prefix=${DARLING_PREFIX:-}
if [ -z "$prefix" ]; then
    echo "cc: DARLING_PREFIX is not set" >&2
    exit 2
fi
zig=@ZIG@
stubs=@STUBS@
cache="$prefix/private/tmp/zig-cache"
mkdir -p "$cache"
export HOME="$cache"
export TMPDIR="$prefix/private/tmp"
export ZIG_GLOBAL_CACHE_DIR="$cache"
export ZIG_LOCAL_CACHE_DIR="$cache"
i=0
mapped=
newline='
'
for arg in "$@"; do
    case $arg in
        /Volumes/SystemRoot/*) arg=${arg#/Volumes/SystemRoot} ;;
        /tmp/*) arg="$prefix/private/tmp/${arg#/tmp/}" ;;
        /private/tmp/*) arg="$prefix/private/tmp/${arg#/private/tmp/}" ;;
        /*) arg="$prefix$arg" ;;
    esac
    if [ "$i" -eq 0 ]; then
        mapped=$arg
    else
        mapped="$mapped$newline$arg"
    fi
    i=$((i + 1))
done
set -f
old_ifs=$IFS
IFS=$newline
# The newline-joined arguments split back into $@ without glob expansion.
# shellcheck disable=SC2086
set -- $mapped
IFS=$old_ifs
exec "$zig" cc -target aarch64-macos.27.0 \\
    -F "$stubs/System/Library/Frameworks" -L "$stubs/usr/lib" \\
    -Wl,-undefined,dynamic_lookup "$@"
"""
PRODUCTS = ["xsh", "xsht", "xsh-test-helper"]


def stage_binary(case_dir, key, source_path):
    bin_dir = os.path.join(case_dir, "bin")
    os.makedirs(bin_dir, exist_ok=True)
    dest = os.path.join(bin_dir, key)
    shutil.copyfile(source_path, dest)
    os.chmod(dest, 0o755)
    return dest


def host_path_env():
    path = os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin")
    if shutil.which("cargo"):
        return path
    home = os.environ.get("HOME", "")
    for candidate in sorted(glob.glob(os.path.join(home, ".rustup", "toolchains", "*", "bin"))):
        if os.path.isfile(os.path.join(candidate, "cargo")):
            return candidate + os.pathsep + path
    return path


def guest_visible(path):
    return GUEST_VISIBLE_HOST_ROOT + os.path.abspath(path)


def suite_environment(case_id, args):
    env = list(UPSTREAM_TEST_ENV.items())
    if args.mode != "guest":
        return env
    env.append(("SSL_CERT_FILE", GUEST_TRUST_BUNDLE))
    tools = os.path.abspath(args.guest_tools)
    if case_id in GUEST_TOOLS_CASES:
        bin_dir = os.path.join(tools, "bin")
        if not os.path.isdir(bin_dir):
            raise SystemExit("guest tools not staged: missing {} (run run_suite.py --stage-guest-tools)".format(bin_dir))
        bin_dirs = [bin_dir]
    elif case_id in GUEST_PYTHON_CASES:
        stage_guest_python(tools)
        return env
    elif case_id in GUEST_GIT_CASES:
        git_dir = stage_guest_git(tools)
        if case_id != "xsh.suite.scripts.stdlib.v1":
            return env
        bin_dirs = [stage_guest_cc(tools, REPO_ROOT, getattr(args, "zig", "") or None), git_dir]
    else:
        return env
    env.append(("PATH", ":".join(guest_visible(dist) for dist in bin_dirs) + ":" + GUEST_DEFAULT_PATH))
    return env


def macho_arm64(path):
    try:
        with open(path, "rb") as handle:
            header = handle.read(8)
    except OSError:
        return False
    return header[:4] == b"\xcf\xfa\xed\xfe" and int.from_bytes(header[4:8], "little") == 0x0100000C


def build_guest_shim(work_root, zig=None):
    out = os.path.join(work_root, "f401_shim")
    source = os.path.join(os.path.dirname(os.path.abspath(__file__)), "guest_shim.c")
    if os.path.isfile(out) and os.path.getmtime(out) >= os.path.getmtime(source):
        return out
    os.makedirs(work_root, exist_ok=True)
    zig_bin = zig or shutil.which("zig") or "zig"
    command = [zig_bin, "cc", "-target", "aarch64-macos.27.0", "-o", out, source]
    proc = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300)
    if proc.returncode != 0 or not os.path.isfile(out) or not macho_arm64(out):
        raise RuntimeError("guest shim build failed: rc={} stderr={}".format(proc.returncode, proc.stderr.decode("utf-8", "replace")[-400:]))
    os.chmod(out, 0o755)
    return out


def shim_guest_path(case_dir, relative):
    return GUEST_VISIBLE_HOST_ROOT + os.path.join(os.path.abspath(case_dir), relative)


def run_guest_binary(args, case_dir, relative, argv, timeout, env_extra=()):
    shim = build_guest_shim("/tmp/f4-01/bin", getattr(args, "zig", ""))
    shim_dest = os.path.join(case_dir, "bin", "f401_shim")
    shutil.copyfile(shim, shim_dest)
    os.chmod(shim_dest, 0o755)
    guest_binary = shim_guest_path(case_dir, relative)
    return run_loader(args.loader, args.runtime_root, case_dir, "./bin/f401_shim", [guest_binary, *argv], timeout, env_extra)


def run_loader(loader, runtime_root, case_dir, guest_path, argv, timeout, env_extra=()):
    cmd = [
        sys.executable, loader,
        "--runtime-root", runtime_root,
        "--case-dir", case_dir,
        "--timeout", str(timeout),
        "--mode", "nonroot",
    ]
    for name, value in env_extra:
        cmd += ["--env", "%s=%s" % (name, value)]
    cmd += ["--", guest_path, *argv]
    env = dict(os.environ)
    env.update({"HOME": os.path.join(case_dir, ".home"), "TMPDIR": os.path.join(case_dir, ".tmp"), "LANG": "C.UTF-8"})
    started = time.monotonic()
    try:
        proc = subprocess.run(cmd, cwd=case_dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout + 120)
        rc, out, err, timed_out = proc.returncode, proc.stdout, proc.stderr, False
    except subprocess.TimeoutExpired as exc:
        rc, out, err, timed_out = 124, exc.stdout or b"", exc.stderr or b"", True
    return {"rc": rc, "stdout": out, "stderr": err, "timed_out": timed_out, "duration_ms": round((time.monotonic() - started) * 1000.0, 1)}


def run_host(argv, cwd, timeout, env=None):
    started = time.monotonic()
    run_env = dict(os.environ)
    if env:
        run_env.update(env)
    try:
        proc = subprocess.run(argv, cwd=cwd, env=run_env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
        return {"rc": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr, "timed_out": False, "duration_ms": round((time.monotonic() - started) * 1000.0, 1)}
    except subprocess.TimeoutExpired as exc:
        return {"rc": 124, "stdout": exc.stdout or b"", "stderr": exc.stderr or b"", "timed_out": True, "duration_ms": round((time.monotonic() - started) * 1000.0, 1)}


def prepare_case_dir(case_root, short_name):
    case_dir = os.path.join(case_root, short_name)
    shutil.rmtree(case_dir, ignore_errors=True)
    os.makedirs(os.path.join(case_dir, ".home"), exist_ok=True)
    os.makedirs(os.path.join(case_dir, ".tmp"), exist_ok=True)
    os.makedirs(os.path.join(case_dir, "bin"), exist_ok=True)
    return case_dir


def skip_filters(binary_args):
    filters = []
    index = 0
    while index < len(binary_args):
        if binary_args[index] == "--skip" and index + 1 < len(binary_args):
            filters.append(binary_args[index + 1])
            index += 2
        else:
            index += 1
    return filters


def apply_upstream_skips(per_test, skipped_reasons, manifest_ids, filters):
    for test_id in manifest_ids:
        if test_id in per_test:
            continue
        for pattern in filters:
            if pattern in test_id:
                per_test[test_id] = "skipped"
                skipped_reasons[test_id] = "upstream-selector-skip: " + pattern
                break



# Pinned Darwin guest tools (F4-15). They are staged in the case-visible host
# tree <tools_root> (guest /Volumes/SystemRoot<tools_root>) and only the two
# GUEST_TOOLS_CASES get <tools_root>/bin in front of the guest PATH.
GUEST_TOOLS_PYTHON_URL = ("https://github.com/laputa-systems/python-build/releases/download/"
                          "release-eba18a204a0a33a6470be0469390eb7ff3583eeb/cpython-3.15.1-aarch64-apple-darwin.tar.xz")
GUEST_TOOLS_PYTHON_SHA = "1afacadb4e010e824a78cbe6fa289f84ec0ffdffef228d5234a1704cbfc706f1"
GUEST_TOOLS_GIT_URL = ("https://github.com/laputa-systems/git-build/releases/download/"
                       "release-ce37e7876c0f365862c09b57805363e41acd6560/git-2.56.0-aarch64-apple-darwin.tar.xz")
GUEST_TOOLS_GIT_SHA = "05f072a83d87bc36f92b874c7c0c715ce3f60c9f9a6f52e9f74ffb2e8762c20c"
GUEST_GIT_BINARY_SHA = "c60d3e4a86a74468066a9d1f89459a44e65912d5c6ba12bd19cb1797fb8f9072"
GUEST_TOOLS_PGREP = """#!/bin/sh
# Minimal pgrep for the XSH guest environment: -P <ppid> lists the children of
# that process via the guest's ps (Darwin's pgrep is not in the runtime image).
ppid=
while [ $# -gt 0 ]; do
    case "$1" in
        -P) ppid=${2:-}; shift 2 ;;
        -P*) ppid=${1#-P}; shift ;;
        *) shift ;;
    esac
done
if [ -z "$ppid" ]; then
    echo "pgrep: only -P <ppid> is supported" >&2
    exit 2
fi
/bin/ps -axo pid=,ppid= | /usr/bin/awk -v p="$ppid" -v self="$$" '$2 == p && $1 != self { print $1; found = 1 } END { exit found ? 0 : 1 }'
"""


def _download(url, dest):
    with urllib.request.urlopen(url, timeout=300) as response, open(dest, "wb") as handle:
        shutil.copyfileobj(response, handle)


def _fetch_guest_tree(tools, name, url, sha, strip):
    """Unpack a pinned release under <tools>/<name>: the git release has bin/,
    libexec/, share/ at its archive root, the CPython release wraps them in
    python/ (strip=1)."""
    dest = os.path.join(tools, name)
    if os.path.isfile(os.path.join(dest, ".staged")):
        return
    assets = os.path.join(tools, "assets")
    os.makedirs(assets, exist_ok=True)
    archive = os.path.join(assets, name + ".tar.xz")
    if not os.path.isfile(archive) or sha256_file(archive) != sha:
        _download(url, archive + ".tmp")
        os.replace(archive + ".tmp", archive)
    if sha256_file(archive) != sha:
        raise SystemExit("guest tools: {} sha256 mismatch for {}".format(name, archive))
    shutil.rmtree(dest, ignore_errors=True)
    os.makedirs(dest)
    subprocess.run(["tar", "-xJf", archive, "-C", dest, "--strip-components", str(strip)], check=True)
    open(os.path.join(dest, ".staged"), "w").close()


def _write_wrapper(path, text):
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.chmod(path, 0o755)


def stage_guest_cc(tools, repo, zig=None):
    """Stage the guest `cc` wrapper for the stdlib suite (F4-42). The guest
    image has Darwin's xcrun shims but no CLT or compiler, so the wrapper
    starts the runner's pinned Zig cross-compiler -- an ELF binary the host
    executes through /Volumes/SystemRoot -- and maps the guest paths in its
    arguments to host paths."""
    zig = zig or _find_zig()
    if not zig:
        raise SystemExit("guest tools: no zig on PATH or RUNNER_TEMP for the guest cc wrapper")
    zig = os.path.abspath(zig)
    with open(zig, "rb") as handle:
        if handle.read(4) != b"\x7fELF":
            raise SystemExit("guest tools: guest cc needs the Linux ELF zig compiler, got {}".format(zig))
    bin_dir = os.path.join(tools, "cc", "bin")
    os.makedirs(bin_dir, exist_ok=True)
    script = (GUEST_CC_SCRIPT.replace("@ZIG@", GUEST_VISIBLE_HOST_ROOT + zig)
                            .replace("@STUBS@", os.path.join(repo, "toolchain", "darwin-stubs")))
    _write_wrapper(os.path.join(bin_dir, "cc"), script)
    return bin_dir


def stage_guest_python(tools):
    _fetch_guest_tree(tools, "python", GUEST_TOOLS_PYTHON_URL, GUEST_TOOLS_PYTHON_SHA, 1)
    if not os.access(os.path.join(tools, "python", "bin", "python3.15"), os.X_OK):
        raise SystemExit("guest tools: python tree has no bin/python3.15")
    return os.path.join(tools, "python", "bin")


def stage_guest_git(tools):
    _fetch_guest_tree(tools, "git", GUEST_TOOLS_GIT_URL, GUEST_TOOLS_GIT_SHA, 0)
    bin_dir = os.path.join(tools, "git", "bin")
    git = os.path.join(bin_dir, "git")
    if not os.path.isfile(git) or not os.access(git, os.X_OK):
        raise SystemExit("guest tools: git tree has no bin/git")
    if sha256_file(git) != GUEST_GIT_BINARY_SHA:
        raise SystemExit("guest tools: staged bin/git sha256 mismatch")
    return bin_dir


def stage_guest_tools(tools_root, repo):
    """Stage cargo/rustc, python3, git and pgrep for the XSH guest suite in
    <tools_root>/tools (F4-15). Nothing is installed into the product runtime.
    The cargo registry (the runner's CARGO_HOME, which the guest reads under
    /Volumes/SystemRoot) is warmed with the host cargo for everything `cargo
    metadata` resolves, because the cross-target build only fetches the crates
    that target needs."""
    tools = os.path.join(tools_root, "tools")
    bin_dir = os.path.join(tools, "bin")
    os.makedirs(bin_dir, exist_ok=True)
    darwin_cargo = os.path.join(tools_root, "darwin-cargo")
    if not (os.access(os.path.join(darwin_cargo, "cargo"), os.X_OK)
            and os.access(os.path.join(darwin_cargo, "rustc"), os.X_OK)):
        subprocess.run(["sh", os.path.join(repo, "qualification", "usr", "fetch-darwin-cargo.sh"), darwin_cargo],
                       check=True, stdout=subprocess.DEVNULL)
    stage_guest_python(tools)
    stage_guest_git(tools)
    guest = GUEST_VISIBLE_HOST_ROOT + tools_root
    cargo_home = os.path.abspath(os.environ.get("CARGO_HOME") or os.path.join(os.path.expanduser("~"), ".cargo"))
    rustup_home = os.path.abspath(os.environ.get("RUSTUP_HOME") or os.path.join(os.path.expanduser("~"), ".rustup"))
    real_cargo = os.path.realpath(os.path.join(darwin_cargo, "cargo"))
    real_rustc = os.path.realpath(os.path.join(darwin_cargo, "rustc"))
    _write_wrapper(os.path.join(bin_dir, "python3"), "#!/bin/sh\nexec {}/tools/python/bin/python3.15 \"$@\"\n".format(guest))
    _write_wrapper(os.path.join(bin_dir, "git"), "#!/bin/sh\nexec {}/tools/git/bin/git \"$@\"\n".format(guest))
    _write_wrapper(os.path.join(bin_dir, "cargo"),
                   "#!/bin/sh\n"
                   "export CARGO_HOME=/Volumes/SystemRoot{}\n"
                   "export RUSTUP_HOME=/Volumes/SystemRoot{}\n"
                   "export CARGO_NET_OFFLINE=true\n"
                   "exec /Volumes/SystemRoot{} \"$@\"\n".format(cargo_home, rustup_home, real_cargo))
    _write_wrapper(os.path.join(bin_dir, "rustc"), "#!/bin/sh\nexec /Volumes/SystemRoot{} \"$@\"\n".format(real_rustc))
    _write_wrapper(os.path.join(bin_dir, "pgrep"), GUEST_TOOLS_PGREP)
    manifest = os.path.join(tools_root, "xsh-src", "Cargo.toml")
    host_cargo = shutil.which("cargo")
    if os.path.isfile(manifest) and host_cargo:
        env = dict(os.environ)
        env["CARGO_HOME"] = cargo_home
        env["CARGO_NET_OFFLINE"] = "false"
        result = subprocess.run([host_cargo, "metadata", "--locked", "--format-version=1"],
                                cwd=os.path.dirname(manifest), env=env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        if result.returncode != 0:
            sys.stderr.write("warning: cargo metadata prefetch failed; libc_hygiene may miss crates\n")
    print("staged guest tools in {}: {}".format(tools, " ".join(sorted(os.listdir(bin_dir)))))


GUEST_SMOKE_SCRIPT = """export PATH={tools}/bin:/usr/bin:/bin:/usr/sbin:/sbin:/usr/local/bin
echo '== which'
command -v python3 git cargo rustc pgrep || true
echo '== python3 --version'
python3 --version 2>&1; echo python_version_rc=$?
echo '== python3 without compat'
env -u DYLD_INSERT_LIBRARIES -u DYLD_FORCE_FLAT_NAMESPACE {tools}/python/bin/python3.15 --version 2>&1; echo python_nocompat_rc=$?
echo '== python3 with executable_path rpath'
{tools}/python-ep/bin/python3.15 --version 2>&1; echo python_ep_rc=$?
echo '== rpath probes'
./bin/lp_probe 2>&1; echo lp_probe_rc=$?
./bin/ep_probe 2>&1; echo ep_probe_rc=$?
echo '== git --version'
git --version 2>&1; echo git_rc=$?
echo '== cargo --version'
cargo --version 2>&1; echo cargo_version_rc=$?
echo '== cargo metadata (xsh-src)'
cargo metadata --locked --format-version=1 --manifest-path /Volumes/SystemRoot/tmp/f4-01/xsh-src/Cargo.toml > "$PWD/.home/meta.json" 2> "$PWD/.home/meta.err"; echo cargo_metadata_rc=$?
head -c 400 "$PWD/.home/meta.err"; echo; wc -c "$PWD/.home/meta.json"
echo '== ulimit'
/bin/sh -c 'ulimit -S -s 256; echo ulimit_rc=$?; ulimit -S -s'
for probe in default_stack explicit_stack; do
    "{case_dir}/bin/$probe"; echo "$probe unrestricted rc=$?"
    /bin/sh -c 'ulimit -S -s 256 || exit 99; exec "$@"' small-stack "{case_dir}/bin/$probe"
    echo "$probe limited rc=$?"
done
XSH=/Volumes/SystemRoot/tmp/f4-01/xsh-src/target/aarch64-apple-darwin/verification/xsh
if [ -x "$XSH" ]; then
"$XSH" --version 2>&1; echo xsh_version_rc=$?
/bin/sh -c 'ulimit -S -s 256 || exit 99; exec "$@"' small-stack "$XSH" --version 2>&1; echo ulimit_xsh_rc=$?
printf 'print 41+1\\n' > "$PWD/.home/stack.xsh"
/bin/sh -c 'ulimit -S -s 256 || exit 99; exec "$@"' small-stack "$XSH" "$PWD/.home/stack.xsh" 2>&1; echo ulimit_xsh_script_rc=$?
# the frozen small-eval-stack script: 40 nested parens, cold XDG_CACHE_HOME
mkdir -p "$PWD/.home/cold-cache"
XDG_CACHE_HOME="$PWD/.home/cold-cache" /bin/sh -c 'ulimit -S -s 256 || exit 99; exec "$@"' small-stack "$XSH" {case_dir}/nested.xsh 2>&1; echo ulimit_nested_rc=$?
else
echo 'ulimit_xsh skipped: xsh not visible'
fi
echo '== pgrep'
sleep 20 &
child=$!
sleep 0.2
echo pgrep_child=$child listed=[$(pgrep -P $$ | tr '\\n' ' ')]
kill $child 2>/dev/null || true
echo '== end'
"""


def _find_zig():
    zig = shutil.which("zig")
    if zig:
        return zig
    temp = os.environ.get("RUNNER_TEMP", "/tmp")
    if os.path.isdir(temp):
        for name in sorted(os.listdir(temp)):
            candidate = os.path.join(temp, name, "zig")
            if name.startswith("zig-aarch64-linux-") and os.access(candidate, os.X_OK):
                return candidate
    return None


def guest_tools_smoke(runtime_root, tools_root, repo, zig=None):
    """Diagnostic (F4-15): print what the staged guest tools report inside the
    guest, with the rpath and small-stack probes. Never used by the evaluator."""
    case_dir = os.path.join(tools_root, "smoke")
    shutil.rmtree(case_dir, ignore_errors=True)
    for sub in ("bin", "lib", ".home", ".tmp"):
        os.makedirs(os.path.join(case_dir, sub))
    zig = zig or _find_zig()
    if not zig:
        raise SystemExit("smoke: no zig on PATH")

    def zig_cc(*argv):
        result = subprocess.run([zig, "cc", "-target", "aarch64-macos.27.0", "-O1", *argv])
        if result.returncode != 0:
            raise SystemExit("smoke: zig cc failed for " + argv[-1])

    zig_cc("-o", os.path.join(case_dir, "bin", "guest_shell"), os.path.join(repo, "qualification", "usr", "guest_shell.c"))
    os.chmod(os.path.join(case_dir, "bin", "guest_shell"), 0o755)
    stack_probe = os.path.join(os.path.dirname(__file__), "stack_probe.c")
    zig_cc("-o", os.path.join(case_dir, "bin", "default_stack"), stack_probe)
    zig_cc("-o", os.path.join(case_dir, "bin", "explicit_stack"), stack_probe, "-Wl,-stack_size,0x1000000")
    with open(os.path.join(case_dir, "probe_lib.c"), "w") as handle:
        handle.write("int probe_answer(void) { return 42; }\n")
    with open(os.path.join(case_dir, "probe_main.c"), "w") as handle:
        handle.write("#include <stdio.h>\nint probe_answer(void);\nint main(void) { printf(\"probe=%d\\n\", probe_answer()); return 0; }\n")
    zig_cc("-dynamiclib", "-o", os.path.join(case_dir, "lib", "libprobe.dylib"), os.path.join(case_dir, "probe_lib.c"))
    for name, rpath in (("lp_probe", "@loader_path/../lib"), ("ep_probe", "@executable_path/../lib")):
        zig_cc("-o", os.path.join(case_dir, "bin", name), os.path.join(case_dir, "probe_main.c"),
               "-L" + os.path.join(case_dir, "lib"), "-lprobe", "-Wl,-rpath," + rpath)
    source_python = os.path.join(tools_root, "tools", "python")
    if os.path.isdir(source_python):
        target_python = os.path.join(tools_root, "tools", "python-ep")
        shutil.rmtree(target_python, ignore_errors=True)
        shutil.copytree(source_python, target_python)
        shutil.copyfile(os.path.join(source_python, "lib", "libpython3.15.dylib"),
                        os.path.join(target_python, "libpython3.15.dylib"))
        binary = os.path.join(target_python, "bin", "python3.15")
        data = open(binary, "rb").read()
        old = b"@loader_path/../lib\x00"
        new = b"@executable_path/..\x00"
        assert len(old) == len(new)
        index = data.find(old)
        if index >= 0:
            with open(binary, "wb") as handle:
                handle.write(data[:index] + new + data[index + len(old):])
    nested = "".join("1 + (" for _ in range(40))
    with open(os.path.join(case_dir, "nested.xsh"), "w") as handle:
        handle.write("let value = " + nested + "1 + 1" + ")" * 40 + "\nprint ${value}\n")
    script = GUEST_SMOKE_SCRIPT.format(tools=GUEST_VISIBLE_HOST_ROOT + tools_root + "/tools",
                                       case_dir=GUEST_VISIBLE_HOST_ROOT + tools_root + "/smoke")
    result = subprocess.run([sys.executable, os.path.join(repo, "runtime", "loader", "loader.py"),
                             "--runtime-root", runtime_root, "--case-dir", case_dir,
                             "--timeout", "180", "--mode", "nonroot", "--",
                             "./bin/guest_shell", "-c", script], cwd=case_dir)
    print("smoke loader rc={}".format(result.returncode))
    return result.returncode


def run_rust_case(case, args, manifest, manifest_sha, artifacts, out_dir):
    case_id = case["case_id"]
    runs = []
    per_test = {}
    skipped_reasons = {}
    error = ""
    case_dir = None
    env_extra = suite_environment(case_id, args)
    if args.mode == "guest":
        case_dir = prepare_case_dir(args.case_dir_root, case["short"])
    environment = dict(env_extra)
    for target_kind, target_name in case["targets"]:
        key = cases.test_binary_key(target_kind, target_name, case["package"])
        artifact = artifacts.get((case["package"], target_kind, key))
        if artifact is None:
            raise SystemExit(f"{case_id}: no built executable for {target_kind} {key}")
        exe = artifact["executable"]
        binary_args = list(case["binary_args"].get(key, [])) if target_kind == "test" else []
        if target_kind == "test" and args.extra_args:
            binary_args = binary_args + args.extra_args.split()
        if args.mode == "guest":
            staged = stage_binary(case_dir, key, exe)
            res = run_guest_binary(args, case_dir, "bin/" + key, binary_args, case["timeout_sec"], env_extra)
            guest_sha = sha256_file(staged)
        else:
            cwd = artifact["package_dir"] or args.source
            if args.cwd_root:
                cwd = os.path.join(args.cwd_root, os.path.relpath(cwd, args.source))
            host_env = {"TMPDIR": args.tmpdir} if args.tmpdir else {}
            host_env.update(UPSTREAM_TEST_ENV)
            host_env["PATH"] = host_path_env()
            environment["TMPDIR"] = args.tmpdir or os.environ.get("TMPDIR", "")
            res = run_host([exe, *binary_args], cwd, case["timeout_sec"], host_env)
            guest_sha = sha256_file(exe)
        text = res["stdout"].decode("utf-8", "replace")
        parsed = parse_libtest(text, key)
        per_test.update(parsed)
        prefix = key + "::"
        key_ids = [tid for tid in manifest["test_ids"] if tid.startswith(prefix)]
        apply_upstream_skips(per_test, skipped_reasons, key_ids, skip_filters(binary_args))
        runs.append({
            "key": key,
            "executable_sha256": guest_sha,
            "argv": binary_args,
            "exit_code": res["rc"],
            "timed_out": res["timed_out"],
            "duration_ms": res["duration_ms"],
            "stdout_sha256": sha256_bytes(res["stdout"]),
            "stderr_sha256": sha256_bytes(res["stderr"]),
            "stdout_bytes": len(res["stdout"]),
            "stderr_bytes": len(res["stderr"]),
            "stdout_tail": text[-12000:] if res["rc"] != 0 else "",
            "stderr_tail": res["stderr"].decode("utf-8", "replace")[-4000:] if res["rc"] != 0 else "",
        })
    if case_dir:
        shutil.rmtree(case_dir, ignore_errors=True)
    return finalize_result(case, manifest, manifest_sha, per_test, skipped_reasons, runs, error, args, "rust", environment)


def run_script_case(case, args, manifest, manifest_sha, out_dir):
    case_id = case["case_id"]
    files = sorted(glob.glob(os.path.join(args.source, case["glob"])))
    rel_files = [os.path.relpath(p, args.source).replace(os.sep, "/") for p in files]
    events_path = os.path.join(tempfile.mkdtemp(prefix="xsht-events-"), "events.jsonl")
    per_test = {}
    skipped_reasons = {}
    runs = []
    error = ""
    case_dir = None
    env_extra = suite_environment(case_id, args)
    environment = dict(env_extra)
    if args.mode == "guest":
        case_dir = prepare_case_dir(args.case_dir_root, case["short"])
        stage_binary(case_dir, "xsht", args.xsht)
        if args.xsh:
            stage_binary(case_dir, "xsh", args.xsh)
        events_path = os.path.join(case_dir, ".tmp", "events.jsonl")
        if os.path.exists(events_path):
            os.remove(events_path)
        environment["TMPDIR"] = os.path.join(case_dir, ".tmp")
        # XSH_SUITE_EXTRA_ARGS (diagnostic only; the evaluator sets it empty)
        # replaces the file positionals with an explicit xsht selector such as
        # `--exact-id ID` or a file filter.
        selectors = args.extra_args.split() if args.extra_args else rel_files
        res = run_guest_binary(args, case_dir, "bin/xsht",
                               ["test", "--events-jsonl", guest_visible(events_path), *selectors],
                               case["timeout_sec"], env_extra)
        guest_sha = sha256_file(os.path.join(case_dir, "bin", "xsht"))
    else:
        host_env = {"TMPDIR": args.tmpdir} if args.tmpdir else {}
        host_env.update(UPSTREAM_TEST_ENV)
        host_env["PATH"] = host_path_env()
        environment["TMPDIR"] = args.tmpdir or os.environ.get("TMPDIR", "")
        host_cwd = args.cwd_root or args.source
        res = run_host([args.xsht, "test", "--events-jsonl", events_path, *rel_files], host_cwd, case["timeout_sec"], host_env)
        guest_sha = sha256_file(args.xsht)
    text = res["stdout"].decode("utf-8", "replace")
    parsed, reasons, summary = parse_events_file(events_path)
    events_source = "events_jsonl"
    if parsed is None:
        parsed = parse_xsht_stdout(text)
        events_source = "stdout"
    per_test.update(parsed)
    skipped_reasons.update(reasons)
    runs.append({
        "key": "scripts",
        "executable_sha256": guest_sha,
        "argv": ["test", "--events-jsonl", events_path, *rel_files][:4] + [f"<{len(rel_files)} files>"],
        "exit_code": res["rc"],
        "timed_out": res["timed_out"],
        "duration_ms": res["duration_ms"],
        "stdout_sha256": sha256_bytes(res["stdout"]),
        "stderr_sha256": sha256_bytes(res["stderr"]),
        "stdout_bytes": len(res["stdout"]),
        "stderr_bytes": len(res["stderr"]),
        "stdout_tail": text[-12000:] if res["rc"] != 0 else "",
        "stderr_tail": res["stderr"].decode("utf-8", "replace")[-4000:] if res["rc"] != 0 else "",
        "events_source": events_source,
        "events_summary": summary,
    })
    shutil.rmtree(os.path.dirname(events_path), ignore_errors=True)
    if case_dir:
        shutil.rmtree(case_dir, ignore_errors=True)
    return finalize_result(case, manifest, manifest_sha, per_test, skipped_reasons, runs, error, args, "scripts", environment)


def finalize_result(case, manifest, manifest_sha, per_test, skipped_reasons, runs, error, args, group, environment=None):
    manifest_ids = manifest["test_ids"]
    manifest_set = set(manifest_ids)
    observed_set = set(per_test)
    missing = sorted(manifest_set - observed_set)
    extra = sorted(observed_set - manifest_set)
    counts = {"passed": 0, "failed": 0, "skipped": 0, "timed_out": 0, "cancelled": 0, "not_executed": 0, "missing": len(missing), "extra": len(extra)}
    for value in per_test.values():
        counts[value] = counts.get(value, 0) + 1
    failed_ids = sorted(k for k, v in per_test.items() if v in ("failed", "timed_out", "cancelled"))
    all_passed = (
        not missing
        and not extra
        and not failed_ids
        and all(value == "passed" or value == "skipped" for value in per_test.values())
        and all(run["exit_code"] == 0 for run in runs)
        and not error
    )
    return {
        "schema": RESULT_SCHEMA,
        "case_id": case["case_id"],
        "group": group,
        "target": "oracle" if args.mode == "host" else "candidate",
        "execution": "host" if args.mode == "host" else "guest",
        "manifest": "qualification/xsh/manifests/" + case["case_id"] + ".json",
        "manifest_sha256": manifest_sha,
        "test_ids_sha256": canonical_ids_digest(manifest_ids),
        "manifest_test_id_count": len(manifest_ids),
        "status": "pass_native" if (args.mode == "guest" and all_passed) else ("oracle_recorded" if args.mode == "host" else "incorrect"),
        "all_selected_passed": all_passed,
        "counts": counts,
        "per_test": per_test,
        "skipped_reasons": skipped_reasons,
        "failed_ids": failed_ids,
        "missing_ids": missing,
        "extra_ids": extra,
        "runs": runs,
        "environment": environment or {},
        "duration_ms": round(sum(run["duration_ms"] for run in runs), 1),
        "error": error,
        "delegated": False,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("host", "guest"), default="")
    parser.add_argument("--source", default="")
    parser.add_argument("--artifacts", default="")
    parser.add_argument("--xsht", default="")
    parser.add_argument("--xsh", default="")
    parser.add_argument("--manifests", default="")
    parser.add_argument("--out", default="")
    parser.add_argument("--only", default="")
    parser.add_argument("--case-dir-root", default="/tmp/f401")
    parser.add_argument("--tmpdir", default="")
    parser.add_argument("--cwd-root", default="", help="short-path clone of the source tree used as the host-run working directory")
    parser.add_argument("--loader", default="/work/runtime/loader/loader.py")
    parser.add_argument("--products-dir", default="/tmp/f4-01/xsh-src/target/aarch64-apple-darwin/verification")
    parser.add_argument("--guest-source-root", default="")
    parser.add_argument("--guest-tools", default=GUEST_TOOLS_ROOT)
    parser.add_argument("--runtime-root", default="/opt/darling-user")
    parser.add_argument("--zig", default="")
    parser.add_argument("--repo-root", default="")
    parser.add_argument("--stage-guest-tools", action="store_true", help="stage the pinned Darwin guest tools under <source>/../tools and exit")
    parser.add_argument("--stage-guest-python", action="store_true", help="stage only the pinned Darwin python tree under <source>/../tools/python and exit")
    parser.add_argument("--guest-tools-smoke", action="store_true", help="run the guest tools smoke diagnostic (F4-15) and exit")
    parser.add_argument("--extra-args", default=os.environ.get("XSH_SUITE_EXTRA_ARGS", ""))
    args = parser.parse_args()
    repo = os.path.abspath(args.repo_root) if args.repo_root else os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    tools_root = os.path.dirname(os.path.abspath(args.source)) if args.source else "/tmp/f4-01"
    if args.stage_guest_tools:
        stage_guest_tools(tools_root, repo)
        return
    if args.stage_guest_python:
        print("staged guest python in {}".format(stage_guest_python(os.path.join(tools_root, "tools"))))
        return
    if args.guest_tools_smoke:
        raise SystemExit(guest_tools_smoke(args.runtime_root, tools_root, repo, args.zig or None))
    if not args.mode or not args.source or not args.artifacts or not args.xsht or not args.manifests or not args.out:
        parser.error("--mode, --source, --artifacts, --xsht, --manifests and --out are required")

    if args.guest_source_root:
        global GUEST_SOURCE_ROOT
        GUEST_SOURCE_ROOT = args.guest_source_root

    artifacts = load_artifacts(args.artifacts)
    os.makedirs(args.out, exist_ok=True)
    only = [p.strip() for p in args.only.split(",") if p.strip()]
    for case in cases.ALL_CASES:
        if only and not any(case["case_id"].startswith(p) for p in only):
            continue
        manifest, manifest_sha = read_manifest(os.path.join(args.manifests, case["case_id"] + ".json"))
        if case in cases.SCRIPT_CASES:
            result = run_script_case(case, args, manifest, manifest_sha, args.out)
        else:
            result = run_rust_case(case, args, manifest, manifest_sha, artifacts, args.out)
        path = os.path.join(args.out, case["case_id"] + ".json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(result, handle, indent=2, sort_keys=True)
            handle.write("\n")
        print(json.dumps({"case_id": case["case_id"], "status": result["status"], "counts": result["counts"], "duration_ms": result["duration_ms"]}, sort_keys=True))
        sys.stdout.flush()


if __name__ == "__main__":
    main()
