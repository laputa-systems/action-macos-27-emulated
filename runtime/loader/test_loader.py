#!/usr/bin/env python3
"""Offline unit tests for runtime/loader/loader.py using a stub runtime."""

from __future__ import annotations

import json
import os
import stat
import struct
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import loader  # noqa: E402

LOADER = os.path.join(HERE, "loader.py")
SECRET_VALUES = {
    "GITHUB_TOKEN": "host-token-must-not-leak",
    "ACTIONS_RUNTIME_TOKEN": "host-runtime-token-must-not-leak",
    "SSH_AUTH_SOCK": "/nonexistent/host-agent.sock",
    "HOST_ONLY_SECRET": "host-only-value",
}

STUB_TEMPLATE = """#!__PYTHON__
import json
import os
import signal
import shutil
import subprocess
import sys
import time

RUNTIME_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG = os.path.join(RUNTIME_ROOT, "stub-log.jsonl")
HANG = os.path.join(RUNTIME_ROOT, "stub-hang.json")
PREFIX = os.path.join(os.environ.get("HOME", ""), ".darling")


CLEAN_KEEP_NAMES = ("TERM", "COLORTERM", "COLORFGBG", "LANG", "LANGUAGE", "TZ", "USER", "LOGNAME", "DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "XMODIFIERS", "DBUS_SESSION_BUS_ADDRESS", "DBUS_SYSTEM_BUS_ADDRESS", "KRB5_CONFIG", "GDK_SCALE", "DRI_PRIME", "STUB_VERBOSE")
CLEAN_KEEP_PREFIXES = ("LC_", "DARLING_", "XTRACE_", "XDG_", "XKB_", "XCURSOR_", "PULSE_", "PIPEWIRE_", "ALSA_", "MESA_", "LIBGL_", "__GL_", "__NV_", "__EGL_", "VK_")
GUEST_HOST_ROOT = "/Volumes/SystemRoot"


def dyld_loads_inserted_library(guest_env, cwd):
    inserted = guest_env.get("DYLD_INSERT_LIBRARIES")
    if not inserted:
        return True
    if inserted.startswith(GUEST_HOST_ROOT + "/"):
        host = inserted[len(GUEST_HOST_ROOT):]
    elif inserted.startswith("/"):
        host = inserted
    else:
        host = os.path.join(cwd, inserted)
    if os.path.isfile(host):
        return True
    sys.stderr.write(
        "dyld: warning: could not load inserted library '%s' into hardened process because image not found\\n"
        % inserted
    )
    return False


def model_guest_env(raw_env):
    if raw_env.get("DARLING_CLEAN_ENV") != "1":
        guest_env = dict(raw_env)
        for name in ("DARLING_NONROOT", "DARLING_ROOTLESS", "DPREFIX", "DARLING_PROFILE"):
            guest_env.pop(name, None)
        return guest_env
    guest_env = {
        "PATH": "/usr/bin:/bin:/usr/sbin:/sbin:/usr/local/bin",
        "TMPDIR": "/private/tmp",
        "HOME": "/Users/runner",
        "DARLING_PREFIX": os.path.join(raw_env.get("HOME", ""), ".darling"),
        "__darling_binfmt_guest": "1",
    }
    for name, value in raw_env.items():
        if name in ("PATH", "TMPDIR", "HOME", "DARLING_PREFIX", "__darling_binfmt_guest", "__darling_binfmt_launch"):
            continue
        if name in CLEAN_KEEP_NAMES or any(name.startswith(prefix) for prefix in CLEAN_KEEP_PREFIXES):
            guest_env[name] = value
    return guest_env


def log(kind, argv, extra_env=None):
    raw_env = dict(os.environ)
    raw_env.pop("__CF_USER_TEXT_ENCODING", None)
    guest_env = model_guest_env(raw_env)
    if extra_env:
        guest_env.update(extra_env)
    record = {
        "kind": kind,
        "argv": argv,
        "cwd": os.getcwd(),
        "raw_env": raw_env,
        "guest_env": guest_env,
    }
    with open(LOG, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, sort_keys=True) + "\\n")


def kill_hang():
    try:
        with open(HANG, "r", encoding="utf-8") as handle:
            pids = json.load(handle)
    except (OSError, ValueError):
        return
    for pid in pids.values():
        try:
            os.kill(int(pid), signal.SIGKILL)
        except OSError:
            pass


def main():
    argv = sys.argv[1:]
    if argv and argv[0] == "nested_command":
        guest_env = json.loads(os.environ.get("STUB_GUEST_ENV", "{}"))
        if not dyld_loads_inserted_library(guest_env, os.getcwd()):
            return 1
        sys.stdout.write("nested.compat=loaded\\n")
        return 0
    if argv and argv[0] == "shutdown":
        log("shutdown", argv)
        if os.path.exists(os.path.join(RUNTIME_ROOT, "stub-shutdown-hang")):
            child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
            with open(os.path.join(RUNTIME_ROOT, "stub-shutdown-hang.json"), "w", encoding="utf-8") as handle:
                json.dump({"parent": os.getpid(), "child": child.pid}, handle)
            time.sleep(60)
            return 0
        if os.path.exists(os.path.join(RUNTIME_ROOT, "stub-shutdown-notrunning")):
            sys.stderr.write("Darling container is not running\\n")
            return 1
        if os.path.exists(os.path.join(RUNTIME_ROOT, "stub-shutdown-fail")):
            sys.stderr.write("simulated shutdown failure\\n")
            return 1
        kill_hang()
        return 0
    os.makedirs(PREFIX, exist_ok=True)
    if not argv or argv[0] != "exec" or len(argv) < 2:
        sys.stderr.write("stub: expected exec <guest>\\n")
        return 1
    extra_env = {}
    rest = argv[1:]
    if os.path.basename(rest[0]) == "env" and rest[0].replace(os.sep, "/").endswith("libexec/darling/usr/bin/env"):
        rest = rest[1:]
        while rest and "=" in rest[0] and not rest[0].startswith("="):
            name, value = rest[0].split("=", 1)
            extra_env[name] = value
            rest = rest[1:]
        if not rest:
            sys.stderr.write("stub: env form needs a guest program\\n")
            return 1
    guest = rest[0]
    args = rest[1:]
    log("exec", argv, extra_env)
    name = os.path.basename(guest)
    if name == "hello" or name.startswith("hello_"):
        sys.stdout.write("hello.stub\\nargc=%d\\n" % len(args))
        for index, arg in enumerate(args, 1):
            sys.stdout.write("arg%d=%s\\n" % (index, arg))
        return 0
    if name == "exitcode":
        return int(args[0]) if args else 0
    if name == "self_signal":
        sys.stdout.write("before-signal\\n")
        sys.stdout.flush()
        os.kill(os.getpid(), signal.SIGTERM)
        time.sleep(2)
        return 0
    if name == "signal_exit":
        return 143
    if name == "hang":
        child = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)", PREFIX + "/hang-child"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        with open(HANG, "w", encoding="utf-8") as handle:
            json.dump({"parent": os.getpid(), "child": child.pid}, handle)
        sys.stdout.write("hanging\\n")
        sys.stdout.flush()
        time.sleep(60)
        return 0
    if name == "modify":
        with open(args[0], "ab") as handle:
            handle.write(b"X")
        return 0
    if name == "delete":
        os.remove(args[0])
        return 0
    if name == "create":
        with open(args[0], "wb") as handle:
            handle.write(b"new")
        return 0
    if name == "stdio":
        sys.stdout.buffer.write(b"OUT\\x00\\x01\\n\\xff")
        sys.stdout.buffer.flush()
        sys.stderr.buffer.write(b"ERR\\x00\\n")
        sys.stderr.buffer.flush()
        return 0
    if name == "stdin_echo":
        data = sys.stdin.buffer.read()
        sys.stdout.buffer.write(data)
        sys.stdout.buffer.flush()
        return 0
    if name == "env_dump":
        return 0
    if name == "nested_compat":
        guest_env = model_guest_env(dict(os.environ))
        guest_env.update(extra_env)
        if not dyld_loads_inserted_library(guest_env, os.getcwd()):
            return 1
        nested = subprocess.run(
            [sys.executable, os.path.abspath(__file__), "nested_command"],
            cwd=os.path.join(os.getcwd(), args[0]),
            env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "STUB_GUEST_ENV": json.dumps(guest_env)},
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        sys.stdout.buffer.write(nested.stdout)
        sys.stdout.buffer.flush()
        sys.stderr.buffer.write(nested.stderr)
        sys.stderr.buffer.flush()
        return nested.returncode
    sys.stderr.write("stub: unknown fixture " + name + "\\n")
    return 1


sys.exit(main())
"""


def macho_header(cputype=loader.CPU_TYPE_ARM64, cpusubtype=0, filetype=loader.MH_EXECUTE,
                 ncmds=1, sizeofcmds=8, flags=0, reserved=0):
    return struct.pack(
        "<IIIIIIII", loader.MACHO_64_LE_MAGIC_LE, cputype, cpusubtype, filetype, ncmds, sizeofcmds, flags, reserved
    )


def macho_bytes(**kwargs):
    sizeofcmds = kwargs.get("sizeofcmds", 8)
    return macho_header(**kwargs) + b"\x00" * max(sizeofcmds, 0)


def pid_alive(pid):
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:
        with open("/proc/{}/stat".format(int(pid)), "r", encoding="ascii") as handle:
            stat_line = handle.read()
        state = stat_line.rsplit(")", 1)[1].split()[0]
        if state == "Z":
            return False
    except (OSError, IndexError):
        pass
    return True


class LoaderTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="loader-test-")
        self.root = os.path.realpath(self.tmp.name)
        self.runtime = os.path.join(self.root, "runtime")
        self.bin_runtime = os.path.join(self.runtime, "bin")
        os.makedirs(self.bin_runtime)
        self.stub = os.path.join(self.bin_runtime, "darling")
        stub_source = STUB_TEMPLATE.replace("__PYTHON__", sys.executable)
        with open(self.stub, "w", encoding="utf-8") as handle:
            handle.write(stub_source)
        os.chmod(self.stub, 0o755)
        self.env_utility = os.path.join(self.runtime, "libexec", "darling", "usr", "bin", "env")
        self.write_abs(self.env_utility, b"stub guest env utility\n", 0o755)
        self.case = os.path.join(self.root, "case")
        self.case_real = os.path.realpath(self.case)
        os.makedirs(os.path.join(self.case, "bin"))
        os.makedirs(os.path.join(self.case, "malformed"))
        self.host_home = os.path.join(self.root, "host-home")
        os.makedirs(self.host_home)
        fixtures = [
            "hello",
            "hello_arm64e",
            "exitcode",
            "self_signal",
            "signal_exit",
            "hang",
            "modify",
            "delete",
            "create",
            "stdio",
            "stdin_echo",
            "env_dump",
            "nested_compat",
        ]
        for name in fixtures:
            cpusubtype = 0x81000002 if name == "hello_arm64e" else 0
            self.write(os.path.join("bin", name), macho_bytes(cpusubtype=cpusubtype))
        self.write(os.path.join("bin", "libprobe.dylib"), macho_bytes(filetype=6))
        self.write(os.path.join("malformed", "elf_stub.bin"), b"\x7fELF" + b"\x02\x01\x01" + b"\x00" * 57)
        self.write(os.path.join("malformed", "truncated.macho"), macho_header()[:16])
        self.write(os.path.join("malformed", "text.bin"), b"not a mach-o file\n" + b"\x00" * 48)
        self.write(os.path.join("malformed", "empty.bin"), b"")
        self.outside = os.path.join(self.root, "outside_macho")
        with open(self.outside, "wb") as handle:
            handle.write(macho_bytes())
        os.chmod(self.outside, 0o755)
        os.symlink(self.outside, os.path.join(self.case, "bin", "link_out"))
        os.symlink(os.path.join(self.case, "bin", "hello"), os.path.join(self.case, "bin", "link_in"))
        self.host_path = os.environ.get("PATH") or "/usr/bin:/bin"

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, relative, data, mode=0o644):
        path = os.path.join(self.case, relative)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(data)
        os.chmod(path, mode)
        return path

    def write_abs(self, path, data, mode=0o644):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(data)
        os.chmod(path, mode)
        return path

    def valid_opts(self):
        return ["--allow-privileged"] if os.geteuid() == 0 else []

    def compat_guest_library(self):
        return "/Volumes/SystemRoot{}/.compat/libdarwin27compat.dylib".format(self.case_real)

    def cli(self, args, input_bytes=b"", timeout=30, runtime_root=None, case_dir=None, env_extra=None):
        cmd = [
            sys.executable,
            LOADER,
            "--runtime-root",
            runtime_root if runtime_root is not None else self.runtime,
            "--case-dir",
            case_dir if case_dir is not None else self.case,
        ] + list(args)
        env = {"PATH": self.host_path, "LANG": "C.UTF-8", "HOME": self.host_home}
        env.update(SECRET_VALUES)
        if env_extra:
            env.update(env_extra)
        return subprocess.run(cmd, env=env, input=input_bytes, capture_output=True, timeout=timeout)

    def log_entries(self):
        path = os.path.join(self.runtime, "stub-log.jsonl")
        if not os.path.exists(path):
            return []
        entries = []
        with open(path, "r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if line:
                    entries.append(json.loads(line))
        return entries


class FixtureRefusalTests(LoaderTestBase):
    def test_missing_fixture_refused_without_exec(self):
        result = self.cli(self.valid_opts() + ["--", "./bin/does_not_exist"])
        self.assertEqual(result.returncode, loader.EXIT_FIXTURE_MISSING)
        self.assertIn(b"error=fixture_missing", result.stderr)
        self.assertEqual(result.stdout, b"")
        self.assertEqual(self.log_entries(), [])

    def test_elf_rejected_without_exec(self):
        result = self.cli(self.valid_opts() + ["--", "./malformed/elf_stub.bin"])
        self.assertEqual(result.returncode, loader.EXIT_FIXTURE_ELF)
        self.assertIn(b"error=fixture_elf_rejected", result.stderr)
        self.assertEqual(result.stdout, b"")
        self.assertEqual(self.log_entries(), [])

    def test_truncated_macho_rejected(self):
        result = self.cli(self.valid_opts() + ["--", "./malformed/truncated.macho"])
        self.assertEqual(result.returncode, loader.EXIT_FIXTURE_INVALID_MACHO)
        self.assertIn(b"error=fixture_macho_truncated", result.stderr)
        self.assertEqual(self.log_entries(), [])

    def test_bad_magic_rejected(self):
        result = self.cli(self.valid_opts() + ["--", "./malformed/text.bin"])
        self.assertEqual(result.returncode, loader.EXIT_FIXTURE_INVALID_MACHO)
        self.assertIn(b"error=fixture_not_macho", result.stderr)
        self.assertEqual(self.log_entries(), [])

    def test_empty_file_rejected(self):
        result = self.cli(self.valid_opts() + ["--", "./malformed/empty.bin"])
        self.assertEqual(result.returncode, loader.EXIT_FIXTURE_INVALID_MACHO)
        self.assertIn(b"error=fixture_macho_truncated", result.stderr)
        self.assertEqual(self.log_entries(), [])

    def test_relative_path_escape_rejected(self):
        result = self.cli(self.valid_opts() + ["--", "../outside_macho"])
        self.assertEqual(result.returncode, loader.EXIT_FIXTURE_PATH_ESCAPE)
        self.assertIn(b"error=fixture_path_escape", result.stderr)
        self.assertEqual(self.log_entries(), [])

    def test_relative_path_escape_and_reenter_rejected(self):
        base = os.path.basename(self.case)
        result = self.cli(self.valid_opts() + ["--", "../" + base + "/bin/hello"])
        self.assertEqual(result.returncode, loader.EXIT_FIXTURE_PATH_ESCAPE)
        self.assertIn(b"error=fixture_path_escape", result.stderr)
        self.assertEqual(self.log_entries(), [])

    def test_absolute_path_outside_rejected(self):
        result = self.cli(self.valid_opts() + ["--", self.outside])
        self.assertEqual(result.returncode, loader.EXIT_FIXTURE_PATH_ESCAPE)
        self.assertIn(b"error=fixture_path_escape", result.stderr)
        self.assertEqual(self.log_entries(), [])

    def test_symlink_outside_rejected(self):
        result = self.cli(self.valid_opts() + ["--", "./bin/link_out"])
        self.assertEqual(result.returncode, loader.EXIT_FIXTURE_PATH_ESCAPE)
        self.assertIn(b"error=fixture_path_escape", result.stderr)
        self.assertEqual(self.log_entries(), [])

    def test_symlink_inside_rejected(self):
        result = self.cli(self.valid_opts() + ["--", "./bin/link_in"])
        self.assertEqual(result.returncode, loader.EXIT_FIXTURE_NOT_REGULAR)
        self.assertIn(b"error=fixture_not_regular", result.stderr)
        self.assertEqual(self.log_entries(), [])

    def test_directory_fixture_rejected(self):
        result = self.cli(self.valid_opts() + ["--", "./bin"])
        self.assertEqual(result.returncode, loader.EXIT_FIXTURE_NOT_REGULAR)
        self.assertIn(b"error=fixture_not_regular", result.stderr)
        self.assertEqual(self.log_entries(), [])

    def test_dylib_filetype_rejected_as_executable(self):
        result = self.cli(self.valid_opts() + ["--", "./bin/libprobe.dylib"])
        self.assertEqual(result.returncode, loader.EXIT_FIXTURE_INVALID_MACHO)
        self.assertIn(b"error=fixture_invalid_macho_header", result.stderr)
        self.assertEqual(self.log_entries(), [])

    def test_non_arm64_cputype_rejected(self):
        self.write("bin/x86_64_probe", macho_bytes(cputype=0x01000007), 0o755)
        result = self.cli(self.valid_opts() + ["--", "./bin/x86_64_probe"])
        self.assertEqual(result.returncode, loader.EXIT_FIXTURE_INVALID_MACHO)
        self.assertIn(b"error=fixture_invalid_macho_header", result.stderr)
        self.assertEqual(self.log_entries(), [])

    def test_load_commands_exceed_size_rejected(self):
        self.write("bin/badcmds", macho_header(sizeofcmds=4096) + b"\x00" * 8, 0o755)
        result = self.cli(self.valid_opts() + ["--", "./bin/badcmds"])
        self.assertEqual(result.returncode, loader.EXIT_FIXTURE_INVALID_MACHO)
        self.assertIn(b"error=fixture_macho_truncated", result.stderr)
        self.assertEqual(self.log_entries(), [])

    def test_fixture_inside_loader_internal_home_rejected(self):
        self.write(os.path.join(".home", "evil"), macho_bytes())
        result = self.cli(self.valid_opts() + ["--", "./.home/evil"])
        self.assertEqual(result.returncode, loader.EXIT_FIXTURE_PATH_ESCAPE)
        self.assertIn(b"error=fixture_path_escape", result.stderr)
        self.assertEqual(self.log_entries(), [])

    def test_missing_case_dir_refused(self):
        result = self.cli(["--", "./bin/hello"], case_dir=os.path.join(self.root, "missing"))
        self.assertEqual(result.returncode, loader.EXIT_USAGE)
        self.assertIn(b"error=case_dir_missing", result.stderr)
        self.assertEqual(self.log_entries(), [])

    def test_runtime_missing_refused(self):
        result = self.cli(["--", "./bin/hello"], runtime_root=os.path.join(self.root, "no-runtime"))
        self.assertEqual(result.returncode, loader.EXIT_RUNTIME_UNAVAILABLE)
        self.assertIn(b"error=runtime_unavailable", result.stderr)
        self.assertEqual(self.log_entries(), [])

    def test_runtime_launcher_not_executable_refused(self):
        os.chmod(self.stub, 0o644)
        result = self.cli(self.valid_opts() + ["--", "./bin/hello"])
        self.assertEqual(result.returncode, loader.EXIT_RUNTIME_UNAVAILABLE)
        self.assertIn(b"error=runtime_unavailable", result.stderr)
        self.assertEqual(self.log_entries(), [])

    def test_usage_no_guest_after_separator(self):
        result = self.cli(self.valid_opts())
        self.assertEqual(result.returncode, loader.EXIT_USAGE)
        self.assertIn(b"error=usage", result.stderr)
        self.assertEqual(self.log_entries(), [])

    def test_invalid_timeout_refused(self):
        for bad in ("0", "-1"):
            result = self.cli(self.valid_opts() + ["--timeout", bad, "--", "./bin/hello"])
            self.assertEqual(result.returncode, loader.EXIT_USAGE)
            self.assertIn(b"error=usage", result.stderr)
            self.assertEqual(self.log_entries(), [])
        result = self.cli(self.valid_opts() + ["--timeout", "nan", "--", "./bin/hello"])
        self.assertEqual(result.returncode, loader.EXIT_USAGE)
        self.assertEqual(self.log_entries(), [])

    def test_invalid_mode_and_env_names_refused(self):
        result = self.cli(self.valid_opts() + ["--mode", "bogus", "--", "./bin/hello"])
        self.assertEqual(result.returncode, loader.EXIT_USAGE)
        for item in ("HOME=/tmp", "TMPDIR=/tmp", "DARLING_NONROOT=1", "DPREFIX=/tmp/x",
                     "LD_PRELOAD=/x.so", "NOEQUALS", "1BAD=x"):
            result = self.cli(self.valid_opts() + ["--env", item, "--", "./bin/hello"])
            self.assertEqual(result.returncode, loader.EXIT_USAGE, item)
            self.assertIn(b"error=usage", result.stderr)
            self.assertEqual(self.log_entries(), [])


class ExecutionTests(LoaderTestBase):
    def test_hello_stdout_argv_and_cwd(self):
        result = self.cli(self.valid_opts() + ["--", "./bin/hello", "one", "two three", ""])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout,
            b"hello.stub\nargc=3\narg1=one\narg2=two three\narg3=\n",
        )
        self.assertEqual(result.stderr, b"")
        entries = self.log_entries()
        self.assertEqual([e["kind"] for e in entries], ["exec", "shutdown"])
        exec_entry = entries[0]
        self.assertEqual(exec_entry["argv"], ["exec", self.env_utility, "DYLD_FORCE_FLAT_NAMESPACE=1", "DYLD_INSERT_LIBRARIES=" + self.compat_guest_library(), "./bin/hello", "one", "two three", ""])
        self.assertEqual(exec_entry["cwd"], self.case_real)

    def test_compat_library_still_loads_for_nested_command_after_chdir(self):
        os.makedirs(os.path.join(self.case, "elsewhere"))
        result = self.cli(self.valid_opts() + ["--", "./bin/nested_compat", "elsewhere"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, b"nested.compat=loaded\n")
        self.assertNotIn(b"dyld: warning", result.stderr)
        expected = self.compat_guest_library()
        self.assertTrue(expected.startswith("/Volumes/SystemRoot/"))
        self.assertTrue(os.path.isfile(os.path.join(self.case_real, ".compat", "libdarwin27compat.dylib")))
        exec_entry = self.log_entries()[0]
        self.assertIn("DYLD_INSERT_LIBRARIES=" + expected, exec_entry["argv"])
        self.assertEqual(exec_entry["argv"][-2:], ["./bin/nested_compat", "elsewhere"])

    def test_exit_codes_preserved_unchanged(self):
        for code in (0, 42, 250):
            result = self.cli(self.valid_opts() + ["--", "./bin/exitcode", str(code)])
            self.assertEqual(result.returncode, code)
            self.assertEqual(result.stderr, b"")
            self.assertEqual(result.stdout, b"")

    def test_child_killed_by_signal_maps_to_128_plus_n(self):
        result = self.cli(self.valid_opts() + ["--", "./bin/self_signal"])
        self.assertEqual(result.returncode, 143)
        self.assertEqual(result.stdout, b"before-signal\n")

    def test_child_shell_signal_exit_preserved(self):
        result = self.cli(self.valid_opts() + ["--", "./bin/signal_exit"])
        self.assertEqual(result.returncode, 143)
        self.assertEqual(result.stderr, b"")

    def test_stdlib_binary_stdout_stderr_passthrough(self):
        result = self.cli(self.valid_opts() + ["--", "./bin/stdio"])
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, b"OUT\x00\x01\n\xff")
        self.assertEqual(result.stderr, b"ERR\x00\n")

    def test_stdin_binary_passthrough(self):
        payload = b"\x00\x01\x02\n\r\xffPAYLOAD"
        result = self.cli(self.valid_opts() + ["--", "./bin/stdin_echo"], input_bytes=payload)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, payload)
        self.assertEqual(result.stderr, b"")

    def test_env_allowlist_excludes_host_secrets(self):
        opts = self.valid_opts() + [
            "--env", "F0_ALPHA=one",
            "--env", "F0_BETA=two value",
            "--env", "F0_EMPTY=",
            "--", "./bin/env_dump",
        ]
        result = self.cli(opts)
        self.assertEqual(result.returncode, 0, result.stderr)
        entries = self.log_entries()
        raw = entries[0]["raw_env"]
        guest = entries[0]["guest_env"]
        self.assertEqual(
            entries[0]["argv"],
            ["exec", self.env_utility, "DYLD_FORCE_FLAT_NAMESPACE=1", "DYLD_INSERT_LIBRARIES=" + self.compat_guest_library(), "F0_ALPHA=one", "F0_BETA=two value", "F0_EMPTY=", "./bin/env_dump"],
        )
        self.assertEqual(raw.get("DARLING_CLEAN_ENV"), "1")
        for name in ("F0_ALPHA", "F0_BETA", "F0_EMPTY"):
            self.assertNotIn(name, raw)
        expected_guest_keys = {"PATH", "TMPDIR", "HOME", "DARLING_PREFIX", "__darling_binfmt_guest",
                               "LANG", "DARLING_CLEAN_ENV", "F0_ALPHA", "F0_BETA", "F0_EMPTY", "DYLD_FORCE_FLAT_NAMESPACE", "DYLD_INSERT_LIBRARIES"}
        if os.geteuid() != 0:
            expected_guest_keys.add("DARLING_NONROOT")
            self.assertNotIn("DARLING_ROOTLESS", raw)
        else:
            self.assertIn("--allow-privileged", opts)
            self.assertNotIn("DARLING_NONROOT", raw)
            self.assertNotIn("DARLING_ROOTLESS", raw)
        self.assertEqual(set(guest.keys()), expected_guest_keys)
        self.assertEqual(guest["HOME"], "/Users/runner")
        self.assertEqual(guest["TMPDIR"], "/private/tmp")
        self.assertEqual(guest["PATH"], "/usr/bin:/bin:/usr/sbin:/sbin:/usr/local/bin")
        self.assertEqual(guest["LANG"], "C.UTF-8")
        self.assertEqual(guest["F0_ALPHA"], "one")
        self.assertEqual(guest["F0_BETA"], "two value")
        self.assertEqual(guest["F0_EMPTY"], "")
        for secret_name, secret_value in SECRET_VALUES.items():
            self.assertNotIn(secret_name, raw)
            self.assertNotIn(secret_value, raw.values())
            self.assertNotIn(secret_name, guest)
        self.assertTrue(os.path.isdir(os.path.join(self.case_real, ".home")))
        self.assertTrue(os.path.isdir(os.path.join(self.case_real, ".tmp")))

    def test_clean_env_keeps_launchd_variables_out_of_guest(self):
        result = self.cli(self.valid_opts() + ["--", "./bin/hello", "x"])
        self.assertEqual(result.returncode, 0, result.stderr)
        entry = self.log_entries()[0]
        self.assertEqual(entry["argv"], ["exec", self.env_utility, "DYLD_FORCE_FLAT_NAMESPACE=1", "DYLD_INSERT_LIBRARIES=" + self.compat_guest_library(), "./bin/hello", "x"])
        self.assertEqual(entry["raw_env"].get("DARLING_CLEAN_ENV"), "1")
        self.assertNotIn("SSH_AUTH_SOCK", entry["guest_env"])
        for secret_name, secret_value in SECRET_VALUES.items():
            self.assertNotIn(secret_name, entry["guest_env"])
            self.assertNotIn(secret_value, entry["guest_env"].values())

    def test_env_requires_guest_env_utility(self):
        os.remove(self.env_utility)
        result = self.cli(self.valid_opts() + ["--env", "F0_ALPHA=one", "--", "./bin/hello"])
        self.assertEqual(result.returncode, loader.EXIT_RUNTIME_UNAVAILABLE)
        self.assertIn(b"error=runtime_unavailable", result.stderr)
        self.assertEqual(self.log_entries(), [])
        result = self.cli(self.valid_opts() + ["--", "./bin/hello"])
        self.assertEqual(result.returncode, loader.EXIT_RUNTIME_UNAVAILABLE)
        self.assertIn(b"error=runtime_unavailable", result.stderr)

    def test_env_cannot_override_compat_injection(self):
        result = self.cli(self.valid_opts() + ["--env", "DYLD_INSERT_LIBRARIES=./bin/x", "--", "./bin/hello"])
        self.assertEqual(result.returncode, loader.EXIT_USAGE)
        self.assertIn(b"loader-injected variable", result.stderr)

    def test_compat_digest_mismatch_is_refused(self):
        swap_root = tempfile.mkdtemp(prefix="compat-swap-")
        try:
            os.makedirs(os.path.join(swap_root, "bin"))
            shutil.copyfile(loader.COMPAT_SHA if hasattr(loader, "COMPAT_SHA") else os.path.join(os.path.dirname(os.path.dirname(loader.COMPAT_LIB_DEFAULT)), "binary.sha256"), os.path.join(swap_root, "binary.sha256"))
            with open(loader.COMPAT_LIB_DEFAULT, "rb") as src, open(os.path.join(swap_root, "bin", "libdarwin27compat.dylib"), "wb") as dst:
                dst.write(src.read())
                dst.write(b"TAMPERED")
            result = self.cli(self.valid_opts() + ["--compat-lib", os.path.join(swap_root, "bin", "libdarwin27compat.dylib"), "--", "./bin/hello"])
            self.assertEqual(result.returncode, loader.EXIT_RUNTIME_UNAVAILABLE)
            self.assertIn(b"compat_unavailable", result.stderr)
            self.assertIn(b"digest mismatch", result.stderr)
            self.assertEqual(self.log_entries(), [])
        finally:
            shutil.rmtree(swap_root, ignore_errors=True)

    def test_allow_privileged_never_escalates_unprivileged_launcher(self):
        result = self.cli(["--allow-privileged", "--", "./bin/hello", "x"])
        self.assertEqual(result.returncode, 0, result.stderr)
        raw = self.log_entries()[0]["raw_env"]
        if os.geteuid() != 0:
            self.assertEqual(raw.get("DARLING_NONROOT"), "1")
            self.assertNotIn("DARLING_ROOTLESS", raw)
        else:
            self.assertNotIn("DARLING_NONROOT", raw)

    def test_privileged_launcher_refused_without_explicit_flag(self):
        if os.geteuid() == 0:
            result = self.cli(["--", "./bin/hello"])
            self.assertEqual(result.returncode, loader.EXIT_PRIVILEGE_REFUSED)
            self.assertIn(b"error=privileged_mode_refused", result.stderr)
            self.assertEqual(self.log_entries(), [])
            return
        os.chmod(self.stub, 0o4755)
        try:
            self.assertTrue(os.stat(self.stub).st_mode & stat.S_ISUID)
            result = self.cli(["--", "./bin/hello"])
            self.assertEqual(result.returncode, loader.EXIT_PRIVILEGE_REFUSED)
            self.assertIn(b"error=", result.stderr)
            self.assertEqual(self.log_entries(), [])
        finally:
            os.chmod(self.stub, 0o755)

    def test_fixture_modified_after_run_detected(self):
        result = self.cli(self.valid_opts() + ["--", "./bin/modify", "bin/hello"])
        self.assertEqual(result.returncode, loader.EXIT_FIXTURE_MODIFIED)
        self.assertIn(b"error=fixture_modified", result.stderr)
        self.assertIn(b"bin/hello", result.stderr)

    def test_aux_file_modified_after_run_detected(self):
        result = self.cli(self.valid_opts() + ["--", "./bin/modify", "bin/libprobe.dylib"])
        self.assertEqual(result.returncode, loader.EXIT_FIXTURE_MODIFIED)
        self.assertIn(b"error=fixture_modified", result.stderr)
        self.assertIn(b"bin/libprobe.dylib", result.stderr)

    def test_fixture_deleted_after_run_detected(self):
        result = self.cli(self.valid_opts() + ["--", "./bin/delete", "bin/hello"])
        self.assertEqual(result.returncode, loader.EXIT_FIXTURE_MODIFIED)
        self.assertIn(b"error=fixture_modified", result.stderr)

    def test_new_guest_files_allowed(self):
        result = self.cli(self.valid_opts() + ["--", "./bin/create", "guest-created.txt"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(os.path.exists(os.path.join(self.case_real, "guest-created.txt")))

    def test_timeout_kills_process_group_and_detached_child(self):
        start = time.monotonic()
        result = self.cli(self.valid_opts() + ["--timeout", "1.5", "--", "./bin/hang"], timeout=20)
        elapsed = time.monotonic() - start
        self.assertEqual(result.returncode, loader.EXIT_TIMEOUT)
        self.assertIn(b"error=timeout", result.stderr)
        self.assertLess(elapsed, 8.0)
        hang_path = os.path.join(self.runtime, "stub-hang.json")
        if not os.path.exists(hang_path):
            self.fail("stub did not record hang pids before timeout")
        with open(hang_path, "r", encoding="utf-8") as handle:
            pids = json.load(handle)
        deadline = time.monotonic() + 4.0
        while time.monotonic() < deadline and (pid_alive(pids["parent"]) or pid_alive(pids["child"])):
            time.sleep(0.05)
        self.assertFalse(pid_alive(pids["parent"]), "launcher parent survived timeout")
        self.assertFalse(pid_alive(pids["child"]), "detached child survived timeout")
        ps = subprocess.run(["ps", "-eo", "pid,command"], capture_output=True, text=True)
        self.assertNotIn(self.case, ps.stdout)
        kinds = [entry["kind"] for entry in self.log_entries()]
        self.assertEqual(kinds[0], "exec")
        self.assertIn("shutdown", kinds)

    def test_shutdown_runs_by_default(self):
        result = self.cli(self.valid_opts() + ["--", "./bin/hello"])
        self.assertEqual(result.returncode, 0, result.stderr)
        entries = self.log_entries()
        self.assertEqual([e["kind"] for e in entries], ["exec", "shutdown"])
        shutdown_env = entries[1]["guest_env"]
        self.assertEqual(set(shutdown_env.keys()), {"PATH", "HOME", "TMPDIR", "LANG"})

    def test_keep_running_skips_shutdown(self):
        result = self.cli(self.valid_opts() + ["--keep-running", "--", "./bin/hello"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([e["kind"] for e in self.log_entries()], ["exec"])

    def test_absolute_fixture_path_inside_case_is_normalized(self):
        result = self.cli(self.valid_opts() + ["--", os.path.join(self.case, "bin", "hello"), "abs"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.log_entries()[0]["argv"], ["exec", self.env_utility, "DYLD_FORCE_FLAT_NAMESPACE=1", "DYLD_INSERT_LIBRARIES=" + self.compat_guest_library(), "./bin/hello", "abs"])

    def test_shutdown_failure_fails_closed(self):
        self.write_abs(os.path.join(self.runtime, "stub-shutdown-fail"), b"1")
        result = self.cli(self.valid_opts() + ["--", "./bin/hello"])
        self.assertEqual(result.returncode, loader.EXIT_CLEANUP_FAILED)
        self.assertIn(b"error=cleanup_failed", result.stderr)
        self.assertIn(b"simulated shutdown failure", result.stderr)

    def test_shutdown_not_running_is_not_a_failure(self):
        self.write_abs(os.path.join(self.runtime, "stub-shutdown-notrunning"), b"1")
        result = self.cli(self.valid_opts() + ["--", "./bin/hello"])
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_run_shutdown_timeout_kills_pipe_holding_children(self):
        self.write_abs(os.path.join(self.runtime, "stub-shutdown-hang"), b"1")
        env = {
            "HOME": os.path.join(self.case_real, ".home"),
            "TMPDIR": os.path.join(self.case_real, ".tmp"),
            "PATH": self.host_path,
            "LANG": "C.UTF-8",
        }
        start = time.monotonic()
        with self.assertRaises(loader.LoaderError) as ctx:
            loader._run_shutdown(self.stub, env, self.case_real, timeout=1.5)
        self.assertEqual(ctx.exception.reason, "cleanup_failed")
        self.assertLess(time.monotonic() - start, 5.0)
        with open(os.path.join(self.runtime, "stub-shutdown-hang.json"), "r", encoding="utf-8") as handle:
            pids = json.load(handle)
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and (pid_alive(pids["parent"]) or pid_alive(pids["child"])):
            time.sleep(0.05)
        self.assertFalse(pid_alive(pids["parent"]), "hanging shutdown parent survived")
        self.assertFalse(pid_alive(pids["child"]), "pipe-holding shutdown child survived")

    def test_timeout_sweep_kills_detached_child_when_shutdown_fails(self):
        if not os.path.isdir("/proc"):
            self.skipTest("/proc process sweep is Linux-only")
        self.write_abs(os.path.join(self.runtime, "stub-shutdown-fail"), b"1")
        result = self.cli(self.valid_opts() + ["--timeout", "1.5", "--", "./bin/hang"], timeout=20)
        self.assertEqual(result.returncode, loader.EXIT_TIMEOUT)
        self.assertIn(b"error=timeout", result.stderr)
        with open(os.path.join(self.runtime, "stub-hang.json"), "r", encoding="utf-8") as handle:
            pids = json.load(handle)
        deadline = time.monotonic() + 4.0
        while time.monotonic() < deadline and (pid_alive(pids["parent"]) or pid_alive(pids["child"])):
            time.sleep(0.05)
        self.assertFalse(pid_alive(pids["parent"]), "launcher parent survived timeout")
        self.assertFalse(pid_alive(pids["child"]), "detached child survived failed shutdown")

    def test_sweep_processes_kills_marked_detached_child(self):
        if not os.path.isdir("/proc"):
            self.skipTest("/proc process sweep is Linux-only")
        child = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(30)", self.case_real],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        try:
            ok = loader._sweep_processes([self.case_real], {os.getpid()}, attempts=5, delay=0.05)
            child.wait(timeout=3.0)
            self.assertTrue(ok)
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=3.0)

    def test_importable_api_returns_structured_result(self):
        result = loader.run_guest(
            runtime_root=self.runtime,
            case_dir=self.case,
            guest_argv=["./bin/hello", "x"],
            timeout=10.0,
            allow_privileged=(os.geteuid() == 0),
            keep_running=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.assertEqual(result["exit_code"], 0)
        self.assertEqual(result["reason"], None)
        self.assertEqual(result["fixture_sha256_before"], loader.sha256_file(os.path.join(self.case, "bin", "hello")))
        expected_mode = "root" if os.geteuid() == 0 else "nonroot"
        self.assertEqual(result["mode"], expected_mode)
        self.assertEqual(result["cleanup_performed"], False)


class PolicyUnitTests(unittest.TestCase):
    def facts(self, privilege):
        return loader.RuntimeFacts(
            launcher="/x/bin/darling",
            euid=1000,
            launcher_uid=1000,
            launcher_gid=1000,
            setuid=False,
            setgid=False,
            file_caps=False,
            process_caps=False,
            privilege=privilege,
        )

    def test_classify_launcher(self):
        cases = [
            ((1000, 1000, False, False, False, False), "unprivileged"),
            ((0, 1000, False, False, False, False), "privileged"),
            ((1000, 0, True, False, False, False), "privileged"),
            ((1000, 1000, True, False, False, False), "privileged_not_root"),
            ((1000, 1000, False, True, False, False), "privileged_not_root"),
            ((1000, 1000, False, False, True, False), "privileged_not_root"),
            ((1000, 1000, False, False, False, True), "privileged_not_root"),
        ]
        for args, expected in cases:
            self.assertEqual(loader.classify_launcher(*args), expected, args)

    def test_auto_prefers_nonroot_and_never_escalates(self):
        facts = self.facts("unprivileged")
        self.assertEqual(loader.select_execution_mode(facts, allow_privileged=False), "nonroot")
        self.assertEqual(loader.select_execution_mode(facts, allow_privileged=True), "nonroot")

    def test_rootless_requires_working_user_namespaces(self):
        facts = self.facts("unprivileged")
        self.assertEqual(loader.select_execution_mode(facts, requested="rootless", userns_ok=True), "rootless")
        with self.assertRaises(loader.LoaderError) as ctx:
            loader.select_execution_mode(facts, requested="rootless", userns_ok=False)
        self.assertEqual(ctx.exception.reason, "user_namespaces_unavailable")
        self.assertEqual(ctx.exception.exit_code, loader.EXIT_PRIVILEGE_REFUSED)

    def test_privileged_mode_requires_flag_and_cannot_be_selected_from_unprivileged(self):
        privileged = self.facts("privileged")
        with self.assertRaises(loader.LoaderError) as ctx:
            loader.select_execution_mode(privileged, allow_privileged=False)
        self.assertEqual(ctx.exception.reason, "privileged_mode_refused")
        self.assertEqual(loader.select_execution_mode(privileged, allow_privileged=True), "root")
        with self.assertRaises(loader.LoaderError):
            loader.select_execution_mode(privileged, requested="nonroot")
        with self.assertRaises(loader.LoaderError):
            loader.select_execution_mode(privileged, requested="rootless", userns_ok=True)
        unprivileged = self.facts("unprivileged")
        with self.assertRaises(loader.LoaderError) as ctx:
            loader.select_execution_mode(unprivileged, allow_privileged=True, requested="privileged")
        self.assertEqual(ctx.exception.reason, "mode_unavailable")
        not_root = self.facts("privileged_not_root")
        with self.assertRaises(loader.LoaderError):
            loader.select_execution_mode(not_root, allow_privileged=True)

    def test_mode_control_env(self):
        self.assertEqual(loader.mode_control_env("nonroot"), {"DARLING_NONROOT": "1"})
        self.assertEqual(loader.mode_control_env("rootless"), {"DARLING_ROOTLESS": "1"})
        self.assertEqual(loader.mode_control_env("root"), {})
        with self.assertRaises(loader.LoaderError):
            loader.mode_control_env("bogus")

    def test_build_launcher_command(self):
        fixture = loader.FixtureInfo(
            path="/tmp/case/bin/hello",
            relative="bin/hello",
            guest_path="./bin/hello",
            sha256="0" * 64,
            size=1,
        )
        self.assertEqual(
            loader.build_launcher_command("/opt/darling/bin/darling", fixture, ["a", "b"]),
            ["/opt/darling/bin/darling", "exec", "./bin/hello", "a", "b"],
        )
        self.assertEqual(
            loader.build_launcher_command(
                "/opt/darling/bin/darling",
                fixture,
                ["a"],
                [("F0_ALPHA", "one"), ("F0_EMPTY", "")],
                "/opt/darling/libexec/darling/usr/bin/env",
            ),
            ["/opt/darling/bin/darling", "exec", "/opt/darling/libexec/darling/usr/bin/env",
             "F0_ALPHA=one", "F0_EMPTY=", "./bin/hello", "a"],
        )
        with self.assertRaises(loader.LoaderError):
            loader.build_launcher_command("/opt/darling/bin/darling", fixture, [], [("A", "1")])

    def test_parse_env_pairs(self):
        self.assertEqual(
            loader.parse_env_pairs(["A=1", "B=x=y", "EMPTY="]),
            [("A", "1"), ("B", "x=y"), ("EMPTY", "")],
        )
        for bad in ("NOEQUALS", "1BAD=x", "A-B=x", "HOME=/x", "TMPDIR=/x", "DARLING_NONROOT=1",
                    "DPREFIX=/x", "LD_PRELOAD=x.so", "BASH_FUNC_f=x"):
            with self.assertRaises(loader.LoaderError, msg=bad):
                loader.parse_env_pairs([bad])


if __name__ == "__main__":
    unittest.main()
