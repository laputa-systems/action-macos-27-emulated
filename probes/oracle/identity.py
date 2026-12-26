#!/usr/bin/env python3
"""Record and verify the native macOS oracle identity facts."""

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys


def run(args):
    p = subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=60)
    return p.stdout.strip() if p.returncode == 0 else f"<error rc={p.returncode}: {p.stderr.strip()}>"


def facts():
    sw_product = run(["sw_vers", "-productVersion"])
    sw_build = run(["sw_vers", "-buildVersion"])
    clang = run(["clang", "--version"]).splitlines()
    swift = run(["swiftc", "--version"]).splitlines()
    xcode = run(["xcodebuild", "-version"]).splitlines()
    sdk = run(["xcrun", "--show-sdk-version", "--sdk", "macosx"])
    sdk_path = run(["xcrun", "--show-sdk-path", "--sdk", "macosx"])
    return {
        "schema": "action-macos-27.oracle-identity.v1",
        "oracle_epoch": f"darwin{sw_product}-{sw_build}",
        "os_product_name": run(["sw_vers", "-productName"]),
        "os_product_version": sw_product,
        "os_build_version": sw_build,
        "kernel_release": run(["uname", "-r"]),
        "kernel_version": run(["uname", "-v"]),
        "arch": platform.machine(),
        "machine_model": run(["sysctl", "-n", "hw.model"]),
        "cpu_brand": run(["sysctl", "-n", "machdep.cpu.brand_string"]),
        "cpu_count": int(run(["sysctl", "-n", "hw.ncpu"]) or "0"),
        "memory_bytes": int(run(["sysctl", "-n", "hw.memsize"]) or "0"),
        "page_size": int(run(["sysctl", "-n", "hw.pagesize"]) or "0"),
        "hostname": platform.node(),
        "clang_version": clang[0] if clang else "",
        "clang_target": clang[1].strip() if len(clang) > 1 else "",
        "swift_version": swift[0] if swift else "",
        "swift_target": swift[1].strip() if len(swift) > 1 else "",
        "xcode_version": xcode[0] if xcode else "",
        "xcode_build": xcode[1] if len(xcode) > 1 else "",
        "macos_sdk_version": sdk,
        "macos_sdk_path": sdk_path,
        "linker": (run(["ld", "-v"]).splitlines() or [""])[0],
    }


def digest(doc):
    data = json.dumps(doc, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    return hashlib.sha256(data).hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out")
    ap.add_argument("--verify")
    args = ap.parse_args()
    actual = facts()
    if args.verify:
        with open(args.verify, "r", encoding="utf-8") as f:
            expected = json.load(f)
        keys = [
            "oracle_epoch",
            "os_product_name",
            "os_product_version",
            "os_build_version",
            "kernel_release",
            "arch",
            "machine_model",
            "cpu_brand",
            "cpu_count",
            "memory_bytes",
            "page_size",
            "xcode_version",
            "xcode_build",
            "macos_sdk_version",
            "clang_version",
            "swift_version",
        ]
        mismatches = [
            {"key": k, "expected": expected.get(k), "actual": actual.get(k)}
            for k in keys
            if expected.get(k) != actual.get(k)
        ]
        if mismatches:
            json.dump({"ok": False, "mismatches": mismatches}, sys.stdout, indent=2, sort_keys=True)
            sys.stdout.write("\n")
            return 1
        json.dump({"ok": True, "oracle_epoch": actual["oracle_epoch"]}, sys.stdout, sort_keys=True)
        sys.stdout.write("\n")
        return 0
    data = json.dumps(actual, indent=2, sort_keys=True) + "\n"
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(data)
    else:
        sys.stdout.write(data)
    return 0


if __name__ == "__main__":
    sys.exit(main())
