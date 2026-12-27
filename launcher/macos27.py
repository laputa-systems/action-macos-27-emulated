#!/usr/bin/env python3
"""Explicit guest execution wrapper for the action-macos-27-emulated campaign.

The host context stays Linux; every guest execution is an explicit subcommand.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile

LAUNCHER_PY = os.path.realpath(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(os.path.dirname(LAUNCHER_PY))
WRAPPER_PATH = os.path.join(REPO_ROOT, "launcher", "macos27")
MANIFEST_PATH = os.path.join(REPO_ROOT, "runtime", "manifest", "manifest.json")

for _module_dir in (
    os.path.join(REPO_ROOT, "runtime", "manifest"),
    os.path.join(REPO_ROOT, "runtime", "sandbox"),
    os.path.join(REPO_ROOT, "runtime", "loader"),
):
    if _module_dir not in sys.path:
        sys.path.insert(0, _module_dir)

loader = None
manifest_tool = None
sandbox = None

DEFAULT_RUNTIME_ROOT = "/opt/darling"
DEFAULT_TIMEOUT = 14.0
DEFAULT_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
DEFAULT_LANG = "C.UTF-8"
SCHEMA_DOCTOR = "action-macos-27.launcher-doctor.v1"
HEX40 = re.compile(r"^[0-9a-f]{40}$")
EXIT_HOST_PATH_REJECTED = 4
MARKER_TRIAL = "trial_runtime_not_source_pinned"
MARKER_SOURCE_PINNED = "source_pinned"


def _ensure_modules(need_manifest=False):
    global loader, manifest_tool, sandbox
    if loader is None:
        import loader as loader_module
        import sandbox as sandbox_module

        loader = loader_module
        sandbox = sandbox_module
    if need_manifest and manifest_tool is None:
        import manifest_tool as manifest_module

        manifest_tool = manifest_module


def _error(reason, message):
    sys.stderr.write("macos27: error={} detail={}\n".format(reason, message))


def _print_loader_error(exc):
    _error(exc.reason, exc.message)


def _sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(262144), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_get(obj, *keys):
    current = obj
    for key in keys:
        if isinstance(current, dict) and key in current:
            current = current[key]
        else:
            return None
    return current


def resolve_runtime_root(value):
    if value is not None and value != "":
        return os.path.abspath(value)
    env_root = os.environ.get("MACOS27_RUNTIME_ROOT")
    if env_root:
        return os.path.abspath(env_root)
    return DEFAULT_RUNTIME_ROOT


def resolve_allow_privileged(flag=False):
    if flag:
        return True
    return os.environ.get("MACOS27_ALLOW_PRIVILEGED") == "1"


def load_manifest():
    _ensure_modules(need_manifest=True)
    doc = manifest_tool.load_json(MANIFEST_PATH)
    errors, _ = manifest_tool.validate_manifest_doc(doc, root=REPO_ROOT)
    if errors:
        raise manifest_tool.ToolError("manifest {} is invalid: {}".format(MANIFEST_PATH, "; ".join(errors)))
    return doc


def _facts_cache_path(runtime_root):
    return os.path.join(os.path.abspath(runtime_root), ".macos27", "host-facts.json")


def gather_facts(runtime_root):
    """Collect live host facts, using action-recorded runner facts when the env lacks RUNNER_*."""
    _ensure_modules(need_manifest=True)
    facts = manifest_tool.collect_facts()
    meta = {"facts": "live", "runner_facts": "live", "cache_path": None, "cache_used": False}
    runner = facts.get("runner") if isinstance(facts.get("runner"), dict) else {}
    if runner.get("runner_os") and runner.get("runner_arch") and (runner.get("image_os") or runner.get("qualified_label_candidate")):
        return facts, meta
    cache_path = _facts_cache_path(runtime_root)
    meta["cache_path"] = cache_path
    if not os.path.isfile(cache_path):
        return facts, meta
    try:
        cached = manifest_tool.load_json(cache_path)
    except manifest_tool.ToolError:
        return facts, meta
    if not isinstance(cached, dict) or cached.get("schema") != manifest_tool.SCHEMA_FACTS:
        return facts, meta
    cached_uname = cached.get("uname") if isinstance(cached.get("uname"), dict) else {}
    live_uname = facts.get("uname") if isinstance(facts.get("uname"), dict) else {}
    for key in ("system", "machine", "release"):
        if cached_uname.get(key) is None or cached_uname.get(key) != live_uname.get(key):
            return facts, meta
    cached_runner = cached.get("runner") if isinstance(cached.get("runner"), dict) else {}
    if not cached_runner.get("runner_os") or not cached_runner.get("runner_arch"):
        return facts, meta
    facts["runner"] = cached_runner
    meta["runner_facts"] = "action_cached_facts"
    meta["cache_used"] = True
    meta["facts"] = "live+action_cached_runner"
    return facts, meta


def runtime_status(runtime_root, allow_privileged):
    """Inspect runtime presence and whether the default least-privilege policy can select a mode."""
    _ensure_modules()
    root = os.path.abspath(runtime_root)
    launcher_path = os.path.join(root, "bin", "darling")
    info = {
        "runtime_root": root,
        "launcher_path": launcher_path,
        "present": False,
        "usable": False,
        "selected_mode": None,
        "mode_error": None,
        "privilege": None,
        "euid": os.geteuid(),
        "launcher_uid": None,
        "setuid": None,
        "setgid": None,
        "file_caps": None,
        "process_caps": None,
        "allow_privileged": bool(allow_privileged),
    }
    try:
        launcher_abs = loader.locate_launcher(root)
    except loader.LoaderError as exc:
        info["mode_error"] = {"reason": exc.reason, "exit_code": exc.exit_code, "message": exc.message}
        return info
    info["present"] = True
    info["launcher_path"] = launcher_abs
    try:
        facts = loader.inspect_runtime(launcher_abs)
    except OSError as exc:
        info["mode_error"] = {
            "reason": "runtime_unavailable",
            "exit_code": loader.EXIT_RUNTIME_UNAVAILABLE,
            "message": str(exc),
        }
        return info
    info["privilege"] = facts.privilege
    info["launcher_uid"] = facts.launcher_uid
    info["setuid"] = facts.setuid
    info["setgid"] = facts.setgid
    info["file_caps"] = facts.file_caps
    info["process_caps"] = facts.process_caps
    try:
        selected = loader.select_execution_mode(
            facts,
            allow_privileged=bool(allow_privileged),
            requested="auto",
            userns_ok=None,
        )
    except loader.LoaderError as exc:
        info["mode_error"] = {"reason": exc.reason, "exit_code": exc.exit_code, "message": exc.message}
        return info
    info["selected_mode"] = selected
    info["usable"] = True
    return info


def _probe_version_doc(launcher_abs, runtime_info):
    tmp = tempfile.mkdtemp(prefix="macos27-probe-")
    try:
        home = os.path.join(tmp, ".home")
        tmpdir = os.path.join(tmp, ".tmp")
        os.mkdir(home, 0o700)
        os.mkdir(tmpdir, 0o700)
        env = {
            "PATH": os.environ.get("PATH") or DEFAULT_PATH,
            "HOME": home,
            "TMPDIR": tmpdir,
            "LANG": os.environ.get("LANG") or DEFAULT_LANG,
        }
        if runtime_info.get("privilege") != "privileged":
            env["DARLING_NONROOT"] = "1"
        proc = subprocess.Popen(
            [launcher_abs, "--version", "--json"],
            cwd=tmp,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
            close_fds=True,
        )
        try:
            out, _err = proc.communicate(timeout=5.0)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                pass
            out, _err = proc.communicate()
        if proc.returncode != 0 or not out:
            return None
        try:
            doc = json.loads(out.decode("utf-8", "replace"))
        except ValueError:
            return None
        return doc if isinstance(doc, dict) else None
    except OSError:
        return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def detect_runtime_provenance(runtime_root, manifest, runtime_info, probe=True):
    _ensure_modules(need_manifest=True)
    root = os.path.abspath(runtime_root)
    trial = _safe_get(manifest, "runtime", "trial_reference") or {}
    backend_commit = _safe_get(manifest, "backend", "commit")
    trial_commit = trial.get("commit") if isinstance(trial, dict) else None
    nightly = trial.get("nightly") if isinstance(trial, dict) else None
    marker_path = os.path.join(root, ".macos27", "runtime-provenance.json")
    result = {
        "marker": "runtime_not_installed" if not runtime_info.get("present") else "unrecognized_runtime",
        "source_pinned": False,
        "runtime_root": root,
        "runtime_present": bool(runtime_info.get("present")),
        "installed_commit": None,
        "expected_trial_commit": trial_commit,
        "expected_backend_pin": backend_commit,
        "nightly": nightly,
        "provenance_source": None,
        "marker_file": marker_path if os.path.isfile(marker_path) else None,
    }
    if os.path.isfile(marker_path):
        try:
            doc = manifest_tool.load_json(marker_path)
        except manifest_tool.ToolError:
            doc = None
        if isinstance(doc, dict) and isinstance(doc.get("marker"), str):
            marker = doc.get("marker")
            accepted = False
            if marker == MARKER_TRIAL:
                accepted = (
                    doc.get("runtime_source") == "recorded-nightly-trial"
                    and isinstance(trial_commit, str)
                    and doc.get("commit") == trial_commit
                )
            elif marker == MARKER_SOURCE_PINNED:
                accepted = (
                    isinstance(backend_commit, str)
                    and doc.get("commit") == backend_commit
                    and doc.get("source_pinned") is True
                )
            if accepted:
                result.update(
                    {
                        "marker": marker,
                        "source_pinned": bool(doc.get("source_pinned", marker == MARKER_SOURCE_PINNED)),
                        "provenance_source": "action_install_marker",
                        "installed_commit": doc.get("commit"),
                        "runtime_source": doc.get("runtime_source"),
                        "archives": doc.get("archives"),
                    }
                )
                return result
    if not runtime_info.get("present") or not probe:
        return result
    if runtime_info.get("privilege") == "privileged" and os.geteuid() != 0:
        return result
    launcher_abs = runtime_info.get("launcher_path")
    if not launcher_abs or not os.access(launcher_abs, os.X_OK):
        return result
    doc = _probe_version_doc(launcher_abs, runtime_info)
    if not isinstance(doc, dict):
        return result
    darling = doc.get("darling") if isinstance(doc.get("darling"), dict) else {}
    commit = darling.get("commit")
    if not isinstance(commit, str) or not commit:
        return result
    result["installed_commit"] = commit
    result["provenance_source"] = "darling_version_probe"
    result["installed_version"] = {
        "commit": commit,
        "setuid": darling.get("setuid"),
        "install_prefix": darling.get("install_prefix"),
        "mode": doc.get("mode"),
    }
    if isinstance(trial_commit, str) and trial_commit and (trial_commit.startswith(commit) or commit.startswith(trial_commit)):
        result["marker"] = MARKER_TRIAL
        result["source_pinned"] = False
    elif isinstance(backend_commit, str) and backend_commit and (backend_commit.startswith(commit) or commit.startswith(backend_commit)):
        result["marker"] = MARKER_SOURCE_PINNED
        result["source_pinned"] = True
    else:
        result["marker"] = "unrecognized_runtime"
        result["source_pinned"] = False
    return result


def resolve_action_sha():
    env_sha = (os.environ.get("MACOS27_ACTION_SHA") or "").strip()
    if env_sha and HEX40.match(env_sha):
        return env_sha, "env"
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=REPO_ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=5.0,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None, "unavailable"
    if proc.returncode == 0:
        sha = proc.stdout.decode("ascii", "replace").strip()
        if HEX40.match(sha):
            return sha, "git_head"
    return None, "unavailable"


def _launcher_provenance(action_sha_source=None):
    return {
        "launcher_path": WRAPPER_PATH if os.path.exists(WRAPPER_PATH) else LAUNCHER_PY,
        "launcher_py": LAUNCHER_PY,
        "launcher_py_sha256": _sha256_file(LAUNCHER_PY),
        "wrapper_path": WRAPPER_PATH,
        "wrapper_sha256": _sha256_file(WRAPPER_PATH) if os.path.isfile(WRAPPER_PATH) else None,
        "repo_root": REPO_ROOT,
        "python_version": sys.version.split()[0],
        "action_sha_source": action_sha_source,
    }


def _select_mode(runtime_root, mode, allow_privileged):
    _ensure_modules()
    launcher_abs = loader.locate_launcher(runtime_root)
    facts = loader.inspect_runtime(launcher_abs)
    userns_ok = None
    if mode == "rootless":
        userns_ok = bool(loader.user_namespaces_work())
    selected = loader.select_execution_mode(
        facts,
        allow_privileged=bool(allow_privileged),
        requested=mode,
        userns_ok=userns_ok,
    )
    return launcher_abs, selected


def _run_prefix_create(launcher_abs, selected_mode, case_dir):
    prefix = os.path.join(case_dir, ".home", ".darling")
    if os.path.isdir(prefix):
        return
    try:
        env = loader.build_guest_env(case_dir, [])
        env.update(loader.mode_control_env(selected_mode))
        os.makedirs(env["HOME"], mode=0o700, exist_ok=True)
        os.makedirs(env["TMPDIR"], mode=0o700, exist_ok=True)
        proc = subprocess.Popen(
            [launcher_abs, "prefix", "create"],
            cwd=case_dir,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
            close_fds=True,
        )
    except (OSError, loader.LoaderError):
        return
    try:
        proc.communicate(timeout=5.0)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
        try:
            proc.communicate(timeout=1.0)
        except subprocess.TimeoutExpired:
            pass


def precreate_prefix(runtime_root, case_dir, mode, allow_privileged):
    try:
        launcher_abs, selected = _select_mode(runtime_root, mode, allow_privileged)
    except (loader.LoaderError, OSError):
        return False
    _run_prefix_create(launcher_abs, selected, case_dir)
    return True


def _cleanup_shutdown(launcher_abs, env, case_dir):
    prefix = os.path.join(case_dir, ".home", ".darling")
    if not os.path.isdir(prefix):
        return None
    try:
        proc = subprocess.Popen(
            [launcher_abs, "shutdown"],
            cwd=case_dir,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
            close_fds=True,
        )
    except OSError as exc:
        return "cannot run darling shutdown: {}".format(exc)
    try:
        _out, err = proc.communicate(timeout=10.0)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
        try:
            proc.communicate(timeout=1.0)
        except subprocess.TimeoutExpired:
            pass
        return "darling shutdown timed out"
    if proc.returncode == 0:
        return None
    if "not running" in err.decode("utf-8", "replace").lower():
        return None
    return "darling shutdown exited {}: {}".format(proc.returncode, err.decode("utf-8", "replace").strip()[-200:])


def cmd_run(args):
    _ensure_modules()
    runtime_root = resolve_runtime_root(args.runtime_root)
    allow_priv = resolve_allow_privileged(args.allow_privileged)
    guest_argv = list(args.guest or [])
    if not guest_argv:
        _error("usage", "no guest executable after --")
        return loader.EXIT_USAGE
    timeout = args.timeout
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout <= 0:
        _error("usage", "timeout must be a positive finite number")
        return loader.EXIT_USAGE
    try:
        loader.parse_env_pairs(args.env or [])
    except loader.LoaderError as exc:
        _print_loader_error(exc)
        return exc.exit_code
    case_dir = os.path.realpath(os.getcwd())
    try:
        for token in guest_argv:
            sandbox.check_host_path_arg(case_dir, token)
    except sandbox.SandboxError as exc:
        _error("host_path_rejected", str(exc))
        return EXIT_HOST_PATH_REJECTED
    try:
        loader.resolve_fixture(case_dir, str(guest_argv[0]))
    except loader.LoaderError as exc:
        _print_loader_error(exc)
        return exc.exit_code
    precreate_prefix(runtime_root, case_dir, args.mode, allow_priv)
    try:
        result = loader.run_guest(
            runtime_root=runtime_root,
            case_dir=case_dir,
            guest_argv=guest_argv,
            timeout=float(timeout),
            env_overrides=list(args.env or []),
            allow_privileged=allow_priv,
            mode=args.mode,
        )
    except loader.LoaderError as exc:
        _print_loader_error(exc)
        return exc.exit_code
    return int(result["exit_code"])


def cmd_shell(args):
    _ensure_modules()
    runtime_root = resolve_runtime_root(args.runtime_root)
    allow_priv = resolve_allow_privileged(args.allow_privileged)
    shell_cmd = list(args.cmd or [])
    if not shell_cmd:
        _error("usage", "no guest command after --")
        return loader.EXIT_USAGE
    timeout = args.timeout
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout <= 0:
        _error("usage", "timeout must be a positive finite number")
        return loader.EXIT_USAGE
    try:
        env_pairs = loader.parse_env_pairs(args.env or [])
        launcher_abs, selected = _select_mode(runtime_root, args.mode, allow_priv)
    except loader.LoaderError as exc:
        _print_loader_error(exc)
        return exc.exit_code
    case_dir = os.path.realpath(os.getcwd())
    try:
        env = loader.build_guest_env(case_dir, env_pairs)
        env.update(loader.mode_control_env(selected))
        os.makedirs(env["HOME"], mode=0o700, exist_ok=True)
        os.makedirs(env["TMPDIR"], mode=0o700, exist_ok=True)
        _run_prefix_create(launcher_abs, selected, case_dir)
    except (OSError, loader.LoaderError) as exc:
        _error("workspace_unwritable", str(exc))
        return loader.EXIT_RUNTIME_UNAVAILABLE
    try:
        proc = subprocess.Popen(
            [launcher_abs, "shell"] + shell_cmd,
            cwd=case_dir,
            env=env,
            start_new_session=True,
        )
    except OSError as exc:
        _error("runtime_unavailable", "cannot execute runtime launcher: {}".format(exc))
        return loader.EXIT_RUNTIME_UNAVAILABLE
    timed_out = False
    try:
        proc.wait(timeout=float(timeout))
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
        try:
            proc.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
            except OSError:
                pass
    if timed_out:
        _cleanup_shutdown(launcher_abs, env, case_dir)
        _error("timeout", "guest shell command timed out after {}s".format(timeout))
        return loader.EXIT_TIMEOUT
    raw_rc = proc.returncode
    exit_code = 128 + (-raw_rc) if raw_rc < 0 else raw_rc
    cleanup_error = _cleanup_shutdown(launcher_abs, env, case_dir)
    if cleanup_error:
        _error("cleanup_failed", cleanup_error)
        return loader.EXIT_CLEANUP_FAILED
    return int(exit_code)


def _build_doctor_report(runtime_root, allow_privileged):
    manifest = load_manifest()
    facts, facts_meta = gather_facts(runtime_root)
    doctor = manifest_tool.evaluate_host(facts, manifest)
    rstatus = runtime_status(runtime_root, allow_privileged)
    provenance = detect_runtime_provenance(runtime_root, manifest, rstatus)
    qualified = bool(doctor["qualified"]) and bool(rstatus["usable"])
    report = {
        "schema": SCHEMA_DOCTOR,
        "qualified": qualified,
        "host_qualified": bool(doctor["qualified"]),
        "runtime_usable": bool(rstatus["usable"]),
        "facts_source": facts_meta,
        "manifest": {
            "path": MANIFEST_PATH,
            "schema": manifest.get("schema"),
            "manifest_digest": manifest.get("manifest_digest"),
            "runtime_digest_status": _safe_get(manifest, "runtime_digest", "status"),
        },
        "runtime": rstatus,
        "runtime_provenance": provenance,
        "host": {
            "os": _safe_get(facts, "uname", "system"),
            "arch": facts.get("arch"),
            "page_size_bytes": facts.get("page_size_bytes"),
            "kernel": facts.get("kernel"),
            "memory_total_bytes": _safe_get(facts, "memory", "total_bytes"),
            "runner": facts.get("runner"),
        },
        "checks": doctor["checks"],
        "recommendations": doctor["recommendations"],
        "mode_policy": {
            "selection_order": _safe_get(manifest, "backend", "execution", "namespace_policy"),
            "allow_privileged": bool(allow_privileged),
            "policy": "least-privilege: DARLING_NONROOT -> DARLING_ROOTLESS -> narrow reviewed sudo exception only if needed; no silent escalation",
        },
        "launcher": _launcher_provenance(),
    }
    return report


def _doctor_text(report):
    lines = []
    lines.append("macos27 doctor: {}".format("qualified" if report["qualified"] else "not qualified"))
    failed = sorted(name for name, entry in report["checks"].items() if not entry.get("ok"))
    lines.append("host_qualified={} failed_host_checks={}".format(report["host_qualified"], ",".join(failed) if failed else "none"))
    runtime = report["runtime"]
    lines.append(
        "runtime_usable={} runtime_present={} selected_mode={} runtime_provenance={}".format(
            report["runtime_usable"],
            runtime.get("present"),
            runtime.get("selected_mode"),
            _safe_get(report, "runtime_provenance", "marker"),
        )
    )
    if runtime.get("mode_error"):
        err = runtime["mode_error"]
        lines.append("runtime_error={} detail={}".format(err.get("reason"), err.get("message")))
    runner = _safe_get(report, "host", "runner") or {}
    lines.append(
        "host_os={} host_arch={} host_page_size_bytes={} runner_label={}".format(
            _safe_get(report, "host", "os"),
            _safe_get(report, "host", "arch", "normalized"),
            _safe_get(report, "host", "page_size_bytes"),
            runner.get("qualified_label_candidate") or runner.get("runner_label"),
        )
    )
    for rec in report.get("recommendations", []):
        lines.append("recommendation: {}".format(rec))
    return "\n".join(lines) + "\n"


def cmd_doctor(args):
    _ensure_modules(need_manifest=True)
    runtime_root = resolve_runtime_root(args.runtime_root)
    allow_priv = resolve_allow_privileged(False)
    try:
        report = _build_doctor_report(runtime_root, allow_priv)
    except manifest_tool.ToolError as exc:
        _error("manifest", str(exc))
        return 2
    if args.json:
        sys.stdout.write(manifest_tool.dumps_json(report))
    else:
        sys.stdout.write(_doctor_text(report))
    return 0 if report["qualified"] else 1


def cmd_capabilities(args):
    _ensure_modules(need_manifest=True)
    runtime_root = resolve_runtime_root(args.runtime_root)
    allow_priv = resolve_allow_privileged(False)
    try:
        manifest = load_manifest()
    except manifest_tool.ToolError as exc:
        _error("manifest", str(exc))
        return 2
    facts, facts_meta = gather_facts(runtime_root)
    caps = manifest_tool.build_capabilities(facts, manifest)
    rstatus = runtime_status(runtime_root, allow_priv)
    provenance = detect_runtime_provenance(runtime_root, manifest, rstatus)
    caps["launcher"] = {
        "launcher_path": WRAPPER_PATH if os.path.exists(WRAPPER_PATH) else LAUNCHER_PY,
        "runtime": rstatus,
        "runtime_provenance": provenance,
        "facts_source": facts_meta,
        "mode_policy": {
            "selection_order": _safe_get(manifest, "backend", "execution", "namespace_policy"),
            "allow_privileged": bool(allow_priv),
        },
    }
    sys.stdout.write(manifest_tool.dumps_json(caps))
    return 0


def _receipt_status(host_qualified, runtime_usable, action_sha, pending_runtime):
    if not host_qualified:
        return "unqualified_host"
    if not runtime_usable:
        return "runtime_unusable"
    if action_sha is None:
        return "missing_action_sha"
    return "pending_runtime_build" if pending_runtime else "built_runtime"


def compat_receipt_block():
    compat_dir = os.path.join(REPO_ROOT, "runtime", "compat")
    sha_file = os.path.join(compat_dir, "binary.sha256")
    scope_file = os.path.join(compat_dir, "scope.json")
    block = {"transitional": True, "page_size_scope": "unknown", "sha256": None}
    try:
        with open(sha_file, "r", encoding="utf-8") as handle:
            fields = handle.read().split()
        if fields:
            block["sha256"] = fields[0]
    except OSError:
        pass
    try:
        with open(scope_file, "r", encoding="utf-8") as handle:
            scope = json.load(handle)
        if isinstance(scope, dict) and isinstance(scope.get("page_size_scope"), str):
            block["page_size_scope"] = scope["page_size_scope"]
            if isinstance(scope.get("page_size_virtualization"), str):
                block["page_size_virtualization"] = scope["page_size_virtualization"]
    except (OSError, ValueError):
        pass
    return block


def cmd_receipt(args):
    _ensure_modules(need_manifest=True)
    runtime_root = resolve_runtime_root(args.runtime_root)
    allow_priv = resolve_allow_privileged(False)
    try:
        manifest = load_manifest()
    except manifest_tool.ToolError as exc:
        _error("manifest", str(exc))
        return 2
    facts, facts_meta = gather_facts(runtime_root)
    doctor = manifest_tool.evaluate_host(facts, manifest)
    rstatus = runtime_status(runtime_root, allow_priv)
    provenance = detect_runtime_provenance(runtime_root, manifest, rstatus)
    action_sha, action_sha_source = resolve_action_sha()
    host_qualified = bool(doctor["qualified"])
    runtime_usable = bool(rstatus["usable"])
    pending_runtime = _safe_get(manifest, "runtime_digest", "status") == "pending_build"
    receipt = None
    if host_qualified and runtime_usable and action_sha is not None:
        try:
            receipt = manifest_tool.build_receipt(manifest, action_sha, facts)
        except manifest_tool.ToolError:
            receipt = None
    if receipt is None:
        receipt = {
            "schema": manifest_tool.SCHEMA_RECEIPT,
            "action_sha": action_sha,
            "backend_sha": manifest["backend"]["commit"],
            "backend_repository": manifest["backend"]["repository"],
            "runtime_digest": manifest["runtime_digest"]["value"],
            "runtime_digest_status": manifest["runtime_digest"]["status"],
            "runtime_definition_digest": manifest["runtime_digest"]["definition_digest"],
            "receipt_status": _receipt_status(host_qualified, runtime_usable, action_sha, pending_runtime),
            "target": manifest["target"],
            "fallback_count": manifest["fallback_count"],
            "manifest_schema": manifest["schema"],
            "manifest_digest": manifest["manifest_digest"],
            "host_qualified": host_qualified,
            "host_facts": facts,
            "sdk_sysroot_identity": manifest["runtime"]["sdk_sysroot"],
            "toolchain_digests": manifest["runtime"]["toolchain"],
            "artifact_hashes": manifest_tool.project_artifact_hashes(manifest),
            "test_ids_results": {"status": "pending", "results": []},
            "timings": None,
            "execution_mode": manifest["runtime"]["execution_modes"],
        }
    projected = manifest_tool.project_artifact_hashes(manifest)
    receipt["artifacts"] = projected
    receipt["artifact_hashes"] = projected
    receipt["runtime_provenance"] = provenance
    receipt["launcher_provenance"] = _launcher_provenance(action_sha_source)
    receipt["runtime_root"] = os.path.abspath(runtime_root)
    receipt["runtime_usable"] = runtime_usable
    receipt["host_facts_source"] = facts_meta
    receipt["eval_marker"] = provenance.get("marker")
    receipt["fallback_count"] = 0
    receipt["compat"] = compat_receipt_block()
    receipt["receipt_digest"] = manifest_tool.compute_receipt_digest(receipt)
    if host_qualified and runtime_usable and action_sha is not None:
        errors = manifest_tool.validate_receipt_doc(receipt, manifest=manifest)
        if errors:
            _error("receipt_invalid", "; ".join(errors))
            return 1
    sys.stdout.write(manifest_tool.dumps_json(receipt))
    return 0


def _split_double_dash(rest):
    if "--" in rest:
        index = rest.index("--")
        return rest[:index], rest[index + 1 :]
    return rest, None


def build_parser():
    parser = argparse.ArgumentParser(
        prog="macos27",
        description=(
            "Explicit guest execution wrapper for action-macos-27-emulated. "
            "Subcommands: run, shell, doctor, capabilities, receipt. The host context stays Linux."
        ),
    )
    sub = parser.add_subparsers(dest="command", metavar="command")
    p_run = sub.add_parser(
        "run",
        help="execute a guest Mach-O fixture in the current case directory",
        description="Validate and execute one guest Mach-O fixture in the current directory.",
    )
    p_run.add_argument("--env", action="append", default=[], metavar="K=V", help="explicit guest environment entry (repeatable)")
    p_run.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT, metavar="N", help="guest timeout in seconds (default: 14)")
    p_run.add_argument(
        "--mode",
        choices=("auto", "nonroot", "rootless", "privileged"),
        default="auto",
        help="execution mode policy (default: auto -> nonroot for unprivileged runtimes; root only with --allow-privileged)",
    )
    p_run.add_argument(
        "--allow-privileged",
        action="store_true",
        help="explicitly permit privileged root mode for an euid 0 or setuid-root runtime; never escalates with sudo",
    )
    p_run.add_argument("--runtime-root", default=None, metavar="PATH", help="Darling install root (default: MACOS27_RUNTIME_ROOT or /opt/darling)")
    p_run.add_argument("guest", nargs="*", help="guest executable relative to cwd and its arguments after --")
    p_run.set_defaults(func=cmd_run)

    p_shell = sub.add_parser(
        "shell",
        help="run an explicit guest shell command through the runtime",
        description="Run an explicit guest command with Darling's shell subcommand in the current directory.",
    )
    p_shell.add_argument("--env", action="append", default=[], metavar="K=V", help="explicit guest environment entry (repeatable)")
    p_shell.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT, metavar="N", help="guest timeout in seconds (default: 14)")
    p_shell.add_argument(
        "--mode",
        choices=("auto", "nonroot", "rootless", "privileged"),
        default="auto",
        help="execution mode policy (default: auto -> nonroot for unprivileged runtimes)",
    )
    p_shell.add_argument("--allow-privileged", action="store_true", help="explicitly permit privileged root mode for a privileged runtime")
    p_shell.add_argument("--runtime-root", default=None, metavar="PATH", help="Darling install root (default: MACOS27_RUNTIME_ROOT or /opt/darling)")
    p_shell.add_argument("cmd", nargs="*", help="guest command and arguments after --")
    p_shell.set_defaults(func=cmd_shell)

    p_doctor = sub.add_parser(
        "doctor",
        help="check host qualification and runtime presence/usable mode",
        description="Evaluate host facts against the runtime manifest and check runtime presence and mode policy.",
    )
    p_doctor.add_argument("--runtime-root", default=None, metavar="PATH", help="Darling install root (default: MACOS27_RUNTIME_ROOT or /opt/darling)")
    p_doctor.add_argument("--json", action="store_true", help="print the full doctor report as JSON")
    p_doctor.set_defaults(func=cmd_doctor)

    p_caps = sub.add_parser(
        "capabilities",
        help="report host arch/page facts and honest per-profile status",
        description="Report host facts, runtime presence and honest per-profile capability status as JSON.",
    )
    p_caps.add_argument("--runtime-root", default=None, metavar="PATH", help="Darling install root (default: MACOS27_RUNTIME_ROOT or /opt/darling)")
    p_caps.set_defaults(func=cmd_capabilities)

    p_receipt = sub.add_parser(
        "receipt",
        help="print one receipt JSON object with required fields and zero fallback",
        description="Print one action-macos-27.receipt.v1 JSON object with host, runtime and launcher provenance.",
    )
    p_receipt.add_argument("--runtime-root", default=None, metavar="PATH", help="Darling install root (default: MACOS27_RUNTIME_ROOT or /opt/darling)")
    p_receipt.set_defaults(func=cmd_receipt)
    return parser, p_run, p_shell


PARSER, RUN_PARSER, SHELL_PARSER = build_parser()


def main(argv=None):
    raw = list(sys.argv[1:] if argv is None else argv)
    if not raw:
        PARSER.print_help(sys.stderr)
        return 2
    if raw[0] in ("-h", "--help"):
        PARSER.parse_args(raw)
        return 0
    if raw[0] == "help":
        PARSER.parse_args(["--help"])
        return 0
    command = raw[0]
    rest = raw[1:]
    if command == "run":
        options, guest = _split_double_dash(rest)
        args = RUN_PARSER.parse_args(options)
        if guest is not None:
            args.guest = guest
        return args.func(args)
    if command == "shell":
        options, cmd = _split_double_dash(rest)
        args = SHELL_PARSER.parse_args(options)
        if cmd is not None:
            args.cmd = cmd
        return args.func(args)
    args = PARSER.parse_args(raw)
    if not hasattr(args, "func"):
        PARSER.print_help(sys.stderr)
        return 2
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
