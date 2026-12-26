#!/usr/bin/env python3
"""Write the composite action outputs to GITHUB_OUTPUT."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys

LAUNCHER_DIR = os.path.dirname(os.path.realpath(os.path.abspath(__file__)))
REPO_ROOT = os.path.dirname(LAUNCHER_DIR)
HEX40 = re.compile(r"^[0-9a-f]{40}$")


def main():
    launcher_dir = os.path.realpath(os.environ.get("GITHUB_ACTION_PATH") or REPO_ROOT)
    launcher_path = os.environ.get("LAUNCHER_PATH") or os.path.join(launcher_dir, "launcher", "macos27")
    if not (os.path.isfile(launcher_path) and os.access(launcher_path, os.X_OK)):
        print("::error::launcher missing or not executable: {}".format(launcher_path))
        return 1
    output_path = os.environ.get("GITHUB_OUTPUT", "")
    if not output_path:
        print("::error::GITHUB_OUTPUT is required")
        return 1
    manifest_path = os.path.join(launcher_dir, "runtime", "manifest", "manifest.json")
    with open(manifest_path, "r", encoding="utf-8") as handle:
        manifest = json.load(handle)
    runtime_root = os.environ.get("INPUT_RUNTIME_ROOT", "/opt/darling")
    marker = "unknown_runtime"
    marker_path = os.path.join(runtime_root, ".macos27", "runtime-provenance.json")
    try:
        with open(marker_path, "r", encoding="utf-8") as handle:
            marker_doc = json.load(handle)
        if isinstance(marker_doc, dict) and isinstance(marker_doc.get("marker"), str):
            marker = marker_doc["marker"]
    except (OSError, ValueError):
        if os.environ.get("INPUT_INSTALL_RUNTIME") == "true" and os.environ.get("INPUT_RUNTIME_SOURCE") == "recorded-nightly-trial":
            marker = "trial_runtime_not_source_pinned"
    sha = (os.environ.get("ACTION_SHA_INPUT") or "").strip()
    if not HEX40.match(sha):
        try:
            proc = subprocess.run(
                ["git", "-C", launcher_dir, "rev-parse", "HEAD"],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=5.0,
            )
            sha = proc.stdout.decode("ascii", "replace").strip() if proc.returncode == 0 else ""
        except (OSError, subprocess.TimeoutExpired):
            sha = ""
        if not HEX40.match(sha):
            sha = ""
    runtime_digest = manifest.get("runtime_digest", {}).get("value")
    lines = [
        "launcher=" + launcher_path,
        "runtime_root=" + runtime_root,
        "backend_sha=" + str(manifest.get("backend", {}).get("commit", "")),
        "runtime_digest=" + ("" if runtime_digest is None else str(runtime_digest)),
        "action_sha=" + sha,
        "runtime_provenance=" + marker,
        "profile=" + os.environ.get("INPUT_PROFILE", ""),
    ]
    with open(output_path, "a", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
