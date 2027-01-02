#!/usr/bin/env python3
"""Release packaging for the qualification build, mirroring dev/release.xsh at c7b60060.

Upstream runs these steps as `cargo dev release package|core|validate|archive`; this
campaign's Linux cross-build has no host Linux xsh to run dev/main.xsh on the runner, so
this script reproduces the same packaging semantics from dev/release.xsh:

  package   package_binaries: dist/<product>-<tag>-<suffix> (0755) + .sha256 sidecar
  validate  validate_artifacts: per-product artifact/sidecar set equality for a triple
  core      package_core: deterministic core-<tag>.tar.xz (applets.json, xsht-config.ini)
  archive   package_archives: xsh-<tag>-<triple>.tar.xz (xsh, xshi->xsh, xsht) + SHA256SUMS

The archive writer matches archive.create: GNU tar headers, uid/gid 0, mtime 0, mode
& 0o7777, no leading "./" in member names; xz level 6.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import pathlib
import sys
import tarfile

TAG = "release-c7b6006068c183d49c1b57be0e878270c2543d17"
TRIPLE = "aarch64-apple-darwin"
SUFFIX = "aarch64-apple-darwin"
CORE_CONFIG = "module_path = ..\n  .\n"
PRODUCTS = ["xsh", "xsht", "xshi"]
PROGRAMS = ["xsh", "xsht"]


def sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def checksum_line(path: pathlib.Path) -> str:
    return f"{sha256_file(path)}  {path.name}\n"


def install_mode(src: pathlib.Path, dest: pathlib.Path, mode: int) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() or dest.is_symlink():
        dest.unlink()
    dest.write_bytes(src.read_bytes())
    os.chmod(dest, mode)


def macho_arm64_description(path: pathlib.Path) -> str:
    data = path.read_bytes()
    magic = data[:4]
    if magic != b"\xcf\xfa\xed\xfe":
        raise SystemExit(f"{path}: not a 64-bit little-endian Mach-O")
    import struct

    cputype = struct.unpack_from("<I", data, 4)[0]
    if cputype != 0x0100000C:
        raise SystemExit(f"{path}: not arm64 (cputype {cputype:#x})")
    return "Mach-O 64-bit arm64"


def verify_binary(path: pathlib.Path) -> None:
    if not path.is_file():
        raise SystemExit(f"missing artifact {path}")
    if not os.access(path, os.X_OK):
        raise SystemExit(f"artifact is not executable {path}")
    if path.stat().st_size < 1024:
        raise SystemExit(f"implausibly small artifact {path}")
    description = macho_arm64_description(path)
    if "Mach-O" not in description or "arm64" not in description:
        raise SystemExit(f"wrong executable format for {path}")


def verify_all(dist: pathlib.Path) -> None:
    for product in PRODUCTS:
        verify_binary(dist / product)


def cmd_package(root: pathlib.Path, dist: pathlib.Path, tag: str) -> None:
    target_dist = root / "target" / TRIPLE / "dist"
    verify_all(target_dist)
    dist.mkdir(parents=True, exist_ok=True)
    for product in PROGRAMS:
        source = target_dist / product
        artifact = dist / f"{product}-{tag}-{SUFFIX}"
        install_mode(source, artifact, 0o755)
        (dist / f"{artifact.name}.sha256").write_text(checksum_line(artifact))


def cmd_validate(dist: pathlib.Path, tag: str, triples: list[str]) -> None:
    expected = []
    for triple in triples:
        suffix = SUFFIX if triple == TRIPLE else None
        if suffix is None:
            raise SystemExit(f"validate: only {TRIPLE} is produced on this host")
        for product in PROGRAMS:
            artifact = dist / f"{product}-{tag}-{suffix}"
            expected.append(artifact.name)
            expected.append(artifact.name + ".sha256")
            if not artifact.exists():
                raise SystemExit(f"missing artifact {artifact}")
            os.chmod(artifact, 0o755)
            verify_binary(artifact)
            sidecar = dist / f"{artifact.name}.sha256"
            if not sidecar.exists():
                raise SystemExit(f"missing checksum {sidecar}")
            if sidecar.read_text() != checksum_line(artifact):
                raise SystemExit(f"invalid checksum {sidecar}")
    for entry in sorted(dist.iterdir()):
        if entry.is_file() and entry.name not in expected:
            raise SystemExit(f"unexpected artifact {entry}")


def core_sources(root: pathlib.Path) -> list[pathlib.Path]:
    core = root / "core"
    rows = []
    for path in core.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix != ".xsh":
            continue
        relative = path.relative_to(core)
        if relative.as_posix().startswith("tests/"):
            continue
        rows.append(relative)
    return sorted(rows, key=lambda p: p.as_posix().encode())


def core_install_path(relative: pathlib.Path) -> str:
    text = relative.as_posix()
    if text.startswith("lib/"):
        return f"core/{text}"
    base = text[:-4] if text.endswith(".xsh") else text
    return f"core/{base}"


def applets_and_manifest(root: pathlib.Path) -> str:
    sources = core_sources(root)
    applets = []
    libraries = []
    for relative in sources:
        text = relative.as_posix()
        if text.startswith("lib/"):
            libraries.append(text)
        elif "/" not in text:
            applets.append({"name": text[:-4], "source": f"core/{text}"})
    names = {a["name"] for a in applets}
    alias_file = root / "core" / "aliases.json"
    aliases = []
    if alias_file.exists():
        table = json.loads(alias_file.read_text())
        for entry in table["aliases"]:
            name = entry["name"]
            target = entry["target"]
            if target not in names:
                raise SystemExit(f"alias {name} targets missing applet {target}")
            if name in names:
                raise SystemExit(f"alias {name} collides with applet core/{name}.xsh")
            aliases.append({"name": name, "target": target})
    manifest = {
        "aliases": sorted(aliases, key=lambda a: a["name"]),
        "applets": sorted(applets, key=lambda a: a["name"]),
        "generated_by": "dev/release.xsh",
        "libraries": sorted(libraries),
    }
    return json.dumps(manifest, indent=2) + "\n"


def add_member(tar: tarfile.TarFile, name: str, mode: int, body: bytes | None, symlink: str | None = None) -> None:
    info = tarfile.TarInfo(name)
    info.uid = 0
    info.gid = 0
    info.uname = ""
    info.gname = ""
    info.mtime = 0
    info.mode = mode
    if symlink is not None:
        info.type = tarfile.SYMTYPE
        info.linkname = symlink
        info.size = 0
        tar.addfile(info)
    else:
        data = body or b""
        info.type = tarfile.REGTYPE
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))


def write_xz_tar(dest: pathlib.Path, members: list[tuple[str, int, bytes | None, str | None]]) -> None:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.GNU_FORMAT) as tar:
        for name, mode, body, symlink in members:
            add_member(tar, name, mode, body, symlink)
    import subprocess

    proc = subprocess.run(
        ["xz", "-6", "-c"],
        input=buf.getvalue(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if proc.returncode != 0:
        raise SystemExit(f"xz failed: {proc.stderr.decode()}")
    dest.write_bytes(proc.stdout)


def cmd_core(root: pathlib.Path, dist: pathlib.Path, tag: str) -> None:
    dist.mkdir(parents=True, exist_ok=True)
    core_archive = dist / f"core-{tag}.tar.xz"
    for entry in sorted(dist.iterdir()):
        if entry.is_file() and entry.suffix == ".xz" and entry != core_archive:
            raise SystemExit(f"unexpected compressed artifact {entry}")
    members = []
    for relative in core_sources(root):
        source = root / "core" / relative
        installed = core_install_path(relative)
        mode = 0o644 if relative.as_posix().startswith("lib/") else 0o755
        members.append((installed, mode, source.read_bytes(), None))
    members.append(("core/applets.json", 0o644, applets_and_manifest(root).encode(), None))
    members.append(("core/xsht-config.ini", 0o644, CORE_CONFIG.encode(), None))
    write_xz_tar(core_archive, members)
    if core_archive.stat().st_size == 0:
        raise SystemExit("core archive is empty")
    (dist / f"core-{tag}.sha256").write_text(checksum_line(core_archive))


def cmd_archive(root: pathlib.Path, dist: pathlib.Path, tag: str, triples: list[str]) -> None:
    entries = sorted(PRODUCTS)
    linked = [p for p in PRODUCTS if p not in PROGRAMS]
    listing = ""
    for triple in sorted(triples):
        if triple != TRIPLE:
            raise SystemExit(f"archive: only {TRIPLE} is produced on this host")
        archive_path = dist / f"xsh-{tag}-{triple}.tar.xz"
        members = []
        for product in sorted(PRODUCTS):
            if product in PROGRAMS:
                artifact = dist / f"{product}-{tag}-{SUFFIX}"
                if not artifact.exists():
                    raise SystemExit(f"archive: missing {artifact}")
                members.append((product, 0o755, artifact.read_bytes(), None))
            elif product in linked:
                members.append((product, 0o777, None, "xsh"))
        members.sort(key=lambda item: item[0].encode())
        if [m[0] for m in members] != entries:
            raise SystemExit("archive: unexpected member order")
        write_xz_tar(archive_path, members)
        listing += checksum_line(archive_path)
    (dist / "SHA256SUMS").write_text(listing)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["package", "validate", "core", "archive"])
    parser.add_argument("--root", type=pathlib.Path, required=True)
    parser.add_argument("--tag", default=TAG)
    parser.add_argument("--targets", default=TRIPLE)
    args = parser.parse_args()
    root = args.root
    dist = root / "dist"
    triples = [t for t in args.targets.split(",") if t]
    if args.action == "package":
        cmd_package(root, dist, args.tag)
    elif args.action == "validate":
        cmd_validate(dist, args.tag, triples)
    elif args.action == "core":
        cmd_core(root, dist, args.tag)
    else:
        cmd_archive(root, dist, args.tag, triples)
    print(f"{args.action}: ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
