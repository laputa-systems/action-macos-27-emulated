#!/usr/bin/env python3
"""Run macos27 doctor for the composite action and record its JSON report."""

from __future__ import annotations

import os
import subprocess
import sys

LAUNCHER_DIR = os.path.dirname(os.path.realpath(os.path.abspath(__file__)))
MACOS27_PY = os.path.join(LAUNCHER_DIR, "macos27.py")


def main():
    runner_temp = os.environ.get("RUNNER_TEMP", "")
    if not runner_temp:
        print("::error::RUNNER_TEMP is required")
        return 1
    runtime_root = os.environ.get("INPUT_RUNTIME_ROOT", "/opt/darling")
    child_env = dict(os.environ)
    if os.environ.get("INPUT_ALLOW_PRIVILEGED", "false") == "true":
        child_env["MACOS27_ALLOW_PRIVILEGED"] = "1"
    else:
        child_env.pop("MACOS27_ALLOW_PRIVILEGED", None)
    proc = subprocess.run(
        [sys.executable, MACOS27_PY, "doctor", "--json", "--runtime-root", runtime_root],
        env=child_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    out_dir = os.path.join(runner_temp, "macos27")
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "doctor.json"), "wb") as handle:
        handle.write(proc.stdout)
    sys.stdout.write(proc.stdout.decode("utf-8", "replace"))
    if proc.stderr:
        sys.stderr.write(proc.stderr.decode("utf-8", "replace"))
    return proc.returncode


if __name__ == "__main__":
    sys.exit(main())
