#!/usr/bin/env python3
# Replay ledger cases through the loader in the warm /tmp/t1 prefix with a chosen compat dylib.
import hashlib
import json
import os
import subprocess
import sys

CASE_DIR = "/tmp/t1"
LOADER = "/work/runtime/loader/loader.py"
ORACLE_DIR = "/work/campaign/cases/oracle"

compat_lib = os.environ.get("COMPAT_LIB", "/tmp/f403-compat/nohooks/bin/libdarwin27compat.dylib")
cases = sys.argv[1:]
if not cases:
    print("usage: run_cases.py CASE [CASE...]")
    sys.exit(2)

for case in cases:
    oracle = json.load(open(os.path.join(ORACLE_DIR, case + ".json")))
    argv = oracle["argv"]
    timeout = float(os.environ.get("CASE_TIMEOUT", "60"))
    for stale in ("dl.bin", "unix.sock", "fs_work"):
        try:
            os.unlink(os.path.join(CASE_DIR, stale))
        except FileNotFoundError:
            pass
        except IsADirectoryError:
            pass
    cmd = [
        "python3", LOADER,
        "--runtime-root", "/opt/darling-user",
        "--case-dir", CASE_DIR,
        "--timeout", str(timeout),
        "--keep-running",
        "--mode", "nonroot",
        "--compat-lib", compat_lib,
        "--",
    ] + argv
    env = {
        "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "LANG": "C.UTF-8",
        "HOME": os.path.join(CASE_DIR, ".home"),
        "TMPDIR": os.path.join(CASE_DIR, ".tmp"),
    }
    try:
        proc = subprocess.run(cmd, cwd=CASE_DIR, env=env, capture_output=True, timeout=timeout + 30)
        rc, out, err = proc.returncode, proc.stdout, proc.stderr
    except subprocess.TimeoutExpired:
        rc, out, err = -999, b"", b"<harness timeout>"
    out_sha = hashlib.sha256(out).hexdigest()
    err_sha = hashlib.sha256(err).hexdigest()
    ok = (rc == oracle["exit_code"] and out_sha == oracle["stdout_sha256"] and err_sha == oracle["stderr_sha256"])
    print(f"CASE {case} rc={rc} oracle_exit={oracle['exit_code']} stdout_match={out_sha == oracle['stdout_sha256']} stderr_match={err_sha == oracle['stderr_sha256']} ALL_MATCH={ok}")
    if not ok:
        print("  STDOUT:", out.decode("utf-8", "replace")[:600].replace("\n", " | "))
        print("  STDERR:", err.decode("utf-8", "replace")[:400].replace("\n", " | "))
    sys.stdout.flush()
