#!/usr/bin/env python3
"""Fail-closed loader for ARM64 Darwin Mach-O guest fixtures executed by Darling."""

from __future__ import annotations

import argparse
import hashlib
import math
import os
import re
import shutil
import signal
import stat
import struct
import subprocess
import sys
import time
from dataclasses import dataclass
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple

DEFAULT_RUNTIME_ROOT = "/opt/darling"
DEFAULT_TIMEOUT = 15.0
MACHO_64_LE_MAGIC_BYTES = b"\xcf\xfa\xed\xfe"
MACHO_64_LE_MAGIC_LE = 0xFEEDFACF
CPU_TYPE_ARM64 = 0x0100000C
MH_EXECUTE = 2
MACH_HEADER_64_SIZE = 32
MIN_LOAD_COMMAND_SIZE = 8

EXIT_USAGE = 2
EXIT_FIXTURE_MISSING = 3
EXIT_FIXTURE_PATH_ESCAPE = 4
EXIT_FIXTURE_NOT_REGULAR = 5
EXIT_FIXTURE_ELF = 6
EXIT_FIXTURE_INVALID_MACHO = 7
EXIT_RUNTIME_UNAVAILABLE = 8
EXIT_PRIVILEGE_REFUSED = 9
EXIT_FIXTURE_MODIFIED = 10
EXIT_CLEANUP_FAILED = 11
EXIT_TIMEOUT = 124

INTERNAL_CASE_DIRS = (".home", ".tmp")
RESERVED_ENV_NAMES = frozenset(("HOME", "TMPDIR"))
FORBIDDEN_ENV_NAMES = frozenset(("DYLD_INSERT_LIBRARIES", "DYLD_FORCE_FLAT_NAMESPACE", "DYLD_LIBRARY_PATH", "DYLD_FALLBACK_LIBRARY_PATH"))
FORBIDDEN_ENV_PREFIXES = ("DARLING_", "DPREFIX", "LD_", "BASH_FUNC_")
COMPAT_CASE_DIR = ".compat"
COMPAT_CASE_NAME = "libdarwin27compat.dylib"
COMPAT_LIB_DEFAULT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "compat", "bin", COMPAT_CASE_NAME)
GUEST_HOST_ROOT = "/Volumes/SystemRoot"
ENV_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
DEFAULT_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
DEFAULT_LANG = "C.UTF-8"
CLEAN_ENV_SETTING = "DARLING_CLEAN_ENV"
GUEST_ENV_UTILITY = ("libexec", "darling", "usr", "bin", "env")

UsernsProbe = Callable[[], bool]


class LoaderError(Exception):
    def __init__(self, reason: str, exit_code: int, message: str):
        super().__init__(message)
        self.reason = reason
        self.exit_code = exit_code
        self.message = message


@dataclass(frozen=True)
class FixtureInfo:
    path: str
    relative: str
    guest_path: str
    sha256: str
    size: int


@dataclass(frozen=True)
class RuntimeFacts:
    launcher: str
    euid: int
    launcher_uid: int
    launcher_gid: int
    setuid: bool
    setgid: bool
    file_caps: bool
    process_caps: bool
    privilege: str


def sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(262144)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _read_header(path: str) -> Tuple[bytes, int, int]:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise LoaderError("fixture_not_regular", EXIT_FIXTURE_NOT_REGULAR, "fixture is not a regular file")
        header = os.read(fd, MACH_HEADER_64_SIZE)
        return header, st.st_size, st.st_mode
    finally:
        os.close(fd)


def _check_relative_segments(guest_path: str, case_real: str) -> str:
    start = os.path.normpath(case_real)
    current = start.split(os.sep)
    for component in guest_path.replace(os.sep, "/").split("/"):
        if component in ("", "."):
            continue
        if component == "..":
            if os.path.normpath(os.sep.join(current)) == start:
                raise LoaderError(
                    "fixture_path_escape",
                    EXIT_FIXTURE_PATH_ESCAPE,
                    "guest executable path escapes the case directory: {!r}".format(guest_path),
                )
            current = current[:-1]
        else:
            current.append(component)
    return os.path.normpath(os.sep.join(current))


def resolve_fixture(case_real: str, guest_path: str) -> FixtureInfo:
    if not guest_path:
        raise LoaderError("fixture_missing", EXIT_FIXTURE_MISSING, "guest executable path is empty")
    if "\x00" in guest_path:
        raise LoaderError("fixture_path_escape", EXIT_FIXTURE_PATH_ESCAPE, "guest executable path contains NUL")
    if os.path.isabs(guest_path):
        lexical = os.path.normpath(guest_path)
        if os.path.commonpath([case_real, lexical]) != case_real:
            raise LoaderError(
                "fixture_path_escape",
                EXIT_FIXTURE_PATH_ESCAPE,
                "guest executable path escapes the case directory: {!r}".format(guest_path),
            )
    else:
        lexical = _check_relative_segments(guest_path, case_real)
        if os.path.commonpath([case_real, lexical]) != case_real:
            raise LoaderError(
                "fixture_path_escape",
                EXIT_FIXTURE_PATH_ESCAPE,
                "guest executable path escapes the case directory: {!r}".format(guest_path),
            )
    relative = os.path.relpath(lexical, case_real)
    if relative == ".":
        raise LoaderError("fixture_not_regular", EXIT_FIXTURE_NOT_REGULAR, "fixture path is the case directory")
    top = relative.split(os.sep)[0]
    if top in INTERNAL_CASE_DIRS:
        raise LoaderError(
            "fixture_path_escape",
            EXIT_FIXTURE_PATH_ESCAPE,
            "guest executable path points into loader workspace {!r}".format(top),
        )
    try:
        lst = os.lstat(lexical)
    except FileNotFoundError:
        raise LoaderError("fixture_missing", EXIT_FIXTURE_MISSING, "fixture does not exist: {}".format(relative))
    except NotADirectoryError:
        raise LoaderError("fixture_missing", EXIT_FIXTURE_MISSING, "fixture parent is not a directory: {}".format(relative))
    if stat.S_ISLNK(lst.st_mode):
        real = os.path.realpath(lexical)
        if os.path.commonpath([case_real, real]) != case_real:
            raise LoaderError(
                "fixture_path_escape",
                EXIT_FIXTURE_PATH_ESCAPE,
                "fixture symlink escapes the case directory: {}".format(relative),
            )
        raise LoaderError("fixture_not_regular", EXIT_FIXTURE_NOT_REGULAR, "fixture is a symlink: {}".format(relative))
    if not stat.S_ISREG(lst.st_mode):
        raise LoaderError("fixture_not_regular", EXIT_FIXTURE_NOT_REGULAR, "fixture is not a regular file: {}".format(relative))
    real = os.path.realpath(lexical)
    if os.path.commonpath([case_real, real]) != case_real:
        raise LoaderError(
            "fixture_path_escape",
            EXIT_FIXTURE_PATH_ESCAPE,
            "fixture resolves outside the case directory: {}".format(relative),
        )
    if real != lexical:
        raise LoaderError(
            "fixture_not_regular",
            EXIT_FIXTURE_NOT_REGULAR,
            "fixture path traverses a symlink: {}".format(relative),
        )
    try:
        header, size, _mode = _read_header(lexical)
    except FileNotFoundError:
        raise LoaderError("fixture_missing", EXIT_FIXTURE_MISSING, "fixture does not exist: {}".format(relative))
    except OSError as exc:
        raise LoaderError("fixture_unreadable", EXIT_FIXTURE_NOT_REGULAR, "cannot read fixture {}: {}".format(relative, exc))
    if len(header) >= 4 and header[:4] == b"\x7fELF":
        raise LoaderError(
            "fixture_elf_rejected",
            EXIT_FIXTURE_ELF,
            "Linux ELF binary rejected, not a Darwin Mach-O: {}".format(relative),
        )
    if size < MACH_HEADER_64_SIZE or len(header) < MACH_HEADER_64_SIZE:
        raise LoaderError(
            "fixture_macho_truncated",
            EXIT_FIXTURE_INVALID_MACHO,
            "Mach-O fixture shorter than a 64-bit header ({} bytes): {}".format(size, relative),
        )
    if header[:4] != MACHO_64_LE_MAGIC_BYTES:
        raise LoaderError(
            "fixture_not_macho",
            EXIT_FIXTURE_INVALID_MACHO,
            "bad Mach-O magic {} (want cffaedfe little-endian): {}".format(header[:4].hex(), relative),
        )
    magic, cputype, _cpusubtype, filetype, ncmds, sizeofcmds, _flags, _reserved = struct.unpack(
        "<IIIIIIII", header
    )
    if magic != MACHO_64_LE_MAGIC_LE:
        raise LoaderError(
            "fixture_not_macho",
            EXIT_FIXTURE_INVALID_MACHO,
            "unexpected Mach-O magic 0x{:08x}: {}".format(magic, relative),
        )
    if cputype != CPU_TYPE_ARM64:
        raise LoaderError(
            "fixture_invalid_macho_header",
            EXIT_FIXTURE_INVALID_MACHO,
            "Mach-O cputype 0x{:08x} is not arm64 (0x{:08x}): {}".format(cputype, CPU_TYPE_ARM64, relative),
        )
    if filetype != MH_EXECUTE:
        raise LoaderError(
            "fixture_invalid_macho_header",
            EXIT_FIXTURE_INVALID_MACHO,
            "Mach-O filetype {} is not MH_EXECUTE: {}".format(filetype, relative),
        )
    if ncmds < 1 or sizeofcmds < MIN_LOAD_COMMAND_SIZE:
        raise LoaderError(
            "fixture_invalid_macho_header",
            EXIT_FIXTURE_INVALID_MACHO,
            "Mach-O has no load commands: {}".format(relative),
        )
    if MACH_HEADER_64_SIZE + sizeofcmds > size:
        raise LoaderError(
            "fixture_macho_truncated",
            EXIT_FIXTURE_INVALID_MACHO,
            "Mach-O load commands exceed file size ({} > {}): {}".format(
                MACH_HEADER_64_SIZE + sizeofcmds, size, relative
            ),
        )
    guest_rel = "./" + relative.replace(os.sep, "/")
    return FixtureInfo(
        path=lexical,
        relative=relative,
        guest_path=guest_rel,
        sha256=sha256_file(lexical),
        size=size,
    )


def snapshot_case(case_real: str) -> Dict[str, Tuple[str, str]]:
    snapshot: Dict[str, Tuple[str, str]] = {}
    for dirpath, dirnames, filenames in os.walk(case_real, followlinks=False):
        rel_dir = os.path.relpath(dirpath, case_real)
        if rel_dir == ".":
            dirnames[:] = sorted(name for name in dirnames if name not in INTERNAL_CASE_DIRS)
            filenames = [name for name in filenames if name not in INTERNAL_CASE_DIRS]
        else:
            dirnames.sort()
            filenames.sort()
        for name in filenames:
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, case_real)
            if rel.split(os.sep)[0] in INTERNAL_CASE_DIRS:
                continue
            try:
                lst = os.lstat(path)
            except FileNotFoundError:
                continue
            if stat.S_ISREG(lst.st_mode):
                snapshot[rel] = ("file", sha256_file(path))
            elif stat.S_ISLNK(lst.st_mode):
                snapshot[rel] = ("symlink", os.readlink(path))
            else:
                snapshot[rel] = ("other", str(stat.S_IFMT(lst.st_mode)))
    return snapshot


def compare_snapshots(
    before: Mapping[str, Tuple[str, str]], after: Mapping[str, Tuple[str, str]]
) -> List[str]:
    changed: List[str] = []
    for rel in sorted(before):
        if after.get(rel) != before[rel]:
            changed.append(rel)
    return changed


def locate_launcher(runtime_root: str) -> str:
    if not runtime_root:
        raise LoaderError("runtime_unavailable", EXIT_RUNTIME_UNAVAILABLE, "empty runtime root")
    root = os.path.abspath(runtime_root)
    if not os.path.isdir(root):
        raise LoaderError("runtime_unavailable", EXIT_RUNTIME_UNAVAILABLE, "runtime root is not a directory: {}".format(root))
    launcher = os.path.join(root, "bin", "darling")
    try:
        st = os.stat(launcher)
    except FileNotFoundError:
        raise LoaderError("runtime_unavailable", EXIT_RUNTIME_UNAVAILABLE, "runtime launcher missing: {}".format(launcher))
    if not stat.S_ISREG(st.st_mode):
        raise LoaderError("runtime_unavailable", EXIT_RUNTIME_UNAVAILABLE, "runtime launcher is not a regular file: {}".format(launcher))
    if not os.access(launcher, os.X_OK):
        raise LoaderError("runtime_unavailable", EXIT_RUNTIME_UNAVAILABLE, "runtime launcher is not executable: {}".format(launcher))
    return launcher


def locate_env_utility(runtime_root: str) -> str:
    path = os.path.join(os.path.abspath(runtime_root), *GUEST_ENV_UTILITY)
    try:
        st = os.stat(path)
    except FileNotFoundError:
        raise LoaderError("runtime_unavailable", EXIT_RUNTIME_UNAVAILABLE, "runtime guest env utility missing: {}".format(path))
    if not stat.S_ISREG(st.st_mode):
        raise LoaderError("runtime_unavailable", EXIT_RUNTIME_UNAVAILABLE, "runtime guest env utility is not a regular file: {}".format(path))
    if not os.access(path, os.X_OK):
        raise LoaderError("runtime_unavailable", EXIT_RUNTIME_UNAVAILABLE, "runtime guest env utility is not executable: {}".format(path))
    return path


def _file_has_capabilities(path: str) -> bool:
    getxattr = getattr(os, "getxattr", None)
    if getxattr is None:
        return False
    try:
        value = getxattr(path, "security.capability")
    except OSError:
        return False
    return bool(value)


def _process_has_capabilities() -> bool:
    try:
        with open("/proc/self/status", "r", encoding="ascii", errors="replace") as handle:
            for line in handle:
                if line.startswith("CapEff:") or line.startswith("CapPrm:"):
                    try:
                        value = int(line.split(":", 1)[1].strip(), 16)
                    except ValueError:
                        return True
                    if value != 0:
                        return True
    except OSError:
        return False
    return False


def classify_launcher(
    euid: int,
    launcher_uid: int,
    setuid: bool,
    setgid: bool,
    file_caps: bool,
    process_caps: bool,
) -> str:
    if euid == 0 or (setuid and launcher_uid == 0):
        return "privileged"
    if setuid or setgid or file_caps or process_caps:
        return "privileged_not_root"
    return "unprivileged"


def inspect_runtime(launcher: str) -> RuntimeFacts:
    st = os.stat(launcher)
    euid = os.geteuid()
    setuid = bool(st.st_mode & stat.S_ISUID)
    setgid = bool(st.st_mode & stat.S_ISGID)
    file_caps = _file_has_capabilities(launcher)
    process_caps = _process_has_capabilities()
    privilege = classify_launcher(euid, st.st_uid, setuid, setgid, file_caps, process_caps)
    return RuntimeFacts(
        launcher=launcher,
        euid=euid,
        launcher_uid=st.st_uid,
        launcher_gid=st.st_gid,
        setuid=setuid,
        setgid=setgid,
        file_caps=file_caps,
        process_caps=process_caps,
        privilege=privilege,
    )


def _select_privileged(facts: RuntimeFacts, allow_privileged: bool) -> str:
    if facts.privilege == "privileged":
        if not allow_privileged:
            raise LoaderError(
                "privileged_mode_refused",
                EXIT_PRIVILEGE_REFUSED,
                "runtime launcher is privileged (euid 0 or setuid root) and unprivileged modes are "
                "not selectable; pass --allow-privileged for an explicit reviewed exception",
            )
        return "root"
    if facts.privilege == "privileged_not_root":
        raise LoaderError(
            "mode_unavailable",
            EXIT_PRIVILEGE_REFUSED,
            "runtime launcher has setuid/setgid/capabilities without euid 0, which Darling refuses; "
            "use an unprivileged install or a setuid-root install",
        )
    raise LoaderError(
        "mode_unavailable",
        EXIT_PRIVILEGE_REFUSED,
        "runtime launcher is unprivileged; the loader does not escalate with sudo or setuid",
    )


def select_execution_mode(
    facts: RuntimeFacts,
    allow_privileged: bool = False,
    requested: str = "auto",
    userns_ok: Optional[bool] = None,
) -> str:
    if requested not in ("auto", "nonroot", "rootless", "privileged"):
        raise LoaderError("usage", EXIT_USAGE, "unknown execution mode {!r}".format(requested))
    if requested == "auto":
        if facts.privilege == "unprivileged":
            return "nonroot"
        return _select_privileged(facts, allow_privileged)
    if requested == "nonroot":
        if facts.privilege != "unprivileged":
            raise LoaderError(
                "mode_unavailable",
                EXIT_PRIVILEGE_REFUSED,
                "DARLING_NONROOT is not selectable for a privileged or privileged-not-root launcher",
            )
        return "nonroot"
    if requested == "rootless":
        if facts.privilege != "unprivileged":
            raise LoaderError(
                "mode_unavailable",
                EXIT_PRIVILEGE_REFUSED,
                "DARLING_ROOTLESS requires an unprivileged launcher",
            )
        if not userns_ok:
            raise LoaderError(
                "user_namespaces_unavailable",
                EXIT_PRIVILEGE_REFUSED,
                "DARLING_ROOTLESS requires working unprivileged user namespaces; probe failed",
            )
        return "rootless"
    return _select_privileged(facts, allow_privileged)


def mode_control_env(mode: str) -> Dict[str, str]:
    if mode == "nonroot":
        return {"DARLING_NONROOT": "1"}
    if mode == "rootless":
        return {"DARLING_ROOTLESS": "1"}
    if mode == "root":
        return {}
    raise LoaderError("usage", EXIT_USAGE, "unknown execution mode {!r}".format(mode))


def _read_sysctl(path: str) -> Optional[str]:
    try:
        with open(path, "r", encoding="ascii", errors="replace") as handle:
            return handle.read().strip()
    except OSError:
        return None


def user_namespaces_work() -> bool:
    if not sys.platform.startswith("linux"):
        return False
    if _read_sysctl("/proc/sys/kernel/unprivileged_userns_clone") == "0":
        return False
    if _read_sysctl("/proc/sys/kernel/apparmor_restrict_unprivileged_userns") == "1":
        return False
    unshare = shutil.which("unshare")
    if unshare is None:
        return False
    try:
        result = subprocess.run(
            [unshare, "--user", "--map-root-user", "true"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5.0,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def parse_env_pairs(items: Sequence[str]) -> List[Tuple[str, str]]:
    parsed: List[Tuple[str, str]] = []
    for item in items:
        if "=" not in item:
            raise LoaderError("usage", EXIT_USAGE, "--env expects K=V, got {!r}".format(item))
        name, value = item.split("=", 1)
        if not ENV_NAME_RE.match(name):
            raise LoaderError("usage", EXIT_USAGE, "invalid --env name {!r}".format(name))
        if "\x00" in value:
            raise LoaderError("usage", EXIT_USAGE, "NUL in --env value for {!r}".format(name))
        if name in RESERVED_ENV_NAMES:
            raise LoaderError("usage", EXIT_USAGE, "--env may not override reserved {!r}".format(name))
        if name in FORBIDDEN_ENV_NAMES:
            raise LoaderError("usage", EXIT_USAGE, "--env may not override loader-injected variable {!r}".format(name))
        if name.startswith(FORBIDDEN_ENV_PREFIXES):
            raise LoaderError("usage", EXIT_USAGE, "--env may not set launcher/loader variable {!r}".format(name))
        parsed.append((name, value))
    return parsed


def build_guest_env(case_real: str, extra: Sequence[Tuple[str, str]]) -> Dict[str, str]:
    env = {
        "PATH": os.environ.get("PATH") or DEFAULT_PATH,
        "HOME": os.path.join(case_real, ".home"),
        "TMPDIR": os.path.join(case_real, ".tmp"),
        "LANG": os.environ.get("LANG") or DEFAULT_LANG,
    }
    for name, value in extra:
        env[name] = value
    return env


def compat_digest_file(compat_lib: str) -> str:
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(compat_lib))), "binary.sha256")


def locate_compat_library(compat_lib: Optional[str] = None) -> str:
    path = os.path.abspath(compat_lib if compat_lib is not None else COMPAT_LIB_DEFAULT)
    if not os.path.isfile(path) or os.path.islink(path):
        raise LoaderError("compat_unavailable", EXIT_RUNTIME_UNAVAILABLE, "Darwin 27 compatibility library missing: {}".format(path))
    with open(path, "rb") as handle:
        if handle.read(4) != MACHO_64_LE_MAGIC_BYTES:
            raise LoaderError("compat_unavailable", EXIT_RUNTIME_UNAVAILABLE, "compatibility library is not Mach-O: {}".format(path))
    digest_file = compat_digest_file(path)
    if not os.path.isfile(digest_file):
        raise LoaderError("compat_unavailable", EXIT_RUNTIME_UNAVAILABLE, "compatibility digest file missing: {}".format(digest_file))
    with open(digest_file, "r", encoding="utf-8") as handle:
        fields = handle.read().split()
    expected = fields[0] if fields else ""
    actual = sha256_file(path)
    if expected != actual:
        raise LoaderError(
            "compat_unavailable",
            EXIT_RUNTIME_UNAVAILABLE,
            "compatibility library digest mismatch: got {} expected {}".format(actual, expected or "<empty>"),
        )
    return path


def stage_compat_library(case_real: str, lib_path: str) -> Tuple[str, str]:
    dest_dir = os.path.join(case_real, COMPAT_CASE_DIR)
    os.makedirs(dest_dir, mode=0o755, exist_ok=True)
    dest = os.path.join(dest_dir, COMPAT_CASE_NAME)
    shutil.copyfile(lib_path, dest)
    os.chmod(dest, 0o644)
    return dest, sha256_file(dest)


def compat_guest_library_path(case_real: str) -> str:
    # Darling exposes the host filesystem to the guest under GUEST_HOST_ROOT; an absolute
    # guest path keeps DYLD_INSERT_LIBRARIES valid in guest children that change directory.
    return GUEST_HOST_ROOT + os.path.join(case_real, COMPAT_CASE_DIR, COMPAT_CASE_NAME)


def compat_guest_env(case_real: str) -> Tuple[Tuple[str, str], ...]:
    return (("DYLD_FORCE_FLAT_NAMESPACE", "1"), ("DYLD_INSERT_LIBRARIES", compat_guest_library_path(case_real)))


def build_launcher_command(
    launcher: str,
    fixture: FixtureInfo,
    guest_args: Sequence[str],
    extra_env: Sequence[Tuple[str, str]] = (),
    env_utility: Optional[str] = None,
) -> List[str]:
    args = list(guest_args)
    if not extra_env:
        return [launcher, "exec", fixture.guest_path] + args
    if not env_utility:
        raise LoaderError("runtime_unavailable", EXIT_RUNTIME_UNAVAILABLE, "guest env utility is required for --env")
    assignments = ["{}={}".format(name, value) for name, value in extra_env]
    return [launcher, "exec", env_utility] + assignments + [fixture.guest_path] + args


def _prefix_path(case_real: str) -> str:
    return os.path.join(case_real, ".home", ".darling")


def _run_shutdown(launcher: str, env: Mapping[str, str], cwd: str, timeout: float = 10.0) -> subprocess.CompletedProcess:
    try:
        proc = subprocess.Popen(
            [launcher, "shutdown"],
            cwd=cwd,
            env=dict(env),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
    except OSError as exc:
        raise LoaderError("cleanup_failed", EXIT_CLEANUP_FAILED, "cannot run darling shutdown: {}".format(exc)) from exc
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        try:
            proc.kill()
        except OSError:
            pass
        try:
            out, err = proc.communicate(timeout=1.0)
        except subprocess.TimeoutExpired:
            for stream in (proc.stdout, proc.stderr):
                try:
                    if stream is not None:
                        stream.close()
                except OSError:
                    pass
            try:
                proc.wait(timeout=1.0)
            except subprocess.TimeoutExpired:
                pass
            out, err = b"", b""
        raise LoaderError("cleanup_failed", EXIT_CLEANUP_FAILED, "darling shutdown timed out after {}s".format(timeout))
    return subprocess.CompletedProcess([launcher, "shutdown"], proc.returncode, out, err)


def _shutdown_ok(result: subprocess.CompletedProcess) -> bool:
    if result.returncode == 0:
        return True
    stderr = result.stderr.decode("utf-8", "replace")
    return "not running" in stderr.lower()


def _shutdown_error(result: subprocess.CompletedProcess) -> str:
    stderr = result.stderr.decode("utf-8", "replace").strip()
    return "darling shutdown exited {}: {}".format(result.returncode, stderr[-300:])


def _ancestor_pids() -> set:
    ancestors = set()
    pid = os.getpid()
    for _ in range(64):
        try:
            with open("/proc/{}/stat".format(pid), "r", encoding="ascii", errors="replace") as handle:
                data = handle.read()
            ppid = int(data.rsplit(")", 1)[1].split()[1])
        except (OSError, IndexError, ValueError):
            break
        if ppid <= 1 or ppid in ancestors:
            break
        ancestors.add(ppid)
        pid = ppid
    return ancestors


def _sweep_processes(markers: Sequence[str], exclude_pids: set, attempts: int = 5, delay: float = 0.1) -> bool:
    if not os.path.isdir("/proc"):
        return True
    encoded = [os.path.realpath(marker).encode("utf-8") for marker in markers if marker]
    euid = os.geteuid()
    for _ in range(attempts):
        matched = 0
        for entry in os.listdir("/proc"):
            if not entry.isdigit():
                continue
            pid = int(entry)
            if pid in exclude_pids:
                continue
            try:
                if os.stat("/proc/{}".format(entry)).st_uid != euid:
                    continue
                with open("/proc/{}/cmdline".format(entry), "rb") as handle:
                    cmdline = handle.read()
            except OSError:
                continue
            if not any(marker in cmdline for marker in encoded):
                continue
            matched += 1
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            except OSError:
                pass
        if matched == 0:
            return True
        time.sleep(delay)
    return False


def _terminate_timed_out(
    proc: subprocess.Popen,
    launcher: str,
    env: Mapping[str, str],
    cwd: str,
    prefix: str,
    case_real: str,
) -> bool:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    try:
        proc.wait(timeout=5.0)
    except subprocess.TimeoutExpired:
        try:
            proc.kill()
        except OSError:
            pass
        try:
            proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            pass
    if os.path.isdir(prefix):
        try:
            _run_shutdown(launcher, env, cwd, timeout=6.0)
        except LoaderError:
            pass
    exclude = _ancestor_pids()
    exclude.add(os.getpid())
    return _sweep_processes([prefix, case_real], exclude)


def run_guest(
    runtime_root: str,
    case_dir: str,
    guest_argv: Sequence[str],
    timeout: float = DEFAULT_TIMEOUT,
    env_overrides: Optional[Sequence[str]] = None,
    allow_privileged: bool = False,
    mode: str = "auto",
    keep_running: bool = False,
    userns_probe: Optional[UsernsProbe] = None,
    stdin=None,
    stdout=None,
    stderr=None,
    compat_lib: Optional[str] = None,
    use_compat: bool = True,
) -> Dict[str, object]:
    if not guest_argv:
        raise LoaderError("usage", EXIT_USAGE, "no guest executable argv")
    if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or not math.isfinite(timeout) or timeout <= 0:
        raise LoaderError("usage", EXIT_USAGE, "timeout must be a positive finite number")
    case_real = os.path.realpath(case_dir)
    if not os.path.isdir(case_real):
        raise LoaderError("case_dir_missing", EXIT_USAGE, "case directory does not exist: {}".format(case_dir))
    fixture = resolve_fixture(case_real, str(guest_argv[0]))
    compat_sha: Optional[str] = None
    compat_env: List[Tuple[str, str]] = []
    if use_compat:
        _, compat_sha = stage_compat_library(case_real, locate_compat_library(compat_lib))
        compat_env = list(compat_guest_env(case_real))
    before = snapshot_case(case_real)
    launcher = locate_launcher(runtime_root)
    facts = inspect_runtime(launcher)
    userns_ok: Optional[bool] = None
    if mode == "rootless":
        probe = userns_probe or user_namespaces_work
        userns_ok = bool(probe())
    selected = select_execution_mode(facts, allow_privileged=allow_privileged, requested=mode, userns_ok=userns_ok)
    extra_env = parse_env_pairs(env_overrides or [])
    guest_overrides = compat_env + extra_env
    guest_env = build_guest_env(case_real, [])
    try:
        os.makedirs(guest_env["HOME"], mode=0o700, exist_ok=True)
        os.makedirs(guest_env["TMPDIR"], mode=0o700, exist_ok=True)
    except OSError as exc:
        raise LoaderError("workspace_unwritable", EXIT_RUNTIME_UNAVAILABLE, "cannot create guest HOME/TMPDIR: {}".format(exc))
    child_env = dict(guest_env)
    child_env.update(mode_control_env(selected))
    child_env[CLEAN_ENV_SETTING] = "1"
    shutdown_env = dict(child_env)
    shutdown_env.pop(CLEAN_ENV_SETTING, None)
    env_utility = locate_env_utility(runtime_root) if guest_overrides else None
    command = build_launcher_command(launcher, fixture, list(guest_argv[1:]), guest_overrides, env_utility)
    started = time.monotonic()
    try:
        proc = subprocess.Popen(
            command,
            cwd=case_real,
            env=child_env,
            stdin=stdin,
            stdout=stdout,
            stderr=stderr,
            start_new_session=True,
        )
    except OSError as exc:
        raise LoaderError("runtime_unavailable", EXIT_RUNTIME_UNAVAILABLE, "cannot execute runtime launcher: {}".format(exc))
    timed_out = False
    cleanup_performed = False
    cleanup_complete = True
    try:
        proc.wait(timeout=float(timeout))
    except subprocess.TimeoutExpired:
        timed_out = True
        prefix = _prefix_path(case_real)
        cleanup_complete = _terminate_timed_out(proc, launcher, shutdown_env, case_real, prefix, case_real)
        cleanup_performed = os.path.isdir(prefix)
    duration_ms = round((time.monotonic() - started) * 1000.0, 3)
    after = snapshot_case(case_real)
    changed = compare_snapshots(before, after)
    if changed:
        raise LoaderError(
            "fixture_modified",
            EXIT_FIXTURE_MODIFIED,
            "fixture or auxiliary files changed during the run: {}".format(", ".join(changed[:8])),
        )
    if timed_out:
        detail = "guest timed out after {}s".format(timeout)
        if not cleanup_complete:
            detail += "; cleanup incomplete"
        raise LoaderError("timeout", EXIT_TIMEOUT, detail)
    raw_rc = proc.returncode
    child_signal: Optional[int] = None
    if raw_rc < 0:
        child_signal = -raw_rc
        exit_code = 128 + child_signal
    else:
        exit_code = raw_rc
    if not keep_running:
        prefix = _prefix_path(case_real)
        if os.path.isdir(prefix):
            try:
                shut = _run_shutdown(launcher, shutdown_env, case_real)
            except LoaderError:
                exclude = _ancestor_pids()
                exclude.add(os.getpid())
                _sweep_processes([prefix, case_real], exclude)
                raise
            cleanup_performed = True
            if not _shutdown_ok(shut):
                raise LoaderError("cleanup_failed", EXIT_CLEANUP_FAILED, _shutdown_error(shut))
    return {
        "exit_code": exit_code,
        "child_returncode": raw_rc,
        "child_signal": child_signal,
        "timed_out": False,
        "mode": selected,
        "reason": None,
        "duration_ms": duration_ms,
        "runtime_command": command,
        "fixture_sha256_before": fixture.sha256,
        "compat_sha256": compat_sha,
        "cleanup_performed": cleanup_performed,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="loader.py",
        description="Execute one ARM64 Darwin Mach-O guest fixture through a Darling runtime, fail-closed.",
    )
    parser.add_argument("--runtime-root", default=DEFAULT_RUNTIME_ROOT, help="Darling install root (default: /opt/darling)")
    parser.add_argument("--case-dir", required=True, help="staged case directory containing the fixture")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT, help="guest timeout in seconds (default: 15)")
    parser.add_argument("--env", action="append", default=[], metavar="K=V", help="explicit guest environment entry")
    parser.add_argument(
        "--allow-privileged",
        action="store_true",
        help="explicitly permit the privileged root mode when unprivileged modes are unavailable; default off",
    )
    parser.add_argument(
        "--mode",
        choices=("auto", "nonroot", "rootless", "privileged"),
        default="auto",
        help="execution mode policy (default: auto -> nonroot when the launcher is unprivileged)",
    )
    parser.add_argument("--keep-running", action="store_true", help="do not run darling shutdown after the guest exits")
    parser.add_argument("--compat-lib", default=None, help="Darwin 27 compatibility dylib (default: runtime/compat/bin)")
    parser.add_argument("guest", nargs="*", help="guest executable and arguments after --")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    if "--" in raw:
        split = raw.index("--")
        option_argv = raw[:split]
        guest_argv = raw[split + 1 :]
    else:
        option_argv = raw
        guest_argv = []
    parser = build_parser()
    args = parser.parse_args(option_argv)
    if not guest_argv:
        sys.stderr.write("loader: error=usage detail=no guest executable after --\n")
        return EXIT_USAGE
    try:
        result = run_guest(
            runtime_root=args.runtime_root,
            case_dir=args.case_dir,
            guest_argv=guest_argv,
            timeout=args.timeout,
            env_overrides=args.env,
            allow_privileged=args.allow_privileged,
            mode=args.mode,
            keep_running=args.keep_running,
            compat_lib=args.compat_lib,
        )
    except LoaderError as exc:
        sys.stderr.write("loader: error={} detail={}\n".format(exc.reason, exc.message))
        return exc.exit_code
    return int(result["exit_code"])


if __name__ == "__main__":
    sys.exit(main())
