#!/usr/bin/env python3
"""Freeze the per-case test-ID manifests for the XSH upstream Darwin suite.

Reads the test executables Cargo built for one host from
`cargo test --no-run --message-format=json`, lists each Rust test binary with
`--list`, lists the `.xsh` script IDs with `xsht test --list-json`, and writes
one manifest file per case plus an index TSV.
"""

from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cases  # noqa: E402

SCHEMA = "action-macos-27.xsh-suite-manifest.v1"


def canonical_ids_digest(test_ids):
    blob = ("\n".join(test_ids) + "\n").encode("utf-8") if test_ids else b""
    return hashlib.sha256(blob).hexdigest()


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def package_name_from_id(package_id):
    tail = package_id.rsplit("#", 1)[-1]
    name = tail.split("@", 1)[0]
    if name:
        return name
    tail = package_id.rsplit("/", 1)[-1]
    return tail.split("@", 1)[0]


def package_name_from_manifest(manifest_path):
    try:
        with open(manifest_path, "r", encoding="utf-8") as handle:
            for line in handle:
                stripped = line.strip()
                if stripped.startswith("name") and "=" in stripped and stripped.startswith("name ="):
                    return stripped.split("=", 1)[1].strip().strip('"')
    except OSError:
        return None
    return None


def load_artifacts(path):
    artifacts = {}
    with open(path, "r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            if msg.get("reason") != "compiler-artifact":
                continue
            target = msg.get("target") or {}
            executable = msg.get("executable")
            if not executable:
                continue
            kinds = target.get("kind") or []
            kind = "lib" if "lib" in kinds else ("bin" if "bin" in kinds else ("test" if "test" in kinds else kinds[0] if kinds else "other"))
            package = package_name_from_manifest(msg.get("manifest_path", "")) or package_name_from_id(msg.get("package_id", ""))
            key = package if kind == "lib" else target.get("name")
            artifacts[(package, kind, key)] = executable
    return artifacts


def find_executable(artifacts, package, target_kind, target_name):
    key = package if target_kind == "lib" else target_name
    exe = artifacts.get((package, target_kind, key))
    if exe is None:
        raise SystemExit(f"missing built test executable for {package} {target_kind} {key}")
    return exe


def run_list(exe):
    proc = subprocess.run([exe, "--list"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=600)
    if proc.returncode != 0:
        raise SystemExit(f"{exe} --list failed rc={proc.returncode}: {proc.stderr[-400:]!r}")
    names = []
    for raw in proc.stdout.decode("utf-8", "replace").splitlines():
        line = raw.strip()
        if line.endswith(": test"):
            names.append(line[: -len(": test")].strip())
    return names


def script_files(source, glob_pattern):
    pattern = os.path.join(source, glob_pattern)
    files = sorted(os.path.relpath(p, source).replace(os.sep, "/") for p in glob.glob(pattern))
    if not files:
        raise SystemExit(f"no scripts match {glob_pattern}")
    return files


def xsht_list(source, xsht, files):
    proc = subprocess.run(
        [xsht, "test", "--list-json", *files],
        cwd=source,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=1800,
    )
    if proc.returncode != 0:
        raise SystemExit(f"xsht test --list-json failed rc={proc.returncode}: {proc.stderr[-800:]!r}")
    ids = json.loads(proc.stdout.decode("utf-8"))
    if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
        raise SystemExit("xsht --list-json did not return a JSON string array")
    return sorted(ids)


def write_manifest(out_dir, manifest):
    path = os.path.join(out_dir, manifest["case_id"] + ".json")
    blob = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8")
    with open(path, "wb") as handle:
        handle.write(blob)
    return path, sha256_bytes(blob)


def build_manifest(case, group, upstream, binaries, test_ids, excluded=None):
    doc = {
        "schema": SCHEMA,
        "case_id": case["case_id"],
        "group": group,
        "source": {
            "repo": cases.PIN["repo"],
            "commit": cases.PIN["commit"],
            "archive": cases.PIN["archive"],
            "archive_sha256": cases.PIN["archive_sha256"],
        },
        "toolchain": cases.TOOLCHAIN,
        "target": cases.TARGET,
        "profile": "verification",
        "upstream": upstream,
        "binaries": binaries,
        "test_ids": test_ids,
        "test_id_count": len(test_ids),
        "test_ids_sha256": canonical_ids_digest(test_ids),
        "timeout_sec": case["timeout_sec"],
    }
    if excluded:
        doc["excluded"] = excluded
    return doc


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True, help="XSH source tree at the pin")
    parser.add_argument("--artifacts", required=True, help="cargo test --no-run --message-format=json output")
    parser.add_argument("--xsht", required=True, help="xsht binary built from the same source")
    parser.add_argument("--out", required=True, help="manifests output directory")
    parser.add_argument("--only", default="", help="comma-separated case IDs or prefixes")
    args = parser.parse_args()

    artifacts = load_artifacts(args.artifacts)
    os.makedirs(args.out, exist_ok=True)
    only = [p.strip() for p in args.only.split(",") if p.strip()]
    index = []
    for case in cases.RUST_CASES + cases.CRATE_CASES:
        if only and not any(case["case_id"].startswith(p) for p in only):
            continue
        test_ids = []
        binaries = []
        for target_kind, target_name in case["targets"]:
            exe = find_executable(artifacts, case["package"], target_kind, target_name)
            key = cases.test_binary_key(target_kind, target_name, case["package"])
            names = run_list(exe)
            binaries.append({"key": key, "target": f"{target_kind}:{target_name or case['package']}"})
            for name in names:
                test_ids.append(f"{key}::{name}")
        raw_count = len(test_ids)
        test_ids = sorted(set(test_ids))
        if len(test_ids) != raw_count:
            raise SystemExit(f"{case['case_id']}: duplicate test IDs in built binaries")
        group = "rust" if case in cases.RUST_CASES else "crate"
        if group == "rust":
            upstream = {
                "command": "cargo test --locked --profile verification --target aarch64-apple-darwin -p xsh --test "
                + case["targets"][0][1],
                "binary_args": case["binary_args"].get(case["targets"][0][1], []),
            }
        else:
            upstream = {
                "command": f"cargo test --locked --profile verification --target aarch64-apple-darwin -p {case['package']} --lib --bins --tests",
                "binary_args": case["binary_args"],
            }
        excluded = None
        if case.get("excluded_harnesses"):
            excluded = [
                {"target": f"test:{name}", "reason": "needs OpenSSH server fixture or ssh-keygen; upstream offline run uses ssh_offline_harnesses"}
                for name in case["excluded_harnesses"]
            ]
        manifest = build_manifest(case, group, upstream, binaries, test_ids, excluded)
        path, digest = write_manifest(args.out, manifest)
        index.append(
            {
                "case_id": case["case_id"],
                "manifest": "qualification/xsh/manifests/" + os.path.basename(path),
                "sha256": digest,
                "test_id_count": len(test_ids),
                "test_ids_sha256": manifest["test_ids_sha256"],
            }
        )
        print(f"{case['case_id']}: {len(test_ids)} ids -> {path}")
    for case in cases.SCRIPT_CASES:
        if only and not any(case["case_id"].startswith(p) for p in only):
            continue
        files = script_files(args.source, case["glob"])
        test_ids = xsht_list(args.source, args.xsht, files)
        manifest = build_manifest(
            case,
            "scripts",
            {
                "command": f"xsht test <files matching {case['glob']}>",
                "cwd": "source root",
                "file_count": len(files),
                "files_glob": case["glob"],
            },
            [{"key": "script", "target": "scripts"}],
            test_ids,
        )
        manifest["upstream"]["file_list_sha256"] = hashlib.sha256(
            ("\n".join(files) + "\n").encode("utf-8")
        ).hexdigest()
        path, digest = write_manifest(args.out, manifest)
        index.append(
            {
                "case_id": case["case_id"],
                "manifest": "qualification/xsh/manifests/" + os.path.basename(path),
                "sha256": digest,
                "test_id_count": len(test_ids),
                "test_ids_sha256": manifest["test_ids_sha256"],
            }
        )
        print(f"{case['case_id']}: {len(test_ids)} ids from {len(files)} files -> {path}")
    index.sort(key=lambda row: row["case_id"])
    index_path = os.path.join(args.out, "index.tsv")
    with open(index_path, "w", encoding="utf-8") as handle:
        handle.write("case_id\tmanifest\tsha256\ttest_id_count\ttest_ids_sha256\n")
        for row in index:
            handle.write(
                "{}\t{}\t{}\t{}\t{}\n".format(
                    row["case_id"], row["manifest"], row["sha256"], row["test_id_count"], row["test_ids_sha256"]
                )
            )
    print(f"wrote {index_path}")


if __name__ == "__main__":
    main()
