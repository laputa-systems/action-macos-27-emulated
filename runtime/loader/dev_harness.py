#!/usr/bin/env python3
"""Development-only harness: run F1-gated fixtures through runtime/loader/loader.py inside a container."""

from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

F1_CASES = [
    "cli.macho.hello.v1",
    "cli.macho.exit_zero.v1",
    "cli.macho.exit_nonzero.v1",
    "cli.macho.exit_boundary.v1",
    "cli.macho.argv_env.v1",
    "cli.macho.cwd.v1",
    "cli.macho.self_hash.v1",
    "cli.macho.stdio_binary.v1",
    "cli.macho.stdin_hash_empty.v1",
    "cli.macho.stdin_hash_binary.v1",
    "cli.macho.dylib_dlopen.v1",
    "cli.macho.dylib_rpath.v1",
    "cli.signal.sigterm.v1",
    "cli.signal.sigint.v1",
    "cli.signal.handler_usr1.v1",
    "cli.signal.child_kill_wait.v1",
    "cli.signal.sigpipe_ignored.v1",
    "packaging.macho_validate_hello.v1",
    "packaging.macho_validate_truncated.v1",
    "packaging.macho_validate_elf.v1",
]


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(262144), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_tsv(path):
    with open(path, newline="", encoding="utf-8") as handle:
        return {row["case_id"]: row for row in csv.DictReader(handle, delimiter="\t")}


def stage_case(fixtures_dir, dest):
    os.makedirs(dest, exist_ok=True)
    shutil.copytree(os.path.join(fixtures_dir, "bin"), os.path.join(dest, "bin"), dirs_exist_ok=True)
    shutil.copytree(os.path.join(fixtures_dir, "malformed"), os.path.join(dest, "malformed"), dirs_exist_ok=True)
    return dest


def loader_env(case_dir):
    return {
        "PATH": os.environ.get("PATH", "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"),
        "LANG": "C.UTF-8",
        "HOME": case_dir,
        "GITHUB_TOKEN": "dev-fake-token-must-not-leak",
        "ACTIONS_RUNTIME_TOKEN": "dev-fake-runtime-token-must-not-leak",
        "SSH_AUTH_SOCK": "/nonexistent/dev.sock",
    }


def run_loader(loader_py, runtime_root, case_dir, argv, env_pairs, stdin_bytes, timeout, allow_privileged,
               mode, extra_opts=None, keep_running=False):
    cmd = [
        sys.executable,
        loader_py,
        "--runtime-root",
        runtime_root,
        "--case-dir",
        case_dir,
        "--timeout",
        str(timeout),
        "--mode",
        mode,
    ]
    if allow_privileged:
        cmd.append("--allow-privileged")
    if extra_opts:
        cmd.extend(extra_opts)
    if keep_running:
        cmd.append("--keep-running")
    for key, value in sorted(env_pairs.items()):
        cmd.extend(["--env", "{}={}".format(key, value)])
    cmd.append("--")
    cmd.extend(argv)
    started = time.monotonic()
    proc = subprocess.run(
        cmd,
        cwd=case_dir,
        env=loader_env(case_dir),
        input=stdin_bytes,
        capture_output=True,
        timeout=float(timeout) + 20.0,
    )
    elapsed_ms = round((time.monotonic() - started) * 1000.0, 3)
    return proc, elapsed_ms


def precreate_prefix(launcher, case_dir, allow_privileged, mode):
    home = os.path.join(case_dir, ".home")
    tmp = os.path.join(case_dir, ".tmp")
    os.makedirs(home, exist_ok=True)
    os.makedirs(tmp, exist_ok=True)
    env = {
        "PATH": os.environ.get("PATH", "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"),
        "HOME": home,
        "TMPDIR": tmp,
        "LANG": "C.UTF-8",
    }
    if mode == "rootless":
        env["DARLING_ROOTLESS"] = "1"
    elif mode == "nonroot" or (mode == "auto" and not (os.geteuid() == 0 and allow_privileged)):
        env["DARLING_NONROOT"] = "1"
    started = time.monotonic()
    proc = subprocess.run([launcher, "prefix", "create"], cwd=case_dir, env=env, capture_output=True, timeout=15)
    return {
        "rc": proc.returncode,
        "stderr": proc.stderr.decode("utf-8", "replace").strip(),
        "elapsed_ms": round((time.monotonic() - started) * 1000.0, 3),
    }


def compare_case(case_id, row, oracle_dir, loader_py, runtime_root, case_dir, allow_privileged, mode, keep_running=False):
    receipt_path = os.path.join(oracle_dir, case_id + ".json")
    with open(receipt_path, "r", encoding="utf-8") as handle:
        receipt = json.load(handle)
    args = json.loads(row["argv_json"]) if row["argv_json"] else []
    argv = ["./" + row["fixture"].replace(os.sep, "/")] + [str(a) for a in args]
    env_pairs = json.loads(row["env_json"]) if row["env_json"] else {}
    stdin_bytes = base64.b64decode(row["stdin_b64"]) if row["stdin_b64"] else b""
    timeout = float(row["timeout_sec"])
    proc, elapsed_ms = run_loader(
        loader_py, runtime_root, case_dir, argv, env_pairs, stdin_bytes, timeout, allow_privileged, mode,
        keep_running=keep_running,
    )
    normalize = [token for token in row["normalize"].split(";") if token]
    rc = proc.returncode
    if rc < 0:
        exit_code, signal_value = None, -rc
    elif "signal_shell_exit" in normalize and rc > 128:
        exit_code, signal_value = None, rc - 128
    else:
        exit_code, signal_value = rc, None
    stdout_sha = sha256_bytes(proc.stdout)
    stderr_sha = sha256_bytes(proc.stderr)
    fixture_after = sha256_file(os.path.join(case_dir, row["fixture"]))
    aux_modified = []
    aux_files = [p for p in row["aux_files"].split(";") if p]
    aux_hashes = [p for p in row["aux_sha256"].split(";") if p]
    for rel, expected in zip(aux_files, aux_hashes):
        path = os.path.join(case_dir, rel)
        actual = sha256_file(path) if os.path.exists(path) else "missing"
        if actual != expected:
            aux_modified.append(rel)
    matches = {
        "exit_code": exit_code == receipt["exit_code"],
        "signal": signal_value == receipt["signal"],
        "stdout": stdout_sha == receipt["stdout_sha256"],
        "stderr": stderr_sha == receipt["stderr_sha256"],
        "fixture_unmodified": fixture_after == row["fixture_sha256"] and not aux_modified,
    }
    result = {
        "case_id": case_id,
        "loader_rc": rc,
        "exit_code": exit_code,
        "signal": signal_value,
        "oracle_exit_code": receipt["exit_code"],
        "oracle_signal": receipt["signal"],
        "stdout_sha256": stdout_sha,
        "oracle_stdout_sha256": receipt["stdout_sha256"],
        "stderr_sha256": stderr_sha,
        "oracle_stderr_sha256": receipt["stderr_sha256"],
        "duration_ms": elapsed_ms,
        "matches": matches,
        "all_match": all(matches.values()),
    }
    if not matches["stdout"]:
        oracle_stdout = base64.b64decode(receipt["stdout_b64"])
        result["stdout_actual_excerpt"] = proc.stdout[:300].decode("utf-8", "replace")
        result["stdout_oracle_excerpt"] = oracle_stdout[:300].decode("utf-8", "replace")
    if not matches["stderr"]:
        oracle_stderr = base64.b64decode(receipt["stderr_b64"])
        result["stderr_actual_excerpt"] = proc.stderr[:400].decode("utf-8", "replace")
        result["stderr_oracle_excerpt"] = oracle_stderr[:400].decode("utf-8", "replace")
    return result


def extra_probes(loader_py, runtime_root, case_dir, allow_privileged, mode):
    extras = {}
    refusal_targets = [
        ("./bin/does_not_exist", 3, "fixture_missing"),
        ("./malformed/elf_stub.bin", 6, "fixture_elf_rejected"),
        ("./malformed/truncated.macho", 7, "fixture_macho_truncated"),
    ]
    refusals = []
    for argv0, expected_rc, reason in refusal_targets:
        proc, elapsed_ms = run_loader(
            loader_py, runtime_root, case_dir, [argv0], {}, b"", 5, allow_privileged, mode
        )
        stderr = proc.stderr.decode("utf-8", "replace")
        refusals.append(
            {
                "guest_path": argv0,
                "rc": proc.returncode,
                "expected_rc": expected_rc,
                "stderr": stderr.strip(),
                "reason_ok": reason in stderr,
                "no_stdout": proc.stdout == b"",
                "duration_ms": elapsed_ms,
            }
        )
    extras["malformed_refusals"] = refusals

    proc, elapsed_ms = run_loader(
        loader_py, runtime_root, case_dir, ["./bin/hang_probe"], {}, b"", 1, allow_privileged, mode
    )
    time.sleep(0.3)
    ps = subprocess.run(["ps", "-eo", "pid,command"], capture_output=True, text=True)
    lingering = case_dir in ps.stdout or "bin/hang_probe" in ps.stdout
    extras["timeout_hang_probe"] = {
        "rc": proc.returncode,
        "duration_ms": elapsed_ms,
        "stderr": proc.stderr.decode("utf-8", "replace").strip(),
        "lingering_process": lingering,
    }

    proc, elapsed_ms = run_loader(
        loader_py,
        runtime_root,
        case_dir,
        ["./bin/argv_env"],
        {"F0_ALPHA": "one", "F0_EMPTY": ""},
        b"",
        20,
        allow_privileged,
        mode,
    )
    out = proc.stdout.decode("utf-8", "replace")
    expected_lines = [
        "env.F0_ALPHA.len=3",
        "env.F0_ALPHA.hex=6f6e65",
        "env.F0_EMPTY.len=0",
        "env.F0_EMPTY.hex=",
        "env.GITHUB_TOKEN=absent",
        "env.ACTIONS_RUNTIME_TOKEN=absent",
        "env.SSH_AUTH_SOCK=absent",
    ]
    extras["env_allowlist_argv_env"] = {
        "rc": proc.returncode,
        "stderr": proc.stderr.decode("utf-8", "replace").strip(),
        "expected_substrings_present": {line: (line in out) for line in expected_lines},
        "stdout": out,
        "duration_ms": elapsed_ms,
    }
    return extras


def repeat_probe(loader_py, runtime_root, fixtures_dir, case_root, allow_privileged, mode):
    case_dir = tempfile.mkdtemp(prefix="dev-repeat-", dir=case_root)
    stage_case(fixtures_dir, case_dir)
    runs = []
    for argv in (["./bin/hello", "one"], ["./bin/exitcode", "42"], ["./bin/exitcode", "0"]):
        proc, elapsed_ms = run_loader(
            loader_py, runtime_root, case_dir, argv, {}, b"", 20, allow_privileged, mode
        )
        runs.append(
            {
                "argv": argv,
                "rc": proc.returncode,
                "stdout_excerpt": proc.stdout[:200].decode("utf-8", "replace"),
                "stderr_len": len(proc.stderr),
                "duration_ms": elapsed_ms,
            }
        )
    return {"case_dir": case_dir, "runs": runs}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runtime-root", required=True)
    parser.add_argument("--loader", default="/work/loader.py")
    parser.add_argument("--fixtures", default="/work/fixtures")
    parser.add_argument("--runtime-tsv", default="/work/runtime.tsv")
    parser.add_argument("--oracle-dir", default="/work/oracle")
    parser.add_argument("--case-root", default="/tmp/dev-cases")
    parser.add_argument("--allow-privileged", action="store_true")
    parser.add_argument("--mode", default="auto")
    parser.add_argument("--fresh", action="store_true", help="stage a fresh case directory per case")
    parser.add_argument("--only", action="append", default=[])
    parser.add_argument("--skip-extras", action="store_true")
    parser.add_argument("--keep-running", action="store_true")
    parser.add_argument("--precreate-prefix", action="store_true")
    args = parser.parse_args()
    rows = load_tsv(args.runtime_tsv)
    os.makedirs(args.case_root, exist_ok=True)
    ids = args.only or F1_CASES
    shared_dir = None
    if not args.fresh:
        shared_dir = stage_case(args.fixtures, tempfile.mkdtemp(prefix="dev-shared-", dir=args.case_root))
    results = []
    precreates = []
    launcher_path = os.path.join(args.runtime_root, "bin", "darling")
    for case_id in ids:
        if case_id not in rows:
            results.append({"case_id": case_id, "error": "unknown case"})
            continue
        case_dir = shared_dir
        if args.fresh:
            case_dir = stage_case(args.fixtures, tempfile.mkdtemp(prefix="dev-fresh-", dir=args.case_root))
        if args.precreate_prefix:
            record = precreate_prefix(launcher_path, case_dir, args.allow_privileged, args.mode)
            record["case_id"] = case_id
            precreates.append(record)
        try:
            results.append(
                compare_case(case_id, rows[case_id], args.oracle_dir, args.loader, args.runtime_root, case_dir,
                             args.allow_privileged, args.mode, args.keep_running)
            )
        finally:
            if args.fresh:
                shutil.rmtree(case_dir, ignore_errors=True)
    extras = {}
    if not args.skip_extras:
        probe_dir = shared_dir or stage_case(args.fixtures, tempfile.mkdtemp(prefix="dev-extra-", dir=args.case_root))
        extras = extra_probes(args.loader, args.runtime_root, probe_dir, args.allow_privileged, args.mode)
        extras["repeated_invocation"] = repeat_probe(
            args.loader, args.runtime_root, args.fixtures, args.case_root, args.allow_privileged, args.mode
        )
    summary = {
        "mode_requested": args.mode,
        "allow_privileged": args.allow_privileged,
        "fresh_case_per_case": args.fresh,
        "keep_running": args.keep_running,
        "runtime_root": args.runtime_root,
        "euid": os.geteuid(),
        "cases_total": len(results),
        "cases_all_match": sum(1 for r in results if r.get("all_match")),
        "cases": results,
        "prefix_precreate": precreates,
        "extras": extras,
    }
    print(json.dumps(summary, indent=2, sort_keys=False))


if __name__ == "__main__":
    main()
