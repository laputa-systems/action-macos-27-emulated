#!/usr/bin/env python3
"""Verify the Linux aarch64 runner context for the composite action."""

from __future__ import annotations

import os
import sys


def main():
    uname = os.uname()
    if uname.sysname != "Linux":
        print("::error::macos27 requires a Linux host; uname -s reported {}".format(uname.sysname))
        return 1
    if uname.machine not in ("aarch64", "arm64"):
        print("::error::macos27 requires an aarch64 host; uname -m reported {}".format(uname.machine))
        return 1
    runner_os = os.environ.get("HOST_RUNNER_OS", "")
    runner_arch = os.environ.get("HOST_RUNNER_ARCH", "")
    if runner_os != "Linux":
        print("::error::runner context must report runner.os=Linux, got {!r}".format(runner_os))
        return 1
    if runner_arch != "ARM64":
        print("::error::runner context must report runner.arch=ARM64, got {!r}".format(runner_arch))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
