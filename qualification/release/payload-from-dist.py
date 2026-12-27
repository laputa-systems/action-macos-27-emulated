#!/usr/bin/env python3
"""Assemble the release staging inputs from the dist build output for packaging.

Upstream `cargo dev release package|core|validate|archive` reads:
  target/aarch64-apple-darwin/dist/{xsh,xsht}           (regular binaries, mode 0755)
  target/aarch64-apple-darwin/dist/xshi -> xsh          (symlink)
and the repository core/ tree plus core/aliases.json for the core archive.

This helper checks the three products exist with the strict-closure audit and
writes `closure-<product>.json` reports next to them. It does not create any
release artifact; that is done by the upstream release commands themselves.
"""

import argparse
import json
import os
import pathlib
import subprocess
import sys


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dist-dir", type=pathlib.Path, required=True)
    parser.add_argument("--closure-check", type=pathlib.Path, required=True)
    parser.add_argument("--symbols-dir", type=pathlib.Path, required=True)
    args = parser.parse_args()

    dist = args.dist_dir
    failures = []
    for product in ("xsh", "xsht"):
        binary = dist / product
        if not binary.is_file():
            failures.append(f"missing {binary}")
            continue
        report = dist / f"closure-{product}.json"
        result = subprocess.run(
            [
                sys.executable,
                str(args.closure_check),
                str(binary),
                "--symbols-dir",
                str(args.symbols_dir),
                "--json",
                str(report),
            ],
            capture_output=True,
            text=True,
        )
        print(result.stdout, end="")
        if result.returncode != 0:
            print(result.stderr, end="", file=sys.stderr)
            failures.append(f"strict closure failed for {product}")
    link = dist / "xshi"
    if not link.is_symlink() or os.readlink(link) != "xsh":
        failures.append("xshi is not a symlink to xsh")
    if failures:
        for failure in failures:
            print(f"payload: {failure}", file=sys.stderr)
        return 1
    print("payload: dist products ready")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
