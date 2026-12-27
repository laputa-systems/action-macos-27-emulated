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

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cases  # noqa: E402

RESULT_SCHEMA = "action-macos-27.xsh-suite-result.v1"
UPSTREAM_TEST_ENV = {"XSH_CODEGEN": "llvm", "XSH_DEV_LINKER": "system"}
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


def ensure_checkout_marker(root, spec_source=None):
    marker = os.path.join(root, ".git")
    if not os.path.exists(marker):
        os.makedirs(marker, exist_ok=True)
    if spec_source:
        docs = os.path.join(root, "docs")
        os.makedirs(docs, exist_ok=True)
        spec = os.path.join(docs, "SPEC.md")
        if not os.path.exists(spec) and os.path.isfile(spec_source):
            shutil.copyfile(spec_source, spec)


def guest_visible(path):
    return GUEST_VISIBLE_HOST_ROOT + os.path.abspath(path)


def link_tree(source, dest, skip_names=("target", ".work")):
    os.makedirs(dest, exist_ok=True)
    for root, dirs, files in os.walk(source):
        rel = os.path.relpath(root, source)
        if rel == ".":
            dirs[:] = [d for d in dirs if d not in skip_names]
        target_dir = dest if rel == "." else os.path.join(dest, rel)
        os.makedirs(target_dir, exist_ok=True)
        for name in files:
            src = os.path.join(root, name)
            dst = os.path.join(target_dir, name)
            try:
                os.link(src, dst)
            except OSError:
                shutil.copyfile(src, dst)
                shutil.copymode(src, dst)


def prepare_guest_prefix(case_dir, runtime_root, source, products_dir, extra_env=()):
    home = os.path.join(case_dir, ".home")
    tmp = os.path.join(case_dir, ".tmp")
    env = dict(os.environ)
    env.update({"HOME": home, "TMPDIR": tmp, "LANG": "C.UTF-8", "DARLING_NONROOT": "1"})
    for name, value in extra_env:
        env[name] = value
    prefix = os.path.join(home, ".darling")
    if not os.path.isdir(prefix):
        subprocess.run([os.path.join(runtime_root, "bin", "darling"), "prefix", "create"], cwd=case_dir, env=env,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
    tree = os.path.join(prefix, "private", GUEST_SOURCE_ROOT.lstrip("/"))
    if not os.path.isdir(os.path.join(tree, "tests")):
        link_tree(source, tree)
        os.makedirs(os.path.join(tree, ".work", "tmp"), exist_ok=True)
    if products_dir:
        product_dest = os.path.join(tree, "target", "aarch64-apple-darwin", "verification")
        os.makedirs(product_dest, exist_ok=True)
        for name in PRODUCTS:
            src = os.path.join(products_dir, name)
            dst = os.path.join(product_dest, name)
            if os.path.isfile(src) and not os.path.exists(dst):
                shutil.copyfile(src, dst)
                os.chmod(dst, 0o755)
    return tree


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


def run_rust_case(case, args, manifest, manifest_sha, artifacts, out_dir):
    case_id = case["case_id"]
    runs = []
    per_test = {}
    skipped_reasons = {}
    error = ""
    case_dir = None
    env_extra = list(UPSTREAM_TEST_ENV.items())
    if args.mode == "guest":
        case_dir = prepare_case_dir(args.case_dir_root, case["short"])
        prepare_guest_prefix(case_dir, args.runtime_root, args.source, args.products_dir, env_extra)
        ensure_checkout_marker(args.case_dir_root, os.path.join(args.source, "docs", "SPEC.md"))
    environment = dict(env_extra)
    for target_kind, target_name in case["targets"]:
        key = cases.test_binary_key(target_kind, target_name, case["package"])
        artifact = artifacts.get((case["package"], target_kind, key))
        if artifact is None:
            raise SystemExit(f"{case_id}: no built executable for {target_kind} {key}")
        exe = artifact["executable"]
        binary_args = case["binary_args"].get(key, []) if target_kind == "test" else []
        if args.mode == "guest":
            staged = stage_binary(case_dir, key, exe)
            res = run_loader(args.loader, args.runtime_root, case_dir, "./bin/" + key, binary_args, case["timeout_sec"], env_extra)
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
            "stdout_tail": text[-2000:] if res["rc"] != 0 else "",
            "stderr_tail": res["stderr"].decode("utf-8", "replace")[-2000:] if res["rc"] != 0 else "",
        })
    if case_dir:
        shutil.rmtree(case_dir, ignore_errors=True)
    return finalize_result(case, manifest, manifest_sha, per_test, skipped_reasons, runs, error, args, "rust", environment)


def run_script_case(case, args, manifest, manifest_sha, out_dir):
    case_id = case["case_id"]
    files = sorted(glob.glob(os.path.join(args.source, case["glob"])))
    rel_files = [os.path.relpath(p, args.source).replace(os.sep, "/") for p in files]
    if args.mode == "guest":
        rel_files = [guest_visible(os.path.join(args.source, rel)) for rel in rel_files]
    events_path = os.path.join(tempfile.mkdtemp(prefix="xsht-events-"), "events.jsonl")
    per_test = {}
    skipped_reasons = {}
    runs = []
    error = ""
    case_dir = None
    env_extra = list(UPSTREAM_TEST_ENV.items())
    environment = dict(UPSTREAM_TEST_ENV)
    if args.mode == "guest":
        case_dir = prepare_case_dir(args.case_dir_root, case["short"])
        prepare_guest_prefix(case_dir, args.runtime_root, args.source, args.products_dir, env_extra)
        ensure_checkout_marker(args.case_dir_root, os.path.join(args.source, "docs", "SPEC.md"))
        stage_binary(case_dir, "xsht", args.xsht)
        if args.xsh:
            stage_binary(case_dir, "xsh", args.xsh)
        events_path = os.path.join(case_dir, ".tmp", "events.jsonl")
        if os.path.exists(events_path):
            os.remove(events_path)
        environment["TMPDIR"] = os.path.join(case_dir, ".tmp")
        res = run_loader(args.loader, args.runtime_root, case_dir, "./bin/xsht",
                         ["test", "--events-jsonl", guest_visible(events_path), *rel_files],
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
        "stdout_tail": text[-2000:] if res["rc"] != 0 else "",
        "stderr_tail": res["stderr"].decode("utf-8", "replace")[-2000:] if res["rc"] != 0 else "",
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
    parser.add_argument("--mode", choices=("host", "guest"), required=True)
    parser.add_argument("--source", required=True)
    parser.add_argument("--artifacts", required=True)
    parser.add_argument("--xsht", required=True)
    parser.add_argument("--xsh", default="")
    parser.add_argument("--manifests", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--only", default="")
    parser.add_argument("--case-dir-root", default="/tmp/f401")
    parser.add_argument("--tmpdir", default="")
    parser.add_argument("--cwd-root", default="", help="short-path clone of the source tree used as the host-run working directory")
    parser.add_argument("--loader", default="/work/runtime/loader/loader.py")
    parser.add_argument("--products-dir", default="/tmp/f4-01/xsh-src/target/aarch64-apple-darwin/verification")
    parser.add_argument("--guest-source-root", default="")
    parser.add_argument("--runtime-root", default="/opt/darling-user")
    args = parser.parse_args()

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
