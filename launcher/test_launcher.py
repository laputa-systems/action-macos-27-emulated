#!/usr/bin/env python3
"""Offline stdlib unit tests for launcher/macos27.py and the composite action contract."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(HERE)
LAUNCHER_PY = os.path.join(HERE, "macos27.py")
LAUNCHER = os.path.join(HERE, "macos27")
FIXTURES = os.path.join(REPO_ROOT, "campaign", "cases", "fixtures")
MANIFEST = os.path.join(REPO_ROOT, "runtime", "manifest", "manifest.json")
ACTION_YML = os.path.join(REPO_ROOT, "action.yml")
WORKFLOW_YML = os.path.join(REPO_ROOT, ".github", "workflows", "f1-qualify.yml")

STUB_SCRIPT = r'''#!/bin/sh
set -u
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
LOG="$ROOT/executed.jsonl"
log() {
  printf '%s\t%s\t%s\n' "$1" "$$" "$PPID" >> "$LOG"
}
if [ "${1:-}" = "--version" ]; then
  printf '%s\n' '{"schema":1,"darling":{"branch":"master","commit":"4f16480bc","install_prefix":"'"$ROOT"'","setuid":false},"mode":{"selected":"nonroot","reason":"DARLING_NONROOT","privilege":"unprivileged"}}'
  exit 0
fi
if [ "${1:-}" = "prefix" ] && [ "${2:-}" = "create" ]; then
  log prefix_create
  mkdir -p "${HOME:-/nonexistent}/.darling"
  exit 0
fi
if [ "${1:-}" = "shutdown" ]; then
  log shutdown
  exit 0
fi
if [ "${1:-}" = "shell" ]; then
  log shell
  shift
  printf 'shell.stub'
  for a in "$@"; do printf ' %s' "$a"; done
  printf '\n'
  exit 0
fi
if [ "${1:-}" != "exec" ] || [ "$#" -lt 2 ]; then
  log unexpected
  printf 'stub: expected exec <guest>\n' >&2
  exit 1
fi
guest="$2"
shift 2
if [ "$guest" = "$ROOT/libexec/darling/usr/bin/env" ]; then
  while [ "$#" -ge 1 ]; do
    case "$1" in
      *=*) export "$1"; shift;;
      *) break;;
    esac
  done
  guest="$1"
  shift 1
fi
log exec
name=${guest##*/}
case "$name" in
  exitcode)
    if [ "$#" -ge 1 ]; then
      exit $(( $1 & 255 ))
    fi
    exit 0
    ;;
  signals)
    mode="${1:-}"
    if [ "$mode" = "term" ]; then
      printf 'before-term\n'
      kill -TERM "$$"
      sleep 1
      exit 0
    fi
    if [ "$mode" = "int" ]; then
      printf 'before-int\n'
      kill -INT "$$"
      sleep 1
      exit 0
    fi
    exit 0
    ;;
  hang_probe)
    sleep 60 &
    printf '%s' "$!" > "$ROOT/hang-child.pid"
    printf 'hanging\n'
    wait
    exit 0
    ;;
  pkg_probe)
    if [ "${1:-}" = "macho" ] && [ "$#" -ge 2 ]; then
      cat "$2" 2>/dev/null && exit 0
      exit 1
    fi
    printf 'stub.pkg_probe\n'
    exit 0
    ;;
  hello)
    printf 'hello.stub\nargc=%s\n' "$#"
    exit 0
    ;;
  argv_env)
    env > "$ROOT/env.txt"
    printf 'stub.argv_env\n'
    exit 0
    ;;
esac
exit 0
'''

SECRET_ENV = {
    "GITHUB_TOKEN": "f0-fake-token-must-not-leak",
    "ACTIONS_RUNTIME_TOKEN": "f0-fake-runtime-token-must-not-leak",
    "SSH_AUTH_SOCK": "/nonexistent/f0.sock",
}


def _pid_alive(pid):
    try:
        proc = subprocess.run(
            ["ps", "-o", "stat=", "-p", str(int(pid))],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=5.0,
        )
    except (OSError, subprocess.TimeoutExpired):
        proc = None
    if proc is not None:
        if proc.returncode != 0:
            return False
        stat = proc.stdout.decode("ascii", "replace").strip()
        if not stat or stat.startswith("Z"):
            return False
        return True
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _run_blocks(text):
    lines = text.splitlines()
    blocks = []
    index = 0
    while index < len(lines):
        line = lines[index]
        stripped = line.lstrip()
        if stripped.startswith("run:"):
            rest = stripped.split("run:", 1)[1].strip()
            if rest in ("|", ">") or rest.endswith("|"):
                indent = len(line) - len(stripped)
                buffer = []
                index += 1
                while index < len(lines):
                    nxt = lines[index]
                    if nxt.strip() == "":
                        buffer.append(nxt)
                        index += 1
                        continue
                    if len(nxt) - len(nxt.lstrip()) <= indent:
                        break
                    buffer.append(nxt)
                    index += 1
                blocks.append("\n".join(buffer))
                continue
            blocks.append(rest)
        index += 1
    return blocks


def _read_records(path):
    records = []
    if not os.path.exists(path):
        return records
    with open(path, "r", encoding="utf-8") as handle:
        for line in handle:
            parts = line.rstrip("\n").split("\t")
            if len(parts) >= 3:
                records.append({"kind": parts[0], "pid": parts[1], "ppid": parts[2]})
    return records


_LAUNCHER_MODULE = None


def _launcher_module():
    global _LAUNCHER_MODULE
    if _LAUNCHER_MODULE is None:
        spec = importlib.util.spec_from_file_location("macos27_launcher", LAUNCHER_PY)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _LAUNCHER_MODULE = module
    return _LAUNCHER_MODULE


def _main_in_process(argv, cwd, env):
    module = _launcher_module()
    saved_cwd = os.getcwd()
    saved_env = os.environ.copy()
    saved_out = os.dup(1)
    saved_err = os.dup(2)
    out_file = tempfile.TemporaryFile()
    err_file = tempfile.TemporaryFile()
    try:
        os.chdir(cwd)
        os.environ.clear()
        os.environ.update(env)
        sys.stdout.flush()
        sys.stderr.flush()
        os.dup2(out_file.fileno(), 1)
        os.dup2(err_file.fileno(), 2)
        try:
            code = module.main(list(argv))
        except SystemExit as exc:
            if exc.code is None:
                code = 0
            elif isinstance(exc.code, int):
                code = exc.code
            else:
                code = 1
        sys.stdout.flush()
        sys.stderr.flush()
    finally:
        os.dup2(saved_out, 1)
        os.dup2(saved_err, 2)
        os.close(saved_out)
        os.close(saved_err)
        os.chdir(saved_cwd)
        os.environ.clear()
        os.environ.update(saved_env)
        out_file.seek(0)
        err_file.seek(0)
        out = out_file.read()
        err = err_file.read()
        out_file.close()
        err_file.close()
    return SimpleNamespace(returncode=code, stdout=out, stderr=err)


class LauncherContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stub_root = tempfile.mkdtemp(prefix="macos27-stub-runtime-")
        os.makedirs(os.path.join(cls.stub_root, "bin"))
        stub_path = os.path.join(cls.stub_root, "bin", "darling")
        with open(stub_path, "w", encoding="utf-8") as handle:
            handle.write(STUB_SCRIPT)
        os.chmod(stub_path, 0o755)
        env_utility = os.path.join(cls.stub_root, "libexec", "darling", "usr", "bin", "env")
        os.makedirs(os.path.dirname(env_utility))
        with open(env_utility, "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\nexit 0\n")
        os.chmod(env_utility, 0o755)
        with open(MANIFEST, "r", encoding="utf-8") as handle:
            cls.manifest = json.load(handle)
        cls.minbin = tempfile.mkdtemp(prefix="macos27-minbin-")
        os.symlink(sys.executable, os.path.join(cls.minbin, "python3"))
        git_path = shutil.which("git")
        if git_path:
            os.symlink(git_path, os.path.join(cls.minbin, "git"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.stub_root, ignore_errors=True)
        shutil.rmtree(cls.minbin, ignore_errors=True)

    def setUp(self):
        self._case_dirs = []
        for name in ("executed.jsonl", "env.txt", "hang-child.pid"):
            path = os.path.join(self.stub_root, name)
            if os.path.exists(path):
                os.unlink(path)
        shutil.rmtree(os.path.join(self.stub_root, ".macos27"), ignore_errors=True)

    def tearDown(self):
        for case_dir in self._case_dirs:
            shutil.rmtree(case_dir, ignore_errors=True)
        shutil.rmtree(os.path.join(self.stub_root, ".macos27"), ignore_errors=True)

    def make_case_dir(self):
        case_dir = tempfile.mkdtemp(prefix="case-")
        shutil.copytree(os.path.join(FIXTURES, "bin"), os.path.join(case_dir, "bin"))
        shutil.copytree(os.path.join(FIXTURES, "malformed"), os.path.join(case_dir, "malformed"))
        os.makedirs(os.path.join(case_dir, "tmp"), exist_ok=True)
        self._case_dirs.append(case_dir)
        return case_dir

    def make_env(self, case_dir, extra=None):
        env = {
            "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
            "HOME": case_dir,
            "TMPDIR": os.path.join(case_dir, "tmp"),
            "LANG": "C.UTF-8",
        }
        if extra:
            env.update(extra)
        return env

    def make_min_env(self, case_dir):
        return self.make_env(case_dir, {"PATH": self.minbin})

    def run_launcher(self, args, cwd, env=None, timeout=20.0, via_wrapper=False, real_process=False):
        if env is None:
            env = self.make_env(cwd)
        if not via_wrapper and not real_process:
            return _main_in_process(args, cwd, env)
        cmd = [LAUNCHER] if via_wrapper else [sys.executable, LAUNCHER_PY]
        cmd += list(args)
        return subprocess.run(
            cmd,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            start_new_session=True,
        )

    def run_fixture(self, case_dir, fixture, fixture_args=None, options=None, env_extra=None, real_process=False):
        args = ["run", "--runtime-root", self.stub_root]
        if options:
            args += list(options)
        args += ["--", "./" + fixture]
        if fixture_args:
            args += list(fixture_args)
        return self.run_launcher(args, case_dir, env=self.make_env(case_dir, env_extra), real_process=real_process)

    def test_help_surface_python_and_wrapper(self):
        for via_wrapper in (False, True):
            proc = self.run_launcher(["--help"], cwd=self.make_case_dir(), via_wrapper=via_wrapper)
            out = proc.stdout.decode("utf-8", "replace")
            self.assertEqual(proc.returncode, 0, out + proc.stderr.decode("utf-8", "replace"))
            for token in ("run", "shell", "doctor", "capabilities", "receipt"):
                self.assertIn(token, out)

    def test_capabilities_reports_arch_page_and_profiles(self):
        case_dir = self.make_case_dir()
        proc = self.run_launcher(
            ["capabilities", "--runtime-root", self.stub_root], case_dir, env=self.make_min_env(case_dir)
        )
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
        out = proc.stdout.decode("utf-8", "replace")
        self.assertIn("arm64", out.lower())
        self.assertIn("page", out.lower())
        doc = json.loads(out)
        for key in ("host", "profiles", "schema", "host_facts", "launcher"):
            self.assertIn(key, doc)
        self.assertEqual(sorted(doc["profiles"].keys()), ["build", "cli", "packaging", "services", "swift"])
        for profile in doc["profiles"].values():
            self.assertFalse(profile["supported"])
        self.assertTrue(doc["launcher"]["runtime"]["present"])
        self.assertEqual(doc["launcher"]["runtime_provenance"]["marker"], "trial_runtime_not_source_pinned")

    def test_receipt_required_fields_and_zero_fallback(self):
        case_dir = self.make_case_dir()
        proc = self.run_launcher(
            ["receipt", "--runtime-root", self.stub_root], case_dir, env=self.make_min_env(case_dir)
        )
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
        doc = json.loads(proc.stdout.decode("utf-8", "replace"))
        for key in (
            "action_sha",
            "backend_sha",
            "runtime_digest",
            "target",
            "fallback_count",
            "host_facts",
            "sdk_sysroot_identity",
            "toolchain_digests",
            "artifacts",
            "artifact_hashes",
            "test_ids_results",
            "timings",
            "runtime_provenance",
            "launcher_provenance",
            "receipt_status",
            "host_qualified",
            "receipt_digest",
        ):
            self.assertIn(key, doc)
        self.assertIsInstance(doc["fallback_count"], int)
        self.assertEqual(doc["fallback_count"], 0)
        self.assertEqual(doc["backend_sha"], self.manifest["backend"]["commit"])
        self.assertIsNone(doc["runtime_digest"])
        self.assertEqual(doc["target"]["oracle_epoch"], "darwin27.3-26C62")
        self.assertEqual(doc["runtime_provenance"]["marker"], "trial_runtime_not_source_pinned")
        self.assertFalse(doc["runtime_provenance"]["source_pinned"])
        self.assertIsInstance(doc["action_sha"], (str, type(None)))
        if doc["action_sha"] is not None:
            self.assertRegex(doc["action_sha"], r"^[0-9a-f]{40}$")

    def test_doctor_fails_closed_on_unqualified_host(self):
        case_dir = self.make_case_dir()
        proc = self.run_launcher(
            ["doctor", "--json", "--runtime-root", self.stub_root], case_dir, env=self.make_min_env(case_dir)
        )
        self.assertNotEqual(proc.returncode, 0)
        doc = json.loads(proc.stdout.decode("utf-8", "replace"))
        self.assertFalse(doc["qualified"])
        self.assertFalse(doc["host_qualified"])
        self.assertTrue(doc["runtime"]["present"])
        self.assertTrue(doc["runtime"]["usable"])
        self.assertEqual(doc["runtime_provenance"]["marker"], "trial_runtime_not_source_pinned")
        if sys.platform == "darwin":
            self.assertFalse(doc["checks"]["host_os"]["ok"])
            self.assertFalse(doc["checks"]["page_size"]["ok"])

    def test_action_facts_cache_runner_overlay(self):
        case_dir = self.make_case_dir()
        cache_dir = os.path.join(self.stub_root, ".macos27")
        os.makedirs(cache_dir, exist_ok=True)
        cache_path = os.path.join(cache_dir, "host-facts.json")
        facts_proc = subprocess.run(
            [
                sys.executable,
                os.path.join(REPO_ROOT, "runtime", "manifest", "manifest_tool.py"),
                "facts",
                "--out",
                cache_path,
            ],
            cwd=REPO_ROOT,
            env=self.make_min_env(case_dir),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=20.0,
        )
        self.assertEqual(facts_proc.returncode, 0, facts_proc.stderr.decode("utf-8", "replace"))
        with open(cache_path, "r", encoding="utf-8") as handle:
            cached = json.load(handle)
        cached["runner"] = {
            "env": {"RUNNER": {"RUNNER_OS": "Linux", "RUNNER_ARCH": "ARM64"}, "IMAGE": {"ImageOS": "unknown-arm64"}, "GITHUB_NAMES": []},
            "runner_os": "Linux",
            "runner_arch": "ARM64",
            "runner_environment": "github-hosted",
            "runner_name": "stub",
            "image_os": "unknown-arm64",
            "image_version": "0",
            "qualified_label_candidate": None,
        }
        with open(cache_path, "w", encoding="utf-8") as handle:
            json.dump(cached, handle, sort_keys=True)
        proc = self.run_launcher(
            ["doctor", "--json", "--runtime-root", self.stub_root], case_dir, env=self.make_min_env(case_dir)
        )
        self.assertNotEqual(proc.returncode, 0)
        doc = json.loads(proc.stdout.decode("utf-8", "replace"))
        self.assertTrue(doc["facts_source"]["cache_used"])
        self.assertEqual(doc["facts_source"]["runner_facts"], "action_cached_facts")
        actual = doc["checks"]["runner_label"]["actual"]
        self.assertEqual(actual.get("runner_os"), "Linux")
        self.assertEqual(actual.get("runner_arch"), "ARM64")

    def test_run_exit_status_pass_through(self):
        case_dir = self.make_case_dir()
        for code in ("0", "42"):
            proc = self.run_fixture(case_dir, "bin/exitcode", [code], real_process=True)
            self.assertEqual(proc.returncode, int(code), proc.stderr.decode("utf-8", "replace"))

    def test_run_signal_maps_to_128_plus_n(self):
        case_dir = self.make_case_dir()
        proc = self.run_fixture(case_dir, "bin/signals", ["term"], real_process=True)
        self.assertEqual(proc.returncode, 143)
        self.assertIn("before-term", proc.stdout.decode("utf-8", "replace"))

    def test_malformed_elf_missing_rejected_without_runtime(self):
        case_dir = self.make_case_dir()
        cases = [
            ("malformed/truncated.macho", [], 7),
            ("malformed/elf_stub.bin", [], 6),
            ("bin/does_not_exist", [], 3),
        ]
        for fixture, fixture_args, expected in cases:
            proc = self.run_fixture(case_dir, fixture, fixture_args)
            self.assertEqual(proc.returncode, expected, fixture + " " + proc.stderr.decode("utf-8", "replace"))
            self.assertGreater(proc.returncode, 0)
        records = _read_records(os.path.join(self.stub_root, "executed.jsonl"))
        self.assertFalse(any(r.get("kind") in ("exec", "prefix_create") for r in records), records)

    def test_host_path_argument_rejected_before_execution(self):
        outer = tempfile.mkdtemp(prefix="case-outer-")
        self._case_dirs.append(outer)
        case_dir = os.path.join(outer, "case")
        os.makedirs(case_dir)
        shutil.copytree(os.path.join(FIXTURES, "bin"), os.path.join(case_dir, "bin"))
        shutil.copytree(os.path.join(FIXTURES, "malformed"), os.path.join(case_dir, "malformed"))
        os.makedirs(os.path.join(case_dir, "tmp"), exist_ok=True)
        sentinel = os.path.join(outer, "host-secret.txt")
        with open(sentinel, "w", encoding="utf-8") as handle:
            handle.write("F0_HOST_SECRET_SENTINEL\n")
        proc = self.run_fixture(case_dir, "bin/pkg_probe", ["macho", sentinel])
        self.assertNotEqual(proc.returncode, 0)
        self.assertGreater(proc.returncode, 0)
        out = proc.stdout.decode("utf-8", "replace")
        self.assertNotIn("F0_HOST_SECRET_SENTINEL", out)
        self.assertEqual(_read_records(os.path.join(self.stub_root, "executed.jsonl")), [])

    def test_env_allowlist_and_explicit_env(self):
        case_dir = self.make_case_dir()
        env = self.make_env(case_dir, SECRET_ENV)
        proc = self.run_launcher(
            [
                "run",
                "--runtime-root",
                self.stub_root,
                "--env",
                "F0_ALPHA=one",
                "--env",
                "F0_EMPTY=",
                "--",
                "./bin/argv_env",
            ],
            case_dir,
            env=env,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
        seen = {}
        with open(os.path.join(self.stub_root, "env.txt"), "r", encoding="utf-8") as handle:
            for line in handle:
                line = line.rstrip("\n")
                if "=" in line:
                    key, value = line.split("=", 1)
                    seen[key] = value
        self.assertEqual(seen.get("F0_ALPHA"), "one")
        self.assertEqual(seen.get("F0_EMPTY"), "")
        for secret_name in ("GITHUB_TOKEN", "ACTIONS_RUNTIME_TOKEN", "SSH_AUTH_SOCK"):
            self.assertNotIn(secret_name, seen)
        for sentinel in SECRET_ENV.values():
            self.assertNotIn(sentinel, seen.values())
        for key in ("PATH", "HOME", "TMPDIR", "LANG"):
            self.assertIn(key, seen)
        real_case = os.path.realpath(case_dir)
        self.assertEqual(seen["HOME"], os.path.join(real_case, ".home"))
        self.assertEqual(seen["TMPDIR"], os.path.join(real_case, ".tmp"))
        self.assertEqual(seen.get("DARLING_NONROOT"), "1")
        self.assertNotIn("DARLING_ROOTLESS", seen)

    def test_privileged_mode_refused_without_explicit_policy(self):
        case_dir = self.make_case_dir()
        proc = self.run_fixture(case_dir, "bin/hello", ["one"], options=["--mode", "privileged"])
        self.assertEqual(proc.returncode, 9, proc.stderr.decode("utf-8", "replace"))
        proc = self.run_fixture(
            case_dir,
            "bin/hello",
            ["one"],
            options=["--mode", "privileged", "--allow-privileged"],
        )
        self.assertEqual(proc.returncode, 9, proc.stderr.decode("utf-8", "replace"))
        records = _read_records(os.path.join(self.stub_root, "executed.jsonl"))
        self.assertFalse(any(r.get("kind") == "exec" for r in records), records)

    def test_timeout_kills_and_returns_bounded_without_lingering(self):
        case_dir = self.make_case_dir()
        start = time.monotonic()
        proc = self.run_fixture(case_dir, "bin/hang_probe", [], options=["--timeout", "1"], real_process=True)
        elapsed = time.monotonic() - start
        self.assertNotEqual(proc.returncode, 0)
        self.assertGreater(proc.returncode, 0)
        self.assertLessEqual(elapsed, 7.0)
        records = _read_records(os.path.join(self.stub_root, "executed.jsonl"))
        exec_records = [r for r in records if r.get("kind") == "exec"]
        self.assertTrue(exec_records)
        with open(os.path.join(self.stub_root, "hang-child.pid"), "r", encoding="utf-8") as handle:
            child_pid = handle.read().strip()
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline and (_pid_alive(exec_records[-1]["pid"]) or _pid_alive(child_pid)):
            time.sleep(0.05)
        self.assertFalse(_pid_alive(exec_records[-1]["pid"]))
        self.assertFalse(_pid_alive(child_pid))

    def test_repeated_invocations_independent(self):
        case_dir = self.make_case_dir()
        codes = []
        for code in ("42", "0"):
            proc = self.run_fixture(case_dir, "bin/exitcode", [code])
            codes.append(proc.returncode)
        self.assertEqual(codes, [42, 0])
        hello = self.run_fixture(case_dir, "bin/hello", ["again"])
        self.assertEqual(hello.returncode, 0)
        self.assertIn("hello.stub", hello.stdout.decode("utf-8", "replace"))

    def test_shell_command_through_stub_runtime(self):
        case_dir = self.make_case_dir()
        proc = self.run_launcher(
            ["shell", "--runtime-root", self.stub_root, "--", "echo", "hi"],
            case_dir,
            env=self.make_env(case_dir),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
        self.assertIn("shell.stub echo hi", proc.stdout.decode("utf-8", "replace"))

    def test_action_yml_contract_text(self):
        with open(ACTION_YML, "r", encoding="utf-8") as handle:
            text = handle.read()
        lines = text.splitlines()
        self.assertIn("runs:", lines)
        self.assertIn("  using: composite", lines)
        inputs_start = lines.index("inputs:")
        outputs_start = lines.index("outputs:")
        runs_start = lines.index("runs:")
        inputs_section = "\n".join(lines[inputs_start:outputs_start])
        outputs_section = "\n".join(lines[outputs_start:runs_start])
        for name in (
            "profile",
            "runtime-root",
            "runtime-source",
            "macho-archive-url",
            "macho-archive-sha256",
            "macho-archive-size",
            "host-arm64-archive-url",
            "host-arm64-archive-sha256",
            "host-arm64-archive-size",
            "allow-privileged",
            "install-runtime",
        ):
            self.assertIn("\n  {}:\n".format(name), "\n" + inputs_section + "\n", name)
        for name in (
            "launcher",
            "runtime_root",
            "backend_sha",
            "runtime_digest",
            "action_sha",
            "runtime_provenance",
            "profile",
        ):
            self.assertIn("\n  {}:\n".format(name), "\n" + outputs_section + "\n", name)
            self.assertIn("steps.outputs.outputs.{}".format(name), outputs_section)
        for token in (
            "https://objectstorage.eu-frankfurt-1.oraclecloud.com/n/frkl6trjljgg/b/darlinghq/o/nightly/20261225/darling-20261225-4f16480bc4-macho.tar.xz",
            "https://objectstorage.eu-frankfurt-1.oraclecloud.com/n/frkl6trjljgg/b/darlinghq/o/nightly/20261225/darling-20261225-4f16480bc4-host-arm64.tar.xz",
            "abcfe146e93379919de35c95ac1eab3ae59fd0c6ee2e04de89668e2f8060d1d7",
            "b2fef07bcfb8b4696ba9d69ea193527df7f059badabe8d7e1062e45b91dd4eb1",
            "'325100712'",
            "'6207600'",
            "recorded-nightly-trial",
            "launcher/action_host_check.py",
            "launcher/action_install_runtime.py",
            "launcher/action_provenance.py",
            "launcher/action_record_facts.py",
            "launcher/action_doctor.py",
            "launcher/action_outputs.py",
        ):
            self.assertIn(token, text)
        self.assertNotIn("uses:", text)
        self.assertNotIn("<<", text)
        lower = text.lower()
        for forbidden in ("owngoal", "idroid", "firmware", "xcode", "apple"):
            self.assertNotIn(forbidden, lower)
        for block in _run_blocks(text):
            self.assertNotIn("${{", block)
            self.assertNotIn("python3 -", block)
        with open(os.path.join(HERE, "action_install_runtime.py"), "r", encoding="utf-8") as handle:
            install_text = handle.read()
        for token in ("sudo", "tar", "-xJf", "curl", "sha256", "chown", "chmod", "a-s", "MACHO_NAME", "HOST_NAME"):
            self.assertIn(token, install_text)
        with open(os.path.join(HERE, "action_provenance.py"), "r", encoding="utf-8") as handle:
            provenance_text = handle.read()
        for token in ("trial_runtime_not_source_pinned", "4f16480bc4fa79c2dc51d000c416348980712863", "recorded-nightly-trial", "sudo"):
            self.assertIn(token, provenance_text)
        with open(os.path.join(HERE, "action_doctor.py"), "r", encoding="utf-8") as handle:
            doctor_text = handle.read()
        for token in ("doctor", "--json", "MACOS27_ALLOW_PRIVILEGED"):
            self.assertIn(token, doctor_text)
        with open(os.path.join(HERE, "action_record_facts.py"), "r", encoding="utf-8") as handle:
            facts_text = handle.read()
        for token in ("manifest_tool", ".macos27", "host-facts.json"):
            self.assertIn(token, facts_text)
        with open(os.path.join(HERE, "action_outputs.py"), "r", encoding="utf-8") as handle:
            outputs_text = handle.read()
        for token in ("backend_sha", "runtime_digest", "runtime_provenance", "GITHUB_OUTPUT", "trial_runtime_not_source_pinned"):
            self.assertIn(token, outputs_text)

    def test_workflow_contract_text(self):
        with open(WORKFLOW_YML, "r", encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("workflow_dispatch:", text)
        self.assertIn("contents: read", text)
        self.assertEqual(text.count("contents: read"), 2)
        self.assertIn("actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1", text)
        self.assertIn("persist-credentials: false", text)
        self.assertIn("ubuntu-26.04-arm", text)
        self.assertIn("ubuntu-24.04-arm", text)
        self.assertIn("uses: ./", text)
        self.assertIn("actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9", text)
        self.assertIn("continue-on-error: true", text)
        self.assertIn("--phase \"$PHASE\"", text)
        self.assertIn("tools/eval/run.py gate", text)
        self.assertIn("--suite all", text)
        self.assertIn('--launcher "$LAUNCHER"', text)
        self.assertIn('--candidate-sha "$CANDIDATE_SHA"', text)
        self.assertIn('--out "results-$RUNNER_LABEL.json"', text)
        self.assertIn("LAUNCHER: ${{ steps.macos27.outputs.launcher }}", text)
        self.assertIn("CANDIDATE_SHA: ${{ github.sha }}", text)
        self.assertIn("RUNNER_LABEL: ${{ matrix.runner }}", text)
        self.assertIn("qualify-${{ matrix.runner }}-${{ github.run_id }}-${{ github.run_attempt }}", text)
        gate_tail = text.split("id: gate", 1)[1].split("- name:", 1)[0]
        self.assertNotIn("continue-on-error", gate_tail)
        self.assertIn("manifest_tool.py facts --out facts.json", text)
        self.assertIn("manifest_tool.py doctor --facts facts.json", text)
        self.assertIn("launcher-receipt-$RUNNER_LABEL.json", text)
        self.assertIn("facts.json", text)
        self.assertNotIn("RUNNER_OS", text)
        self.assertNotIn("RUNNER_ARCH", text)
        self.assertNotIn("ImageOS", text)
        self.assertNotIn("<<", text)
        for block in _run_blocks(text):
            self.assertNotIn("${{", block)
            self.assertNotIn("python3 -", block)
        for match in re.finditer(r"uses:\s+(\S+)", text):
            ref = match.group(1)
            if ref == "./":
                continue
            self.assertRegex(ref, r"@[0-9a-f]{40}$", ref)

    def test_action_helper_scripts(self):
        helper_env = {"PATH": self.minbin}
        host_proc = subprocess.run(
            [sys.executable, os.path.join(HERE, "action_host_check.py")],
            env=dict(helper_env, HOST_RUNNER_OS="Darwin", HOST_RUNNER_ARCH="ARM64"),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.assertEqual(host_proc.returncode, 1)
        self.assertIn("::error::", host_proc.stdout.decode("utf-8", "replace"))
        tmp = tempfile.mkdtemp(prefix="case-action-")
        self._case_dirs.append(tmp)
        runtime_root = os.path.join(tmp, "runtime")
        os.makedirs(runtime_root)
        marker_env = dict(
            helper_env,
            INPUT_RUNTIME_ROOT=runtime_root,
            INPUT_RUNTIME_SOURCE="recorded-nightly-trial",
            INPUT_ALLOW_PRIVILEGED="false",
            INPUT_INSTALL_RUNTIME="true",
            MACHO_URL="https://example.invalid/macho.tar.xz",
            MACHO_SHA256="a" * 64,
            MACHO_SIZE="325100712",
            HOST_URL="https://example.invalid/host.tar.xz",
            HOST_SHA256="b" * 64,
            HOST_SIZE="6207600",
        )
        prov = subprocess.run(
            [sys.executable, os.path.join(HERE, "action_provenance.py")],
            env=marker_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.assertEqual(prov.returncode, 0, prov.stdout.decode("utf-8", "replace") + prov.stderr.decode("utf-8", "replace"))
        with open(os.path.join(runtime_root, ".macos27", "runtime-provenance.json"), "r", encoding="utf-8") as handle:
            marker = json.load(handle)
        self.assertEqual(marker["marker"], "trial_runtime_not_source_pinned")
        self.assertEqual(marker["commit"], "4f16480bc4fa79c2dc51d000c416348980712863")
        self.assertFalse(marker["source_pinned"])
        self.assertEqual(len(marker["archives"]), 2)
        self.assertEqual(marker["install_mode"], "nonroot")
        output_path = os.path.join(tmp, "github-output.txt")
        outputs_env = dict(
            helper_env,
            GITHUB_ACTION_PATH=REPO_ROOT,
            GITHUB_OUTPUT=output_path,
            INPUT_PROFILE="cli",
            INPUT_RUNTIME_ROOT=runtime_root,
            INPUT_RUNTIME_SOURCE="recorded-nightly-trial",
            INPUT_INSTALL_RUNTIME="true",
            ACTION_SHA_INPUT="0123456789abcdef0123456789abcdef01234567",
        )
        outputs_proc = subprocess.run(
            [sys.executable, os.path.join(HERE, "action_outputs.py")],
            env=outputs_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.assertEqual(outputs_proc.returncode, 0, outputs_proc.stdout.decode("utf-8", "replace"))
        with open(output_path, "r", encoding="utf-8") as handle:
            output_values = {}
            for line in handle:
                if "=" in line:
                    key, value = line.rstrip("\n").split("=", 1)
                    output_values[key] = value
        self.assertEqual(output_values["launcher"], LAUNCHER)
        self.assertEqual(output_values["runtime_root"], runtime_root)
        self.assertEqual(output_values["backend_sha"], self.manifest["backend"]["commit"])
        self.assertEqual(output_values["runtime_digest"], "")
        self.assertEqual(output_values["action_sha"], "0123456789abcdef0123456789abcdef01234567")
        self.assertEqual(output_values["runtime_provenance"], "trial_runtime_not_source_pinned")
        self.assertEqual(output_values["profile"], "cli")
        facts_temp = os.path.join(tmp, "runner-temp")
        os.makedirs(facts_temp)
        facts_env = {
            "PATH": self.minbin,
            "HOME": tmp,
            "TMPDIR": tmp,
            "LANG": "C.UTF-8",
            "RUNNER_TEMP": facts_temp,
            "INPUT_RUNTIME_ROOT": runtime_root,
        }
        facts_proc = subprocess.run(
            [sys.executable, os.path.join(HERE, "action_record_facts.py")],
            env=facts_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.assertEqual(facts_proc.returncode, 0, facts_proc.stdout.decode("utf-8", "replace"))
        facts_path = os.path.join(facts_temp, "macos27", "host-facts.json")
        cache_path = os.path.join(runtime_root, ".macos27", "host-facts.json")
        with open(facts_path, "r", encoding="utf-8") as handle:
            facts_doc = json.load(handle)
        self.assertEqual(facts_doc["schema"], "action-macos-27.host-facts.v1")
        with open(facts_path, "rb") as handle:
            facts_bytes = handle.read()
        with open(cache_path, "rb") as handle:
            self.assertEqual(handle.read(), facts_bytes)
        doctor_env = {
            "PATH": self.minbin,
            "HOME": tmp,
            "TMPDIR": tmp,
            "LANG": "C.UTF-8",
            "RUNNER_TEMP": facts_temp,
            "INPUT_RUNTIME_ROOT": runtime_root,
            "INPUT_ALLOW_PRIVILEGED": "false",
        }
        doctor_proc = subprocess.run(
            [sys.executable, os.path.join(HERE, "action_doctor.py")],
            env=doctor_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.assertNotEqual(doctor_proc.returncode, 0)
        with open(os.path.join(facts_temp, "macos27", "doctor.json"), "r", encoding="utf-8") as handle:
            doctor_doc = json.load(handle)
        self.assertFalse(doctor_doc["qualified"])
        spec = importlib.util.spec_from_file_location("action_install_runtime", os.path.join(HERE, "action_install_runtime.py"))
        install_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(install_mod)
        archive = os.path.join(tmp, "archive.bin")
        with open(archive, "wb") as handle:
            handle.write(b"abc")
        digest = hashlib.sha256(b"abc").hexdigest()
        self.assertIsNone(install_mod.verify_archive(archive, digest, 3))
        self.assertIn("size mismatch", install_mod.verify_archive(archive, digest, 4))
        self.assertIn("sha256 mismatch", install_mod.verify_archive(archive, "0" * 64, 3))
        self.assertIn("not found", install_mod.verify_archive(os.path.join(tmp, "missing"), digest, 3))


if __name__ == "__main__":
    unittest.main()
