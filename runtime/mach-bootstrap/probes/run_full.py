#!/usr/bin/env python3
# Replay selected runtime.tsv cases through the loader in /tmp/t1 with a chosen compat dylib,
# using argv/stdin/env/timeout from the frozen ledger and comparing to the oracle receipt.
import base64
import csv
import hashlib
import json
import os
import subprocess
import sys

CASE_DIR = "/tmp/t1"
LOADER = "/work/runtime/loader/loader.py"
ORACLE_DIR = "/work/campaign/cases/oracle"
TSV = os.environ.get("TSV", "/tmp/f403/runtime.tsv")

compat_lib = os.environ.get("COMPAT_LIB", "/tmp/f403-compat/nodns/bin/libdarwin27compat.dylib")
wanted = sys.argv[1:]

rows = {}
with open(TSV, newline="") as fh:
    for row in csv.DictReader(fh, delimiter="\t"):
        rows[row["case_id"]] = row

selected = [c for c in rows if not wanted or c in wanted or any(c.startswith(w) for w in wanted)]
results = []
for case in selected:
    row = rows[case]
    oracle_path = os.path.join(ORACLE_DIR, case + ".json")
    if not os.path.isfile(oracle_path):
        print(f"CASE {case} SKIP no-oracle")
        continue
    oracle = json.load(open(oracle_path))
    argv = oracle["argv"]
    stdin_b64 = row.get("stdin_b64") or ""
    stdin = base64.b64decode(stdin_b64) if stdin_b64 else None
    env_json = json.loads(row["env_json"]) if row.get("env_json") else {}
    timeout = float(row.get("timeout_sec") or 20)
    cmd = [
        "python3", LOADER,
        "--runtime-root", "/opt/darling-user",
        "--case-dir", CASE_DIR,
        "--timeout", str(timeout),
        "--keep-running",
        "--mode", "nonroot",
        "--compat-lib", compat_lib,
    ]
    for k, v in env_json.items():
        cmd += ["--env", f"{k}={v}"]
    cmd += ["--"] + argv
    env = {
        "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "LANG": "C.UTF-8",
        "HOME": os.path.join(CASE_DIR, ".home"),
        "TMPDIR": os.path.join(CASE_DIR, ".tmp"),
    }
    try:
        proc = subprocess.run(cmd, cwd=CASE_DIR, env=env, input=stdin, capture_output=True,
                              timeout=timeout + 30)
        rc, out, err = proc.returncode, proc.stdout, proc.stderr
    except subprocess.TimeoutExpired:
        rc, out, err = -999, b"", b"<harness timeout>"
    out_sha = hashlib.sha256(out).hexdigest()
    err_sha = hashlib.sha256(err).hexdigest()
    ok = (rc == oracle["exit_code"] and out_sha == oracle["stdout_sha256"] and err_sha == oracle["stderr_sha256"])
    results.append((case, rc, ok))
    print(f"CASE {case} rc={rc} oracle_exit={oracle['exit_code']} stdout_match={out_sha == oracle['stdout_sha256']} stderr_match={err_sha == oracle['stderr_sha256']} ALL_MATCH={ok}")
    if not ok:
        print("  STDOUT:", out.decode("utf-8", "replace")[:400].replace("\n", " | "))
        print("  STDERR:", err.decode("utf-8", "replace")[:300].replace("\n", " | "))
    sys.stdout.flush()
passed = sum(1 for _, _, ok in results if ok)
print(f"SUMMARY passed={passed}/{len(results)} failed=[{', '.join(c for c, _, ok in results if not ok)}]")
