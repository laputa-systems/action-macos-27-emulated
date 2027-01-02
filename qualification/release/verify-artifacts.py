#!/usr/bin/env python3
"""Verify the aarch64-apple-darwin XSH release artifact set.

Checks the per-program binaries and SHA-256 sidecars, the deterministic platform
archive (xsh, xshi -> xsh, xsht with uid/gid 0 and mtime 0), SHA256SUMS, and the
core script archive with its generated applet manifest.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import lzma
import pathlib
import sys
import tarfile

TAG = "release-c7b6006068c183d49c1b57be0e878270c2543d17"
TRIPLE = "aarch64-apple-darwin"
SUFFIX = "aarch64-apple-darwin"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: pathlib.Path) -> str:
    return sha256_bytes(path.read_bytes())


def check_sidecar(artifact: pathlib.Path, sidecar: pathlib.Path | None = None) -> None:
    if sidecar is None:
        sidecar = artifact.with_name(artifact.name + ".sha256")
    if not sidecar.exists():
        raise SystemExit(f"missing sidecar {sidecar}")
    expected = f"{sha256_file(artifact)}  {artifact.name}\n"
    actual = sidecar.read_text()
    if actual != expected:
        raise SystemExit(f"{sidecar}: expected {expected!r}, got {actual!r}")


def check_archive(archive: pathlib.Path, binaries: dict[str, pathlib.Path]) -> list[str]:
    with tarfile.open(archive, "r:xz") as tar:
        members = tar.getmembers()
        names = [m.name for m in members]
        for member in members:
            if member.uid != 0 or member.gid != 0 or member.mtime != 0:
                raise SystemExit(
                    f"{archive}: {member.name}: uid/gid/mtime not zero: "
                    f"{member.uid}/{member.gid}/{member.mtime}"
                )
            if member.name in ("xsh", "xsht"):
                if not member.isfile():
                    raise SystemExit(f"{archive}: {member.name} is not a regular file")
                if member.mode != 0o755:
                    raise SystemExit(f"{archive}: {member.name} mode {oct(member.mode)}")
                body = tar.extractfile(member).read()
                if body != binaries[member.name].read_bytes():
                    raise SystemExit(f"{archive}: {member.name} differs from dist artifact")
            elif member.name == "xshi":
                if not member.issym():
                    raise SystemExit(f"{archive}: xshi is not a symlink")
                if member.linkname != "xsh":
                    raise SystemExit(f"{archive}: xshi points to {member.linkname}")
            else:
                raise SystemExit(f"{archive}: unexpected member {member.name}")
        return names


def check_core(archive: pathlib.Path, core_root: pathlib.Path) -> list[str]:
    with tarfile.open(archive, "r:xz") as tar:
        members = tar.getmembers()
        for member in members:
            if member.uid != 0 or member.gid != 0 or member.mtime != 0:
                raise SystemExit(
                    f"{archive}: {member.name}: uid/gid/mtime not zero"
                )
            if member.isfile() and member.mode not in (0o755, 0o644, 0o777):
                raise SystemExit(f"{archive}: {member.name} mode {oct(member.mode)}")
        names = [m.name for m in members]
        for required in ("core/applets.json", "core/xsht-config.ini"):
            if required not in names:
                raise SystemExit(f"{archive}: missing {required}")
        manifest_body = tar.extractfile("core/applets.json").read()
        manifest = json.loads(manifest_body)
        config = tar.extractfile("core/xsht-config.ini").read().decode()
        if config != "module_path = ..\n  .\n":
            raise SystemExit(f"{archive}: unexpected xsht-config.ini {config!r}")
        if manifest.get("generated_by") != "dev/release.xsh":
            raise SystemExit(f"{archive}: unexpected applets.json generator")
        for applet in manifest["applets"]:
            installed = "core/" + applet["name"]
            if installed not in names:
                raise SystemExit(f"{archive}: manifest applet {applet['source']} installed as {installed} missing")
            if not applet["source"] == installed + ".xsh":
                raise SystemExit(f"{archive}: applet {applet['source']} does not match installed {installed}")
        for library in manifest["libraries"]:
            if "core/" + library not in names:
                raise SystemExit(f"{archive}: manifest library {library} missing")
        return names


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("dist", type=pathlib.Path)
    parser.add_argument("--tag", default=TAG)
    parser.add_argument("--core-root", type=pathlib.Path, default=None)
    args = parser.parse_args()

    dist = args.dist
    tag = args.tag
    programs = ["xsh", "xsht"]
    expected = []
    binaries = {}
    for program in programs:
        artifact = dist / f"{program}-{tag}-{SUFFIX}"
        expected.append(artifact.name)
        expected.append(artifact.name + ".sha256")
        binaries[program] = artifact
        if not artifact.exists():
            raise SystemExit(f"missing artifact {artifact}")
        if not (artifact.stat().st_mode & 0o111):
            raise SystemExit(f"artifact not executable: {artifact}")
        check_sidecar(artifact)
    core_archive = dist / f"core-{tag}.tar.xz"
    core_sidecar = dist / f"core-{tag}.sha256"
    platform_archive = dist / f"xsh-{tag}-{TRIPLE}.tar.xz"
    expected += [core_archive.name, core_sidecar.name, platform_archive.name, "SHA256SUMS"]
    check_sidecar(core_archive, core_sidecar)
    platform_names = check_archive(platform_archive, binaries)
    core_names = check_core(core_archive, args.core_root) if args.core_root else []
    sums = (dist / "SHA256SUMS").read_text()
    expected_sums = f"{sha256_file(platform_archive)}  {platform_archive.name}\n"
    if sums != expected_sums:
        raise SystemExit(f"SHA256SUMS mismatch: {sums!r} != {expected_sums!r}")
    present = sorted(entry.name for entry in dist.iterdir() if entry.is_file())
    if present != sorted(expected):
        raise SystemExit(f"unexpected artifact set: {present} != {sorted(expected)}")
    print(f"artifact set ok: {len(expected)} files")
    for name in sorted(expected):
        path = dist / name
        print(f"  {sha256_file(path)}  {path.stat().st_size:>10}  {name}")
    print(f"platform archive members: {platform_names}")
    if core_names:
        print(f"core archive members: {len(core_names)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
