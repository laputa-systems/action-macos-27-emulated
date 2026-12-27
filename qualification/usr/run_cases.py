#!/usr/bin/env python3
"""Run the frozen usr.suite.* cases on the candidate Darling guest or the native macOS oracle."""

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
CASES_PATH = os.path.join(HERE, "cases.json")
DEFAULT_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
STATUS_PASS = "pass_usr"
SYNC_TOLERATE = "tool:agent-browser,tool:ffmpeg,tool:python3,tool:zzz,kache"
TEST_LINE = re.compile(r"^test (.+?) \.\.\. (ok|FAILED|ignored)(?:, .*)?$")
TEST_SUMMARY = re.compile(r"^test result: (ok|FAILED)\. (\d+) passed; (\d+) failed; (\d+) ignored; (\d+) measured; (\d+) filtered out")


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_cases():
    with open(CASES_PATH, "r", encoding="utf-8") as handle:
        return json.load(handle)


def verify_archive(archive, spec):
    size = os.path.getsize(archive)
    digest = sha256_file(archive)
    return size == spec["archive_bytes"] and digest == spec["archive_sha256"], digest


def extract_tree(archive, dest):
    os.makedirs(dest, exist_ok=True)
    subprocess.run(["tar", "-xf", archive, "-C", dest], check=True)
    return dest


def tree_manifest_digest(tree):
    rows = []
    for root, dirs, files in os.walk(tree):
        dirs.sort()
        for name in sorted(files):
            path = os.path.join(root, name)
            if os.path.islink(path):
                continue
            rel = os.path.relpath(path, tree)
            rows.append((rel, os.path.getsize(path), sha256_file(path)))
    for root, dirs, files in os.walk(tree):
        for name in sorted(dirs):
            path = os.path.join(root, name)
            if os.path.islink(path):
                rel = os.path.relpath(path, tree)
                rows.append((rel, "symlink", os.readlink(path)))
    rows.sort()
    text = "".join("{}\t{}\t{}\n".format(*row) for row in rows)
    return sha256_bytes(text.encode("utf-8"))


def macho_arm64(path):
    with open(path, "rb") as handle:
        header = handle.read(32)
    if len(header) < 32 or header[:4] != b"\xcf\xfa\xed\xfe":
        return False
    cputype = int.from_bytes(header[4:8], "little")
    filetype = int.from_bytes(header[12:16], "little")
    return cputype == 0x0100000C and filetype == 2


def parse_test_output(stdout):
    ids = {}
    summaries = []
    for line in stdout.decode("utf-8", "replace").splitlines():
        match = TEST_LINE.match(line)
        if match:
            ids[match.group(1)] = "ok" if match.group(2) == "ok" else ("failed" if match.group(2) == "FAILED" else "ignored")
        summary = TEST_SUMMARY.match(line)
        if summary:
            summaries.append(line)
    return ids, summaries


def run(argv, cwd=None, env=None, timeout=600.0, stdin=b""):
    started = time.monotonic()
    try:
        completed = subprocess.run(
            argv,
            cwd=cwd,
            env=env,
            input=stdin,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            check=False,
        )
        return {
            "argv": list(argv),
            "rc": completed.returncode,
            "timed_out": False,
            "stdout": completed.stdout,
            "stderr": completed.stderr,
            "duration_ms": round((time.monotonic() - started) * 1000.0, 3),
        }
    except subprocess.TimeoutExpired as exc:
        return {
            "argv": list(argv),
            "rc": 124,
            "timed_out": True,
            "stdout": exc.stdout or b"",
            "stderr": exc.stderr or b"",
            "duration_ms": round((time.monotonic() - started) * 1000.0, 3),
        }


def command_record(result):
    return {
        "argv": result["argv"],
        "rc": result["rc"],
        "timed_out": result["timed_out"],
        "stdout_sha256": sha256_bytes(result["stdout"]),
        "stderr_sha256": sha256_bytes(result["stderr"]),
        "stdout_bytes": len(result["stdout"]),
        "stderr_bytes": len(result["stderr"]),
        "stdout_preview": result["stdout"][:400].decode("utf-8", "replace"),
        "stderr_preview": result["stderr"][:400].decode("utf-8", "replace"),
        "duration_ms": result["duration_ms"],
    }


def host_toolchain_env(toolchain_bin, extra_cargo_home=None):
    env = {
        "PATH": (toolchain_bin + ":" if toolchain_bin else "") + os.environ.get("PATH", DEFAULT_PATH) + ":/usr/bin:/bin:/usr/sbin:/sbin",
        "HOME": os.environ.get("HOME", "/"),
        "TMPDIR": os.environ.get("TMPDIR", "/tmp"),
        "LANG": "C.UTF-8",
        "CARGO_BUILD_RUSTC_WRAPPER": "",
        "CARGO_BUILD_RUSTC_WORKSPACE_WRAPPER": "",
    }
    if extra_cargo_home:
        env["CARGO_HOME"] = extra_cargo_home
    for name in ("RUSTUP_HOME", "CARGO_HOME"):
        if name not in env and name in os.environ:
            env[name] = os.environ[name]
    return env


def read_text(data):
    return data.decode("utf-8", "replace")


def normalize_paths(text, replacements):
    for old, new in replacements:
        if old:
            text = text.replace(old, new)
    return text


def sync_report_digest(stdout, stderr, ws, ci_home, guest_ws):
    replacements = []
    for candidate in (guest_ws, ws, os.path.realpath(ws) if os.path.exists(ws) else ""):
        if candidate:
            replacements.append((candidate, "$WS"))
    text = normalize_paths(stdout.decode("utf-8", "replace"), replacements)
    text = re.sub(r"\.tmp[A-Za-z0-9]{6,}", ".tmpXXXXXX", text)
    text = re.sub(r"^sync apply\s+\S+$", "sync apply <HOST>", text, flags=re.M)
    text = re.sub(r"added \d+ packages in \d+s", "added N packages in Ts", text)
    text = re.sub(r'^"\S+" ejected\.$', '"<DISK>" ejected.', text, flags=re.M)
    lines = text.splitlines()
    progress = sorted(line for line in lines if line.startswith(("↓ ", "⠋ ", "✓ ")))
    body = sorted(line for line in lines if not line.startswith(("↓ ", "⠋ ", "✓ ")))
    tasks = sorted(line for line in body if re.match(r"^  (failed|tolerated|applied|up to date|skipped|blocked|login)\s+", line))
    links = sorted(line for line in body if line.startswith("LINK: "))
    summary = [line.strip() for line in body if line.strip().startswith(("✗ ", "✓ ")) and " applied" in line]
    err = normalize_paths(stderr.decode("utf-8", "replace"), replacements)
    err = re.sub(r"\.tmp[A-Za-z0-9]{6,}", ".tmpXXXXXX", err)
    err_lines = sorted(line for line in err.splitlines() if line.strip() != "")
    launchers = []
    bin_dir = os.path.join(ci_home, ".local", "bin")
    if os.path.isdir(bin_dir):
        launchers = sorted(os.listdir(bin_dir))
    return {
        "body_sha256": sha256_bytes("\n".join(body).encode("utf-8")),
        "task_lines": tasks,
        "task_lines_sha256": sha256_bytes("\n".join(tasks).encode("utf-8")),
        "link_count": len(links),
        "links_sha256": sha256_bytes("\n".join(links).encode("utf-8")),
        "summary_lines": summary,
        "progress_count": len(progress),
        "stderr_lines_sha256": sha256_bytes("\n".join(err_lines).encode("utf-8")),
        "stderr_line_count": len(err_lines),
        "launcher_count": len(launchers),
        "launchers_sha256": sha256_bytes("\n".join(launchers).encode("utf-8")),
        "body_lines": body[:80],
        "stderr_tail": err_lines[-20:],
    }


def gh_metadata(gh_output_text):
    lines = [line for line in gh_output_text.splitlines() if line.startswith("result=")]
    if len(lines) != 1:
        return None, None, "expected exactly one result= line, got {}".format(len(lines))
    raw = lines[0][len("result="):]
    try:
        parsed = json.loads(raw)
    except ValueError as exc:
        return None, raw, "result= is not JSON: {}".format(exc)
    digest = sha256_bytes(json.dumps(parsed, sort_keys=True, separators=(",", ":")).encode("utf-8"))
    return parsed, raw, ""


def library_stdout_norm(stdout, cache_root, guest_cache_root):
    text = stdout.decode("utf-8", "replace")
    for prefix in (guest_cache_root, cache_root):
        if prefix:
            text = text.replace(prefix, "<CACHE>")
    lines = text.splitlines()
    return {
        "lines": lines,
        "basenames": [os.path.basename(line) for line in lines],
        "sha256": sha256_bytes(text.encode("utf-8")),
    }


def check_library_cache(cache_root, assets):
    cache = os.path.join(cache_root, ".cache", "usr-xsh")
    asset = os.path.join(cache, assets["xsh_runtime_aarch64_apple_darwin"]["sha256"])
    library = os.path.join(cache, "buildlib-" + assets["buildlib_xsh_archive"]["lock_sha256"])
    out = {"xsh_asset": None, "library": None}
    if os.path.isfile(asset):
        out["xsh_asset"] = {"bytes": os.path.getsize(asset), "sha256": sha256_file(asset)}
    if os.path.isdir(library):
        entries = {}
        for name in sorted(os.listdir(library)):
            path = os.path.join(library, name)
            if os.path.isfile(path):
                entries[name] = sha256_file(path)
        out["library"] = {"entries": len(entries), "entries_sha256": sha256_bytes(json.dumps(entries, sort_keys=True).encode("utf-8"))}
    out["ok"] = (
        out["xsh_asset"] is not None
        and out["xsh_asset"]["bytes"] == assets["xsh_runtime_aarch64_apple_darwin"]["bytes"]
        and out["xsh_asset"]["sha256"] == assets["xsh_runtime_aarch64_apple_darwin"]["sha256"]
        and out["library"] is not None
        and out["library"]["entries"] == assets["buildlib_xsh_archive"]["modules"]
    )
    return out


def stage_ws(usr_tree, case_dir, name="ws"):
    ws = os.path.join(case_dir, ".home", name)
    if os.path.exists(ws):
        shutil.rmtree(ws)
    shutil.copytree(usr_tree, ws, symlinks=True)
    return ws


def case_dir_for(work, case_id):
    path = os.path.join(work, "case-" + case_id)
    if os.path.exists(path):
        shutil.rmtree(path)
    os.makedirs(os.path.join(path, ".home"), mode=0o700, exist_ok=True)
    os.makedirs(os.path.join(path, ".tmp"), mode=0o700, exist_ok=True)
    return path


def build_guest_shell(work, source, zig=None):
    out = os.path.join(work, "guest_shell")
    zig_bin = zig or shutil.which("zig") or "/usr/local/bin/zig"
    result = run([zig_bin, "cc", "-target", "aarch64-macos.27.0", "-o", out, source], timeout=300.0)
    if result["rc"] != 0 or not os.path.isfile(out) or not macho_arm64(out):
        raise RuntimeError("guest_shell build failed: rc={} stderr={}".format(result["rc"], read_text(result["stderr"])[-300:]))
    os.chmod(out, 0o755)
    return out


def guest_run(args, case_dir, script, timeout, launcher_backend="launcher"):
    if launcher_backend == "launcher":
        runtime_root = args.runtime_root
        cmd = [
            sys.executable,
            args.launcher,
            "run",
            "--runtime-root",
            runtime_root,
            "--mode",
            args.mode,
            "--timeout",
            str(int(timeout)),
            "--",
            "./bin/guest_shell",
            "-c",
            script,
        ]
        env = {
            "PATH": os.environ.get("PATH", DEFAULT_PATH),
            "HOME": os.path.join(case_dir, ".home"),
            "TMPDIR": os.path.join(case_dir, ".tmp"),
            "LANG": "C.UTF-8",
        }
    else:
        runtime_root = args.runtime_root
        darling = os.path.join(runtime_root, "bin", "darling")
        env_utility = os.path.join(runtime_root, "libexec", "darling", "usr", "bin", "env")
        compat = os.path.join(case_dir, ".compat", "libdarwin27compat.dylib")
        os.makedirs(os.path.dirname(compat), exist_ok=True)
        shutil.copyfile(os.path.join(REPO, "runtime", "compat", "bin", "libdarwin27compat.dylib"), compat)
        os.chmod(compat, 0o644)
        prefix_env = {
            "PATH": DEFAULT_PATH,
            "HOME": os.path.join(case_dir, ".home"),
            "TMPDIR": os.path.join(case_dir, ".tmp"),
            "LANG": "C.UTF-8",
            "DARLING_NONROOT": "1",
        }
        if args.exec_backend_options.get("precreate_prefix", True):
            run([darling, "prefix", "create"], cwd=case_dir, env=prefix_env, timeout=timeout)
        cmd = [
            darling,
            "exec",
            env_utility,
            "DYLD_FORCE_FLAT_NAMESPACE=1",
            "DYLD_INSERT_LIBRARIES=./.compat/libdarwin27compat.dylib",
            "./bin/guest_shell",
            "-c",
            script,
        ]
        env = prefix_env
    started = time.monotonic()
    try:
        completed = subprocess.run(
            cmd,
            cwd=case_dir,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            check=False,
        )
        rc = completed.returncode
        out, err, timed_out = completed.stdout, completed.stderr, False
    except subprocess.TimeoutExpired as exc:
        rc, out, err, timed_out = 124, exc.stdout or b"", exc.stderr or b"", True
    duration = round((time.monotonic() - started) * 1000.0, 3)
    return {
        "rc": rc,
        "timed_out": timed_out,
        "stdout": out,
        "stderr": err,
        "duration_ms": duration,
    }


def guest_read(case_dir, name):
    path = os.path.join(case_dir, ".home", "out", name)
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except OSError:
        return None


def guest_out_script(inner):
    return "mkdir -p \"$PWD/.home/out\"\n" + inner


def host_archive_tree(args, work):
    tree = os.path.join(work, "usr-tree")
    if os.path.isdir(tree):
        shutil.rmtree(tree)
    extract_tree(args.usr_archive, tree)
    digest = tree_manifest_digest(tree)
    return tree, digest


def oracle_run_hook_release(spec, ws, case_work, env, timeout):
    cargo_home = os.path.join(case_work, "cargo-home")
    os.makedirs(cargo_home, exist_ok=True)
    env = dict(env)
    env["CARGO_HOME"] = cargo_home
    env["HOME"] = os.path.join(case_work, "home")
    os.makedirs(env["HOME"], exist_ok=True)
    tools = os.path.join(ws, "tools", "usr-hook")
    target = os.path.join(ws, "target")
    result = {"case_id": spec["case_id"], "target": "oracle", "kind": "usr", "commands": []}
    test = run(["cargo", "test", "--locked", "--release", "--target-dir", target], cwd=tools, env=env, timeout=timeout)
    ids, summaries = parse_test_output(test["stdout"])
    result["commands"].append(dict(command_record(test), step="cargo_test", test_ids=ids, test_summary=summaries[-1] if summaries else ""))
    build = run(
        ["cargo", "build", "--locked", "--release", "--bin", "usr-hook", "--target-dir", target, "--target", "aarch64-apple-darwin"],
        cwd=tools,
        env=env,
        timeout=timeout,
    )
    result["commands"].append(dict(command_record(build), step="cargo_build"))
    artifact = os.path.join(target, "aarch64-apple-darwin", "release", "usr-hook")
    result["artifact_exists"] = os.path.isfile(artifact)
    if result["artifact_exists"]:
        result["artifact_sha256"] = sha256_file(artifact)
        result["artifact_size"] = os.path.getsize(artifact)
        result["artifact_macho_arm64"] = macho_arm64(artifact)
        version = run([artifact, "--version"], cwd=ws, env=env, timeout=60.0)
        result["commands"].append(dict(command_record(version), step="version"))
        result["version_stdout"] = version["stdout"].decode("utf-8", "replace")
        result["version_stdout_sha256"] = sha256_bytes(version["stdout"])
        result["grep_ok"] = re.search(r"^usr-hook [0-9]", result["version_stdout"], re.M) is not None
    result["test_ids"] = ids
    result["test_id_count"] = len(ids)
    result["test_summary"] = summaries[-1] if summaries else ""
    ok = (
        test["rc"] == 0
        and not test["timed_out"]
        and build["rc"] == 0
        and not build["timed_out"]
        and result.get("artifact_macho_arm64", False)
        and result.get("version_stdout") == "usr-hook 0.1.0\n"
        and result.get("grep_ok", False)
        and len(ids) == 59
        and all(v == "ok" for v in ids.values())
    )
    result["status"] = STATUS_PASS if ok else "reference_failure"
    result["error"] = "" if ok else "oracle hook_release mismatch"
    return result


def oracle_run_hook_notices(spec, ws, case_work, env, timeout, assets):
    env = dict(env)
    home = os.path.join(case_work, "home")
    os.makedirs(home, exist_ok=True)
    env["HOME"] = home
    env.pop("XDG_CACHE_HOME", None)
    result = {"case_id": spec["case_id"], "target": "oracle", "kind": "usr", "commands": []}
    res = run(
        ["sh", "bootstrap/xsh-run", "aarch64-apple-darwin", "bootstrap/xsh-runtime.lock", "tools/usr-hook/notices.xsh", "--check"],
        cwd=ws,
        env=env,
        timeout=timeout,
    )
    result["commands"].append(dict(command_record(res), step="notices_check"))
    cache = os.path.join(home, ".cache", "usr-xsh")
    result["cache_xsh_assets"] = sorted(os.listdir(cache)) if os.path.isdir(cache) else []
    asset = os.path.join(cache, assets["xsh_runtime_aarch64_apple_darwin"]["sha256"])
    if os.path.isfile(asset):
        result["xsh_asset_bytes"] = os.path.getsize(asset)
        result["xsh_asset_sha256"] = sha256_file(asset)
    ok = res["rc"] == 0 and not res["timed_out"] and res["stdout"] == b"" and res["stderr"] == b"" and result.get("xsh_asset_sha256") == assets["xsh_runtime_aarch64_apple_darwin"]["sha256"]
    result["status"] = STATUS_PASS if ok else "reference_failure"
    result["error"] = "" if ok else "oracle notices check mismatch"
    return result


def oracle_run_sync(spec, ws, case_work, env, timeout):
    env = dict(env)
    ci_home = os.path.join(ws, ".work", "ci-home")
    tmp = os.path.join(ws, ".work", "tmp")
    apps = os.path.join(ws, ".work", "applications")
    for path in (tmp, ci_home, apps):
        os.makedirs(path, exist_ok=True)
    gh_output = os.path.join(tmp, "gh-output")
    if os.path.exists(gh_output):
        os.remove(gh_output)
    home = os.path.join(case_work, "home")
    os.makedirs(home, exist_ok=True)
    env_a = dict(env)
    env_a["HOME"] = home
    env_a.pop("XDG_CACHE_HOME", None)
    env_a.pop("USR_PNPM_RELEASE_METADATA", None)
    result = {"case_id": spec["case_id"], "target": "oracle", "kind": "usr", "commands": []}
    step_a = run(["sh", "tools/sync/github-release.sh", "pnpm", "--github-output", gh_output], cwd=ws, env=env_a, timeout=timeout)
    result["commands"].append(dict(command_record(step_a), step="pnpm_metadata"))
    gh_text = ""
    if os.path.isfile(gh_output):
        with open(gh_output, "r", encoding="utf-8") as handle:
            gh_text = handle.read()
    parsed, raw_metadata, problem = gh_metadata(gh_text)
    result["gh_output_sha256"] = sha256_bytes(gh_text.encode("utf-8"))
    result["metadata_sha256"] = sha256_bytes(json.dumps(parsed, sort_keys=True, separators=(",", ":")).encode("utf-8")) if parsed is not None else ""
    result["metadata_problem"] = problem
    env_b = dict(env_a)
    env_b.update(
        {
            "HOME": ci_home,
            "XDG_CONFIG_HOME": os.path.join(ci_home, ".config"),
            "TMPDIR": tmp,
            "SYNC_TOLERATE": SYNC_TOLERATE,
            "SYNC_APPLICATIONS_DIR": apps,
            "GHOSTTY_APPLICATIONS_DIR": apps,
        }
    )
    if raw_metadata is not None:
        env_b["USR_PNPM_RELEASE_METADATA"] = raw_metadata
    step_b = run(["sh", "sync"], cwd=ws, env=env_b, timeout=timeout)
    result["commands"].append(dict(command_record(step_b), step="sync_apply"))
    result["report"] = sync_report_digest(step_b["stdout"], step_b["stderr"], ws, ci_home, "")
    ok = step_a["rc"] == 0 and not step_a["timed_out"] and parsed is not None and step_b["rc"] == 0 and not step_b["timed_out"]
    result["status"] = STATUS_PASS if ok else "reference_failure"
    result["error"] = "" if ok else "oracle sync mismatch"
    return result


def oracle_run_library(spec, ws, case_work, env, timeout, assets):
    env = dict(env)
    home = os.path.join(case_work, "home")
    os.makedirs(home, exist_ok=True)
    env["HOME"] = home
    env.pop("XDG_CACHE_HOME", None)
    result = {"case_id": spec["case_id"], "target": "oracle", "kind": "usr", "commands": []}
    res = run(
        [
            "sh",
            os.path.join(ws, "bootstrap", "xsh-library-run"),
            "aarch64-apple-darwin",
            os.path.join(ws, "bootstrap", "xsh-runtime.lock"),
            os.path.join(ws, "bootstrap", "xsh-library.lock"),
            "tools/sync/test_runtime_driver.xsh",
        ],
        cwd=ws,
        env=env,
        timeout=timeout,
    )
    result["commands"].append(dict(command_record(res), step="library_bootstrap"))
    cache = os.path.join(home, ".cache", "usr-xsh")
    result["stdout_norm"] = library_stdout_norm(res["stdout"], cache, "")
    result["cache"] = check_library_cache(home, assets)
    result["cache_dir"] = case_work
    ok = res["rc"] == 0 and not res["timed_out"] and res["stderr"] == b"" and result["cache"]["ok"] and len(result["stdout_norm"]["lines"]) == 2
    result["status"] = STATUS_PASS if ok else "reference_failure"
    result["error"] = "" if ok else "oracle library bootstrap mismatch"
    return result


def candidate_host_hook_release(spec, ws, case_work, args, timeout):
    env = dict(os.environ)
    env["RUSTC_WRAPPER"] = ""
    env["CARGO_BUILD_RUSTC_WRAPPER"] = ""
    env["CARGO_BUILD_RUSTC_WORKSPACE_WRAPPER"] = ""
    env.pop("RUSTC", None)
    ngcc = os.path.join(REPO, "toolchain", "zigcc")
    env["CARGO_TARGET_AARCH64_APPLE_DARWIN_LINKER"] = ngcc
    env["CC_aarch64_apple_darwin"] = ngcc
    if args.cargo_home:
        env["CARGO_HOME"] = args.cargo_home
    env["HOME"] = os.path.join(case_work, "home")
    os.makedirs(env["HOME"], exist_ok=True)
    tools = os.path.join(ws, "tools", "usr-hook")
    target = os.path.join(ws, "target")
    result = {"commands": []}
    test_build = run(
        ["cargo", "test", "--locked", "--release", "--target", "aarch64-apple-darwin", "--no-run",
         "--target-dir", target, "--message-format=json"],
        cwd=tools,
        env=env,
        timeout=timeout,
    )
    test_binary = ""
    for line in test_build["stdout"].decode("utf-8", "replace").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        if msg.get("reason") != "compiler-artifact":
            continue
        prof = msg.get("profile") or {}
        tgt = msg.get("target") or {}
        if prof.get("test") and msg.get("executable") and tgt.get("name") == "usr-hook":
            test_binary = msg["executable"]
    result["test_binary"] = test_binary
    result["test_build_rc"] = test_build["rc"]
    result["commands"].append(dict(command_record(test_build), step="cargo_test"))
    build = run(
        ["cargo", "build", "--locked", "--release", "--bin", "usr-hook", "--target-dir", target, "--target", "aarch64-apple-darwin"],
        cwd=tools,
        env=env,
        timeout=timeout,
    )
    result["commands"].append(dict(command_record(build), step="cargo_build"))
    artifact = os.path.join(target, "aarch64-apple-darwin", "release", "usr-hook")
    result["artifact_exists"] = os.path.isfile(artifact)
    if result["artifact_exists"]:
        result["artifact_sha256"] = sha256_file(artifact)
        result["artifact_size"] = os.path.getsize(artifact)
        result["artifact_macho_arm64"] = macho_arm64(artifact)
    result["build_rc"] = build["rc"]
    result["artifact"] = artifact
    result["host_env_note"] = "usr-hook test binary cross-built for aarch64-apple-darwin and executed in the Darling guest; release binary built with toolchain/zigcc"
    return result


def find_test_manifest(cases, args):
    manifest = cases["test_manifest"]
    path = os.path.join(REPO, manifest["path"])
    with open(path, "r", encoding="utf-8") as handle:
        ids = [line.strip() for line in handle if line.strip()]
    return ids


def build_sha256sum(work):
    out = os.path.join(work, "sha256sum")
    source = os.path.join(HERE, "sha256sum.c")
    if os.path.isfile(out) and os.path.getmtime(out) >= os.path.getmtime(source) and macho_arm64(out):
        return out
    zig_bin = shutil.which("zig") or "/usr/local/bin/zig"
    result = run([zig_bin, "cc", "-target", "aarch64-macos.27.0", "-O2", "-o", out, source], timeout=300.0)
    if result["rc"] != 0 or not os.path.isfile(out) or not macho_arm64(out):
        raise RuntimeError("sha256sum build failed: rc={} stderr={}".format(result["rc"], read_text(result["stderr"])[-300:]))
    os.chmod(out, 0o755)
    return out


def make_guest_case(args, work, usr_tree, case_id):
    case_dir = case_dir_for(work, case_id)
    os.makedirs(os.path.join(case_dir, "bin"), exist_ok=True)
    os.makedirs(os.path.join(case_dir, "tools-bin"), exist_ok=True)
    shutil.copyfile(args.guest_shell, os.path.join(case_dir, "bin", "guest_shell"))
    os.chmod(os.path.join(case_dir, "bin", "guest_shell"), 0o755)
    shutil.copyfile(build_sha256sum(work), os.path.join(case_dir, "tools-bin", "sha256sum"))
    os.chmod(os.path.join(case_dir, "tools-bin", "sha256sum"), 0o755)
    ws = stage_ws(usr_tree, case_dir)
    return case_dir, ws


def write_guest_out(case_dir):
    os.makedirs(os.path.join(case_dir, ".home", "out"), exist_ok=True)


def candidate_hook_release(spec, args, work, usr_tree, timeout, manifest_ids):
    case_work = os.path.join(work, "work-" + spec["case_id"])
    os.makedirs(case_work, exist_ok=True)
    case_dir, ws = make_guest_case(args, work, usr_tree, spec["case_id"])
    host = candidate_host_hook_release(spec, ws, case_work, args, timeout)
    result = {"case_id": spec["case_id"], "target": "candidate", "kind": "usr", "commands": host["commands"]}
    for key in ("test_ids", "test_id_count", "test_summary", "test_rc", "build_rc", "artifact_exists", "artifact_sha256", "artifact_size", "artifact_macho_arm64", "host_env_note"):
        if key in host:
            result[key] = host[key]
    artifact = host.get("artifact")
    version_ok = False
    if artifact and os.path.isfile(artifact):
        os.makedirs(os.path.join(case_dir, ".home", "bin"), exist_ok=True)
        staged = os.path.join(case_dir, ".home", "bin", "usr-hook")
        shutil.copyfile(artifact, staged)
        os.chmod(staged, 0o755)
        write_guest_out(case_dir)
        test_binary = host.get("test_binary") or ""
        if test_binary and os.path.isfile(test_binary):
            staged_tests = os.path.join(case_dir, ".home", "bin", "usr-hook-tests")
            shutil.copyfile(test_binary, staged_tests)
            os.chmod(staged_tests, 0o755)
        script = guest_out_script(
            "R=\"$PWD\"\n"
            "./.home/bin/usr-hook --version > \"$R/.home/out/version.out\" 2> \"$R/.home/out/version.err\"\n"
            "echo $? > \"$R/.home/out/version.rc\"\n"
            "grep -q '^usr-hook [0-9]' \"$R/.home/out/version.out\"\n"
            "echo $? > \"$R/.home/out/grep.rc\"\n"
            "if [ -x \"$R/.home/bin/usr-hook-tests\" ]; then\n"
            "  \"$R/.home/bin/usr-hook-tests\" --test-threads=1 > \"$R/.home/out/tests.out\" 2> \"$R/.home/out/tests.err\"\n"
            "  echo $? > \"$R/.home/out/tests.rc\"\n"
            "fi\n"
        )
        guest = guest_run(args, case_dir, script, timeout, args.guest_backend)
        version_out = guest_read(case_dir, "version.out")
        version_err = guest_read(case_dir, "version.err")
        version_rc = guest_read(case_dir, "version.rc")
        grep_rc = guest_read(case_dir, "grep.rc")
        tests_out = guest_read(case_dir, "tests.out") or b""
        tests_err = guest_read(case_dir, "tests.err") or b""
        tests_rc_raw = guest_read(case_dir, "tests.rc")
        tests_rc = int(tests_rc_raw.decode().strip()) if tests_rc_raw else None
        ids, summaries = parse_test_output(tests_out + b"\n" + tests_err)
        result["tests_guest_rc"] = tests_rc
        result["tests_guest_stderr_preview"] = read_text(tests_err)[-600:]
        result["test_ids"] = ids
        result["test_id_count"] = len(ids)
        result["test_summary"] = summaries[-1] if summaries else ""
        result["test_rc"] = 0 if (tests_rc == 0 and host.get("test_build_rc") == 0) else (tests_rc or 101)
        for cmd in result["commands"]:
            if cmd.get("step") == "cargo_test":
                cmd["rc"] = result["test_rc"]
                cmd["test_ids"] = ids
                cmd["test_summary"] = result["test_summary"]
        result["guest"] = {
            "rc": guest["rc"],
            "timed_out": guest["timed_out"],
            "duration_ms": guest["duration_ms"],
            "stdout_sha256": sha256_bytes(guest["stdout"]),
            "stderr_sha256": sha256_bytes(guest["stderr"]),
            "stderr_preview": read_text(guest["stderr"])[-300:],
        }
        result["version_stdout"] = read_text(version_out) if version_out is not None else None
        result["version_stdout_sha256"] = sha256_bytes(version_out) if version_out is not None else ""
        result["version_stderr_sha256"] = sha256_bytes(version_err) if version_err is not None else ""
        result["version_rc"] = int(version_rc.decode().strip()) if version_rc else None
        result["grep_rc"] = int(grep_rc.decode().strip()) if grep_rc else None
        result["grep_ok"] = result.get("grep_rc") == 0 and re.search(r"^usr-hook [0-9]", result.get("version_stdout") or "", re.M) is not None
        result["commands"].append({
            "step": "version",
            "rc": result["version_rc"],
            "timed_out": False,
            "stdout_sha256": result["version_stdout_sha256"],
            "stderr_sha256": result["version_stderr_sha256"],
        })
        version_ok = result.get("version_stdout") == "usr-hook 0.1.0\n" and result.get("grep_ok") is True and not guest["timed_out"]
        result["status"] = STATUS_PASS if (
            result.get("test_rc") == 0
            and host["build_rc"] == 0
            and host.get("artifact_macho_arm64")
            and result.get("test_id_count") == len(manifest_ids)
            and sorted(result.get("test_ids") or {}) == sorted(manifest_ids)
            and all(v == "ok" for v in (result.get("test_ids") or {}).values())
            and version_ok
            and not guest["timed_out"]
        ) else "incorrect"
        result["error"] = "" if result["status"] == STATUS_PASS else "hook_release mismatch"
    else:
        result["status"] = "incorrect"
        result["error"] = "artifact missing"
    return result


def probe_record(guest, case_dir, name):
    rc_raw = guest_read(case_dir, name + ".rc")
    out = guest_read(case_dir, name + ".out") or b""
    err = guest_read(case_dir, name + ".err") or b""
    return {
        "rc": int(rc_raw.decode().strip()) if rc_raw else None,
        "timed_out": guest["timed_out"],
        "guest_rc": guest["rc"],
        "duration_ms": guest["duration_ms"],
        "stdout_sha256": sha256_bytes(out),
        "stderr_sha256": sha256_bytes(err),
        "stdout_preview": read_text(out)[-600:],
        "stderr_preview": read_text(err)[-1500:],
        "guest_stderr_preview": read_text(guest["stderr"])[-300:],
    }


def host_fetch_verified(url, dest, size, digest):
    try:
        with urllib.request.urlopen(url, timeout=60) as response, open(dest, "wb") as handle:
            shutil.copyfileobj(response, handle)
    except Exception as exc:
        return "fetch failed: {}".format(exc)
    actual_size = os.path.getsize(dest)
    actual_digest = sha256_file(dest)
    if actual_size != size or actual_digest != digest:
        return "digest mismatch: bytes={} sha256={}".format(actual_size, actual_digest)
    return ""


def candidate_hook_notices(spec, args, work, usr_tree, timeout, assets):
    case_dir, ws = make_guest_case(args, work, usr_tree, spec["case_id"])
    write_guest_out(case_dir)
    tools_dir = os.path.join(ws, ".work", "tools-bin")
    os.makedirs(tools_dir, exist_ok=True)
    cargo_wrapper = ""
    prefetch = {}
    if args.darwin_toolchain:
        cargo_home = os.path.abspath(os.environ.get("CARGO_HOME", os.path.expanduser("~/.cargo")))
        rustup_home = os.path.abspath(os.environ.get("RUSTUP_HOME", os.path.expanduser("~/.rustup")))
        staged_cargo_home = os.path.join(case_dir, ".home", "cargo-home")
        host_cargo = shutil.which("cargo", path=os.environ.get("PATH", DEFAULT_PATH)) or os.path.expanduser("~/.cargo/bin/cargo")
        manifest = os.path.join(ws, "tools", "usr-hook", "Cargo.toml")
        if os.path.isfile(host_cargo) and os.path.isfile(manifest):
            if os.path.exists(staged_cargo_home):
                shutil.rmtree(staged_cargo_home)
            os.makedirs(staged_cargo_home)
            prefetch_home = os.path.join(case_dir, ".home", "prefetch-home")
            os.makedirs(prefetch_home, exist_ok=True)
            penv = dict(os.environ)
            for key in ("RUSTC", "RUSTC_WRAPPER", "RUSTC_WORKSPACE_WRAPPER"):
                penv.pop(key, None)
            penv["CARGO_BUILD_RUSTC_WRAPPER"] = ""
            penv["CARGO_BUILD_RUSTC_WORKSPACE_WRAPPER"] = ""
            penv["CARGO_HOME"] = staged_cargo_home
            penv["HOME"] = prefetch_home
            penv["RUSTUP_HOME"] = os.environ.get("RUSTUP_HOME") or os.path.join(os.environ.get("HOME", "/"), ".rustup")
            penv["TMPDIR"] = os.path.join(case_dir, ".tmp")
            fetched = run(
                [host_cargo, "metadata", "--format-version", "1", "--locked", "--manifest-path", manifest],
                cwd=os.path.dirname(manifest),
                env=penv,
                timeout=600.0,
            )
            prefetch = {
                "rc": fetched["rc"],
                "timed_out": fetched["timed_out"],
                "duration_ms": fetched["duration_ms"],
                "stderr_preview": read_text(fetched["stderr"])[-600:],
                "cargo": host_cargo,
            }
        else:
            prefetch = {"rc": None, "error": "host cargo or manifest missing", "cargo": host_cargo}
        if prefetch.get("rc") == 0:
            cargo_home = staged_cargo_home
            cargo_wrapper = "staged Darwin toolchain from {} with prefetched CARGO_HOME".format(args.darwin_toolchain)
        else:
            cargo_wrapper = "staged Darwin toolchain from " + args.darwin_toolchain
        for name in ("cargo", "rustc"):
            source = os.path.join(args.darwin_toolchain, name)
            if os.path.exists(source):
                real = os.path.realpath(source)
                wrapper = "#!/bin/sh\n"
                wrapper += "export CARGO_HOME=/Volumes/SystemRoot{}\n".format(cargo_home)
                wrapper += "export RUSTUP_HOME=/Volumes/SystemRoot{}\n".format(rustup_home)
                wrapper += 'exec /Volumes/SystemRoot{} "$@"\n'.format(real)
                wrapper_path = os.path.join(tools_dir, name)
                with open(wrapper_path, "w", encoding="utf-8") as handle:
                    handle.write(wrapper)
                os.chmod(wrapper_path, 0o755)
        cold_dir = os.path.join(ws, ".work", "tools-bin-cold")
        os.makedirs(cold_dir, exist_ok=True)
        cold_cargo = os.path.join(args.darwin_toolchain, "cargo")
        if os.path.exists(cold_cargo):
            cold_wrapper = "#!/bin/sh\n"
            cold_wrapper += "export CARGO_HOME=/Volumes/SystemRoot{}/.home/cold-cargo\n".format(case_dir)
            cold_wrapper += "export RUSTUP_HOME=/Volumes/SystemRoot{}\n".format(rustup_home)
            cold_wrapper += 'exec /Volumes/SystemRoot{} "$@"\n'.format(os.path.realpath(cold_cargo))
            cold_path = os.path.join(cold_dir, "cargo")
            with open(cold_path, "w", encoding="utf-8") as handle:
                handle.write(cold_wrapper)
            os.chmod(cold_path, 0o755)
    else:
        cargo_real = shutil.which("cargo", path=os.environ.get("PATH", DEFAULT_PATH))
        cargo_home = os.environ.get("CARGO_HOME", os.path.expanduser("~/.cargo"))
        rustup_home = os.environ.get("RUSTUP_HOME", "")
        guest_cargo = "/Volumes/SystemRoot" + cargo_real if cargo_real and cargo_real.startswith("/") else cargo_real
        cargo_wrapper = "#!/bin/sh\n"
        cargo_wrapper += "export CARGO_HOME=/Volumes/SystemRoot{}\n".format(cargo_home)
        if rustup_home:
            cargo_wrapper += "export RUSTUP_HOME=/Volumes/SystemRoot{}\n".format(rustup_home)
        cargo_wrapper += "exec {} \"$@\"\n".format(guest_cargo)
        wrapper_path = os.path.join(tools_dir, "cargo")
        with open(wrapper_path, "w", encoding="utf-8") as handle:
            handle.write(cargo_wrapper)
        os.chmod(wrapper_path, 0o755)
    script = guest_out_script(
        "R=\"$PWD\"\n"
        "export HOME=\"$R/.home/guesthome\"\n"
        "mkdir -p \"$HOME\"\n"
        "cd \"$R/.home/ws\"\n"
        "PATH=\"$R/.home/ws/.work/tools-bin:$PATH\"\n"
        "export PATH\n"
        "M=\"$R/.home/ws/tools/usr-hook/Cargo.toml\"\n"
        "cargo --version > \"$R/.home/out/cargo-version.out\" 2> \"$R/.home/out/cargo-version.err\"\n"
        "echo $? > \"$R/.home/out/cargo-version.rc\"\n"
        "rustc --version > \"$R/.home/out/rustc-version.out\" 2> \"$R/.home/out/rustc-version.err\"\n"
        "echo $? > \"$R/.home/out/rustc-version.rc\"\n"
        "curl --version > \"$R/.home/out/curl-version.out\" 2> \"$R/.home/out/curl-version.err\"\n"
        "echo $? > \"$R/.home/out/curl-version.rc\"\n"
        "curl -sS --max-time 20 -o /dev/null -w '%{http_code}' https://index.crates.io/config.json > \"$R/.home/out/curl-index.out\" 2> \"$R/.home/out/curl-index.err\"\n"
        "echo $? > \"$R/.home/out/curl-index.rc\"\n"
        "\"$R/.home/ws/.work/tools-bin-cold/cargo\" tree --target all -e normal,no-proc-macro --prefix none --format '{p}' --locked --manifest-path \"$M\" > \"$R/.home/out/cargo-tree-cold.out\" 2> \"$R/.home/out/cargo-tree-cold.err\"\n"
        "echo $? > \"$R/.home/out/cargo-tree-cold.rc\"\n"
        "cargo tree --offline --target all -e normal,no-proc-macro --prefix none --format '{p}' --locked --manifest-path \"$M\" > \"$R/.home/out/cargo-tree-offline.out\" 2> \"$R/.home/out/cargo-tree-offline.err\"\n"
        "echo $? > \"$R/.home/out/cargo-tree-offline.rc\"\n"
        "cargo metadata --format-version 1 --locked --manifest-path \"$M\" > \"$R/.home/out/cargo-metadata.out\" 2> \"$R/.home/out/cargo-metadata.err\"\n"
        "echo $? > \"$R/.home/out/cargo-metadata.rc\"\n"
        "sh bootstrap/xsh-run aarch64-apple-darwin bootstrap/xsh-runtime.lock tools/usr-hook/notices.xsh --check > \"$R/.home/out/notices.out\" 2> \"$R/.home/out/notices.err\"\n"
        "echo $? > \"$R/.home/out/notices.rc\"\n"
        "cargo tree --target all -e normal,no-proc-macro --prefix none --format '{p}' --locked --manifest-path \"$M\" > \"$R/.home/out/cargo-tree.out\" 2> \"$R/.home/out/cargo-tree.err\"\n"
        "echo $? > \"$R/.home/out/cargo-tree.rc\"\n"
    )
    guest = guest_run(args, case_dir, script, timeout, args.guest_backend)
    out = guest_read(case_dir, "notices.out")
    err = guest_read(case_dir, "notices.err")
    rc = guest_read(case_dir, "notices.rc")
    result = {
        "case_id": spec["case_id"],
        "target": "candidate",
        "kind": "usr",
        "guest": {
            "rc": guest["rc"],
            "timed_out": guest["timed_out"],
            "duration_ms": guest["duration_ms"],
            "stdout_sha256": sha256_bytes(guest["stdout"]),
            "stderr_sha256": sha256_bytes(guest["stderr"]),
            "stderr_preview": read_text(guest["stderr"])[-300:],
        },
        "notices_rc": int(rc.decode().strip()) if rc else None,
        "notices_stdout_sha256": sha256_bytes(out) if out is not None else "",
        "notices_stderr_sha256": sha256_bytes(err) if err is not None else "",
        "notices_stdout": read_text(out) if out is not None else None,
        "notices_stderr": read_text(err) if err is not None else None,
        "cargo_wrapper": cargo_wrapper,
        "cargo_version_rc": int(guest_read(case_dir, "cargo-version.rc").decode().strip()) if guest_read(case_dir, "cargo-version.rc") else None,
        "cargo_version_stdout": read_text(guest_read(case_dir, "cargo-version.out") or b""),
        "cargo_version_stderr": read_text(guest_read(case_dir, "cargo-version.err") or b""),
        "cargo_tree_rc": int(guest_read(case_dir, "cargo-tree.rc").decode().strip()) if guest_read(case_dir, "cargo-tree.rc") else None,
        "cargo_tree_stdout": read_text(guest_read(case_dir, "cargo-tree.out") or b"")[:2000],
        "cargo_tree_stderr": read_text(guest_read(case_dir, "cargo-tree.err") or b"")[-1500:],
        "rustc_version_rc": int(guest_read(case_dir, "rustc-version.rc").decode().strip()) if guest_read(case_dir, "rustc-version.rc") else None,
        "rustc_version_stdout": read_text(guest_read(case_dir, "rustc-version.out") or b""),
        "rustc_version_stderr": read_text(guest_read(case_dir, "rustc-version.err") or b"")[-600:],
        "curl_version_rc": int(guest_read(case_dir, "curl-version.rc").decode().strip()) if guest_read(case_dir, "curl-version.rc") else None,
        "curl_version_stdout": read_text(guest_read(case_dir, "curl-version.out") or b"")[:400],
        "curl_version_stderr": read_text(guest_read(case_dir, "curl-version.err") or b"")[-600:],
        "curl_index_rc": int(guest_read(case_dir, "curl-index.rc").decode().strip()) if guest_read(case_dir, "curl-index.rc") else None,
        "curl_index_stdout": read_text(guest_read(case_dir, "curl-index.out") or b"")[:400],
        "curl_index_stderr": read_text(guest_read(case_dir, "curl-index.err") or b"")[-600:],
        "cargo_prefetch": prefetch,
        "cargo_tree_cold_rc": int(guest_read(case_dir, "cargo-tree-cold.rc").decode().strip()) if guest_read(case_dir, "cargo-tree-cold.rc") else None,
        "cargo_tree_cold_stdout": read_text(guest_read(case_dir, "cargo-tree-cold.out") or b"")[:400],
        "cargo_tree_cold_stderr": read_text(guest_read(case_dir, "cargo-tree-cold.err") or b"")[-800:],
        "cargo_tree_offline_rc": int(guest_read(case_dir, "cargo-tree-offline.rc").decode().strip()) if guest_read(case_dir, "cargo-tree-offline.rc") else None,
        "cargo_tree_offline_stdout": read_text(guest_read(case_dir, "cargo-tree-offline.out") or b"")[:600],
        "cargo_tree_offline_stderr": read_text(guest_read(case_dir, "cargo-tree-offline.err") or b"")[-1200:],
        "cargo_metadata_rc": int(guest_read(case_dir, "cargo-metadata.rc").decode().strip()) if guest_read(case_dir, "cargo-metadata.rc") else None,
        "cargo_metadata_stdout_bytes": len(guest_read(case_dir, "cargo-metadata.out") or b""),
        "cargo_metadata_stderr": read_text(guest_read(case_dir, "cargo-metadata.err") or b"")[-1200:],
    }
    cache = os.path.join(case_dir, ".home", "guesthome", ".cache", "usr-xsh")
    asset = os.path.join(cache, assets["xsh_runtime_aarch64_apple_darwin"]["sha256"])
    if os.path.isfile(asset):
        result["xsh_asset_bytes"] = os.path.getsize(asset)
        result["xsh_asset_sha256"] = sha256_file(asset)
    ok = result["notices_rc"] == 0 and not guest["timed_out"] and out == b"" and err == b"" and result.get("xsh_asset_sha256") == assets["xsh_runtime_aarch64_apple_darwin"]["sha256"]
    result["status"] = STATUS_PASS if ok else "incorrect"
    result["error"] = "" if ok else "hook_notices mismatch"
    return result


def candidate_sync(spec, args, work, usr_tree, timeout):
    case_dir, ws = make_guest_case(args, work, usr_tree, spec["case_id"])
    write_guest_out(case_dir)
    script = guest_out_script(
        "R=\"$PWD\"\n"
        "W=\"$R/.home/ws\"\n"
        "export HOME=\"$R/.home/guesthome\"\n"
        "mkdir -p \"$HOME\"\n"
        "cd \"$W\"\n"
        "mkdir -p .work/tmp .work/ci-home .work/applications\n"
        "( sh tools/sync/github-release.sh pnpm --github-output \"$W/.work/tmp/gh-output\" ) > \"$R/.home/out/step-a.out\" 2> \"$R/.home/out/step-a.err\"\n"
        "echo $? > \"$R/.home/out/step-a.rc\"\n"
        "metadata=$(sed -n 's/^result=//p' \"$W/.work/tmp/gh-output\")\n"
        "( HOME=\"$W/.work/ci-home\" XDG_CONFIG_HOME=\"$W/.work/ci-home/.config\" TMPDIR=\"$W/.work/tmp\" SYNC_TOLERATE=\"tool:agent-browser,tool:ffmpeg,tool:python3,tool:zzz,kache\" SYNC_APPLICATIONS_DIR=\"$W/.work/applications\" GHOSTTY_APPLICATIONS_DIR=\"$W/.work/applications\" USR_PNPM_RELEASE_METADATA=\"$metadata\" sh sync ) > \"$R/.home/out/step-b.out\" 2> \"$R/.home/out/step-b.err\"\n"
        "echo $? > \"$R/.home/out/step-b.rc\"\n"
    )
    guest = guest_run(args, case_dir, script, timeout, args.guest_backend)
    out_a = guest_read(case_dir, "step-a.out") or b""
    err_a = guest_read(case_dir, "step-a.err") or b""
    rc_a = guest_read(case_dir, "step-a.rc")
    out_b = guest_read(case_dir, "step-b.out") or b""
    err_b = guest_read(case_dir, "step-b.err") or b""
    rc_b = guest_read(case_dir, "step-b.rc")
    gh_path = os.path.join(ws, ".work", "tmp", "gh-output")
    gh_text = ""
    if os.path.isfile(gh_path):
        with open(gh_path, "r", encoding="utf-8", errors="replace") as handle:
            gh_text = handle.read()
    parsed, raw_metadata, problem = gh_metadata(gh_text)
    ci_home = os.path.join(ws, ".work", "ci-home")
    result = {
        "case_id": spec["case_id"],
        "target": "candidate",
        "kind": "usr",
        "guest": {"rc": guest["rc"], "timed_out": guest["timed_out"], "duration_ms": guest["duration_ms"], "stdout_sha256": sha256_bytes(guest["stdout"]), "stderr_sha256": sha256_bytes(guest["stderr"]), "stderr_preview": read_text(guest["stderr"])[-300:]},
        "step_a_rc": int(rc_a.decode().strip()) if rc_a else None,
        "step_a_stdout_sha256": sha256_bytes(out_a),
        "step_a_stderr_sha256": sha256_bytes(err_a),
        "step_a_stderr_preview": read_text(err_a)[-400:],
        "step_b_rc": int(rc_b.decode().strip()) if rc_b else None,
        "step_b_stdout_sha256": sha256_bytes(out_b),
        "step_b_stderr_sha256": sha256_bytes(err_b),
        "step_b_stderr_preview": read_text(err_b)[-400:],
        "gh_output_sha256": sha256_bytes(gh_text.encode("utf-8")),
        "metadata_sha256": sha256_bytes(json.dumps(parsed, sort_keys=True, separators=(",", ":")).encode("utf-8")) if parsed is not None else "",
        "metadata_problem": problem,
        "report": sync_report_digest(out_b, err_b, ws, ci_home, "/Volumes/SystemRoot" + ws),
    }
    ok = result["step_a_rc"] == 0 and result["step_b_rc"] == 0 and parsed is not None and not guest["timed_out"]
    result["status"] = STATUS_PASS if ok else "incorrect"
    result["error"] = "" if ok else "sync mismatch"
    return result


def library_diagnostics(args, case_dir, ws, assets):
    diag = {}
    alive = guest_run(
        args,
        case_dir,
        guest_out_script("echo alive > \"$PWD/.home/out/diag-alive.txt\"\n"),
        60.0,
        args.guest_backend,
    )
    diag["alive"] = {
        "guest_rc": alive["rc"],
        "timed_out": alive["timed_out"],
        "duration_ms": alive["duration_ms"],
        "marker": guest_read(case_dir, "diag-alive.txt") is not None,
        "guest_stderr_preview": read_text(alive["stderr"])[-300:],
    }
    plain = guest_run(
        args,
        case_dir,
        guest_out_script(
            "R=\"$PWD\"\n"
            "W=\"$R/.home/ws\"\n"
            "export HOME=\"$R/.home/guesthome\"\n"
            "mkdir -p \"$HOME\"\n"
            "cd \"$W\"\n"
            "sh bootstrap/xsh-run aarch64-apple-darwin bootstrap/xsh-runtime.lock tools/sync/test_runtime_driver.xsh > \"$R/.home/out/diag-plain.out\" 2> \"$R/.home/out/diag-plain.err\"\n"
            "echo $? > \"$R/.home/out/diag-plain.rc\"\n"
        ),
        90.0,
        args.guest_backend,
    )
    diag["plain_driver"] = probe_record(plain, case_dir, "diag-plain")
    ca_script = guest_out_script(
        "{ ls -l /etc/ssl/cert.pem /etc/ssl/certs/ca-certificates.crt /System/Library/OpenSSL/certs 2>&1; head -c 200 /etc/ssl/cert.pem 2>&1; } > \"$PWD/.home/out/diag-ca.out\"\n"
    )
    ca_guest = guest_run(args, case_dir, ca_script, 60.0, args.guest_backend)
    ca_out = guest_read(case_dir, "diag-ca") or b""
    diag["guest_ca"] = {
        "guest_rc": ca_guest["rc"],
        "timed_out": ca_guest["timed_out"],
        "duration_ms": ca_guest["duration_ms"],
        "stdout": read_text(ca_out)[:800],
        "guest_stderr_preview": read_text(ca_guest["stderr"])[-300:],
    }
    host_ca = ""
    for candidate in ("/etc/ssl/certs/ca-certificates.crt", "/etc/ssl/cert.pem"):
        if os.path.isfile(candidate):
            host_ca = candidate
            break
    staged_ca = ""
    if host_ca:
        staged_ca = os.path.join(case_dir, "diag-ca-certificates.crt")
        shutil.copyfile(host_ca, staged_ca)
    diag["host_ca_source"] = host_ca
    asset_guest = "/Volumes/SystemRoot" + os.path.join(
        case_dir, ".home", "guesthome", ".cache", "usr-xsh", assets["xsh_runtime_aarch64_apple_darwin"]["sha256"]
    )

    def library_probe(name, home_name, extra_env, timeout_seconds):
        script = guest_out_script(
            "R=\"$PWD\"\n"
            "W=\"$R/.home/ws\"\n"
            "export HOME=\"$R/.home/" + home_name + "\"\n"
            "mkdir -p \"$HOME\"\n"
            "cd \"$W\"\n"
            "SYNC_XSH_ASSET=\"" + asset_guest + "\" " + extra_env + " sh -x \"$W/bootstrap/xsh-library-run\" aarch64-apple-darwin \"$W/bootstrap/xsh-runtime.lock\" \"$W/bootstrap/xsh-library.lock\" tools/sync/test_runtime_driver.xsh > \"$R/.home/out/" + name + ".out\" 2> \"$R/.home/out/" + name + ".err\"\n"
            "echo $? > \"$R/.home/out/" + name + ".rc\"\n"
        )
        return probe_record(guest_run(args, case_dir, script, timeout_seconds, args.guest_backend), case_dir, name)

    diag["cert_guest"] = library_probe("diag-cert-guest", "cert-home-guest", "SSL_CERT_FILE=/etc/ssl/cert.pem", 60.0)
    if staged_ca:
        diag["cert_host"] = library_probe(
            "diag-cert-host",
            "cert-home-host",
            "SSL_CERT_FILE=/Volumes/SystemRoot" + staged_ca,
            60.0,
        )
    asset_zip = os.path.join(case_dir, "diag-buildlib.zip")
    fetched = host_fetch_verified(
        assets["buildlib_xsh_archive"]["url"],
        asset_zip,
        assets["buildlib_xsh_archive"]["bytes"],
        assets["buildlib_xsh_archive"]["sha256"],
    )
    diag["preseed_fetch_error"] = fetched
    if not fetched:
        diag["preseed_library"] = library_probe(
            "diag-preseed",
            "preseed-home",
            "SYNC_XSH_LIBRARY_ASSET=/Volumes/SystemRoot" + asset_zip,
            60.0,
        )
    return diag


def candidate_library(spec, args, work, usr_tree, timeout, assets):
    case_dir, ws = make_guest_case(args, work, usr_tree, spec["case_id"])
    write_guest_out(case_dir)
    timeout = min(timeout, 120.0)
    script = guest_out_script(
        "R=\"$PWD\"\n"
        "W=\"$R/.home/ws\"\n"
        "export HOME=\"$R/.home/guesthome\"\n"
        "mkdir -p \"$HOME\"\n"
        "cd \"$W\"\n"
        "sh \"$W/bootstrap/xsh-library-run\" aarch64-apple-darwin \"$W/bootstrap/xsh-runtime.lock\" \"$W/bootstrap/xsh-library.lock\" tools/sync/test_runtime_driver.xsh > \"$R/.home/out/lib.out\" 2> \"$R/.home/out/lib.err\"\n"
        "echo $? > \"$R/.home/out/lib.rc\"\n"
    )
    guest = guest_run(args, case_dir, script, timeout, args.guest_backend)
    out = guest_read(case_dir, "lib.out")
    err = guest_read(case_dir, "lib.err")
    rc = guest_read(case_dir, "lib.rc")
    cache = os.path.join(case_dir, ".home", "guesthome", ".cache", "usr-xsh")
    guest_cache = "/Volumes/SystemRoot" + cache
    stdout_norm = library_stdout_norm(out or b"", cache, guest_cache)
    result = {
        "case_id": spec["case_id"],
        "target": "candidate",
        "kind": "usr",
        "guest": {"rc": guest["rc"], "timed_out": guest["timed_out"], "duration_ms": guest["duration_ms"], "stdout_sha256": sha256_bytes(guest["stdout"]), "stderr_sha256": sha256_bytes(guest["stderr"]), "stderr_preview": read_text(guest["stderr"])[-300:]},
        "library_rc": int(rc.decode().strip()) if rc else None,
        "stdout_sha256": sha256_bytes(out) if out is not None else "",
        "stderr_sha256": sha256_bytes(err) if err is not None else "",
        "stderr_preview": read_text(err)[-400:] if err is not None else "",
        "stdout_norm": stdout_norm,
        "cache": check_library_cache(os.path.join(case_dir, ".home", "guesthome"), assets),
    }
    ok = result["library_rc"] == 0 and not guest["timed_out"] and err == b"" and result["cache"]["ok"] and len(stdout_norm["lines"]) == 2
    if not ok:
        result["diagnostics"] = library_diagnostics(args, case_dir, ws, assets)
    result["status"] = STATUS_PASS if ok else "incorrect"
    result["error"] = "" if ok else "library bootstrap mismatch"
    return result


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", choices=("oracle", "candidate"), required=True)
    parser.add_argument("--usr-archive", required=True)
    parser.add_argument("--cases", default="")
    parser.add_argument("--out", required=True)
    parser.add_argument("--work", default="")
    parser.add_argument("--runtime-root", default="/opt/darling")
    parser.add_argument("--launcher", default=os.path.join(REPO, "launcher", "macos27.py"))
    parser.add_argument("--mode", default="nonroot")
    parser.add_argument("--guest-backend", choices=("launcher", "exec"), default="launcher")
    parser.add_argument("--guest-shell", default="")
    parser.add_argument("--toolchain-bin", default="")
    parser.add_argument("--cargo-home", default="")
    parser.add_argument("--darwin-toolchain", default="", help="directory with Darwin cargo/rustc to stage into the guest for usr.suite.hook_notices.v1")
    parser.add_argument("--timeout-scale", type=float, default=1.0)
    parser.add_argument("--keep-workspace", action="store_true")
    args = parser.parse_args(argv)
    args.usr_archive = os.path.abspath(args.usr_archive)
    args.out = os.path.abspath(args.out)
    args.launcher = os.path.abspath(args.launcher)
    args.exec_backend_options = {"precreate_prefix": os.environ.get("USR_SHARED_PREFIX_PRECREATE", "1") != "0"}
    cases = load_cases()
    ok, archive_digest = verify_archive(args.usr_archive, cases["source"])
    if not ok:
        print(json.dumps({"error": "usr archive digest mismatch", "sha256": archive_digest}), file=sys.stderr)
        return 2
    selected = [case for case in cases["cases"] if not args.cases or case["case_id"] in args.cases.split(",")]
    if args.target == "candidate":
        default_work = os.path.join("/tmp", "usr-cases-candidate")
    else:
        default_work = os.path.join(REPO, ".work", "tmp", "usr-cases-" + args.target)
    work = os.path.abspath(args.work or default_work)
    os.makedirs(work, exist_ok=True)
    manifest_ids = find_test_manifest(cases, args)
    results = []
    if args.target == "oracle":
        if os.uname().sysname != "Darwin":
            print(json.dumps({"error": "oracle target runs natively on the macOS oracle host"}), file=sys.stderr)
            return 2
        tree = os.path.join(work, "usr-tree")
        if os.path.isdir(tree):
            shutil.rmtree(tree)
        extract_tree(args.usr_archive, tree)
        toolbin = args.toolchain_bin or os.path.join(os.path.expanduser("~"), ".rustup", "toolchains", "1.100.1-aarch64-apple-darwin", "bin")
        env = host_toolchain_env(toolbin)
        for spec in selected:
            timeout = spec["timeout_sec"] * args.timeout_scale
            case_work = os.path.join(work, "work-" + spec["case_id"])
            ws = os.path.join(case_work, "ws")
            if os.path.exists(ws):
                shutil.rmtree(ws)
            os.makedirs(case_work, exist_ok=True)
            shutil.copytree(tree, ws, symlinks=True)
            if spec["case_id"] == "usr.suite.hook_release.v1":
                entry = oracle_run_hook_release(spec, ws, case_work, env, timeout)
            elif spec["case_id"] == "usr.suite.hook_notices.v1":
                entry = oracle_run_hook_notices(spec, ws, case_work, env, timeout, cases["pinned_assets"])
            elif spec["case_id"] == "usr.suite.sync_fresh_home.v1":
                entry = oracle_run_sync(spec, ws, case_work, env, timeout)
            else:
                entry = oracle_run_library(spec, ws, case_work, env, timeout, cases["pinned_assets"])
            entry["source_manifest_sha256"] = cases["source"]["tree_manifest_sha256"]
            results.append(entry)
            if not args.keep_workspace:
                shutil.rmtree(case_work, ignore_errors=True)
    else:
        tree = os.path.join(work, "usr-tree")
        if os.path.isdir(tree):
            shutil.rmtree(tree)
        extract_tree(args.usr_archive, tree)
        if not args.guest_shell:
            args.guest_shell = build_guest_shell(work, os.path.join(HERE, "guest_shell.c"))
        for spec in selected:
            timeout = spec["timeout_sec"] * args.timeout_scale
            if spec["case_id"] == "usr.suite.hook_release.v1":
                entry = candidate_hook_release(spec, args, work, tree, timeout, manifest_ids)
            elif spec["case_id"] == "usr.suite.hook_notices.v1":
                entry = candidate_hook_notices(spec, args, work, tree, timeout, cases["pinned_assets"])
            elif spec["case_id"] == "usr.suite.sync_fresh_home.v1":
                entry = candidate_sync(spec, args, work, tree, timeout)
            else:
                entry = candidate_library(spec, args, work, tree, timeout, cases["pinned_assets"])
            entry["source_manifest_sha256"] = cases["source"]["tree_manifest_sha256"]
            results.append(entry)
    doc = {
        "schema": "action-macos-27.results.v1",
        "target": args.target,
        "suite": "usr",
        "source_commit": cases["source"]["commit"],
        "source_archive_sha256": cases["source"]["archive_sha256"],
        "results": results,
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as handle:
        json.dump(doc, handle, indent=2, sort_keys=True)
        handle.write("\n")
    counts = {}
    for entry in results:
        counts[entry["status"]] = counts.get(entry["status"], 0) + 1
        if entry["status"] != STATUS_PASS:
            guest = entry.get("guest") or {}
            print(json.dumps({
                "case_id": entry["case_id"],
                "status": entry["status"],
                "error": entry.get("error"),
                "guest_rc": guest.get("rc"),
                "guest_stderr": str(guest.get("stderr_preview") or "")[-400:],
                "notices_rc": entry.get("notices_rc"),
                "notices_stdout": str(entry.get("notices_stdout") or "")[:300],
                "notices_stderr": str(entry.get("notices_stderr") or "")[-600:],
                "step_a_rc": entry.get("step_a_rc"),
                "step_a_stderr": str(entry.get("step_a_stderr_preview") or "")[-400:],
                "step_b_rc": entry.get("step_b_rc"),
                "step_b_stderr": str(entry.get("step_b_stderr_preview") or "")[-400:],
                "metadata_problem": entry.get("metadata_problem"),
                "report": {k: entry.get("report", {}).get(k) for k in ("summary_lines", "progress_count", "stderr_tail")} if isinstance(entry.get("report"), dict) else None,
                "stdout_norm": entry.get("stdout_norm"),
                "cache": entry.get("cache"),
            }, sort_keys=True)[:2000])
    print(json.dumps({"out": args.out, "target": args.target, "counts": counts}, sort_keys=True))
    return 0 if all(entry["status"] == STATUS_PASS for entry in results) else 1


if __name__ == "__main__":
    sys.exit(main())
