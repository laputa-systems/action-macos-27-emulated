#!/usr/bin/env python3
"""Qualify one fleet CLI consumer on the emulated macOS runtime.

Reads qualification/workflow/consumers.tsv, cross-builds the pinned consumer's
test executables for aarch64-apple-darwin with the pinned Zig/Rust toolchain,
imports the source tree and executables at the same /tmp path inside the
Darling prefix, and runs every test executable through `macos27 run`.

The result is a JSON document with per-test IDs, counts, commands and digests,
plus the raw stdout/stderr logs of every guest run.
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
MANIFEST = HERE / "consumers.tsv"
SCHEMA = "action-macos-27.workflow-qualification.v1"
TARGET = "aarch64-apple-darwin"
BASE_TMP = Path("/tmp/wq")
GUEST_HOST_ROOT = "/Volumes/SystemRoot"
DEFAULT_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
DEFAULT_GUEST_TIMEOUT = 900
LIBTEST_LINE = re.compile(r"^test (.+?) \.\.\. (ok|FAILED|ignored)(?:, .*)?$")
SUMMARY_LINE = re.compile(
    r"^test result: (ok|FAILED)\. (\d+) passed; (\d+) failed; (\d+) ignored; (\d+) measured; (\d+) filtered out"
)


@dataclasses.dataclass(frozen=True)
class Consumer:
    name: str
    repository: str
    commit: str
    default_branch: str
    native_workflow: str
    native_job: str
    native_command: str
    cargo_test_args: str


@dataclasses.dataclass(frozen=True)
class Artifact:
    package: str
    target: str
    kinds: tuple[str, ...]
    relpath: str
    path: str
    key: str = ""

    def record(self) -> dict[str, object]:
        item: dict[str, object] = {
            "package": self.package,
            "target": self.target,
            "size": os.path.getsize(self.path),
            "sha256": sha256_file(self.path),
            "macho_arm64": macho_arm64(self.path),
        }
        if self.key:
            item["key"] = self.key
        return item


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_consumers(path: Path = MANIFEST) -> list[Consumer]:
    with open(path, "r", encoding="utf-8") as handle:
        lines = [line.rstrip("\n") for line in handle if line.strip()]
    header = lines[0].split("\t")
    rows: list[Consumer] = []
    for line in lines[1:]:
        fields = line.split("\t")
        fields.extend([""] * (len(header) - len(fields)))
        record = dict(zip(header, fields))
        rows.append(
            Consumer(
                name=record["consumer"],
                repository=record["repository"],
                commit=record["commit"],
                default_branch=record["default_branch"],
                native_workflow=record["native_workflow"],
                native_job=record["native_job"],
                native_command=record["native_command"],
                cargo_test_args=record["cargo_test_args"],
            )
        )
    return rows


def select_consumers(rows: Sequence[Consumer], spec: str) -> list[Consumer]:
    names = [row.name for row in rows]
    if spec in ("", "all"):
        return list(rows)
    selected: list[Consumer] = []
    for item in (part.strip() for part in spec.split(",")):
        if not item:
            continue
        if item not in names:
            raise SystemExit("unknown consumers: {} (known: {})".format(item, ", ".join(names)))
        for row in rows:
            if row.name == item and row not in selected:
                selected.append(row)
    return selected


def toolchain_channel(src: Path) -> str | None:
    path = src / "rust-toolchain.toml"
    if not path.is_file():
        return None
    with open(path, "r", encoding="utf-8") as handle:
        for line in handle:
            match = re.match(r'\s*channel\s*=\s*"([^"]+)"', line)
            if match:
                return match.group(1)
    return None


def find_cargo(channel: str | None) -> str:
    rustup = shutil.which("rustup")
    if channel and rustup:
        result = subprocess.run(
            [rustup, "which", "--toolchain", channel, "cargo"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
        if result.returncode == 0:
            candidate = result.stdout.decode("utf-8", "replace").strip()
            if candidate and os.path.isfile(candidate):
                return candidate
    cargo = shutil.which("cargo")
    if not cargo:
        raise SystemExit("cargo not found in PATH or rustup")
    return cargo


def build_env(build_root: Path, zigcc: str, base: Mapping[str, str]) -> dict[str, str]:
    env = {
        "PATH": base.get("PATH", DEFAULT_PATH),
        "HOME": base.get("HOME", "/root"),
        "LANG": "C.UTF-8",
        "RUSTC_WRAPPER": "",
        "CARGO_BUILD_RUSTC_WRAPPER": "",
        "RUSTC_WORKSPACE_WRAPPER": "",
        "RUSTFLAGS": "-C debuginfo=0",
        "MACOSX_DEPLOYMENT_TARGET": "27.0",
        "CARGO_TARGET_AARCH64_APPLE_DARWIN_LINKER": zigcc,
        "CC_aarch64_apple_darwin": zigcc,
        "AR_aarch64_apple_darwin": base.get("AR_aarch64_apple_darwin", "/usr/bin/ar"),
        "CARGO_TARGET_DIR": str(build_root / "target"),
        "CARGO_INCREMENTAL": "0",
        "CARGO_TERM_COLOR": "never",
        "ZIG": base.get("ZIG", "zig"),
    }
    for name in ("CARGO_HOME", "RUSTUP_HOME", "RUNNER_TEMP"):
        if name in base:
            env[name] = base[name]
    return env


def build_command(cargo: str, row: Consumer) -> list[str]:
    return [
        cargo,
        "test",
        *row.cargo_test_args.split(),
        "--no-run",
        "--target",
        TARGET,
        "--message-format=json",
        "--config",
        'env.SDKROOT.value=""',
        "--config",
        "env.SDKROOT.relative=false",
    ]


def copy_source(src: Path, dest: Path) -> None:
    ignore = shutil.ignore_patterns(".git", "target", ".work", ".cache", "__pycache__")
    shutil.copytree(src, dest, symlinks=True, ignore=ignore)


def package_name(manifest_path: str, cache: dict[str, str]) -> str:
    if manifest_path in cache:
        return cache[manifest_path]
    name = "unknown"
    try:
        with open(manifest_path, "r", encoding="utf-8") as handle:
            in_package = False
            for line in handle:
                stripped = line.strip()
                if stripped.startswith("["):
                    in_package = stripped == "[package]"
                    continue
                if in_package:
                    match = re.match(r'name\s*=\s*"([^"]+)"', stripped)
                    if match:
                        name = match.group(1)
                        break
    except OSError:
        pass
    cache[manifest_path] = name
    return name


def macho_arm64(path: str | Path) -> bool:
    try:
        with open(path, "rb") as handle:
            header = handle.read(32)
    except OSError:
        return False
    if len(header) < 32 or header[:4] != b"\xcf\xfa\xed\xfe":
        return False
    cputype = int.from_bytes(header[4:8], "little")
    filetype = int.from_bytes(header[12:16], "little")
    return cputype == 0x0100000C and filetype == 2


def sanitize(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-") or "target"


def parse_artifacts(stdout_text: str, build_root: Path) -> tuple[list[Artifact], list[Artifact], list[str]]:
    tests: list[Artifact] = []
    bins: list[Artifact] = []
    build_errors: list[str] = []
    cache: dict[str, str] = {}
    used_keys: set[str] = set()
    for line in stdout_text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("{"):
            continue
        try:
            message = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        reason = message.get("reason")
        if reason == "compiler-message":
            rendered = message.get("message") or {}
            if rendered.get("level") == "error":
                build_errors.append(str(rendered.get("rendered") or "").strip()[:2000])
            continue
        if reason != "compiler-artifact":
            continue
        executable = message.get("executable")
        if not executable:
            continue
        target = message.get("target") or {}
        kinds = tuple(target.get("kind") or ())
        profile = message.get("profile") or {}
        if "custom-build" in kinds or "proc-macro" in kinds:
            continue
        manifest_path = str(message.get("manifest_path") or "")
        package = package_name(manifest_path, cache)
        target_name = str(target.get("name") or "unknown")
        try:
            relpath = str(Path(executable).resolve().relative_to(build_root.resolve()))
        except ValueError as error:
            raise SystemExit("executable outside build root: {}".format(executable)) from error
        if profile.get("test"):
            base_key = sanitize("{}/{}".format(package, target_name))
            key = base_key
            index = 2
            while key in used_keys:
                key = "{}-{}".format(base_key, index)
                index += 1
            used_keys.add(key)
            tests.append(Artifact(package, target_name, kinds, relpath, str(executable), key))
        elif "bin" in kinds:
            bins.append(Artifact(package, target_name, kinds, relpath, str(executable)))
    tests.sort(key=lambda item: item.key)
    bins.sort(key=lambda item: (item.package, item.target))
    return tests, bins, build_errors


def run_build(
    row: Consumer, checkout: Path, build_root: Path, results_dir: Path
) -> tuple[dict[str, object], list[Artifact], list[Artifact]]:
    src = build_root / "src"
    if src.exists():
        shutil.rmtree(src)
    copy_source(checkout, src)
    channel = toolchain_channel(src)
    cargo = find_cargo(channel)
    zigcc = str(REPO / "toolchain" / "zigcc")
    if not os.path.isfile(zigcc):
        raise SystemExit("missing pinned zigcc wrapper: {}".format(zigcc))
    env = build_env(build_root, zigcc, os.environ)
    argv = build_command(cargo, row)
    started = time.monotonic()
    proc = subprocess.run(argv, cwd=src, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    duration_ms = round((time.monotonic() - started) * 1000.0, 1)
    stdout_text = proc.stdout.decode("utf-8", "replace")
    stderr_text = proc.stderr.decode("utf-8", "replace")
    (results_dir / "build.jsonl").write_text(stdout_text, encoding="utf-8")
    (results_dir / "build.stderr").write_text(stderr_text, encoding="utf-8")
    tests, bins, build_errors = parse_artifacts(stdout_text, build_root)
    build: dict[str, object] = {
        "argv": argv,
        "env": {key: value for key, value in sorted(env.items()) if key != "PATH"},
        "toolchain_channel": channel,
        "toolchain_cargo": cargo,
        "rc": proc.returncode,
        "duration_ms": duration_ms,
        "stdout_sha256": sha256_bytes(proc.stdout),
        "stderr_sha256": sha256_bytes(proc.stderr),
        "stderr_tail": stderr_text[-4000:],
        "build_errors": build_errors[-5:],
        "test_binaries": [artifact.record() for artifact in tests],
        "binaries": [artifact.record() for artifact in bins],
    }
    return build, tests, bins


def pruned_env(case_dir: Path) -> dict[str, str]:
    return {
        "PATH": os.environ.get("PATH", DEFAULT_PATH),
        "HOME": str(case_dir / ".home"),
        "TMPDIR": str(case_dir / ".tmp"),
        "LANG": "C.UTF-8",
    }


def create_prefix(runtime_root: Path, case_dir: Path) -> Path:
    runtime = runtime_root / "bin" / "darling"
    if not runtime.is_file() or not os.access(runtime, os.X_OK):
        raise SystemExit("runtime launcher missing: {}".format(runtime))
    (case_dir / ".home").mkdir(mode=0o700, parents=True, exist_ok=True)
    (case_dir / ".tmp").mkdir(mode=0o700, parents=True, exist_ok=True)
    env = pruned_env(case_dir)
    env["DARLING_NONROOT"] = "1"
    proc = subprocess.run(
        [str(runtime), "prefix", "create"],
        cwd=case_dir,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=120,
        check=False,
    )
    if proc.returncode != 0:
        raise SystemExit(
            "darling prefix create failed rc={} stderr={}".format(
                proc.returncode, proc.stderr.decode("utf-8", "replace")[-800:]
            )
        )
    prefix = case_dir / ".home" / ".darling"
    if not prefix.is_dir():
        raise SystemExit("prefix create did not create {}".format(prefix))
    return prefix


def stage_guest_tree(build_root: Path, prefix: Path, consumer: str) -> Path:
    """Import the source tree and executables at their build-time /tmp path.

    Cargo bakes /tmp/wq/<consumer>/src into CARGO_MANIFEST_DIR and
    /tmp/wq/<consumer>/target into CARGO_BIN_EXE_*; the guest's /tmp is the
    prefix's private/tmp, so copying under <prefix>/private/tmp/wq/<consumer>
    makes those absolute paths resolve inside the guest.
    """
    src = build_root / "src"
    dest_root = prefix / "private" / "tmp" / "wq" / consumer
    dest_root.parent.mkdir(parents=True, exist_ok=True)
    if dest_root.exists():
        shutil.rmtree(dest_root)
    copy_source(src, dest_root / "src")
    return dest_root


def stage_artifact(dest_root: Path, artifact: Artifact) -> Path:
    dest = dest_root / artifact.relpath
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(artifact.path, dest)
    os.chmod(dest, 0o755)
    return dest


def run_guest_test(
    launcher: Path, runtime_root: Path, case_dir: Path, key: str, timeout: int
) -> dict[str, object]:
    argv = [
        str(launcher),
        "run",
        "--runtime-root",
        str(runtime_root),
        "--mode",
        "auto",
        "--timeout",
        str(timeout),
        "--",
        "./bin/" + key,
        "--test-threads=1",
    ]
    started = time.monotonic()
    try:
        proc = subprocess.run(
            argv,
            cwd=case_dir,
            env=pruned_env(case_dir),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout + 180,
            check=False,
        )
        rc, stdout, stderr, timed_out = proc.returncode, proc.stdout, proc.stderr, False
    except subprocess.TimeoutExpired as exc:
        rc, stdout, stderr, timed_out = 124, exc.stdout or b"", exc.stderr or b"", True
    return {
        "argv": argv,
        "rc": rc,
        "stdout": stdout,
        "stderr": stderr,
        "timed_out": timed_out,
        "duration_ms": round((time.monotonic() - started) * 1000.0, 1),
    }


def parse_libtest(stdout_bytes: bytes) -> tuple[dict[str, str], list[dict[str, object]]]:
    tests: dict[str, str] = {}
    summaries: list[dict[str, object]] = []
    for line in stdout_bytes.decode("utf-8", "replace").splitlines():
        match = LIBTEST_LINE.match(line)
        if match:
            name, status = match.group(1), match.group(2)
            if name.endswith(" - should panic"):
                name = name[: -len(" - should panic")]
            tests[name] = "passed" if status == "ok" else ("failed" if status == "FAILED" else "ignored")
            continue
        summary = SUMMARY_LINE.match(line)
        if summary:
            summaries.append(
                {
                    "result": summary.group(1),
                    "passed": int(summary.group(2)),
                    "failed": int(summary.group(3)),
                    "ignored": int(summary.group(4)),
                    "measured": int(summary.group(5)),
                    "filtered_out": int(summary.group(6)),
                }
            )
    return tests, summaries


def write_result(results_dir: Path, results: dict[str, object]) -> None:
    (results_dir / "{}-result.json".format(results["consumer"])).write_text(
        json.dumps(results, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    counts = results.get("counts") or {}
    summary = {
        "consumer": results["consumer"],
        "result": results["result"],
        "passed": counts.get("passed", 0),
        "failed": counts.get("failed", 0),
        "ignored": counts.get("ignored", 0),
        "total": counts.get("total", 0),
        "commit": results["commit"],
    }
    (results_dir / "summary.txt").write_text(
        " ".join("{}={}".format(key, value) for key, value in summary.items()) + "\n", encoding="utf-8"
    )


def qualify(row: Consumer, checkout: Path, launcher: Path, runtime_root: Path, out_dir: Path, timeout: int) -> int:
    results_dir = out_dir / row.name
    if results_dir.exists():
        shutil.rmtree(results_dir)
    (results_dir / "logs").mkdir(parents=True)
    build_root = BASE_TMP / row.name
    if build_root.exists():
        shutil.rmtree(build_root)
    build_root.mkdir(parents=True)
    case_dir = BASE_TMP / "case" / row.name
    if case_dir.exists():
        shutil.rmtree(case_dir)
    (case_dir / "bin").mkdir(parents=True)

    build, tests, bins = run_build(row, checkout, build_root, results_dir)
    results: dict[str, object] = {
        "schema": SCHEMA,
        "consumer": row.name,
        "repository": row.repository,
        "commit": row.commit,
        "default_branch": row.default_branch,
        "generated_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "native_reference": {
            "workflow": row.native_workflow,
            "job": row.native_job,
            "command": row.native_command,
        },
        "execution": {
            "launcher": str(launcher),
            "runtime_root": str(runtime_root),
            "mode": "auto (unprivileged runtime selects nonroot)",
            "build_root": str(build_root),
            "case_dir": str(case_dir),
            "guest_path_import": GUEST_HOST_ROOT + str(build_root),
        },
        "build": build,
        "guest_runs": [],
        "tests": {},
        "counts": {},
        "custom_harnesses": [],
        "failed_ids": [],
        "result": "fail",
    }
    marker = runtime_root / ".macos27" / "runtime-provenance.json"
    if marker.is_file():
        try:
            results["execution"]["runtime_provenance"] = json.loads(marker.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    if build["rc"] != 0 or not tests:
        results["error"] = "cross-build failed" if build["rc"] != 0 else "no test executables produced"
        write_result(results_dir, results)
        return 1

    prefix = create_prefix(runtime_root, case_dir)
    dest_root = stage_guest_tree(build_root, prefix, row.name)
    for artifact in bins:
        stage_artifact(dest_root, artifact)
    for artifact in tests:
        staged = case_dir / "bin" / artifact.key
        shutil.copy2(artifact.path, staged)
        os.chmod(staged, 0o755)
        stage_artifact(dest_root, artifact)

    all_tests: dict[str, str] = {}
    failed_ids: list[str] = []
    custom: list[dict[str, object]] = []
    guest_runs: list[dict[str, object]] = []
    for artifact in tests:
        outcome = run_guest_test(launcher, runtime_root, case_dir, artifact.key, timeout)
        stdout = bytes(outcome["stdout"])
        stderr = bytes(outcome["stderr"])
        logs = results_dir / "logs"
        (logs / (artifact.key + ".stdout")).write_bytes(stdout)
        (logs / (artifact.key + ".stderr")).write_bytes(stderr)
        per_test, summaries = parse_libtest(stdout)
        for name, status in per_test.items():
            full = "{}::{}".format(artifact.key, name)
            all_tests[full] = status
            if status == "failed":
                failed_ids.append(full)
        harness = "libtest" if (per_test or summaries) else "custom"
        if harness == "custom" and outcome["rc"] != 0:
            failed_ids.append(artifact.key + "::custom-harness")
        guest_runs.append(
            {
                "key": artifact.key,
                "harness": harness,
                "rc": outcome["rc"],
                "timed_out": outcome["timed_out"],
                "duration_ms": outcome["duration_ms"],
                "stdout_sha256": sha256_bytes(stdout),
                "stderr_sha256": sha256_bytes(stderr),
                "stdout_bytes": len(stdout),
                "stderr_bytes": len(stderr),
                "summaries": summaries,
                "stdout_tail": stdout.decode("utf-8", "replace")[-4000:] if outcome["rc"] != 0 else "",
                "stderr_tail": stderr.decode("utf-8", "replace")[-4000:] if outcome["rc"] != 0 else "",
            }
        )
        if harness == "custom":
            custom.append({"key": artifact.key, "rc": outcome["rc"], "timed_out": outcome["timed_out"]})

    counts: dict[str, int] = {"passed": 0, "failed": 0, "ignored": 0, "total": len(all_tests)}
    for status in all_tests.values():
        counts[status] = counts.get(status, 0) + 1
    libtest_ok = all(
        entry["rc"] == 0
        and not entry["timed_out"]
        and len(entry["summaries"]) > 0
        and entry["summaries"][-1]["failed"] == 0
        for entry in guest_runs
        if entry["harness"] == "libtest"
    )
    custom_ok = all(item["rc"] == 0 and not item["timed_out"] for item in custom)
    results["guest_runs"] = guest_runs
    results["tests"] = all_tests
    results["counts"] = counts
    results["custom_harnesses"] = custom
    results["failed_ids"] = sorted(set(failed_ids))
    results["result"] = "pass" if (libtest_ok and custom_ok and not failed_ids) else "fail"
    write_result(results_dir, results)
    print(
        "qualification: {} result={} passed={} failed={} ignored={} binaries={} custom={}".format(
            row.name, results["result"], counts["passed"], counts["failed"], counts["ignored"],
            len(guest_runs), len(custom),
        )
    )
    return 0 if results["result"] == "pass" else 1


def prepare_matrix(only: str, output_path: str) -> int:
    rows = select_consumers(load_consumers(), only)
    matrix = [
        {"name": row.name, "repository": row.repository, "commit": row.commit}
        for row in rows
    ]
    line = "matrix=" + json.dumps(matrix, sort_keys=True) + "\n"
    with open(output_path, "a", encoding="utf-8") as handle:
        handle.write(line)
    return 0


def ensure_host_bridge() -> int:
    if os.path.islink("/Volumes/SystemRoot") and os.path.realpath("/Volumes/SystemRoot") == "/":
        return 0
    for argv in (["sudo", "-n", "mkdir", "-p", "/Volumes"], ["sudo", "-n", "ln", "-sfn", "/", "/Volumes/SystemRoot"]):
        result = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
        if result.returncode != 0:
            sys.stderr.write("{}\n".format(" ".join(argv)))
            sys.stderr.write(result.stderr.decode("utf-8", "replace"))
            return result.returncode
    return 0


def resolve_env_path(value: str | None, env_name: str, default: Path) -> Path:
    chosen = value if value else os.environ.get(env_name)
    return Path(chosen) if chosen else default


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="print the selected consumer matrix as JSON and exit")
    parser.add_argument("--only", default="all", help="with --list/--prepare-matrix: comma-separated names or all")
    parser.add_argument("--prepare-matrix", action="store_true", help="write the GitHub Actions matrix output")
    parser.add_argument("--ensure-host-bridge", action="store_true", help="create /Volumes/SystemRoot -> / on the host")
    parser.add_argument("--qualify", action="store_true", help="build and qualify one consumer")
    parser.add_argument("--consumer", default="", help="consumer name (default: CONSUMER env for --qualify)")
    parser.add_argument("--checkout", default="", help="pinned consumer checkout (default: consumers/<name>)")
    parser.add_argument("--launcher", default="", help="macos27 launcher path (default: LAUNCHER env or repo launcher)")
    parser.add_argument("--runtime-root", default="", help="Darling root (default: RUNTIME_ROOT env or /opt/darling)")
    parser.add_argument("--out-dir", default="results", help="result and log output directory")
    parser.add_argument("--timeout-per-test", type=int, default=DEFAULT_GUEST_TIMEOUT, help="guest timeout per executable")
    args = parser.parse_args()

    if args.list:
        rows = select_consumers(load_consumers(), args.only)
        print(json.dumps([{"name": row.name, "repository": row.repository, "commit": row.commit} for row in rows]))
        return 0
    if args.prepare_matrix:
        output = os.environ.get("GITHUB_OUTPUT")
        if not output:
            parser.error("--prepare-matrix requires GITHUB_OUTPUT")
        return prepare_matrix(args.only, output)
    if args.ensure_host_bridge:
        return ensure_host_bridge()
    if not args.qualify:
        parser.error("one of --list, --prepare-matrix, --ensure-host-bridge or --qualify is required")

    name = args.consumer or os.environ.get("CONSUMER", "")
    if not name:
        parser.error("--consumer or CONSUMER is required")
    matches = [row for row in load_consumers() if row.name == name]
    if not matches:
        parser.error("unknown consumer: {}".format(name))
    checkout = Path(args.checkout) if args.checkout else Path.cwd() / "consumers" / name
    launcher = resolve_env_path(args.launcher, "LAUNCHER", REPO / "launcher" / "macos27")
    runtime_root = resolve_env_path(args.runtime_root, "RUNTIME_ROOT", Path("/opt/darling"))
    return qualify(matches[0], checkout.resolve(), launcher.resolve(), runtime_root.resolve(),
                   Path(args.out_dir).resolve(), args.timeout_per_test)


if __name__ == "__main__":
    sys.exit(main())
