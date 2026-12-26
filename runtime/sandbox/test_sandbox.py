#!/usr/bin/env python3
"""Offline stdlib unittest suite for runtime/sandbox/sandbox.py."""

import base64
import hashlib
import json
import os
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

SANDBOX_DIR = os.path.dirname(os.path.abspath(__file__))
if SANDBOX_DIR not in sys.path:
    sys.path.insert(0, SANDBOX_DIR)

import sandbox


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def pid_alive(pid):
    if os.path.isdir("/proc/self"):
        try:
            with open("/proc/%d/stat" % pid, "r", encoding="utf-8", errors="replace") as handle:
                data = handle.read()
        except FileNotFoundError:
            return False
        except OSError:
            data = ""
        end = data.rfind(")")
        if end != -1:
            fields = data[end + 2:].split()
            if fields and fields[0] == "Z":
                return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def read_pid(path):
    with open(path, "r", encoding="utf-8") as handle:
        text = handle.read().strip()
    if not text:
        raise AssertionError("empty pid file: %s" % path)
    return int(text)


def wait_for_file(path, timeout=15.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as handle:
                    if handle.read().strip():
                        return
            except OSError:
                pass
        time.sleep(0.01)
    raise AssertionError("timed out waiting for %s" % path)


def open_fd_count():
    for directory in ("/dev/fd", "/proc/self/fd"):
        if os.path.isdir(directory):
            try:
                return len(os.listdir(directory))
            except OSError:
                return None
    return None


class SandboxTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="sandbox-test-")
        self.addCleanup(self._tmp.cleanup)
        self.root = self._tmp.name
        self.fixtures = os.path.join(self.root, "fixtures")
        os.makedirs(os.path.join(self.fixtures, "bin"))
        os.makedirs(os.path.join(self.fixtures, "malformed"))
        self._fixture("bin/tool", b"tool-bytes\n", 0o755)
        self._fixture("bin/libprobe.dylib", b"aux-bytes\n", 0o755)
        self._fixture("malformed/truncated.macho", b"\xcf\xfa\xed\xfe" + b"\x00" * 12, 0o644)
        self.work = os.path.join(self.root, "work")

    def _fixture(self, rel, data, mode=0o644):
        path = os.path.join(self.fixtures, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(data)
        os.chmod(path, mode)
        return path

    def _case_file(self, case_dir, rel, data):
        path = os.path.join(case_dir, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(data)
        return path

    def _stage(self):
        staged = sandbox.stage_case(self.fixtures, self.work)
        self.addCleanup(lambda: sandbox.cleanup(staged["case_dir"]))
        return staged

    def _assert_dead(self, pids, timeout=3.0):
        end = time.monotonic() + timeout
        alive = [pid for pid in pids if pid_alive(pid)]
        while alive and time.monotonic() < end:
            time.sleep(0.02)
            alive = [pid for pid in alive if pid_alive(pid)]
        if alive:
            self.fail("processes still alive after run_bounded returned: %r" % alive)


class StageCaseTests(SandboxTestBase):
    def test_stages_fixtures_and_isolated_home_tmp(self):
        staged = self._stage()
        case_dir = staged["case_dir"]
        self.assertTrue(os.path.isabs(case_dir))
        self.assertEqual(os.path.realpath(os.path.dirname(case_dir)), os.path.realpath(self.work))
        self.assertEqual(os.listdir(self.work), [os.path.basename(case_dir)])
        self.assertEqual(staged["source"], os.path.abspath(self.fixtures))
        self.assertEqual(staged["home"], os.path.join(case_dir, ".home"))
        self.assertEqual(staged["tmp"], os.path.join(case_dir, ".tmp"))
        self.assertTrue(os.path.isdir(staged["home"]))
        self.assertTrue(os.path.isdir(staged["tmp"]))
        self.assertEqual(stat.S_IMODE(os.stat(staged["home"]).st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(os.stat(staged["tmp"]).st_mode), 0o700)
        self.assertEqual(
            staged["staged"],
            ["bin/libprobe.dylib", "bin/tool", "malformed/truncated.macho"],
        )
        with open(os.path.join(self.fixtures, "bin/tool"), "rb") as handle:
            tool_data = handle.read()
        with open(os.path.join(case_dir, "bin/tool"), "rb") as handle:
            staged_data = handle.read()
        self.assertEqual(tool_data, staged_data)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(case_dir, "bin/tool")).st_mode), 0o755)
        self.assertEqual(staged["hashes"]["bin/tool"], sha256_bytes(tool_data))
        self.assertEqual(staged["hashes"]["bin/libprobe.dylib"], sha256_bytes(b"aux-bytes\n"))
        self.assertEqual(sorted(staged["hashes"].keys()), staged["staged"])

    def test_stage_case_repeat_invocations_are_fresh(self):
        first = self._stage()
        second = self._stage()
        self.assertNotEqual(first["case_dir"], second["case_dir"])
        self._case_file(first["case_dir"], "bin/only_first", b"x")
        self.assertFalse(os.path.exists(os.path.join(second["case_dir"], "bin/only_first")))
        self.assertFalse(os.path.exists(os.path.join(first["case_dir"], "bin/only_second")))
        self.assertEqual(first["hashes"], second["hashes"])
        self.assertTrue(sandbox.cleanup(first["case_dir"]))
        self.assertFalse(os.path.exists(first["case_dir"]))
        self.assertTrue(os.path.isdir(second["case_dir"]))

    def test_stage_case_creates_missing_work_dir(self):
        nested = os.path.join(self.root, "nested", "work")
        staged = sandbox.stage_case(self.fixtures, nested)
        self.addCleanup(lambda: sandbox.cleanup(staged["case_dir"]))
        self.assertTrue(os.path.isdir(staged["case_dir"]))
        self.assertEqual(os.path.dirname(staged["case_dir"]), nested)

    def test_stage_case_rejects_symlinks_in_fixtures(self):
        outside = os.path.join(self.root, "outside.txt")
        with open(outside, "wb") as handle:
            handle.write(b"outside")
        os.symlink(outside, os.path.join(self.fixtures, "bin", "link"))
        with self.assertRaises(sandbox.SandboxError):
            sandbox.stage_case(self.fixtures, self.work)
        self.assertFalse(os.path.exists(self.work) and os.listdir(self.work))
        os.unlink(os.path.join(self.fixtures, "bin", "link"))
        os.symlink(self.root, os.path.join(self.fixtures, "malformed", "linkdir"))
        with self.assertRaises(sandbox.SandboxError):
            sandbox.stage_case(self.fixtures, self.work)
        os.unlink(os.path.join(self.fixtures, "malformed", "linkdir"))
        link_source = os.path.join(self.root, "fixtures-link")
        os.symlink(self.fixtures, link_source)
        with self.assertRaises(sandbox.SandboxError):
            sandbox.stage_case(link_source, self.work)
        self.assertFalse(os.path.exists(self.work) and os.listdir(self.work))

    def test_stage_case_rejects_special_files_and_bad_sources(self):
        fifo = os.path.join(self.fixtures, "bin", "fifo")
        os.mkfifo(fifo)
        with self.assertRaises(sandbox.SandboxError):
            sandbox.stage_case(self.fixtures, self.work)
        os.unlink(fifo)
        with self.assertRaises(sandbox.SandboxError):
            sandbox.stage_case(os.path.join(self.root, "missing-fixtures"), self.work)
        empty_source = os.path.join(self.root, "empty-fixtures")
        os.makedirs(os.path.join(empty_source, "src"))
        with self.assertRaises(sandbox.SandboxError):
            sandbox.stage_case(empty_source, self.work)
        work_file = os.path.join(self.root, "work-file")
        with open(work_file, "wb") as handle:
            handle.write(b"x")
        with self.assertRaises(sandbox.SandboxError):
            sandbox.stage_case(self.fixtures, work_file)
        with self.assertRaises(sandbox.SandboxError):
            sandbox.stage_case("", self.work)

    def test_stage_case_repo_fixtures_if_present(self):
        repo_fixtures = os.path.abspath(os.path.join(SANDBOX_DIR, "..", "..", "campaign", "cases", "fixtures"))
        if not os.path.isdir(repo_fixtures):
            self.skipTest("campaign/cases/fixtures not present")
        repo_work = os.path.join(self.root, "repo-work")
        staged = sandbox.stage_case(repo_fixtures, repo_work)
        self.addCleanup(lambda: sandbox.cleanup(staged["case_dir"]))
        for rel in ("bin/hello", "bin/libprobe.dylib", "bin/hang_probe", "malformed/truncated.macho", "malformed/elf_stub.bin"):
            self.assertIn(rel, staged["hashes"])
            with open(os.path.join(repo_fixtures, rel), "rb") as handle:
                expected = sha256_bytes(handle.read())
            self.assertEqual(staged["hashes"][rel], expected)
        self.assertEqual(sandbox.verify_integrity(staged["case_dir"], staged["hashes"]), [])


class BuildEnvTests(SandboxTestBase):
    def test_allowlist_only_strips_host_secrets(self):
        sentinels = {
            "GITHUB_TOKEN": "host-github-token-must-not-leak",
            "ACTIONS_RUNTIME_TOKEN": "host-runtime-token-must-not-leak",
            "SSH_AUTH_SOCK": "/nonexistent/host-agent.sock",
            "ARBITRARY_HOST_SECRET": "host-arbitrary-secret",
            "F0_ALPHA": "host-value-must-not-leak",
        }
        with mock.patch.dict(os.environ, sentinels):
            staged = self._stage()
            env = sandbox.build_env(staged["case_dir"])
        self.assertEqual(sorted(env.keys()), sorted(sandbox.CORE_ENV_KEYS))
        self.assertEqual(env["HOME"], staged["home"])
        self.assertEqual(env["TMPDIR"], staged["tmp"])
        self.assertEqual(env["LANG"], "C.UTF-8")
        self.assertEqual(env["PATH"], os.environ["PATH"])
        for key, value in sentinels.items():
            self.assertNotIn(key, env)
            self.assertNotIn(value, env.values())

    def test_base_supplies_only_path(self):
        staged = self._stage()
        env = sandbox.build_env(
            staged["case_dir"],
            base={
                "PATH": "/custom/bin:/usr/bin",
                "GITHUB_TOKEN": "leak",
                "HOME": "/evil-home",
                "TMPDIR": "/evil-tmp",
                "LANG": "en_US.UTF-8",
            },
        )
        self.assertEqual(env["PATH"], "/custom/bin:/usr/bin")
        self.assertEqual(env["HOME"], staged["home"])
        self.assertEqual(env["TMPDIR"], staged["tmp"])
        self.assertEqual(env["LANG"], "C.UTF-8")
        self.assertEqual(sorted(env.keys()), sorted(sandbox.CORE_ENV_KEYS))
        for bad_path in ("", "bad\x00path", "bad\npath", 123, None):
            env = sandbox.build_env(staged["case_dir"], base={"PATH": bad_path})
            self.assertEqual(env["PATH"], sandbox.DEFAULT_PATH)
        with self.assertRaises(sandbox.SandboxError):
            sandbox.build_env(staged["case_dir"], base="not-a-mapping")

    def test_extra_env_only_and_validation(self):
        staged = self._stage()
        env = sandbox.build_env(
            staged["case_dir"],
            extra_env={"F0_ALPHA": "one", "F0_EMPTY": "", "F0_EQ": "a=b=c"},
        )
        self.assertEqual(env["F0_ALPHA"], "one")
        self.assertEqual(env["F0_EMPTY"], "")
        self.assertEqual(env["F0_EQ"], "a=b=c")
        self.assertEqual(
            sorted(env.keys()),
            ["F0_ALPHA", "F0_EMPTY", "F0_EQ", "HOME", "LANG", "PATH", "TMPDIR"],
        )
        invalid_keys = ["", "1BAD", "A=B", "A B", "A-B", "A\nB", "A\x00B", None, 5, "ä"]
        for key in invalid_keys:
            with self.subTest(key=key):
                with self.assertRaises(sandbox.SandboxError):
                    sandbox.build_env(staged["case_dir"], extra_env={key: "v"})
        invalid_values = ["a\x00b", "a\nb", "a\rb", b"bytes", 5, None, ["x"]]
        for value in invalid_values:
            with self.subTest(value=value):
                with self.assertRaises(sandbox.SandboxError):
                    sandbox.build_env(staged["case_dir"], extra_env={"F0_BAD": value})
        for reserved in sandbox.CORE_ENV_KEYS:
            with self.subTest(reserved=reserved):
                with self.assertRaises(sandbox.SandboxError):
                    sandbox.build_env(staged["case_dir"], extra_env={reserved: "override"})
        with self.assertRaises(sandbox.SandboxError):
            sandbox.build_env(staged["case_dir"], extra_env=["F0_ALPHA=one"])
        with self.assertRaises(sandbox.SandboxError):
            sandbox.build_env("", extra_env=None)

    def test_build_env_is_pure_and_returns_fresh_dicts(self):
        staged = self._stage()
        before = sorted(os.listdir(staged["case_dir"]))
        first = sandbox.build_env(staged["case_dir"], extra_env={"F0_ALPHA": "one"})
        after = sorted(os.listdir(staged["case_dir"]))
        self.assertEqual(before, after)
        self.assertFalse(os.path.exists(os.path.join(staged["case_dir"], "fresh-dir")))
        first["F0_ALPHA"] = "mutated"
        first["EXTRA"] = "mutated"
        second = sandbox.build_env(staged["case_dir"], extra_env={"F0_ALPHA": "one"})
        self.assertEqual(second["F0_ALPHA"], "one")
        self.assertNotIn("EXTRA", second)

    def test_child_process_does_not_see_host_secrets(self):
        sentinels = {
            "GITHUB_TOKEN": "f0-fake-token-must-not-leak",
            "ACTIONS_RUNTIME_TOKEN": "f0-fake-runtime-token-must-not-leak",
            "SSH_AUTH_SOCK": "/nonexistent/f0.sock",
            "HOST_ONLY_SENTINEL": "host-only-value",
        }
        with mock.patch.dict(os.environ, sentinels):
            staged = self._stage()
            env = sandbox.build_env(staged["case_dir"], extra_env={"F0_ALPHA": "one", "F0_EMPTY": ""})
            result = sandbox.run_bounded(
                [sys.executable, "-c", "import json, os; print(json.dumps(dict(os.environ), sort_keys=True))"],
                staged["case_dir"],
                env,
                timeout=20,
                grace=0.3,
            )
        self.assertEqual(result["rc"], 0, result)
        self.assertEqual(result["stderr"], b"")
        child_env = json.loads(result["stdout"].decode("utf-8"))
        expected_keys = ["F0_ALPHA", "F0_EMPTY", "HOME", "LANG", "PATH", "TMPDIR"]
        if sys.platform == "darwin":
            expected_keys.append("__CF_USER_TEXT_ENCODING")
        self.assertEqual(sorted(child_env.keys()), sorted(expected_keys))
        self.assertEqual(child_env["F0_ALPHA"], "one")
        self.assertEqual(child_env["F0_EMPTY"], "")
        self.assertEqual(child_env["HOME"], staged["home"])
        self.assertEqual(child_env["TMPDIR"], staged["tmp"])
        self.assertEqual(child_env["LANG"], "C.UTF-8")
        for key, value in sentinels.items():
            self.assertNotIn(key, child_env)
            self.assertNotIn(value, child_env.values())


class RunBoundedTests(SandboxTestBase):
    def setUp(self):
        super().setUp()
        self.staged = self._stage()
        self.case_dir = self.staged["case_dir"]
        self.env = sandbox.build_env(self.case_dir)

    def test_small_outputs_and_exit_status(self):
        result = sandbox.run_bounded(
            ["sh", "-c", "printf out; printf err >&2; exit 3"],
            self.case_dir,
            self.env,
            timeout=10,
            grace=0.2,
        )
        self.assertEqual(result["rc"], 3)
        self.assertEqual(result["stdout"], b"out")
        self.assertEqual(result["stderr"], b"err")
        self.assertFalse(result["timed_out"])
        self.assertFalse(result["signaled"])
        self.assertFalse(result["cancelled"])
        self.assertIsNone(result["cancelled_by_signal"])
        self.assertFalse(result["stdout_truncated"])
        self.assertFalse(result["stderr_truncated"])
        self.assertFalse(result["truncated"])
        self.assertEqual(result["error"], "")
        self.assertGreater(result["duration_ms"], 0)
        self.assertIsNone(result["capture_limit"])
        self.assertEqual(
            set(result.keys()),
            {
                "rc",
                "stdout",
                "stderr",
                "timed_out",
                "signaled",
                "duration_ms",
                "cancelled",
                "cancelled_by_signal",
                "stdout_truncated",
                "stderr_truncated",
                "truncated",
                "capture_limit",
                "error",
            },
        )
        zero = sandbox.run_bounded(["sh", "-c", "exit 0"], self.case_dir, self.env, timeout=10)
        self.assertEqual(zero["rc"], 0)
        self.assertEqual(zero["stdout"], b"")
        self.assertEqual(zero["stderr"], b"")

    def test_stdin_passthrough_binary_and_early_exit(self):
        data = bytes(range(256)) * 8
        result = sandbox.run_bounded(["/bin/cat"], self.case_dir, self.env, stdin_bytes=data, timeout=10)
        self.assertEqual(result["rc"], 0)
        self.assertEqual(result["stdout"], data)
        self.assertEqual(result["stderr"], b"")
        empty = sandbox.run_bounded(["/bin/cat"], self.case_dir, self.env, stdin_bytes=b"", timeout=10)
        self.assertEqual(empty["rc"], 0)
        self.assertEqual(empty["stdout"], b"")
        large = b"x" * (2 * 1024 * 1024)
        result = sandbox.run_bounded(["sh", "-c", "exit 0"], self.case_dir, self.env, stdin_bytes=large, timeout=10)
        self.assertEqual(result["rc"], 0)
        self.assertFalse(result["timed_out"])
        self.assertLess(result["duration_ms"], 8000)

    def test_spawn_error_is_explicit(self):
        result = sandbox.run_bounded(["/nonexistent/sandbox-missing-exe"], self.case_dir, self.env, timeout=5)
        self.assertIsNone(result["rc"])
        self.assertEqual(result["stdout"], b"")
        self.assertEqual(result["stderr"], b"")
        self.assertFalse(result["timed_out"])
        self.assertFalse(result["signaled"])
        self.assertFalse(result["cancelled"])
        self.assertFalse(result["truncated"])
        self.assertIn("FileNotFoundError", result["error"])
        self.assertGreater(result["duration_ms"], 0)

    def test_input_validation(self):
        with self.assertRaises(sandbox.SandboxError):
            sandbox.run_bounded([], self.case_dir, self.env)
        with self.assertRaises(sandbox.SandboxError):
            sandbox.run_bounded("sh -c true", self.case_dir, self.env)
        with self.assertRaises(sandbox.SandboxError):
            sandbox.run_bounded(["sh", 5], self.case_dir, self.env)
        with self.assertRaises(sandbox.SandboxError):
            sandbox.run_bounded(["sh\x00"], self.case_dir, self.env)
        with self.assertRaises(sandbox.SandboxError):
            sandbox.run_bounded(["sh"], "", self.env)
        with self.assertRaises(sandbox.SandboxError):
            sandbox.run_bounded(["sh"], self.case_dir, {"BAD KEY": "v"})
        with self.assertRaises(sandbox.SandboxError):
            sandbox.run_bounded(["sh"], self.case_dir, {"K": "bad\nvalue"})
        with self.assertRaises(sandbox.SandboxError):
            sandbox.run_bounded(["sh"], self.case_dir, self.env, timeout=-1)
        with self.assertRaises(sandbox.SandboxError):
            sandbox.run_bounded(["sh"], self.case_dir, self.env, timeout=True)
        with self.assertRaises(sandbox.SandboxError):
            sandbox.run_bounded(["sh"], self.case_dir, self.env, grace=-0.1)
        with self.assertRaises(sandbox.SandboxError):
            sandbox.run_bounded(["sh"], self.case_dir, self.env, capture_limit=-1)
        with self.assertRaises(sandbox.SandboxError):
            sandbox.run_bounded(["sh"], self.case_dir, self.env, capture_limit=True)
        with self.assertRaises(sandbox.SandboxError):
            sandbox.run_bounded(["sh"], self.case_dir, self.env, stdin_bytes="text")

    def test_timeout_kills_child_and_leaves_no_lingering_process(self):
        pidfile = os.path.join(self.case_dir, "child.pid")
        script = 'echo $$ > "$1"; exec /bin/sleep 30'
        result = sandbox.run_bounded(
            ["sh", "-c", script, "sh", pidfile],
            self.case_dir,
            self.env,
            timeout=0.6,
            grace=0.3,
        )
        self.assertTrue(result["timed_out"])
        self.assertFalse(result["cancelled"])
        self.assertIsNotNone(result["rc"])
        self.assertNotEqual(result["rc"], 0)
        self.assertTrue(result["signaled"])
        self.assertEqual(result["rc"], -signal.SIGTERM)
        self.assertGreaterEqual(result["duration_ms"], 400)
        self.assertLess(result["duration_ms"], 5000)
        self.assertEqual(result["error"], "")
        self.assertFalse(pid_alive(read_pid(pidfile)))

    def test_timeout_escalates_sigterm_to_sigkill_for_process_group(self):
        cpid = os.path.join(self.case_dir, "parent.pid")
        gpid = os.path.join(self.case_dir, "grandchild.pid")
        script = 'trap "" TERM; /bin/sleep 30 & echo $! > "$1"; echo $$ > "$2"; wait'
        result = sandbox.run_bounded(
            ["sh", "-c", script, "sh", gpid, cpid],
            self.case_dir,
            self.env,
            timeout=0.6,
            grace=0.35,
        )
        self.assertTrue(result["timed_out"])
        self.assertEqual(result["rc"], -signal.SIGKILL)
        self.assertTrue(result["signaled"])
        self.assertGreaterEqual(result["duration_ms"], 800)
        self.assertLess(result["duration_ms"], 6000)
        self._assert_dead([read_pid(cpid), read_pid(gpid)])

    def test_timeout_kills_grandchild_on_sigterm(self):
        cpid = os.path.join(self.case_dir, "parent.pid")
        gpid = os.path.join(self.case_dir, "grandchild.pid")
        script = '/bin/sleep 30 & echo $! > "$1"; echo $$ > "$2"; wait'
        result = sandbox.run_bounded(
            ["sh", "-c", script, "sh", gpid, cpid],
            self.case_dir,
            self.env,
            timeout=0.6,
            grace=0.3,
        )
        self.assertTrue(result["timed_out"])
        self.assertEqual(result["rc"], -signal.SIGTERM)
        self._assert_dead([read_pid(cpid), read_pid(gpid)])

    def test_lingering_group_cleaned_after_normal_leader_exit(self):
        gpid = os.path.join(self.case_dir, "background.pid")
        script = 'trap "" TERM; /bin/sleep 30 >/dev/null 2>&1 & echo $! > "$1"; exit 0'
        result = sandbox.run_bounded(
            ["sh", "-c", script, "sh", gpid],
            self.case_dir,
            self.env,
            timeout=10,
            grace=0.3,
        )
        self.assertEqual(result["rc"], 0)
        self.assertFalse(result["timed_out"])
        self.assertFalse(result["cancelled"])
        self.assertGreaterEqual(result["duration_ms"], 250)
        self.assertLess(result["duration_ms"], 5000)
        self._assert_dead([read_pid(gpid)])

    def test_cancel_event_kills_child(self):
        pidfile = os.path.join(self.case_dir, "child.pid")
        event = threading.Event()

        def trigger():
            wait_for_file(pidfile)
            time.sleep(0.1)
            event.set()

        thread = threading.Thread(target=trigger)
        thread.start()
        result = sandbox.run_bounded(
            ["sh", "-c", 'echo $$ > "$1"; exec /bin/sleep 30', "sh", pidfile],
            self.case_dir,
            self.env,
            timeout=30,
            grace=0.3,
            cancel_event=event,
        )
        thread.join(timeout=5)
        self.assertFalse(thread.is_alive())
        self.assertTrue(result["cancelled"])
        self.assertFalse(result["timed_out"])
        self.assertIsNone(result["cancelled_by_signal"])
        self.assertEqual(result["rc"], -signal.SIGTERM)
        self.assertLess(result["duration_ms"], 5000)
        self.assertFalse(pid_alive(read_pid(pidfile)))

    def test_cancel_callback_kills_child_group(self):
        cpid = os.path.join(self.case_dir, "parent.pid")
        gpid = os.path.join(self.case_dir, "grandchild.pid")
        trigger_file = os.path.join(self.case_dir, "cancel.trigger")
        child_code = (
            "import os, subprocess, time\n"
            "grand = subprocess.Popen(['/bin/sleep', '30'])\n"
            "open(%r, 'w').write(str(os.getpid()))\n"
            "open(%r, 'w').write(str(grand.pid))\n"
            "time.sleep(30)\n" % (cpid, gpid)
        )

        def trigger():
            wait_for_file(cpid)
            wait_for_file(gpid)
            with open(trigger_file, "w", encoding="utf-8") as handle:
                handle.write("cancel")

        thread = threading.Thread(target=trigger)
        thread.start()
        result = sandbox.run_bounded(
            [sys.executable, "-c", child_code],
            self.case_dir,
            self.env,
            timeout=30,
            grace=0.3,
            cancel_callback=lambda: os.path.exists(trigger_file),
        )
        thread.join(timeout=5)
        self.assertFalse(thread.is_alive())
        self.assertTrue(result["cancelled"])
        self.assertFalse(result["timed_out"])
        self.assertIsNone(result["cancelled_by_signal"])
        self.assertEqual(result["rc"], -signal.SIGTERM)
        self.assertLess(result["duration_ms"], 8000)
        self._assert_dead([read_pid(cpid), read_pid(gpid)])

    def test_external_sigterm_to_runner_cancels_and_escalates(self):
        cpid = os.path.join(self.case_dir, "parent.pid")
        gpid = os.path.join(self.case_dir, "grandchild.pid")
        outfile = os.path.join(self.root, "runner-result.json")
        runner = os.path.join(self.root, "runner.py")
        runner_code = (
            "import json, sys\n"
            "sys.path.insert(0, %r)\n"
            "import sandbox\n"
            "case_dir, cpid, gpid, outfile, grace = sys.argv[1:6]\n"
            "script = 'trap \"\" TERM; /bin/sleep 30 & echo $! > \"$1\"; echo $$ > \"$2\"; wait'\n"
            "res = sandbox.run_bounded(['sh', '-c', script, 'sh', gpid, cpid], case_dir, "
            "sandbox.build_env(case_dir), timeout=30, grace=float(grace))\n"
            "doc = {k: (v.hex() if isinstance(v, (bytes, bytearray)) else v) for k, v in res.items()}\n"
            "with open(outfile, 'w', encoding='utf-8') as handle:\n"
            "    json.dump(doc, handle, sort_keys=True)\n"
            "sys.exit(0 if res['cancelled'] else 3)\n" % SANDBOX_DIR
        )
        with open(runner, "w", encoding="utf-8") as handle:
            handle.write(runner_code)
        runner_env = dict(os.environ)
        runner_env["PYTHONPATH"] = SANDBOX_DIR
        proc = subprocess.Popen(
            [sys.executable, runner, self.case_dir, cpid, gpid, outfile, "0.35"],
            cwd=self.root,
            env=runner_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
        try:
            wait_for_file(cpid)
            wait_for_file(gpid)
            os.kill(proc.pid, signal.SIGTERM)
            stdout, stderr = proc.communicate(timeout=15)
            self.assertEqual(proc.returncode, 0, (stdout, stderr))
            with open(outfile, "r", encoding="utf-8") as handle:
                result = json.load(handle)
            self.assertTrue(result["cancelled"])
            self.assertFalse(result["timed_out"])
            self.assertEqual(result["cancelled_by_signal"], int(signal.SIGTERM))
            self.assertEqual(result["rc"], -signal.SIGKILL)
            self.assertTrue(result["signaled"])
            self.assertLess(result["duration_ms"], 8000)
            self._assert_dead([read_pid(cpid), read_pid(gpid)])
        finally:
            if proc.poll() is None:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except OSError:
                    pass
                proc.wait()
            for path in (cpid, gpid):
                if os.path.exists(path):
                    try:
                        os.kill(read_pid(path), signal.SIGKILL)
                    except OSError:
                        pass

    def test_capture_default_unbounded_and_opt_in_cap(self):
        loop_script = 'i=0; while [ $i -lt 2000 ]; do printf 0123456789; i=$((i+1)); done; printf err >&2'
        full = sandbox.run_bounded(["sh", "-c", loop_script], self.case_dir, self.env, timeout=15)
        self.assertEqual(full["rc"], 0)
        self.assertEqual(len(full["stdout"]), 20000)
        self.assertEqual(full["stderr"], b"err")
        self.assertFalse(full["truncated"])
        self.assertFalse(full["stdout_truncated"])
        self.assertFalse(full["stderr_truncated"])
        self.assertIsNone(full["capture_limit"])
        capped = sandbox.run_bounded(
            ["sh", "-c", loop_script],
            self.case_dir,
            self.env,
            timeout=15,
            capture_limit=100,
        )
        self.assertEqual(capped["rc"], 0)
        self.assertEqual(capped["stdout"], b"0123456789" * 10)
        self.assertEqual(len(capped["stdout"]), 100)
        self.assertTrue(capped["stdout_truncated"])
        self.assertFalse(capped["stderr_truncated"])
        self.assertTrue(capped["truncated"])
        self.assertEqual(capped["stderr"], b"err")
        self.assertEqual(capped["capture_limit"], 100)
        stderr_capped = sandbox.run_bounded(
            ["sh", "-c", loop_script],
            self.case_dir,
            self.env,
            timeout=15,
            capture_limit=0,
        )
        self.assertEqual(stderr_capped["rc"], 0)
        self.assertEqual(stderr_capped["stdout"], b"")
        self.assertEqual(stderr_capped["stderr"], b"")
        self.assertTrue(stderr_capped["stdout_truncated"])
        self.assertTrue(stderr_capped["stderr_truncated"])
        self.assertTrue(stderr_capped["truncated"])
        self.assertEqual(sha256_bytes(stderr_capped["stdout"]), sha256_bytes(b""))
        self.assertEqual(sha256_bytes(stderr_capped["stderr"]), sha256_bytes(b""))

    def test_repeated_runs_do_not_leak_file_descriptors(self):
        before = open_fd_count()
        for index in range(8):
            result = sandbox.run_bounded(
                ["sh", "-c", "printf %s run; exit %s" % ("x", 0)],
                self.case_dir,
                self.env,
                timeout=5,
                grace=0.2,
            )
            self.assertEqual(result["rc"], 0)
            self.assertEqual(result["stdout"], b"x")
        after = open_fd_count()
        if before is not None and after is not None:
            self.assertLessEqual(after - before, 2)


class CleanupRepeatTests(SandboxTestBase):
    def test_cleanup_removes_case_tree_and_is_idempotent(self):
        staged = self._stage()
        case_dir = staged["case_dir"]
        self._case_file(case_dir, ".home/state", b"x")
        self._case_file(case_dir, ".tmp/tempfile", b"y")
        self._case_file(case_dir, "sub/created.txt", b"z")
        self.assertTrue(sandbox.cleanup(case_dir))
        self.assertFalse(os.path.exists(case_dir))
        self.assertEqual(os.listdir(self.work), [])
        self.assertFalse(sandbox.cleanup(case_dir))

    def test_cleanup_refuses_unsafe_targets(self):
        outside = os.path.join(self.root, "outside-dir")
        os.makedirs(outside)
        marker = os.path.join(outside, "keep.txt")
        with open(marker, "wb") as handle:
            handle.write(b"keep")
        link = os.path.join(self.root, "case-link")
        os.symlink(outside, link)
        with self.assertRaises(sandbox.SandboxError):
            sandbox.cleanup(link)
        self.assertTrue(os.path.exists(marker))
        file_path = os.path.join(self.root, "plain-file")
        with open(file_path, "wb") as handle:
            handle.write(b"x")
        with self.assertRaises(sandbox.SandboxError):
            sandbox.cleanup(file_path)
        self.assertTrue(os.path.exists(file_path))
        unrelated = os.path.join(self.root, "tmp")
        os.makedirs(os.path.join(unrelated, "keep"))
        with self.assertRaises(sandbox.SandboxError):
            sandbox.cleanup(unrelated)
        self.assertTrue(os.path.isdir(os.path.join(unrelated, "keep")))
        with self.assertRaises(sandbox.SandboxError):
            sandbox.cleanup("/")
        with self.assertRaises(sandbox.SandboxError):
            sandbox.cleanup(os.path.expanduser("~"))
        with self.assertRaises(sandbox.SandboxError):
            sandbox.cleanup("")

    def test_repeated_invocations_keep_independent_state(self):
        runs = [0, 42, 0]
        for index, code in enumerate(runs):
            staged = self._stage()
            self.assertFalse(os.path.exists(os.path.join(staged["home"], "state")))
            self.assertFalse(os.path.exists(os.path.join(staged["tmp"], "temp")))
            self.assertFalse(os.path.exists(os.path.join(staged["case_dir"], "created.txt")))
            env = sandbox.build_env(staged["case_dir"], extra_env={"F0_ALPHA": "run%d" % index})
            script = (
                'printf "%s" "$F0_ALPHA" > "$HOME/state"; '
                'printf temp > "$TMPDIR/temp"; '
                'printf created > created.txt; exit ' + str(code)
            )
            result = sandbox.run_bounded(["sh", "-c", script], staged["case_dir"], env, timeout=10, grace=0.2)
            self.assertEqual(result["rc"], code)
            self.assertEqual(result["stderr"], b"")
            with open(os.path.join(staged["home"], "state"), "r", encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "run%d" % index)
            self.assertTrue(os.path.exists(os.path.join(staged["case_dir"], "created.txt")))
            self.assertTrue(sandbox.cleanup(staged["case_dir"]))
            self.assertEqual(os.listdir(self.work), [])
        self.assertEqual(sorted(os.listdir(self.root)), ["fixtures", "work"])

    def test_repeated_runs_in_same_case_dir_keep_independent_exit_status(self):
        staged = self._stage()
        for code in (0, 42, 0):
            env = sandbox.build_env(staged["case_dir"])
            result = sandbox.run_bounded(["sh", "-c", "exit %d" % code], staged["case_dir"], env, timeout=10)
            self.assertEqual(result["rc"], code)
            self.assertFalse(result["timed_out"])
            self.assertFalse(result["signaled"])
        self.assertEqual(sandbox.verify_integrity(staged["case_dir"], staged["hashes"]), [])
        self.assertFalse(os.path.exists(os.path.join(staged["home"], "state")))


class IntegrityAndPathTests(SandboxTestBase):
    def setUp(self):
        super().setUp()
        self.staged = self._stage()
        self.case_dir = self.staged["case_dir"]

    def test_verify_integrity_unmodified_passes_and_extra_files_ignored(self):
        self.assertEqual(sandbox.verify_integrity(self.case_dir, self.staged["hashes"]), [])
        self._case_file(self.case_dir, "created.txt", b"new")
        self._case_file(self.case_dir, "sub/nested.txt", b"new")
        self.assertEqual(sandbox.verify_integrity(self.case_dir, self.staged["hashes"]), [])
        subset = {"bin/tool": self.staged["hashes"]["bin/tool"]}
        self.assertEqual(sandbox.verify_integrity(self.case_dir, subset), [])
        self.assertEqual(sandbox.verify_integrity(self.case_dir, {}), [])

    def test_verify_integrity_detects_modified_missing_and_symlink(self):
        with open(os.path.join(self.case_dir, "bin/tool"), "ab") as handle:
            handle.write(b"tampered")
        os.unlink(os.path.join(self.case_dir, "bin/libprobe.dylib"))
        os.unlink(os.path.join(self.case_dir, "malformed/truncated.macho"))
        outside = os.path.join(self.root, "outside.bin")
        with open(outside, "wb") as handle:
            handle.write(b"outside")
        os.symlink(outside, os.path.join(self.case_dir, "malformed/truncated.macho"))
        problems = sandbox.verify_integrity(self.case_dir, self.staged["hashes"])
        self.assertEqual([p["path"] for p in problems], ["bin/libprobe.dylib", "bin/tool", "malformed/truncated.macho"])
        self.assertEqual(problems[0]["status"], "missing")
        self.assertIsNone(problems[0]["actual"])
        self.assertEqual(problems[0]["expected"], self.staged["hashes"]["bin/libprobe.dylib"])
        self.assertEqual(problems[1]["status"], "modified")
        self.assertEqual(problems[1]["actual"], sha256_bytes(b"tool-bytes\ntampered"))
        self.assertEqual(problems[1]["expected"], self.staged["hashes"]["bin/tool"])
        self.assertEqual(problems[2]["status"], "modified")
        self.assertEqual(problems[2]["actual"], "symlink")
        os.unlink(os.path.join(self.case_dir, "malformed/truncated.macho"))
        os.mkdir(os.path.join(self.case_dir, "malformed/truncated.macho"))
        problems = sandbox.verify_integrity(self.case_dir, self.staged["hashes"])
        self.assertEqual(problems[-1]["status"], "modified")
        self.assertEqual(problems[-1]["actual"], "not_regular")

    def test_verify_integrity_rejects_invalid_inputs(self):
        with self.assertRaises(sandbox.SandboxError):
            sandbox.verify_integrity(self.case_dir, ["not", "a", "mapping"])
        for bad in ("../escape", "/abs/path", "bin//tool", "bin/./tool", "bin\\tool", "", "bin/\x00tool"):
            with self.subTest(bad=bad):
                with self.assertRaises(sandbox.SandboxError):
                    sandbox.verify_integrity(self.case_dir, {bad: "0" * 64})
        with self.assertRaises(sandbox.SandboxError):
            sandbox.verify_integrity(self.case_dir, {"bin/tool": ""})
        with self.assertRaises(sandbox.SandboxError):
            sandbox.verify_integrity(self.case_dir, {"bin/tool": 5})

    def test_resolve_guest_path_accepts_paths_inside_case_dir(self):
        root = os.path.realpath(self.case_dir)
        self.assertEqual(sandbox.resolve_guest_path(self.case_dir, "bin/tool"), os.path.join(root, "bin/tool"))
        self.assertEqual(sandbox.resolve_guest_path(self.case_dir, "./bin/tool"), os.path.join(root, "bin/tool"))
        absolute_inside = os.path.join(self.case_dir, "bin", "tool")
        self.assertEqual(sandbox.resolve_guest_path(self.case_dir, absolute_inside), os.path.join(root, "bin/tool"))
        self.assertEqual(
            sandbox.resolve_guest_path(self.case_dir, "bin/not-yet-created"),
            os.path.join(root, "bin/not-yet-created"),
        )
        self.assertEqual(sandbox.resolve_guest_path(self.case_dir, "."), root)
        inner_link = os.path.join(self.case_dir, "inner-link")
        os.symlink("bin/tool", inner_link)
        self.assertEqual(sandbox.resolve_guest_path(self.case_dir, "inner-link"), os.path.join(root, "bin/tool"))

    def test_resolve_guest_path_rejects_escapes(self):
        outside_file = os.path.join(self.root, "outside.txt")
        with open(outside_file, "wb") as handle:
            handle.write(b"host sentinel")
        os.symlink(outside_file, os.path.join(self.case_dir, "escape-file"))
        os.symlink(self.root, os.path.join(self.case_dir, "escape-dir"))
        escapes = [
            "../outside.txt",
            "bin/../../outside.txt",
            "bin/../bin/tool",
            outside_file,
            os.path.join(self.root, "escape-dir", "outside.txt"),
            "escape-file",
            "escape-dir/outside.txt",
            "/etc/passwd",
        ]
        for arg in escapes:
            with self.subTest(arg=arg):
                with self.assertRaises(sandbox.PathEscapeError) as ctx:
                    sandbox.resolve_guest_path(self.case_dir, arg)
                self.assertTrue(str(ctx.exception))
        for bad in ("", "bin/\x00tool"):
            with self.subTest(bad=bad):
                with self.assertRaises(sandbox.SandboxError):
                    sandbox.resolve_guest_path(self.case_dir, bad)
        with self.assertRaises(sandbox.SandboxError):
            sandbox.resolve_guest_path(self.case_dir, 5)
        with self.assertRaises(sandbox.SandboxError):
            sandbox.resolve_guest_path(os.path.join(self.root, "missing-case"), "bin/tool")

    def test_check_host_path_arg_policy(self):
        for token in ("macho", "42", "one", "term", "", "c\nd", "two value", "a b", "usr1"):
            with self.subTest(token=token):
                self.assertEqual(sandbox.check_host_path_arg(self.case_dir, token), token)
        for token in ("bin/tool", "./bin/tool", os.path.join(self.case_dir, "bin", "tool"), "."):
            with self.subTest(token=token):
                self.assertEqual(sandbox.check_host_path_arg(self.case_dir, token), token)
        sentinel = os.path.join(self.root, "host-secret.txt")
        with open(sentinel, "w", encoding="utf-8") as handle:
            handle.write("F0_HOST_SECRET_SENTINEL\n")
        os.symlink(self.root, os.path.join(self.case_dir, "escape-dir"))
        os.symlink(sentinel, os.path.join(self.case_dir, "escape-file"))
        for token in (
            sentinel,
            "../outside.txt",
            "bin/../../outside.txt",
            "escape-file",
            "escape-dir/host-secret.txt",
            "/etc/passwd",
        ):
            with self.subTest(token=token):
                with self.assertRaises(sandbox.PathEscapeError):
                    sandbox.check_host_path_arg(self.case_dir, token)
        with self.assertRaises(sandbox.SandboxError):
            sandbox.check_host_path_arg(self.case_dir, "bin/\x00tool")
        with self.assertRaises(sandbox.SandboxError):
            sandbox.check_host_path_arg(self.case_dir, 5)
        self.assertEqual(sandbox.check_host_path_arg(self.case_dir, "bin/hello"), "bin/hello")
        self.assertEqual(sandbox.check_host_path_arg(self.case_dir, "malformed/truncated.macho"), "malformed/truncated.macho")
        with open(sentinel, "r", encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "F0_HOST_SECRET_SENTINEL\n")

    def test_isolation_report(self):
        report = sandbox.isolation_report(self.case_dir)
        self.assertEqual(report["schema"], sandbox.SCHEMA_ISOLATION)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["case_dir"], os.path.abspath(self.case_dir))
        self.assertEqual(report["env_keys"], sorted(sandbox.CORE_ENV_KEYS))
        self.assertEqual(report["symlinks"], [])
        self.assertEqual(report["escaping_symlinks"], [])
        self.assertTrue(all(report["checks"].values()))
        contract = report["host_path_isolation_contract"]
        self.assertEqual(contract["case_id"], "host.sandbox.no_host_path.v1")
        self.assertEqual(contract["driver"], "host_path_isolation")
        self.assertEqual(contract["enforced_by"], "check_host_path_arg")
        self.assertFalse(contract["kernel_isolation"])
        self.assertTrue(contract["launcher_requirement"])
        os.symlink("bin/tool", os.path.join(self.case_dir, "inner-link"))
        inner_report = sandbox.isolation_report(self.case_dir)
        self.assertTrue(inner_report["ok"])
        self.assertEqual(inner_report["symlinks"], ["inner-link"])
        self.assertEqual(inner_report["escaping_symlinks"], [])
        os.symlink(self.root, os.path.join(self.case_dir, "escape-dir"))
        escaped_report = sandbox.isolation_report(self.case_dir)
        self.assertFalse(escaped_report["ok"])
        self.assertFalse(escaped_report["checks"]["no_escaping_symlinks"])
        self.assertEqual(escaped_report["escaping_symlinks"], ["escape-dir"])
        missing_report = sandbox.isolation_report(os.path.join(self.root, "missing-case"))
        self.assertFalse(missing_report["ok"])
        self.assertFalse(missing_report["checks"]["case_dir_exists"])
        self.assertFalse(missing_report["checks"]["case_dir_is_dir"])
        plain = os.path.join(self.root, "plain-dir")
        os.mkdir(plain)
        before = sorted(os.listdir(plain))
        sandbox.isolation_report(plain)
        self.assertEqual(sorted(os.listdir(plain)), before)


class CliTests(SandboxTestBase):
    def test_cli_selftest_deterministic_ok(self):
        script = os.path.join(SANDBOX_DIR, "sandbox.py")
        first = subprocess.run(
            [sys.executable, script, "selftest"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(first.returncode, 0, first.stderr)
        doc = json.loads(first.stdout)
        self.assertEqual(doc["schema"], sandbox.SCHEMA_SELFTEST)
        self.assertTrue(doc["ok"], doc)
        self.assertTrue(all(doc["checks"].values()))
        self.assertNotIn("duration", first.stdout)
        second = subprocess.run(
            [sys.executable, script, "selftest"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(first.stdout, second.stdout)

    def test_cli_probe_timeout_output_and_exit_codes(self):
        script = os.path.join(SANDBOX_DIR, "sandbox.py")
        before_root = sorted(os.listdir(self.root))
        ok = subprocess.run(
            [sys.executable, script, "probe-timeout", "--timeout", "10", "--cwd", self.root, "--", "/bin/sh", "-c", "printf hi"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(ok.returncode, 0, ok.stderr)
        self.assertEqual(sorted(os.listdir(self.root)), before_root)
        doc = json.loads(ok.stdout)
        self.assertEqual(doc["schema"], sandbox.SCHEMA_PROBE)
        self.assertEqual(doc["rc"], 0)
        self.assertEqual(base64.b64decode(doc["stdout_b64"]), b"hi")
        self.assertEqual(doc["stdout_len"], 2)
        self.assertEqual(doc["stdout_sha256"], sha256_bytes(b"hi"))
        self.assertFalse(doc["timed_out"])
        self.assertFalse(doc["signaled"])
        self.assertEqual(doc["error"], "")
        nonzero = subprocess.run(
            [sys.executable, script, "probe-timeout", "--timeout", "10", "--cwd", self.root, "--", "/bin/sh", "-c", "exit 7"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(nonzero.returncode, 1)
        self.assertEqual(json.loads(nonzero.stdout)["rc"], 7)
        timeout_run = subprocess.run(
            [
                sys.executable,
                script,
                "probe-timeout",
                "--timeout",
                "0.3",
                "--grace",
                "0.2",
                "--",
                "/bin/sleep",
                "5",
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(timeout_run.returncode, 124, timeout_run.stderr)
        timed_doc = json.loads(timeout_run.stdout)
        self.assertTrue(timed_doc["timed_out"])
        self.assertTrue(timed_doc["signaled"])
        self.assertLess(timed_doc["duration_ms"], 5000)
        spawn = subprocess.run(
            [sys.executable, script, "probe-timeout", "--timeout", "5", "--", "/nonexistent/sandbox-exe"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(spawn.returncode, 125)
        spawn_doc = json.loads(spawn.stdout)
        self.assertIsNone(spawn_doc["rc"])
        self.assertIn("FileNotFoundError", spawn_doc["error"])


if __name__ == "__main__":
    unittest.main()
