#!/usr/bin/env python3
"""Write the runtime provenance marker for the recorded nightly trial runtime."""

from __future__ import annotations

import json
import os
import subprocess
import sys

MACHO_NAME = "darling-20261225-4f16480bc4-macho.tar.xz"
HOST_NAME = "darling-20261225-4f16480bc4-host-arm64.tar.xz"
TRIAL_COMMIT = "4f16480bc4fa79c2dc51d000c416348980712863"
TRIAL_NIGHTLY = "20261225-4f16480bc4"


def _ensure_marker_dir(runtime_root):
    marker_dir = os.path.join(runtime_root, ".macos27")
    if os.path.isdir(marker_dir) and os.access(marker_dir, os.W_OK):
        return marker_dir
    try:
        os.makedirs(marker_dir, mode=0o755, exist_ok=True)
        if os.access(marker_dir, os.W_OK):
            return marker_dir
    except OSError:
        pass
    proc = subprocess.run(
        ["sudo", "-n", "install", "-d", "-o", str(os.getuid()), "-g", str(os.getgid()), "-m", "0755", marker_dir],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    return marker_dir if proc.returncode == 0 else None


def main():
    runtime_root = os.environ.get("INPUT_RUNTIME_ROOT", "")
    if not runtime_root or not os.path.isdir(runtime_root):
        return 0
    if os.environ.get("INPUT_INSTALL_RUNTIME", "true") != "true":
        return 0
    if os.environ.get("INPUT_RUNTIME_SOURCE", "") != "recorded-nightly-trial":
        return 0
    marker_dir = _ensure_marker_dir(runtime_root)
    if marker_dir is None:
        print("::error::cannot create provenance marker directory under {}".format(runtime_root))
        return 1
    try:
        macho_size = int(os.environ.get("MACHO_SIZE", "0"))
        host_size = int(os.environ.get("HOST_SIZE", "0"))
    except ValueError:
        print("::error::archive size inputs must be exact byte counts")
        return 1
    allow_privileged = os.environ.get("INPUT_ALLOW_PRIVILEGED", "false") == "true"
    document = {
        "schema": "action-macos-27.runtime-provenance.v1",
        "runtime_source": "recorded-nightly-trial",
        "marker": "trial_runtime_not_source_pinned",
        "source_pinned": False,
        "nightly": TRIAL_NIGHTLY,
        "commit": TRIAL_COMMIT,
        "archives": [
            {
                "name": MACHO_NAME,
                "url": os.environ.get("MACHO_URL", ""),
                "sha256": os.environ.get("MACHO_SHA256", ""),
                "size_bytes": macho_size,
            },
            {
                "name": HOST_NAME,
                "url": os.environ.get("HOST_URL", ""),
                "sha256": os.environ.get("HOST_SHA256", ""),
                "size_bytes": host_size,
            },
        ],
        "runtime_root": runtime_root,
        "install_mode": "privileged" if allow_privileged else "nonroot",
    }
    with open(os.path.join(marker_dir, "runtime-provenance.json"), "w", encoding="utf-8") as handle:
        json.dump(document, handle, indent=2, sort_keys=True)
        handle.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
