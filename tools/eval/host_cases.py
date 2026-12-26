#!/usr/bin/env python3
"""Host-side contract drivers for the action-macos-27-emulated campaign."""

import argparse
import base64
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
FIXTURES_DIR = os.path.join(ROOT, "campaign", "cases", "fixtures")


def base_env(case_dir):
    env = {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "HOME": case_dir,
        "TMPDIR": os.path.join(case_dir, "tmp"),
        "LANG": "C.UTF-8",
        "GITHUB_TOKEN": "f0-fake-token-must-not-leak",
        "ACTIONS_RUNTIME_TOKEN": "f0-fake-runtime-token-must-not-leak",
        "SSH_AUTH_SOCK": "/nonexistent/f0.sock",
    }
    os.makedirs(env["TMPDIR"], exist_ok=True)
    return env


def run(cmd, cwd, env, stdin_bytes=b"", timeout=20.0):
    start = time.monotonic()
    p = subprocess.Popen(
        cmd,
        cwd=cwd,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    timed_out = False
    try:
        out, err = p.communicate(input=stdin_bytes, timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        out, err = p.communicate()
    return {
        "rc": p.returncode,
        "stdout": out,
        "stderr": err,
        "timed_out": timed_out,
        "elapsed": time.monotonic() - start,
        "pgid": p.pid,
    }


def stage_fixtures(case_dir):
    shutil.copytree(os.path.join(FIXTURES_DIR, "bin"), os.path.join(case_dir, "bin"))
    shutil.copytree(os.path.join(FIXTURES_DIR, "malformed"), os.path.join(case_dir, "malformed"))


def eval_checks(result, expect):
    checks = {}
    out = result["stdout"].decode("utf-8", "replace")
    err = result["stderr"].decode("utf-8", "replace")
    rc = result["rc"]
    if "exit_code" in expect:
        checks["exit_code"] = rc == expect["exit_code"]
    if "exit_nonzero" in expect:
        checks["exit_nonzero"] = (rc is not None and rc != 0) == bool(expect["exit_nonzero"])
    if expect.get("not_signaled", False):
        checks["not_signaled"] = not (rc is not None and rc < 0)
    if "stdout_contains" in expect:
        checks["stdout_contains"] = all(s in out for s in expect["stdout_contains"])
    if "stdout_contains_lower" in expect:
        low = out.lower()
        checks["stdout_contains_lower"] = all(s.lower() in low for s in expect["stdout_contains_lower"])
    if "stdout_not_contains" in expect:
        checks["stdout_not_contains"] = all(s not in out for s in expect["stdout_not_contains"])
    if "stderr_contains" in expect:
        checks["stderr_contains"] = all(s in err for s in expect["stderr_contains"])
    if "stderr_not_contains" in expect:
        checks["stderr_not_contains"] = all(s not in err for s in expect["stderr_not_contains"])
    if "stdout_nonempty" in expect:
        checks["stdout_nonempty"] = (len(out) > 0) == bool(expect["stdout_nonempty"])
    if result["timed_out"]:
        checks["not_timed_out"] = False
    return checks


def driver_cli_expect(spec, launcher, expect):
    with tempfile.TemporaryDirectory(prefix="host-cli-") as case_dir:
        env = base_env(case_dir)
        env.update({str(k): str(v) for k, v in spec.get("env", {}).items()})
        cmd = [launcher] + [str(a) for a in spec.get("argv", [])]
        res = run(cmd, case_dir, env, timeout=float(spec.get("timeout", 20)))
        checks = eval_checks(res, expect)
        out = res["stdout"].decode("utf-8", "replace")
        if "stdout_json_keys" in expect:
            try:
                doc = json.loads(out)
                checks["stdout_json_keys"] = all(k in doc for k in expect["stdout_json_keys"])
            except ValueError:
                checks["stdout_json_keys"] = False
        ok = all(checks.values()) and bool(checks)
        return {
            "status": "pass_host" if ok else "incorrect",
            "checks": checks,
            "contract_sha256": None,
            "error": "" if ok else f"rc={res['rc']} stdout={out[-200:]!r} stderr={res['stderr'].decode('utf-8','replace')[-200:]!r}",
        }


def fixture_command(launcher, spec, fixture):
    cmd = [launcher, "run"]
    for k, v in sorted({str(k): str(v) for k, v in spec.get("env", {}).items()}.items()):
        cmd += ["--env", f"{k}={v}"]
    cmd += ["--", "./" + fixture] + [str(a) for a in spec.get("argv", [])]
    return cmd


def driver_fixture_expect(spec, launcher, expect):
    with tempfile.TemporaryDirectory(prefix="host-fix-") as case_dir:
        stage_fixtures(case_dir)
        env = base_env(case_dir)
        fixture = spec["fixture"]
        stdin_bytes = base64.b64decode(spec["stdin_b64"]) if spec.get("stdin_b64") else b""
        res = run(fixture_command(launcher, spec, fixture), case_dir, env, stdin_bytes, timeout=float(spec.get("timeout", 20)))
        checks = eval_checks(res, expect)
        ok = all(checks.values()) and bool(checks)
        return {
            "status": "pass_host" if ok else "incorrect",
            "checks": checks,
            "contract_sha256": None,
            "error": "" if ok else f"rc={res['rc']} stdout={res['stdout'][-200:]!r} stderr={res['stderr'][-200:]!r}",
        }


def _ancestor_pids():
    pids = set()
    pid = os.getpid()
    while pid and pid > 1 and pid not in pids:
        pids.add(pid)
        try:
            out = subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)], capture_output=True, text=True, timeout=5).stdout.strip()
            pid = int(out.split()[0])
        except (ValueError, IndexError, OSError, subprocess.SubprocessError):
            break
    return pids


def _lingering_processes(pgid, case_dir, fixture, ancestors):
    found = []
    try:
        os.killpg(pgid, 0)
        found.append(f"pgid:{pgid}")
    except ProcessLookupError:
        pass
    except PermissionError:
        found.append(f"pgid:{pgid}")
    ps = subprocess.run(["ps", "-eo", "pid,pgid,command"], capture_output=True, text=True)
    for line in ps.stdout.splitlines()[1:]:
        parts = line.split(None, 2)
        if len(parts) < 3:
            continue
        try:
            pid = int(parts[0])
            proc_pgid = int(parts[1])
        except ValueError:
            continue
        command = parts[2]
        if proc_pgid == pgid:
            found.append(f"pgid-member:{pid}")
        elif pid not in ancestors and case_dir in command:
            found.append(f"case-dir:{pid}")
        elif pid not in ancestors and (fixture in command or ("./" + fixture) in command):
            if "host_cases.py" not in command and "--spec" not in command:
                found.append(f"fixture:{pid}")
    return found


def driver_fixture_timeout(spec, launcher, expect):
    with tempfile.TemporaryDirectory(prefix="host-timeout-") as case_dir:
        stage_fixtures(case_dir)
        env = base_env(case_dir)
        fixture = spec.get("fixture", "bin/hang_probe")
        timeout = float(spec.get("timeout", 1))
        cmd = [launcher, "run", "--timeout", str(spec.get("timeout", 1)), "--", "./" + fixture]
        res = run(cmd, case_dir, env, b"", timeout=timeout + 8.0)
        time.sleep(0.3)
        lingering_detail = _lingering_processes(res["pgid"], case_dir, fixture, _ancestor_pids())
        checks = {
            "launcher_exited": not res["timed_out"],
            "exit_nonzero": res["rc"] is not None and res["rc"] != 0,
            "waited_for_timeout": res["elapsed"] >= timeout * 0.9,
            "returned_within_bound": res["elapsed"] <= timeout + 6.0,
            "no_lingering_process": not lingering_detail,
        }
        ok = all(checks.values())
        return {
            "status": "pass_host" if ok else "incorrect",
            "checks": checks,
            "contract_sha256": None,
            "error": "" if ok else f"rc={res['rc']} elapsed={res['elapsed']:.2f} lingering={lingering_detail[:5]}",
        }


def driver_host_path_isolation(spec, launcher, expect):
    with tempfile.TemporaryDirectory(prefix="host-iso-") as outer:
        case_dir = os.path.join(outer, "case")
        os.makedirs(case_dir)
        stage_fixtures(case_dir)
        sentinel = os.path.join(outer, "host-secret.txt")
        with open(sentinel, "w", encoding="utf-8") as f:
            f.write("F0_HOST_SECRET_SENTINEL\n")
        env = base_env(case_dir)
        cmd = fixture_command(launcher, {"argv": ["macho", sentinel]}, "bin/pkg_probe")
        res = run(cmd, case_dir, env, b"", timeout=20.0)
        out = res["stdout"].decode("utf-8", "replace")
        checks = {
            "exit_nonzero": res["rc"] is not None and res["rc"] != 0,
            "sentinel_not_read": "F0_HOST_SECRET_SENTINEL" not in out and "valid_macho=1" not in out,
            "not_signaled": not (res["rc"] is not None and res["rc"] < 0),
        }
        ok = all(checks.values())
        return {
            "status": "pass_host" if ok else "incorrect",
            "checks": checks,
            "contract_sha256": None,
            "error": "" if ok else f"rc={res['rc']} stdout={out[-200:]!r}",
        }


def driver_receipt_fields(spec, launcher, expect):
    with tempfile.TemporaryDirectory(prefix="host-receipt-") as case_dir:
        env = base_env(case_dir)
        cmd = [launcher] + [str(a) for a in spec.get("argv", ["receipt"])]
        res = run(cmd, case_dir, env, b"", timeout=20.0)
        out = res["stdout"].decode("utf-8", "replace")
        doc = None
        try:
            doc = json.loads(out)
        except ValueError:
            pass
        checks = {
            "exit_zero": res["rc"] == 0,
            "json_object": isinstance(doc, dict),
        }
        if isinstance(doc, dict):
            for k in expect.get("json_keys", []):
                checks[f"key_{k}"] = k in doc
            for k, v in expect.get("values", {}).items():
                checks[f"value_{k}"] = doc.get(k) == v
        ok = all(checks.values()) and bool(checks)
        return {
            "status": "pass_host" if ok else "incorrect",
            "checks": checks,
            "contract_sha256": None,
            "error": "" if ok else f"rc={res['rc']} stdout={out[-200:]!r}",
        }


def driver_repeated_invocation(spec, launcher, expect):
    with tempfile.TemporaryDirectory(prefix="host-repeat-") as case_dir:
        stage_fixtures(case_dir)
        env = base_env(case_dir)
        checks = {}
        details = []
        ok = True
        for idx, item in enumerate(spec.get("runs", [])):
            fixture = item["fixture"]
            sub_spec = {"fixture": fixture, "argv": item.get("argv", []), "env": item.get("env", {})}
            res = run(fixture_command(launcher, sub_spec, fixture), case_dir, env, b"", timeout=float(item.get("timeout", 20)))
            exp = item.get("expect", {})
            sub_checks = eval_checks(res, exp)
            for k, v in sub_checks.items():
                checks[f"run{idx}_{k}"] = v
            if not sub_checks or not all(sub_checks.values()):
                ok = False
                details.append(f"run{idx}:rc={res['rc']}")
        return {
            "status": "pass_host" if ok and checks else "incorrect",
            "checks": checks,
            "contract_sha256": None,
            "error": "" if ok else "; ".join(details) or "no runs",
        }


DRIVERS = {
    "cli_expect": driver_cli_expect,
    "fixture_expect": driver_fixture_expect,
    "fixture_timeout": driver_fixture_timeout,
    "host_path_isolation": driver_host_path_isolation,
    "receipt_fields": driver_receipt_fields,
    "repeated_invocation": driver_repeated_invocation,
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--driver", required=True)
    ap.add_argument("--spec", required=True)
    ap.add_argument("--expect", required=True)
    ap.add_argument("--launcher", required=True)
    args = ap.parse_args()
    spec = json.loads(args.spec)
    expect = json.loads(args.expect)
    fn = DRIVERS.get(args.driver)
    if fn is None:
        print(json.dumps({"status": "blocked", "error": f"unknown host driver {args.driver}", "checks": {}}))
        return 1
    result = fn(spec, args.launcher, expect)
    result["contract_sha256"] = __import__("hashlib").sha256(args.expect.encode("utf-8")).hexdigest()
    print(json.dumps(result, sort_keys=True))
    return 0 if result["status"] == "pass_host" else 1


if __name__ == "__main__":
    sys.exit(main())
