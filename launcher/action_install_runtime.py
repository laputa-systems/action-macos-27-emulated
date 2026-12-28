#!/usr/bin/env python3
"""Download, verify and install the pinned fork-built Darling runtime release."""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys

HEX64 = re.compile(r"^[0-9a-f]{64}$")
MACHO_NAME = "darling-macho.tar.xz"
HOST_NAME = "darling-host-arm64.tar.xz"
RUNTIME_SOURCE = "pinned-fork-release"
DEFAULT_RUNTIME_ROOT = "/opt/darling"


def _error(message):
    print("::error::" + message)


def _run(argv, what):
    proc = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", "replace").strip()[-400:]
        _error("{} failed (rc {}): {}".format(what, proc.returncode, detail))
        return False
    return True


def verify_archive(path, want_sha256, want_size):
    if not os.path.isfile(path):
        return "archive not found: {}".format(path)
    actual_size = os.path.getsize(path)
    if str(actual_size) != str(want_size):
        return "archive size mismatch for {}: got {} expected {}".format(path, actual_size, want_size)
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    actual_sha = digest.hexdigest()
    if actual_sha != want_sha256:
        return "archive sha256 mismatch for {}: got {} expected {}".format(path, actual_sha, want_sha256)
    return None


def fetch_archive(url, dest, want_sha256, want_size):
    proc = subprocess.run(
        ["curl", "-fsSL", "--connect-timeout", "30", "--retry", "3", "--retry-delay", "2", "-o", dest, url],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", "replace").strip()[-400:]
        return "download failed for {}: {}".format(url, detail)
    return verify_archive(dest, want_sha256, want_size)


def main():
    source = os.environ.get("INPUT_RUNTIME_SOURCE", "")
    runtime_root = os.environ.get("INPUT_RUNTIME_ROOT", DEFAULT_RUNTIME_ROOT)
    allow_raw = os.environ.get("INPUT_ALLOW_PRIVILEGED", "false")
    if source != RUNTIME_SOURCE:
        _error("runtime-source must be {} (the immutable release asset of the pinned fork-built runtime; no mutable refs): {}".format(RUNTIME_SOURCE, source))
        return 1
    if allow_raw not in ("true", "false"):
        _error("allow-privileged must be true or false, got: {}".format(allow_raw))
        return 1
    allow_privileged = allow_raw == "true"
    macho_url = os.environ.get("MACHO_URL", "")
    macho_sha = os.environ.get("MACHO_SHA256", "")
    macho_size = os.environ.get("MACHO_SIZE", "")
    host_url = os.environ.get("HOST_URL", "")
    host_sha = os.environ.get("HOST_SHA256", "")
    host_size = os.environ.get("HOST_SIZE", "")
    for digest in (macho_sha, host_sha):
        if not HEX64.match(digest):
            _error("archive sha256 inputs must be 64 lowercase hex characters")
            return 1
    for size in (macho_size, host_size):
        if not size.isdigit():
            _error("archive size inputs must be exact byte counts")
            return 1
    runner_temp = os.environ.get("RUNNER_TEMP", "")
    if not runner_temp:
        _error("RUNNER_TEMP is required")
        return 1
    download_dir = os.path.join(runner_temp, "macos27")
    os.makedirs(download_dir, exist_ok=True)
    macho_path = os.path.join(download_dir, MACHO_NAME)
    host_path = os.path.join(download_dir, HOST_NAME)
    for url, dest, want_sha, want_size in (
        (macho_url, macho_path, macho_sha, macho_size),
        (host_url, host_path, host_sha, host_size),
    ):
        problem = fetch_archive(url, dest, want_sha, want_size)
        if problem:
            _error(problem)
            return 1
    uid = os.getuid()
    gid = os.getgid()
    if not _run(["sudo", "-n", "tar", "-xJf", macho_path, "-C", "/"], "tar extraction of the macOS-side image"):
        return 1
    if not _run(["sudo", "-n", "tar", "-xJf", host_path, "-C", "/"], "tar extraction of the host ARM64 archive"):
        return 1
    launcher = os.path.join(runtime_root, "bin", "darling")
    if not os.path.isfile(launcher) or not os.access(launcher, os.X_OK):
        _error("runtime launcher missing after extraction: {} (the runtime archives extract to /opt/darling)".format(launcher))
        return 1
    marker_dir = os.path.join(runtime_root, ".macos27")
    if allow_privileged:
        if not _run(["sudo", "-n", "install", "-d", "-o", str(uid), "-g", str(gid), "-m", "0755", marker_dir], "creating {}".format(marker_dir)):
            return 1
        github_env = os.environ.get("GITHUB_ENV", "")
        if not github_env:
            _error("GITHUB_ENV is required when allow-privileged is true")
            return 1
        with open(github_env, "a", encoding="utf-8") as handle:
            handle.write("MACOS27_ALLOW_PRIVILEGED=1\n")
    else:
        if not _run(["sudo", "-n", "chown", "-R", "{}:{}".format(uid, gid), runtime_root], "chown of {}".format(runtime_root)):
            return 1
        if not _run(["sudo", "-n", "chmod", "-R", "a-s", runtime_root], "chmod of {}".format(runtime_root)):
            return 1
        try:
            os.makedirs(marker_dir, mode=0o755, exist_ok=True)
        except OSError as exc:
            _error("cannot create {}: {}".format(marker_dir, exc))
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
