#!/usr/bin/env python3
"""Run one F4-04 XSH release-pipeline case on the oracle (Mac) or candidate (Linux).

Usage:
  python3 qualification/release/run-case.py --case CASE --target oracle|candidate \
      --out OUT.json [--work-dir DIR] [--artifact PATH] [--launcher PATH] \
      [--runtime-root PATH] [--timeout SEC]

Cases:
  xsh.release.pipeline.v1
    candidate: strict-closure build of the pinned source (build-release.sh with
      toolchain/relink/strictcc), closure audit (payload-from-dist.py), release
      packaging (package-release.py package|validate|core|archive) and artifact
      verification (verify-artifacts.py). Status pass_release | incorrect |
      reference_failure.
    oracle: asserts the pinned upstream release policy invariants parsed from the
      pinned source archive (no rebuild); deterministic.
  xsh.release.native_hardware.v1
    oracle (Mac only): executes --artifact (the exact Linux-produced release
      artifact) and records artifact_sha256/size and workload/--startup/xshi
      outputs. With --receipt PATH also writes the oracle receipt JSON.
    candidate: rebuilds (or reuses the cached work dir), requires the built xsh
      sha256 to equal the oracle receipt artifact_sha256 and the stdout hashes to
      equal the oracle receipt; otherwise incorrect (no fallback).
  xsh.release.parity.v1
    candidate: runs the strict-closure artifact in the Darling guest through the
      launcher (workload, --startup, xshi smoke) and compares stdout hashes against
      the build.xsh_release.v1 oracle receipt and the native_hardware receipt.
    oracle: compares the build.xsh_release.v1 oracle receipt with the pinned
      policy/allowlist invariants (no rebuild).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tarfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
RELEASE = ROOT / "qualification" / "release"
RELINK = ROOT / "toolchain" / "relink"
PIN_SHA = "c7b6006068c183d49c1b57be0e878270c2543d17"
TAG = f"release-{PIN_SHA}"
TRIPLE = "aarch64-apple-darwin"
ARCHIVE = ROOT / "campaign" / "cases" / "fixtures" / "buildxsh" / "xsh-src.tar.gz"
ARCHIVE_SHA = "43a97c37c7e0c49b2642a789bdf7c8f6d4c87e14df5ad869688a38279cc40fca"
WORKLOAD = ROOT / "campaign" / "cases" / "fixtures" / "buildxsh" / "workload.xsh"
WORKLOAD_SHA = "6c033257a7997f9b8ba8da4ec1f87cf00b9728d06db0e3b0ee27619585c91a90"
ORACLE_DIR = ROOT / "campaign" / "cases" / "oracle"
F3_RECEIPT = ORACLE_DIR / "build.xsh_release.v1.json"
NATIVE_RECEIPT = ORACLE_DIR / "xsh.release.native_hardware.v1.release-receipt.json"
ARTIFACT_DIR = ROOT / "campaign" / "cases" / "fixtures" / "release"
F3_WORKLOAD_STDOUT_SHA = "6a39b667df3b57d6678e34a16922c4d48e419f88bbcb06e1b0c2470411fae82b"
EXPECTED_ALLOWLIST = {"Security": 14, "CoreFoundation": 23, "Hypervisor": 21, "libiconv": 0}


def sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def run(cmd, cwd=None, env=None, timeout=None) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
    )


def build_env() -> dict:
    env = dict(os.environ)
    if "RUSTUP_HOME" not in env and pathlib.Path("/opt/rustup").is_dir():
        env["RUSTUP_HOME"] = "/opt/rustup"
    if "CARGO_HOME" not in env and pathlib.Path("/opt/cargo").is_dir():
        env["CARGO_HOME"] = "/opt/cargo"
    if pathlib.Path("/opt/cargo/bin").is_dir() and "/opt/cargo/bin" not in env.get("PATH", ""):
        env["PATH"] = "/opt/cargo/bin:" + env.get("PATH", "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin")
    return env


def prepare_work(work: pathlib.Path) -> tuple[pathlib.Path, pathlib.Path]:
    work.mkdir(parents=True, exist_ok=True)
    src = work / "src"
    relink = work / "relink"
    if not (src / "Cargo.toml").exists():
        if src.exists():
            shutil.rmtree(src)
        src.mkdir(parents=True)
        with tarfile.open(ARCHIVE, "r:gz") as tar:
            tar.extractall(src)
    if not (relink / "strictcc").exists():
        if relink.exists():
            shutil.rmtree(relink)
        shutil.copytree(RELINK, relink)
    return src, relink


def pinned_source_cargo(archive: pathlib.Path) -> dict:
    with tarfile.open(archive, "r:gz") as tar:
        cargo = tar.extractfile("Cargo.toml").read().decode()
        dist = tar.extractfile("dev/dist.xsh").read().decode()
        targets = tar.extractfile("dev/targets.xsh").read().decode()
        release_yml = tar.extractfile(".github/workflows/release.yml").read().decode()
        darwin_yml = tar.extractfile(".github/workflows/release-darwin.yml").read().decode()
        context = tar.extractfile("dev/context.xsh").read().decode()
    return {"cargo": cargo, "dist": dist, "targets": targets, "release": release_yml, "release_darwin": darwin_yml, "context": context}


def check_policy_invariants() -> dict:
    errors = []
    if sha256_file(ARCHIVE) != ARCHIVE_SHA:
        errors.append("pinned archive sha256 mismatch")
    if sha256_file(WORKLOAD) != WORKLOAD_SHA:
        errors.append("workload.xsh sha256 mismatch")
    source = pinned_source_cargo(ARCHIVE)
    cargo = source["cargo"]
    targets = source["targets"]
    dist = source["dist"]
    yml = source["release"]
    darwin = source["release_darwin"]
    context = source["context"]
    profile = cargo.split("[profile.dist]", 1)[1].split("[", 1)[0] if "[profile.dist]" in cargo else ""
    checks = {
        "profile_dist_inherits_release": 'inherits = "release"' in profile,
        "profile_dist_lto_fat": 'lto = "fat"' in profile,
        "profile_dist_codegen_units_1": "codegen-units = 1" in profile,
        "profile_dist_strip_true": "strip = true" in profile,
        "profile_release_lto_thin": 'lto = "thin"' in cargo.split("[profile.release]", 1)[1].split("[", 1)[0],
        "build_std_optimize_for_size": '-Z build-std=std -Z build-std-features=optimize_for_size' in targets,
        "distribution_features": 'export const distribution_features = "xsh/net xsh/ssh xsh/tools xsh/allocator-bun"' in targets,
        "distribution_test_features": 'export const distribution_test_features = "xsht/native-tests,xsht/allocator-bun"' in targets,
        "products": 'export const products = ["xsh", "xsht", "xshi"]' in targets,
        "programs": 'export const programs = ["xsh", "xsht"]' in targets,
        "release_triples": 'export const release_triples = ["aarch64-apple-darwin", "aarch64-unknown-linux-musl", "x86_64-unknown-linux-musl"]' in targets,
        "deployment_target_default": 'env.get_or("DARWIN_DEPLOYMENT_TARGET", "27.0")' in context,
        "darwin_rustflags_location_detail": '-Zlocation-detail=none' in targets and '-Zunstable-options' in targets and '-Cpanic=immediate-abort' in targets,
        "darwin_target_cpu_apple_m1": '"target-cpu=apple-m1"' in targets,
        "darwin_cflags_apple_m1": '"-mcpu=apple-m1"' in targets,
        "release_workflow_dist_command": "cargo dev dist --target aarch64-apple-darwin --docker never --ci" in darwin,
        "release_workflow_smoke_package": "cargo dev release smoke --target aarch64-apple-darwin" in darwin and "cargo dev release package --target aarch64-apple-darwin" in darwin,
        "release_workflow_tag": "RELEASE_TAG: release-${{ github.event.workflow_run.head_sha || github.sha }}" in yml,
        "release_darwin_workflow_tag": "RELEASE_TAG: release-${{ inputs.sha }}" in darwin,
        "release_darwin_workflow_add_darwin": "cargo dev release add-darwin" in darwin,
        "archive_create_xz_level_6": "XzWriter::new(sink, XzOptions::with_preset(level as u32))" not in dist,  # level lives in xsh-codec
        "dist_verify_all_before_helper": "verify.verify_all(ctx, targets.native_execution(ctx.target, ctx.host_os, ctx.host_arch))" in dist,
    }
    # xsh-codec compression: DEFAULT_LEVEL = 6 and xz preset; check from the archive.
    with tarfile.open(ARCHIVE, "r:gz") as tar:
        if "crates/xsh-codec/src/compression.rs" in tar.getnames():
            compression = tar.extractfile("crates/xsh-codec/src/compression.rs").read().decode()
            checks["xz_default_level_6"] = "DEFAULT_LEVEL: i64 = 6" in compression and "XzOptions::with_preset(level as u32)" in compression
    allowlists = {}
    for name, expected in EXPECTED_ALLOWLIST.items():
        path = RELINK / "symbols" / f"{name}.txt"
        symbols = [l.strip() for l in path.read_text().splitlines() if l.strip() and not l.startswith("#")]
        allowlists[name] = {
            "count": len(symbols),
            "sha256": sha256_file(path),
            "matches": len(symbols) == expected,
        }
        if len(symbols) != expected:
            errors.append(f"allowlist {name}: {len(symbols)} symbols, expected {expected}")
    for key, ok in checks.items():
        if not ok:
            errors.append(f"policy invariant failed: {key}")
    gen = run([sys.executable, str(RELINK / "gen-stubs.py"), "--check"])
    if gen.returncode != 0:
        errors.append("generated stubs differ from symbols: " + gen.stderr.decode()[-200:])
    return {"errors": errors, "checks": checks, "allowlists": allowlists, "tag": TAG, "triple": TRIPLE}


def artifact_fields(dist: pathlib.Path) -> dict:
    files = [
        ("xsh", dist / f"xsh-{TAG}-{TRIPLE}"),
        ("xsht", dist / f"xsht-{TAG}-{TRIPLE}"),
        ("platform_archive", dist / f"xsh-{TAG}-{TRIPLE}.tar.xz"),
        ("core_archive", dist / f"core-{TAG}.tar.xz"),
        ("SHA256SUMS", dist / "SHA256SUMS"),
    ]
    out = {}
    for key, path in files:
        if path.is_file():
            out[key] = {"sha256": sha256_file(path), "size": path.stat().st_size, "name": path.name}
        else:
            out[key] = None
    return out


def build_and_audit(work: pathlib.Path, skip_build_if_present: bool) -> tuple[dict, str | None, pathlib.Path]:
    src, relink = prepare_work(work)
    env = build_env()
    target_dist = src / "target" / TRIPLE / "dist"
    built = target_dist / "xsh"
    log = work / "build.log"
    errors = []
    if not (skip_build_if_present and built.is_file()):
        start = time.monotonic()
        proc = run(["sh", str(RELEASE / "build-release.sh"), str(src), str(relink)], env=env)
        log.write_bytes(proc.stdout + proc.stderr)
        build_seconds = round(time.monotonic() - start, 1)
        if proc.returncode != 0:
            return ({"build_ok": False, "build_seconds": build_seconds}, f"strict dist build failed rc={proc.returncode}: {proc.stderr.decode()[-400:]}", src / "dist")
    else:
        build_seconds = None
    # strict closure audit
    closure = {}
    for product in ("xsh", "xsht"):
        report = work / f"closure-{product}.json"
        proc = run([
            sys.executable,
            str(RELINK / "check-closure.py"),
            str(target_dist / product),
            "--symbols-dir",
            str(RELINK / "symbols"),
            "--json",
            str(report),
        ])
        if proc.returncode != 0:
            errors.append(f"strict closure audit failed for {product}: {proc.stderr.decode()[-300:].strip()}")
            closure[product] = {"ok": False}
            continue
        data = json.loads(report.read_text())
        groups = {g["library"]: len(g["symbols"]) for g in data["import_groups"]}
        closure[product] = {
            "ok": True,
            "total_imports": data["total_imports"],
            "dynamic_lookup_ordinal_imports": len(data["dynamic_lookup_imports"]),
            "dylibs": data["dylibs"],
            "import_groups": groups,
        }
        if data["dynamic_lookup_imports"]:
            errors.append(f"{product}: {len(data['dynamic_lookup_imports'])} dynamic-lookup imports")
    dist = src / "dist"
    if not errors:
        for action, extra in (("package", []), ("validate", ["--targets", TRIPLE]), ("core", []), ("archive", ["--targets", TRIPLE])):
            proc = run([sys.executable, str(RELEASE / "package-release.py"), action, "--root", str(src), "--tag", TAG] + extra)
            if proc.returncode != 0:
                errors.append(f"package-release {action} failed: {proc.stderr.decode()[-300:].strip()}")
                break
    if not errors:
        proc = run([
            sys.executable,
            str(RELEASE / "verify-artifacts.py"),
            str(dist),
            "--tag",
            TAG,
            "--core-root",
            str(src),
        ])
        if proc.returncode != 0:
            errors.append("verify-artifacts failed: " + proc.stderr.decode()[-300:].strip())
    result = {
        "build_ok": not errors,
        "build_seconds": build_seconds,
        "closure": closure,
        "artifacts": artifact_fields(dist) if not errors else {},
    }
    return result, ("; ".join(errors) if errors else None), dist


def native_run(binary: pathlib.Path, workload: pathlib.Path, work: pathlib.Path, timeout: float) -> dict:
    """Execute the artifact natively (Mac oracle), mirroring run-native.sh steps."""
    work.mkdir(parents=True, exist_ok=True)
    case = work / "native-case"
    if case.exists():
        shutil.rmtree(case)
    case.mkdir(parents=True)
    xsh = case / "xsh"
    shutil.copyfile(binary, xsh)
    os.chmod(xsh, 0o755)
    shutil.copyfile(workload, case / "workload.xsh")
    version = run([str(xsh), "--version"], cwd=case, timeout=timeout)
    workload_proc = run([str(xsh), "./workload.xsh"], cwd=case, timeout=timeout)
    startup = run([str(xsh), "--startup"], cwd=case, timeout=timeout)
    xshi = case / "xshi"
    os.symlink("xsh", xshi)
    smoke = run([str(xshi), "--no-config", "-c", "echo ok"], cwd=case, timeout=timeout)
    return {
        "artifact_sha256": sha256_file(xsh),
        "artifact_size": xsh.stat().st_size,
        "version": {"exit_code": version.returncode, "stdout": version.stdout.decode("utf-8", "replace"), "stderr_sha256": sha256_bytes(version.stderr)},
        "workload": {
            "argv": ["./xsh", "./workload.xsh"],
            "exit_code": workload_proc.returncode,
            "stdout_sha256": sha256_bytes(workload_proc.stdout),
            "stderr_sha256": sha256_bytes(workload_proc.stderr),
            "stdout": workload_proc.stdout.decode("utf-8", "replace"),
            "stderr": workload_proc.stderr.decode("utf-8", "replace"),
        },
        "startup": {
            "argv": ["./xsh", "--startup"],
            "exit_code": startup.returncode,
            "stdout_sha256": sha256_bytes(startup.stdout),
            "stderr_sha256": sha256_bytes(startup.stderr),
        },
        "xshi_smoke": {
            "argv": ["./xshi", "--no-config", "-c", "echo ok"],
            "exit_code": smoke.returncode,
            "stdout_sha256": sha256_bytes(smoke.stdout),
            "stderr_sha256": sha256_bytes(smoke.stderr),
            "stdout": smoke.stdout.decode("utf-8", "replace"),
            "stderr": smoke.stderr.decode("utf-8", "replace"),
        },
    }


def guest_run(binary: pathlib.Path, workload: pathlib.Path, launcher: pathlib.Path, runtime_root: str, work: pathlib.Path, timeout: float) -> dict:
    case = work / "g"
    if case.exists():
        shutil.rmtree(case)
    case.mkdir(parents=True)
    xsh = case / "xsh"
    shutil.copyfile(binary, xsh)
    os.chmod(xsh, 0o755)
    shutil.copyfile(workload, case / "workload.xsh")
    # the launcher refuses symlink fixtures, so the xshi smoke uses a copy with argv[0]=xshi
    xshi = case / "xshi"
    shutil.copyfile(binary, xshi)
    os.chmod(xshi, 0o755)
    base = [str(launcher), "run", "--timeout", str(int(timeout)), "--runtime-root", runtime_root, "--"]
    workload_proc = run(base + ["./xsh", "./workload.xsh"], cwd=case, timeout=timeout + 30)
    startup = run(base + ["./xsh", "--startup"], cwd=case, timeout=timeout + 30)
    smoke = run(base + ["./xshi", "--no-config", "-c", "echo ok"], cwd=case, timeout=timeout + 30)
    return {
        "workload": {
            "argv": ["./xsh", "./workload.xsh"],
            "exit_code": workload_proc.returncode,
            "stdout_sha256": sha256_bytes(workload_proc.stdout),
            "stderr_sha256": sha256_bytes(workload_proc.stderr),
            "stdout": workload_proc.stdout.decode("utf-8", "replace"),
            "stderr": workload_proc.stderr.decode("utf-8", "replace")[-400:],
        },
        "startup": {
            "argv": ["./xsh", "--startup"],
            "exit_code": startup.returncode,
            "stdout_sha256": sha256_bytes(startup.stdout),
            "stderr_sha256": sha256_bytes(startup.stderr),
            "stderr": startup.stderr.decode("utf-8", "replace")[-400:],
        },
        "xshi_smoke": {
            "argv": ["./xshi", "--no-config", "-c", "echo ok"],
            "exit_code": smoke.returncode,
            "stdout_sha256": sha256_bytes(smoke.stdout),
            "stderr_sha256": sha256_bytes(smoke.stderr),
            "stdout": smoke.stdout.decode("utf-8", "replace"),
            "stderr": smoke.stderr.decode("utf-8", "replace")[-400:],
        },
    }


def entry(case_id: str, target: str, status: str, **fields) -> dict:
    return {"case_id": case_id, "kind": "release_suite", "runner": "release_suite", "target": target, "status": status, **fields}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", required=True, choices=["xsh.release.pipeline.v1", "xsh.release.native_hardware.v1", "xsh.release.parity.v1"])
    parser.add_argument("--target", required=True, choices=["oracle", "candidate"])
    parser.add_argument("--out", required=True, type=pathlib.Path)
    parser.add_argument("--work-dir", type=pathlib.Path, default=ROOT / ".work" / "tmp" / "release-build")
    parser.add_argument("--artifact", type=pathlib.Path, default=None)
    parser.add_argument("--receipt", type=pathlib.Path, default=None)
    parser.add_argument("--launcher", type=pathlib.Path, default=ROOT / "launcher" / "macos27")
    parser.add_argument("--runtime-root", default=os.environ.get("MACOS27_RUNTIME_ROOT", "/opt/darling"))
    parser.add_argument("--timeout", type=float, default=90.0)
    args = parser.parse_args()
    args.work_dir = args.work_dir.expanduser().resolve()
    args.launcher = args.launcher.expanduser().resolve()
    if args.artifact is not None:
        args.artifact = args.artifact.expanduser().resolve()
    case_id = args.case
    target = args.target
    host = os.uname().sysname

    if case_id == "xsh.release.pipeline.v1":
        if target == "oracle":
            if host != "Darwin":
                result = entry(case_id, target, "reference_failure", error="oracle must run on the macOS oracle host")
            else:
                inv = check_policy_invariants()
                status = "pass_release" if not inv["errors"] else "reference_failure"
                result = entry(case_id, target, status, policy=inv, error="; ".join(inv["errors"]) or None)
        else:
            impl = build_and_audit(args.work_dir, skip_build_if_present=True)
            build, error, _ = impl
            status = "pass_release" if error is None else "incorrect"
            result = entry(case_id, target, status, build=build, error=error)
    elif case_id == "xsh.release.native_hardware.v1":
        if target == "oracle":
            if host != "Darwin":
                result = entry(case_id, target, "reference_failure", error="oracle must run on the macOS oracle host")
            elif args.artifact is None:
                result = entry(case_id, target, "reference_failure", error="--artifact is required for the native hardware oracle run")
            else:
                run_result = native_run(args.artifact, WORKLOAD, args.work_dir, args.timeout)
                inv = check_policy_invariants()
                ok = run_result["workload"]["exit_code"] == 0 and run_result["workload"]["stdout_sha256"] == F3_WORKLOAD_STDOUT_SHA and run_result["xshi_smoke"]["stdout"] == "ok\n" and not inv["errors"]
                status = "pass_release" if ok else "reference_failure"
                receipt = {
                    "schema": "action-macos-27.release-receipt.v1",
                    "case_id": case_id,
                    "kind": "release_native",
                    "oracle_epoch": json.loads((ROOT / "probes" / "oracle" / "identity.json").read_text())["oracle_epoch"],
                    "oracle_identity_sha256": sha256_file(ROOT / "probes" / "oracle" / "identity.json"),
                    "source_sha": PIN_SHA,
                    "workload_sha256": WORKLOAD_SHA,
                    **run_result,
                }
                if args.receipt:
                    args.receipt.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
                result = entry(case_id, target, status, artifact_sha256=run_result["artifact_sha256"], artifact_size=run_result["artifact_size"], native=run_result, error=None if ok else "native run output differs from frozen workload oracle")
        else:
            artifact = pathlib.Path(args.artifact) if args.artifact else (ARTIFACT_DIR / f"xsh-{TAG}-{TRIPLE}")
            receipt_path = NATIVE_RECEIPT if NATIVE_RECEIPT.exists() else args.receipt
            error = None
            closure = None
            artifact_sha = None
            artifact_size = None
            receipt_sha = None
            if receipt_path is None or not pathlib.Path(receipt_path).exists():
                error = f"missing native hardware oracle receipt {NATIVE_RECEIPT}"
            elif not artifact.is_file():
                error = f"missing qualified release artifact {artifact}"
            else:
                receipt_sha = sha256_file(pathlib.Path(receipt_path))
                receipt = json.loads(pathlib.Path(receipt_path).read_text())
                artifact_sha = sha256_file(artifact)
                artifact_size = artifact.stat().st_size
                if artifact_sha != receipt.get("artifact_sha256"):
                    error = f"artifact sha256 {artifact_sha} differs from native receipt {receipt.get('artifact_sha256')}"
                elif artifact_size != receipt.get("artifact_size"):
                    error = f"artifact size {artifact_size} differs from native receipt {receipt.get('artifact_size')}"
                elif receipt.get("workload", {}).get("stdout_sha256") != F3_WORKLOAD_STDOUT_SHA:
                    error = "native receipt workload stdout hash differs from frozen oracle"
                else:
                    args.work_dir.mkdir(parents=True, exist_ok=True)
                    report = args.work_dir / "closure-artifact.json"
                    proc = run([sys.executable, str(RELINK / "check-closure.py"), str(artifact), "--symbols-dir", str(RELINK / "symbols"), "--json", str(report)])
                    if proc.returncode != 0:
                        error = "artifact strict closure audit failed: " + proc.stderr.decode()[-300:].strip()
                    else:
                        data = json.loads(report.read_text())
                        closure = {
                            "ok": True,
                            "total_imports": data["total_imports"],
                            "dynamic_lookup_ordinal_imports": len(data["dynamic_lookup_imports"]),
                            "dylibs": data["dylibs"],
                            "import_groups": {g["library"]: len(g["symbols"]) for g in data["import_groups"]},
                        }
                        if data["dynamic_lookup_imports"]:
                            error = f"artifact has {len(data['dynamic_lookup_imports'])} dynamic-lookup imports"
            status = "pass_release" if error is None else "incorrect"
            result = entry(case_id, target, status, artifact_sha256=artifact_sha, artifact_size=artifact_size, artifact_name=artifact.name, closure=closure, receipt_sha256=receipt_sha, error=error)
    else:  # xsh.release.parity.v1
        if target == "oracle":
            if host != "Darwin":
                result = entry(case_id, target, "reference_failure", error="oracle must run on the macOS oracle host")
            else:
                inv = check_policy_invariants()
                f3 = json.loads(F3_RECEIPT.read_text())
                fixture = ARTIFACT_DIR / f"xsh-{TAG}-{TRIPLE}"
                fixture_sha = sha256_file(fixture) if fixture.is_file() else None
                errors = list(inv["errors"]) + ([] if fixture_sha else [f"missing qualified release artifact {fixture}"])
                ok = f3.get("stdout_sha256") == F3_WORKLOAD_STDOUT_SHA and f3.get("exit_code") == 0 and not errors
                result = entry(case_id, target, "pass_release" if ok else "reference_failure", reference_stdout_sha256=f3.get("stdout_sha256"), artifact_sha256=fixture_sha, policy=inv, error="; ".join(errors) or None)
        else:
            artifact = pathlib.Path(args.artifact) if args.artifact else (ARTIFACT_DIR / f"xsh-{TAG}-{TRIPLE}")
            error = None
            guest = None
            checks = {}
            artifact_sha = None
            if not artifact.is_file():
                error = f"missing qualified release artifact {artifact}"
            elif not NATIVE_RECEIPT.exists():
                error = f"missing native hardware oracle receipt {NATIVE_RECEIPT}"
            else:
                native = json.loads(NATIVE_RECEIPT.read_text())
                artifact_sha = sha256_file(artifact)
                if artifact_sha != native.get("artifact_sha256"):
                    error = f"artifact sha256 {artifact_sha} differs from native receipt {native.get('artifact_sha256')}"
                else:
                    guest = guest_run(artifact, WORKLOAD, args.launcher, args.runtime_root, args.work_dir, args.timeout)
                    checks = {
                        "workload_exit_0": guest["workload"]["exit_code"] == 0,
                        "workload_stdout_oracle": guest["workload"]["stdout_sha256"] == F3_WORKLOAD_STDOUT_SHA,
                        "startup_exit_0": guest["startup"]["exit_code"] == 0,
                        "xshi_smoke_ok": guest["xshi_smoke"]["exit_code"] == 0 and guest["xshi_smoke"]["stdout"] == "ok\n",
                        "workload_matches_native": guest["workload"]["stdout_sha256"] == native.get("workload", {}).get("stdout_sha256"),
                        "startup_matches_native": guest["startup"]["stdout_sha256"] == native.get("startup", {}).get("stdout_sha256"),
                        "xshi_matches_native": guest["xshi_smoke"]["stdout_sha256"] == native.get("xshi_smoke", {}).get("stdout_sha256"),
                    }
                    failed = [k for k, v in checks.items() if not v]
                    if failed:
                        error = "guest parity failed: " + ", ".join(failed)
            status = "pass_release" if error is None else "incorrect"
            result = entry(case_id, target, status, artifact_sha256=artifact_sha, checks=checks, guest=guest, error=error)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"case_id": case_id, "target": target, "status": result["status"], "error": result.get("error")}, sort_keys=True))
    return 0 if result["status"] == "pass_release" else 1


if __name__ == "__main__":
    raise SystemExit(main())
