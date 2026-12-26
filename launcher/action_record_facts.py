#!/usr/bin/env python3
"""Record host facts for the launcher and cache runner facts in the runtime root."""

from __future__ import annotations

import os
import subprocess
import sys

LAUNCHER_DIR = os.path.dirname(os.path.realpath(os.path.abspath(__file__)))
REPO_ROOT = os.path.dirname(LAUNCHER_DIR)
MANIFEST_DIR = os.path.join(REPO_ROOT, "runtime", "manifest")
if MANIFEST_DIR not in sys.path:
    sys.path.insert(0, MANIFEST_DIR)

import manifest_tool  # noqa: E402

DEFAULT_RUNTIME_ROOT = "/opt/darling"


def _ensure_cache_dir(runtime_root):
    cache_dir = os.path.join(runtime_root, ".macos27")
    if os.path.isdir(cache_dir) and os.access(cache_dir, os.W_OK):
        return cache_dir
    try:
        os.makedirs(cache_dir, mode=0o755, exist_ok=True)
        if os.access(cache_dir, os.W_OK):
            return cache_dir
    except OSError:
        pass
    proc = subprocess.run(
        ["sudo", "-n", "install", "-d", "-o", str(os.getuid()), "-g", str(os.getgid()), "-m", "0755", cache_dir],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    return cache_dir if proc.returncode == 0 else None


def main():
    runner_temp = os.environ.get("RUNNER_TEMP", "")
    if not runner_temp:
        print("::error::RUNNER_TEMP is required")
        return 1
    facts = manifest_tool.collect_facts()
    text = manifest_tool.dumps_json(facts)
    facts_dir = os.path.join(runner_temp, "macos27")
    os.makedirs(facts_dir, exist_ok=True)
    facts_out = os.path.join(facts_dir, "host-facts.json")
    with open(facts_out, "w", encoding="utf-8") as handle:
        handle.write(text)
    runtime_root = os.environ.get("INPUT_RUNTIME_ROOT", DEFAULT_RUNTIME_ROOT)
    if os.path.isdir(runtime_root):
        cache_dir = _ensure_cache_dir(runtime_root)
        if cache_dir is None:
            print("::error::cannot create facts cache directory under {}".format(runtime_root))
            return 1
        with open(os.path.join(cache_dir, "host-facts.json"), "w", encoding="utf-8") as handle:
            handle.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
