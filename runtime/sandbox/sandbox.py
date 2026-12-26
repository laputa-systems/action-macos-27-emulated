#!/usr/bin/env python3
"""Sandbox primitives for the action-macos-27-emulated F1 host contract.

Python 3 standard library only, deterministic, importable and CLI-runnable.
Works on macOS and Linux; no Linux-only module-level imports and no /proc reads.
This module is not a security boundary against hostile guest code; see
runtime/sandbox/README.md for the exact contract and non-scope.
"""

import argparse
import base64
import hashlib
import json
import math
import os
import re
import selectors
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Mapping

SCHEMA_SELFTEST = "action-macos-27.sandbox-selftest.v1"
SCHEMA_ISOLATION = "action-macos-27.sandbox-isolation.v1"
SCHEMA_PROBE = "action-macos-27.sandbox-probe.v1"

CORE_ENV_KEYS = ("PATH", "HOME", "TMPDIR", "LANG")
RESERVED_ENV_KEYS = frozenset(CORE_ENV_KEYS)
DEFAULT_PATH = "/usr/local/bin:/usr/bin:/bin"
DEFAULT_LANG = "C.UTF-8"
DEFAULT_TIMEOUT = 20.0
DEFAULT_GRACE = 1.0
DEFAULT_POLL_INTERVAL = 0.02
STAGED_DIRS = ("bin", "malformed")
CASE_HOME_NAME = ".home"
CASE_TMP_NAME = ".tmp"
KILL_REAP_BOUND = 2.0
READ_CHUNK = 65536
WRITE_CHUNK = 65536
MAX_IO_CHUNKS_PER_WAKE = 4

ENV_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
HOST_PATH_ISOLATION_CASE = "host.sandbox.no_host_path.v1"


class SandboxError(Exception):
    """Invalid sandbox input or refused unsafe path."""


class PathEscapeError(SandboxError):
    """A guest path argument escapes the case directory."""


def _as_path(value, what):
    if not isinstance(value, str) or value == "":
        raise SandboxError("%s must be a non-empty string" % what)
    if "\x00" in value:
        raise SandboxError("%s must not contain NUL" % what)
    return os.path.abspath(value)


def _sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _validate_env_key(key):
    if not isinstance(key, str) or not ENV_KEY_RE.match(key):
        raise SandboxError("invalid environment key: %r" % (key,))
    return key


def _validate_env_value(key, value):
    if not isinstance(value, str):
        raise SandboxError("environment value for %s must be a string" % key)
    if "\x00" in value or "\n" in value or "\r" in value:
        raise SandboxError("environment value for %s must not contain NUL or newline" % key)
    return value


def _validate_env_mapping(env, what="env"):
    if not isinstance(env, Mapping):
        raise SandboxError("%s must be a mapping of strings" % what)
    checked = {}
    for key in sorted(env.keys()):
        _validate_env_key(key)
        checked[key] = _validate_env_value(key, env[key])
    return checked


def _validate_relative_path(rel_path, what="expected path"):
    if not isinstance(rel_path, str) or rel_path == "":
        raise SandboxError("%s must be a non-empty string" % what)
    if "\x00" in rel_path or "\\" in rel_path or rel_path.startswith("/"):
        raise SandboxError("%s must be a relative POSIX path: %r" % (what, rel_path))
    parts = rel_path.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise SandboxError("%s must not contain empty, '.' or '..' components: %r" % (what, rel_path))
    return rel_path


def _within(root_real, candidate_real):
    try:
        return os.path.commonpath([root_real, candidate_real]) == root_real
    except ValueError:
        return False


def _copy_tree_no_symlinks(src_dir, dst_dir, rel_root=""):
    src_stat = os.lstat(src_dir)
    if not stat.S_ISDIR(src_stat.st_mode):
        raise SandboxError("fixtures source is not a directory: %s" % src_dir)
    os.mkdir(dst_dir, stat.S_IMODE(src_stat.st_mode) | 0o700)
    os.chmod(dst_dir, stat.S_IMODE(src_stat.st_mode) | 0o700)
    for name in sorted(os.listdir(src_dir)):
        if name in ("", ".", "..") or "/" in name or "\\" in name or "\x00" in name:
            raise SandboxError("unsafe fixtures entry name: %r" % (name,))
        rel = rel_root + "/" + name if rel_root else name
        src_path = os.path.join(src_dir, name)
        dst_path = os.path.join(dst_dir, name)
        entry_stat = os.lstat(src_path)
        if stat.S_ISLNK(entry_stat.st_mode):
            raise SandboxError("refusing symlink in fixtures tree: %s" % rel)
        if stat.S_ISDIR(entry_stat.st_mode):
            _copy_tree_no_symlinks(src_path, dst_path, rel)
        elif stat.S_ISREG(entry_stat.st_mode):
            with open(src_path, "rb") as reader, open(dst_path, "xb") as writer:
                shutil.copyfileobj(reader, writer, 1024 * 1024)
            os.chmod(dst_path, stat.S_IMODE(entry_stat.st_mode))
        else:
            raise SandboxError("unsupported file type in fixtures tree: %s" % rel)


def _collect_staged_hashes(case_dir, staged_dirs):
    hashes = {}
    staged = []
    for top in staged_dirs:
        top_path = os.path.join(case_dir, top)
        for base, dirs, files in os.walk(top_path):
            dirs.sort()
            for name in sorted(files):
                full = os.path.join(base, name)
                rel = os.path.relpath(full, case_dir).replace(os.sep, "/")
                staged.append(rel)
                hashes[rel] = _sha256_file(full)
    staged.sort()
    return staged, {key: hashes[key] for key in sorted(hashes)}


def stage_case(source_fixtures_dir, work_dir):
    """Copy bin/ and malformed/ fixtures into a fresh per-invocation case dir."""
    src = _as_path(source_fixtures_dir, "source_fixtures_dir")
    work = _as_path(work_dir, "work_dir")
    if os.path.islink(src):
        raise SandboxError("refusing symlink source fixtures directory: %s" % src)
    if not os.path.isdir(src):
        raise SandboxError("source fixtures directory not found: %s" % src)
    if os.path.islink(work):
        raise SandboxError("refusing symlink work directory: %s" % work)
    if os.path.exists(work) and not os.path.isdir(work):
        raise SandboxError("work directory is not a directory: %s" % work)
    selected = []
    for name in STAGED_DIRS:
        candidate = os.path.join(src, name)
        try:
            entry_stat = os.lstat(candidate)
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(entry_stat.st_mode):
            raise SandboxError("refusing symlink fixtures subdirectory: %s" % name)
        if not stat.S_ISDIR(entry_stat.st_mode):
            raise SandboxError("fixtures entry is not a directory: %s" % name)
        selected.append(name)
    if not selected:
        raise SandboxError("source fixtures directory has none of: %s" % ", ".join(STAGED_DIRS))
    os.makedirs(work, exist_ok=True)
    case_dir = tempfile.mkdtemp(prefix="case-", dir=work)
    try:
        for name in selected:
            _copy_tree_no_symlinks(os.path.join(src, name), os.path.join(case_dir, name), name)
        home = os.path.join(case_dir, CASE_HOME_NAME)
        tmp = os.path.join(case_dir, CASE_TMP_NAME)
        os.mkdir(home, 0o700)
        os.mkdir(tmp, 0o700)
        os.chmod(home, 0o700)
        os.chmod(tmp, 0o700)
        staged, hashes = _collect_staged_hashes(case_dir, selected)
        return {
            "case_dir": case_dir,
            "home": home,
            "tmp": tmp,
            "source": src,
            "staged": staged,
            "hashes": hashes,
        }
    except BaseException:
        shutil.rmtree(case_dir, ignore_errors=True)
        raise


def build_env(case_dir, extra_env=None, base=None):
    """Build an allowlist-only environment for a staged case directory."""
    root = _as_path(case_dir, "case_dir")
    if base is None:
        base = os.environ
    if base is not None and not isinstance(base, Mapping):
        raise SandboxError("base must be a mapping or None")
    path_value = base.get("PATH") if isinstance(base, Mapping) else None
    if (
        not isinstance(path_value, str)
        or path_value == ""
        or "\x00" in path_value
        or "\n" in path_value
        or "\r" in path_value
    ):
        path_value = DEFAULT_PATH
    env = {
        "PATH": path_value,
        "HOME": os.path.join(root, CASE_HOME_NAME),
        "TMPDIR": os.path.join(root, CASE_TMP_NAME),
        "LANG": DEFAULT_LANG,
    }
    if extra_env is None:
        return env
    if not isinstance(extra_env, Mapping):
        raise SandboxError("extra_env must be a mapping")
    for key in sorted(extra_env.keys()):
        _validate_env_key(key)
        if key in RESERVED_ENV_KEYS:
            raise SandboxError("extra_env may not override reserved key: %s" % key)
        env[key] = _validate_env_value(key, extra_env[key])
    return env


def _validate_number(value, what, allow_zero=True):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SandboxError("%s must be a number" % what)
    number = float(value)
    if not math.isfinite(number) or number < 0 or (not allow_zero and number <= 0):
        raise SandboxError("%s must be finite and %s" % (what, "non-negative" if allow_zero else "positive"))
    return number


def _validate_capture_limit(capture_limit):
    if capture_limit is None:
        return None
    if isinstance(capture_limit, bool) or not isinstance(capture_limit, int) or capture_limit < 0:
        raise SandboxError("capture_limit must be None or a non-negative integer")
    return capture_limit


def _validate_argv(argv):
    if isinstance(argv, (str, bytes, bytearray)):
        raise SandboxError("argv must be a sequence of strings, not a single string")
    try:
        args = list(argv)
    except TypeError:
        raise SandboxError("argv must be a sequence of strings")
    if not args:
        raise SandboxError("argv must not be empty")
    for arg in args:
        if not isinstance(arg, str):
            raise SandboxError("argv entries must be strings")
        if "\x00" in arg:
            raise SandboxError("argv entries must not contain NUL")
    if args[0] == "":
        raise SandboxError("argv[0] must not be empty")
    return args


def _signal_group(pgid, signum):
    try:
        os.killpg(pgid, signum)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        try:
            os.kill(pgid, signum)
            return True
        except OSError:
            return False
    except OSError:
        return False


def _group_alive(pgid):
    try:
        os.killpg(pgid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _terminate_lingering_group(pgid, grace):
    if not _group_alive(pgid):
        return
    _signal_group(pgid, signal.SIGTERM)
    deadline = time.monotonic() + grace
    while time.monotonic() < deadline and _group_alive(pgid):
        time.sleep(0.01)
    if _group_alive(pgid):
        _signal_group(pgid, signal.SIGKILL)
        deadline = time.monotonic() + KILL_REAP_BOUND
        while time.monotonic() < deadline and _group_alive(pgid):
            time.sleep(0.01)


def run_bounded(
    argv,
    cwd,
    env,
    stdin_bytes=b"",
    timeout=DEFAULT_TIMEOUT,
    capture_limit=None,
    grace=DEFAULT_GRACE,
    cancel_event=None,
    cancel_callback=None,
    catch_signals=True,
    poll_interval=DEFAULT_POLL_INTERVAL,
):
    """Run argv in a new process group with bounded time and optional capture cap.

    On timeout or cancellation the whole process group receives SIGTERM, then
    SIGKILL after grace. Pipes are closed and the child is reaped before return.
    Spawn OSError is returned in the result (rc None, error non-empty), not raised.
    """
    args = _validate_argv(argv)
    work_dir = _as_path(cwd, "cwd")
    child_env = _validate_env_mapping(env)
    if isinstance(stdin_bytes, str):
        raise SandboxError("stdin_bytes must be bytes-like")
    try:
        stdin_data = bytes(stdin_bytes)
    except TypeError:
        raise SandboxError("stdin_bytes must be bytes-like")
    timeout_value = None if timeout is None else _validate_number(timeout, "timeout")
    grace_value = _validate_number(grace, "grace")
    limit = _validate_capture_limit(capture_limit)
    poll = _validate_number(poll_interval, "poll_interval", allow_zero=False)
    if cancel_event is not None and not hasattr(cancel_event, "is_set"):
        raise SandboxError("cancel_event must provide is_set()")
    if cancel_callback is not None and not callable(cancel_callback):
        raise SandboxError("cancel_callback must be callable")

    cancel_flag = {"requested": False, "signum": None}
    saved_handlers = []
    if catch_signals and threading.current_thread() is threading.main_thread():
        def _on_signal(signum, _frame):
            cancel_flag["requested"] = True
            if cancel_flag["signum"] is None:
                cancel_flag["signum"] = signum

        for signum in (getattr(signal, "SIGTERM", None), getattr(signal, "SIGINT", None)):
            if signum is None:
                continue
            try:
                previous = signal.getsignal(signum)
                signal.signal(signum, _on_signal)
            except (ValueError, OSError):
                continue
            saved_handlers.append((signum, previous))

    start = time.monotonic()
    proc = None
    selector = None
    stdin_obj = None
    stream_objs = {}
    open_streams = set()
    stdin_open = False
    stdin_view = None
    stdin_offset = 0

    buffers = {"stdout": bytearray(), "stderr": bytearray()}
    truncated = {"stdout": False, "stderr": False}

    def _close_stream(name):
        if name not in open_streams:
            return
        open_streams.discard(name)
        obj = stream_objs.get(name)
        if obj is None:
            return
        try:
            selector.unregister(obj)
        except (KeyError, ValueError, OSError):
            pass
        try:
            obj.close()
        except OSError:
            pass

    def _close_stdin():
        nonlocal stdin_open
        if not stdin_open:
            return
        stdin_open = False
        if stdin_obj is None:
            return
        try:
            selector.unregister(stdin_obj)
        except (KeyError, ValueError, OSError):
            pass
        try:
            stdin_obj.close()
        except OSError:
            pass

    def _read_ready(name):
        obj = stream_objs.get(name)
        if obj is None:
            return
        for _ in range(MAX_IO_CHUNKS_PER_WAKE):
            try:
                chunk = os.read(obj.fileno(), READ_CHUNK)
            except BlockingIOError:
                return
            except OSError:
                _close_stream(name)
                return
            if not chunk:
                _close_stream(name)
                return
            buf = buffers[name]
            if limit is None:
                buf.extend(chunk)
            else:
                room = limit - len(buf)
                if room > 0:
                    buf.extend(chunk[:room])
                if len(chunk) > room:
                    truncated[name] = True

    def _write_stdin():
        nonlocal stdin_offset
        if not stdin_open or stdin_obj is None or stdin_view is None:
            return
        for _ in range(MAX_IO_CHUNKS_PER_WAKE):
            if stdin_offset >= len(stdin_view):
                _close_stdin()
                return
            end = min(stdin_offset + WRITE_CHUNK, len(stdin_view))
            try:
                written = os.write(stdin_obj.fileno(), stdin_view[stdin_offset:end])
            except BlockingIOError:
                return
            except OSError:
                _close_stdin()
                return
            if written <= 0:
                _close_stdin()
                return
            stdin_offset += written

    try:
        try:
            proc = subprocess.Popen(
                args,
                cwd=work_dir,
                env=child_env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                start_new_session=True,
                close_fds=True,
            )
        except OSError as exc:
            return {
                "rc": None,
                "stdout": b"",
                "stderr": b"",
                "timed_out": False,
                "signaled": False,
                "duration_ms": round((time.monotonic() - start) * 1000.0, 3),
                "cancelled": False,
                "cancelled_by_signal": None,
                "stdout_truncated": False,
                "stderr_truncated": False,
                "truncated": False,
                "capture_limit": limit,
                "error": "%s: %s" % (type(exc).__name__, exc),
            }

        pgid = proc.pid
        selector = selectors.DefaultSelector()
        stream_objs = {"stdout": proc.stdout, "stderr": proc.stderr}
        stdin_obj = proc.stdin
        os.set_blocking(proc.stdout.fileno(), False)
        os.set_blocking(proc.stderr.fileno(), False)
        selector.register(proc.stdout, selectors.EVENT_READ, "stdout")
        selector.register(proc.stderr, selectors.EVENT_READ, "stderr")
        open_streams = {"stdout", "stderr"}
        if stdin_data:
            os.set_blocking(stdin_obj.fileno(), False)
            selector.register(stdin_obj, selectors.EVENT_WRITE, "stdin")
            stdin_open = True
            stdin_view = memoryview(stdin_data)
        else:
            try:
                stdin_obj.close()
            except OSError:
                pass

        deadline = None if timeout_value is None else start + timeout_value
        timed_out = False
        cancelled = False
        cancel_signal = None
        rc = None

        while True:
            if cancel_flag["requested"]:
                if not cancelled:
                    cancelled = True
                    cancel_signal = cancel_flag["signum"]
            if cancel_event is not None and cancel_event.is_set():
                cancelled = True
            if cancel_callback is not None and not cancelled:
                if cancel_callback():
                    cancelled = True
            now = time.monotonic()
            if not timed_out and not cancelled and deadline is not None and now >= deadline:
                timed_out = True
            if timed_out or cancelled:
                break
            if not open_streams and not stdin_open:
                if proc.poll() is not None:
                    break
                wait = poll
                if deadline is not None:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        timed_out = True
                        break
                    wait = min(wait, remaining)
                time.sleep(wait)
                continue
            wait = poll
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    timed_out = True
                    break
                wait = min(wait, remaining)
            for key, _mask in selector.select(wait):
                name = key.data
                if name == "stdin":
                    _write_stdin()
                else:
                    _read_ready(name)

        if timed_out or cancelled:
            _close_stdin()
            _signal_group(pgid, signal.SIGTERM)
            grace_deadline = time.monotonic() + grace_value
            while True:
                remaining = grace_deadline - time.monotonic()
                if remaining <= 0:
                    break
                if proc.poll() is not None and not _group_alive(pgid):
                    break
                step = min(poll, remaining)
                if open_streams:
                    for key, _mask in selector.select(step):
                        if key.data == "stdin":
                            _close_stdin()
                        else:
                            _read_ready(key.data)
                else:
                    time.sleep(step)
            if proc.poll() is None or _group_alive(pgid):
                _signal_group(pgid, signal.SIGKILL)
                kill_deadline = time.monotonic() + KILL_REAP_BOUND
                while time.monotonic() < kill_deadline:
                    if proc.poll() is not None and not _group_alive(pgid) and not open_streams:
                        break
                    step = min(poll, max(0.0, kill_deadline - time.monotonic()))
                    if open_streams:
                        for key, _mask in selector.select(step):
                            if key.data == "stdin":
                                _close_stdin()
                            else:
                                _read_ready(key.data)
                    else:
                        time.sleep(step)
                if proc.poll() is None or _group_alive(pgid):
                    _signal_group(pgid, signal.SIGKILL)
            if proc.poll() is None:
                try:
                    proc.wait(timeout=KILL_REAP_BOUND)
                except subprocess.TimeoutExpired:
                    _signal_group(pgid, signal.SIGKILL)
                    proc.wait()
            rc = proc.returncode
        else:
            rc = proc.wait()

        if proc.poll() is not None and _group_alive(pgid):
            _terminate_lingering_group(pgid, grace_value)

        duration_ms = round((time.monotonic() - start) * 1000.0, 3)
        return {
            "rc": rc,
            "stdout": bytes(buffers["stdout"]),
            "stderr": bytes(buffers["stderr"]),
            "timed_out": bool(timed_out),
            "signaled": bool(rc is not None and rc < 0),
            "duration_ms": duration_ms,
            "cancelled": bool(cancelled),
            "cancelled_by_signal": cancel_signal,
            "stdout_truncated": bool(truncated["stdout"]),
            "stderr_truncated": bool(truncated["stderr"]),
            "truncated": bool(truncated["stdout"] or truncated["stderr"]),
            "capture_limit": limit,
            "error": "",
        }
    finally:
        if selector is not None:
            if stdin_open:
                _close_stdin()
            for name in list(open_streams):
                _close_stream(name)
            try:
                selector.close()
            except OSError:
                pass
        if proc is not None:
            try:
                if proc.poll() is None:
                    _signal_group(proc.pid, signal.SIGTERM)
                    deadline = time.monotonic() + grace_value
                    while time.monotonic() < deadline and proc.poll() is None:
                        time.sleep(0.01)
                    if proc.poll() is None or _group_alive(proc.pid):
                        _signal_group(proc.pid, signal.SIGKILL)
                elif _group_alive(proc.pid):
                    _signal_group(proc.pid, signal.SIGKILL)
                if proc.poll() is None:
                    try:
                        proc.wait(timeout=KILL_REAP_BOUND)
                    except subprocess.TimeoutExpired:
                        _signal_group(proc.pid, signal.SIGKILL)
                        try:
                            proc.wait(timeout=KILL_REAP_BOUND)
                        except subprocess.TimeoutExpired:
                            pass
            except Exception:
                pass
        for signum, previous in reversed(saved_handlers):
            try:
                signal.signal(signum, previous)
            except (ValueError, OSError):
                pass


def _make_tree_writable(root):
    for base, dirs, files in os.walk(root, topdown=False, followlinks=False):
        for name in dirs + files:
            path = os.path.join(base, name)
            try:
                entry_stat = os.lstat(path)
            except OSError:
                continue
            if stat.S_ISLNK(entry_stat.st_mode):
                continue
            try:
                os.chmod(path, 0o700 if stat.S_ISDIR(entry_stat.st_mode) else 0o600)
            except OSError:
                pass
    try:
        os.chmod(root, 0o700)
    except OSError:
        pass


def cleanup(case_dir):
    """Remove a directory created by stage_case; returns False when already absent."""
    root = _as_path(case_dir, "case_dir")
    try:
        entry_stat = os.lstat(root)
    except FileNotFoundError:
        return False
    if stat.S_ISLNK(entry_stat.st_mode):
        raise SandboxError("refusing to clean a symlink: %s" % root)
    if not stat.S_ISDIR(entry_stat.st_mode):
        raise SandboxError("refusing to clean a non-directory: %s" % root)
    real = os.path.realpath(root)
    home = os.path.realpath(os.path.expanduser("~"))
    if real == os.path.sep or real == home or len(real.strip(os.path.sep).split(os.path.sep)) < 2:
        raise SandboxError("refusing to clean unsafe path: %s" % root)
    if os.path.dirname(real) == real:
        raise SandboxError("refusing to clean filesystem root: %s" % root)
    if not os.path.basename(root).startswith("case-"):
        raise SandboxError("refusing to clean directory not created by stage_case: %s" % root)
    try:
        shutil.rmtree(root)
    except OSError:
        _make_tree_writable(root)
        shutil.rmtree(root)
    return True


def verify_integrity(case_dir, expected_hashes):
    """Re-hash main and aux files; return sorted modified/missing problem records."""
    root = _as_path(case_dir, "case_dir")
    if not isinstance(expected_hashes, Mapping):
        raise SandboxError("expected_hashes must be a mapping")
    problems = []
    for rel_path in sorted(expected_hashes.keys()):
        _validate_relative_path(rel_path)
        expected = expected_hashes[rel_path]
        if not isinstance(expected, str) or expected == "":
            raise SandboxError("expected hash for %s must be a non-empty string" % rel_path)
        full = os.path.join(root, rel_path)
        try:
            entry_stat = os.lstat(full)
        except FileNotFoundError:
            problems.append({"path": rel_path, "status": "missing", "expected": expected, "actual": None})
            continue
        except OSError:
            problems.append({"path": rel_path, "status": "modified", "expected": expected, "actual": "unreadable"})
            continue
        if stat.S_ISLNK(entry_stat.st_mode):
            problems.append({"path": rel_path, "status": "modified", "expected": expected, "actual": "symlink"})
            continue
        if not stat.S_ISREG(entry_stat.st_mode):
            problems.append({"path": rel_path, "status": "modified", "expected": expected, "actual": "not_regular"})
            continue
        try:
            actual = _sha256_file(full)
        except OSError:
            problems.append({"path": rel_path, "status": "modified", "expected": expected, "actual": "unreadable"})
            continue
        if actual != expected:
            problems.append({"path": rel_path, "status": "modified", "expected": expected, "actual": actual})
    return problems


def _validate_guest_arg(guest_arg):
    if not isinstance(guest_arg, str) or guest_arg == "":
        raise SandboxError("guest path argument must be a non-empty string")
    if "\x00" in guest_arg:
        raise SandboxError("guest path argument must not contain NUL")


def resolve_guest_path(case_dir, guest_arg):
    """Resolve a guest path argument inside case_dir or raise PathEscapeError."""
    root = _as_path(case_dir, "case_dir")
    if os.path.islink(root):
        raise SandboxError("refusing symlink case directory: %s" % root)
    if not os.path.isdir(root):
        raise SandboxError("case directory not found: %s" % root)
    _validate_guest_arg(guest_arg)
    parts = guest_arg.split("/")
    if ".." in parts:
        raise PathEscapeError("guest path traversal rejected: %r" % guest_arg)
    root_real = os.path.realpath(root)
    if os.path.isabs(guest_arg):
        candidate = guest_arg
    else:
        candidate = os.path.join(root, guest_arg)
    resolved = os.path.realpath(candidate)
    if not _within(root_real, resolved):
        raise PathEscapeError("guest path escapes case directory: %r" % guest_arg)
    return resolved


def check_host_path_arg(case_dir, arg):
    """Validate one guest argv token for host-path isolation before execution.

    Every non-empty token is resolved inside case_dir; escapes (absolute paths
    outside, '..' components, symlinks resolving outside) raise PathEscapeError.
    The empty token and tokens naming nothing inside case_dir pass through
    unchanged. Returns the original token on success.
    """
    if not isinstance(arg, str):
        raise SandboxError("guest argument must be a string")
    if "\x00" in arg:
        raise SandboxError("guest argument must not contain NUL")
    if arg == "":
        return arg
    resolve_guest_path(case_dir, arg)
    return arg


def isolation_report(case_dir):
    """Report workspace staging and host-path argument policy checks for case_dir."""
    root = _as_path(case_dir, "case_dir")
    exists = os.path.exists(root)
    is_link = os.path.islink(root)
    is_dir = os.path.isdir(root) and not is_link
    env = build_env(root)
    root_real = os.path.realpath(root)
    home_inside = False
    tmp_inside = False
    if is_dir:
        home_inside = _within(root_real, os.path.realpath(env["HOME"]))
        tmp_inside = _within(root_real, os.path.realpath(env["TMPDIR"]))
    else:
        home_inside = env["HOME"].startswith(root + os.sep)
        tmp_inside = env["TMPDIR"].startswith(root + os.sep)
    symlinks = []
    escaping = []
    if is_dir:
        for base, dirs, files in os.walk(root, followlinks=False):
            dirs.sort()
            for name in sorted(dirs) + sorted(files):
                full = os.path.join(base, name)
                if os.path.islink(full):
                    rel = os.path.relpath(full, root).replace(os.sep, "/")
                    symlinks.append(rel)
                    if not _within(root_real, os.path.realpath(full)):
                        escaping.append(rel)
    env_keys = sorted(env.keys())
    checks = {
        "case_dir_absolute": os.path.isabs(root),
        "case_dir_exists": exists,
        "case_dir_is_dir": is_dir,
        "case_dir_not_symlink": not is_link,
        "env_keys_allowlisted": env_keys == sorted(CORE_ENV_KEYS),
        "home_inside_case_dir": bool(home_inside),
        "tmpdir_inside_case_dir": bool(tmp_inside),
        "no_secret_env_keys": not any(k in env for k in ("GITHUB_TOKEN", "ACTIONS_RUNTIME_TOKEN", "SSH_AUTH_SOCK")),
        "no_escaping_symlinks": not escaping,
    }
    return {
        "schema": SCHEMA_ISOLATION,
        "case_dir": root,
        "checks": checks,
        "env_keys": env_keys,
        "symlinks": sorted(symlinks),
        "escaping_symlinks": sorted(escaping),
        "host_path_isolation_contract": {
            "case_id": HOST_PATH_ISOLATION_CASE,
            "driver": "host_path_isolation",
            "enforced_by": "check_host_path_arg",
            "launcher_requirement": (
                "reject the invocation with a non-zero, non-signaled exit before executing the guest "
                "when a guest path argument resolves outside the case directory"
            ),
            "kernel_isolation": False,
            "note": (
                "no VM, mount or kernel namespace isolation is implemented: unprivileged mount/pid/net "
                "and uid_map namespaces are blocked on the qualified runners; path-argument rejection "
                "is the documented host-path test contract"
            ),
        },
        "ok": all(checks.values()),
    }


def _selftest():
    checks = {}
    with tempfile.TemporaryDirectory(prefix="sandbox-selftest-") as outer:
        fixtures = os.path.join(outer, "fixtures")
        os.makedirs(os.path.join(fixtures, "bin"))
        os.makedirs(os.path.join(fixtures, "malformed"))
        with open(os.path.join(fixtures, "bin", "ok"), "wb") as handle:
            handle.write(b"#!/bin/sh\nexit 0\n")
        with open(os.path.join(fixtures, "bin", "lib.fake"), "wb") as handle:
            handle.write(b"aux-data\n")
        with open(os.path.join(fixtures, "malformed", "bad.bin"), "wb") as handle:
            handle.write(b"bad")
        work = os.path.join(outer, "work")
        staged = stage_case(fixtures, work)
        case_dir = staged["case_dir"]
        checks["stage_case"] = (
            os.path.isdir(case_dir)
            and os.path.isdir(staged["home"])
            and os.path.isdir(staged["tmp"])
            and staged["staged"] == ["bin/lib.fake", "bin/ok", "malformed/bad.bin"]
            and len(staged["hashes"]) == 3
        )
        env = build_env(
            case_dir,
            extra_env={"F0_EMPTY": "", "F0_ALPHA": "one"},
            base={
                "PATH": os.environ.get("PATH", DEFAULT_PATH),
                "GITHUB_TOKEN": "selftest-secret-must-not-leak",
                "ACTIONS_RUNTIME_TOKEN": "selftest-runtime-token-must-not-leak",
                "SSH_AUTH_SOCK": "/nonexistent/selftest.sock",
            },
        )
        checks["env_allowlist"] = (
            sorted(env.keys()) == ["F0_ALPHA", "F0_EMPTY", "HOME", "LANG", "PATH", "TMPDIR"]
            and env["HOME"] == staged["home"]
            and env["TMPDIR"] == staged["tmp"]
            and env["LANG"] == DEFAULT_LANG
            and env["F0_ALPHA"] == "one"
            and env["F0_EMPTY"] == ""
            and "GITHUB_TOKEN" not in env
            and "ACTIONS_RUNTIME_TOKEN" not in env
            and "SSH_AUTH_SOCK" not in env
        )
        python = sys.executable
        res = run_bounded(
            [python, "-c", "import sys; sys.stdout.write('ok'); sys.stderr.write('e')"],
            case_dir,
            env,
            timeout=10,
            grace=0.2,
        )
        checks["run_bounded"] = (
            res["rc"] == 0
            and res["stdout"] == b"ok"
            and res["stderr"] == b"e"
            and not res["timed_out"]
            and not res["cancelled"]
            and not res["signaled"]
            and res["error"] == ""
        )
        res = run_bounded(
            [python, "-c", "import sys; sys.stdout.write(sys.stdin.read())"],
            case_dir,
            env,
            stdin_bytes=b"input",
            timeout=10,
            grace=0.2,
        )
        checks["stdin_passthrough"] = res["rc"] == 0 and res["stdout"] == b"input"
        res = run_bounded(
            [python, "-c", "import time; time.sleep(10)"],
            case_dir,
            env,
            timeout=0.2,
            grace=0.2,
        )
        checks["timeout_cleanup"] = (
            res["timed_out"]
            and not res["cancelled"]
            and res["rc"] is not None
            and res["rc"] != 0
            and res["signaled"]
            and res["duration_ms"] < 5000
        )
        res = run_bounded(
            [python, "-c", "import sys; sys.stdout.write('abcdef')"],
            case_dir,
            env,
            timeout=10,
            capture_limit=3,
            grace=0.2,
        )
        checks["capture_limit"] = (
            res["rc"] == 0
            and res["stdout"] == b"abc"
            and res["stdout_truncated"]
            and not res["stderr_truncated"]
            and res["truncated"]
        )
        with open(os.path.join(case_dir, "bin", "lib.fake"), "ab") as handle:
            handle.write(b"x")
        problems = verify_integrity(case_dir, staged["hashes"])
        checks["integrity_detects_change"] = (
            len(problems) == 1 and problems[0]["path"] == "bin/lib.fake" and problems[0]["status"] == "modified"
        )
        try:
            resolve_guest_path(case_dir, "../escape")
            traversal_rejected = False
        except PathEscapeError:
            traversal_rejected = True
        checks["traversal_rejected"] = traversal_rejected
        try:
            check_host_path_arg(case_dir, "/etc/passwd")
            host_path_rejected = False
        except PathEscapeError:
            host_path_rejected = True
        checks["host_path_rejected"] = host_path_rejected
        checks["guest_path_allowed"] = check_host_path_arg(case_dir, "bin/ok") == "bin/ok"
        res = run_bounded(
            [os.path.join(case_dir, "bin", "does-not-exist")],
            case_dir,
            env,
            timeout=5,
            grace=0.2,
        )
        checks["spawn_error"] = res["rc"] is None and res["error"] != "" and not res["timed_out"]
        report = isolation_report(case_dir)
        checks["isolation_report"] = report["ok"] is True and report["host_path_isolation_contract"]["case_id"] == HOST_PATH_ISOLATION_CASE
        cleaned = cleanup(case_dir)
        checks["cleanup"] = cleaned is True and not os.path.exists(case_dir)
    checks = {key: bool(checks[key]) for key in sorted(checks)}
    return {"schema": SCHEMA_SELFTEST, "ok": all(checks.values()), "checks": checks}


def _dumps(doc):
    return json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=True) + "\n"


def _cmd_selftest(_args):
    report = _selftest()
    sys.stdout.write(_dumps(report))
    return 0 if report["ok"] else 1


def _cmd_probe_timeout(args):
    cmd = list(args.cmd or [])
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        sys.stderr.write("probe-timeout: missing command after --\n")
        return 2
    cwd = os.path.abspath(args.cwd) if args.cwd else os.getcwd()
    if not os.path.isdir(cwd):
        sys.stderr.write("probe-timeout: cwd is not a directory: %s\n" % cwd)
        return 2
    probe_root = tempfile.mkdtemp(prefix="sandbox-probe-")
    try:
        os.mkdir(os.path.join(probe_root, CASE_HOME_NAME), 0o700)
        os.mkdir(os.path.join(probe_root, CASE_TMP_NAME), 0o700)
        env = build_env(probe_root)
        result = run_bounded(
            cmd,
            cwd,
            env,
            stdin_bytes=b"",
            timeout=args.timeout,
            capture_limit=args.capture_limit,
            grace=args.grace,
        )
    except SandboxError as exc:
        sys.stderr.write("probe-timeout: %s\n" % exc)
        return 2
    finally:
        shutil.rmtree(probe_root, ignore_errors=True)
    doc = {
        "schema": SCHEMA_PROBE,
        "rc": result["rc"],
        "stdout_b64": base64.b64encode(result["stdout"]).decode("ascii"),
        "stderr_b64": base64.b64encode(result["stderr"]).decode("ascii"),
        "stdout_len": len(result["stdout"]),
        "stderr_len": len(result["stderr"]),
        "stdout_sha256": hashlib.sha256(result["stdout"]).hexdigest(),
        "stderr_sha256": hashlib.sha256(result["stderr"]).hexdigest(),
        "timed_out": result["timed_out"],
        "signaled": result["signaled"],
        "duration_ms": result["duration_ms"],
        "cancelled": result["cancelled"],
        "cancelled_by_signal": result["cancelled_by_signal"],
        "stdout_truncated": result["stdout_truncated"],
        "stderr_truncated": result["stderr_truncated"],
        "truncated": result["truncated"],
        "capture_limit": result["capture_limit"],
        "error": result["error"],
    }
    sys.stdout.write(_dumps(doc))
    if result["error"]:
        return 125
    if result["timed_out"]:
        return 124
    if result["cancelled"]:
        return 130
    if result["rc"] == 0:
        return 0
    return 1


def main(argv=None):
    parser = argparse.ArgumentParser(prog="sandbox.py", description="action-macos-27 sandbox primitives")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("selftest", help="run offline deterministic selftest and print JSON")
    probe = sub.add_parser("probe-timeout", help="run a bounded command and print JSON")
    probe.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    probe.add_argument("--grace", type=float, default=DEFAULT_GRACE)
    probe.add_argument("--capture-limit", type=int, default=None)
    probe.add_argument("--cwd", default=None)
    probe.add_argument("cmd", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    if args.command == "selftest":
        return _cmd_selftest(args)
    if args.command == "probe-timeout":
        return _cmd_probe_timeout(args)
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
