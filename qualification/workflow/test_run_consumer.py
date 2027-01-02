#!/usr/bin/env python3
"""Unit tests for qualification/workflow/run_consumer.py."""

from __future__ import annotations

import json
import os
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import run_consumer


def macho_header(cputype: int = 0x0100000C, filetype: int = 2) -> bytes:
    return struct.pack("<IIIIIIII", 0xFEEDFACF, cputype, 0, filetype, 1, 8, 0, 0)


class ConsumerSelectionTests(unittest.TestCase):
    def test_all_returns_manifest_order(self) -> None:
        rows = run_consumer.load_consumers()
        names = [row.name for row in rows]
        self.assertEqual(names, ["hi-lite", "jaq", "rustybench", "srv"])
        self.assertEqual([row.name for row in run_consumer.select_consumers(rows, "all")], names)

    def test_subset_keeps_request_order(self) -> None:
        rows = run_consumer.load_consumers()
        self.assertEqual([row.name for row in run_consumer.select_consumers(rows, "srv, hi-lite")], ["srv", "hi-lite"])

    def test_unknown_consumer_fails(self) -> None:
        rows = run_consumer.load_consumers()
        with self.assertRaises(SystemExit):
            run_consumer.select_consumers(rows, "missing")


class BuildCommandTests(unittest.TestCase):
    def test_build_command_overrides_darwin_config(self) -> None:
        row = run_consumer.Consumer("x", "o/r", "0" * 40, "main", "w", "j", "make test", "--workspace --locked")
        argv = run_consumer.build_command("/usr/bin/cargo", row)
        self.assertEqual(argv[:6], ["/usr/bin/cargo", "test", "--workspace", "--locked", "--no-run", "--target"])
        self.assertIn("aarch64-apple-darwin", argv)
        self.assertIn('env.SDKROOT.value=""', argv)
        self.assertIn("env.SDKROOT.relative=false", argv)

    def test_build_env_uses_pinned_zigcc(self) -> None:
        env = run_consumer.build_env(Path("/tmp/wq/hi-lite"), "/repo/toolchain/zigcc", {"PATH": "/bin", "HOME": "/h"})
        self.assertEqual(env["CARGO_TARGET_AARCH64_APPLE_DARWIN_LINKER"], "/repo/toolchain/zigcc")
        self.assertEqual(env["CC_aarch64_apple_darwin"], "/repo/toolchain/zigcc")
        self.assertEqual(env["RUSTFLAGS"], "-C debuginfo=0")
        self.assertEqual(env["MACOSX_DEPLOYMENT_TARGET"], "27.0")
        self.assertEqual(env["CARGO_TARGET_DIR"], "/tmp/wq/hi-lite/target")
        self.assertEqual(env["RUSTC_WRAPPER"], "")

    def test_toolchain_channel_reads_pin(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "rust-toolchain.toml").write_text('[toolchain]\nchannel = "nightly-2026-11-09"\n', encoding="utf-8")
            self.assertEqual(run_consumer.toolchain_channel(root), "nightly-2026-11-09")
            self.assertIsNone(run_consumer.toolchain_channel(root / "missing"))


class ArtifactParsingTests(unittest.TestCase):
    def write_executable(self, root: Path, rel: str, magic: bytes = b"") -> Path:
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(magic + b"x" * 40)
        return path

    def test_artifacts_split_tests_bins_and_duplicate_target_names(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            build_root = root / "build"
            package_a = root / "src" / "a"
            package_b = root / "src" / "b"
            for package, name in ((package_a, "alpha"), (package_b, "beta")):
                package.mkdir(parents=True)
                (package / "Cargo.toml").write_text('[package]\nname = "{}"\n'.format(name), encoding="utf-8")
            exe_a = self.write_executable(build_root, "target/aarch64-apple-darwin/debug/deps/funs-a", macho_header())
            exe_b = self.write_executable(build_root, "target/aarch64-apple-darwin/debug/deps/funs-b", macho_header())
            bin_exe = self.write_executable(build_root, "target/aarch64-apple-darwin/debug/alpha", macho_header())
            messages = [
                {"reason": "compiler-artifact", "executable": str(exe_a), "manifest_path": str(package_a / "Cargo.toml"),
                 "target": {"name": "funs", "kind": ["test"]}, "profile": {"test": True}},
                {"reason": "compiler-artifact", "executable": str(exe_b), "manifest_path": str(package_b / "Cargo.toml"),
                 "target": {"name": "funs", "kind": ["test"]}, "profile": {"test": True}},
                {"reason": "compiler-artifact", "executable": str(bin_exe), "manifest_path": str(package_a / "Cargo.toml"),
                 "target": {"name": "alpha", "kind": ["bin"]}, "profile": {"test": False}},
                {"reason": "compiler-artifact", "executable": str(bin_exe), "manifest_path": str(package_a / "Cargo.toml"),
                 "target": {"name": "build-script-build", "kind": ["custom-build"]}, "profile": {"test": False}},
                {"reason": "compiler-message", "message": {"level": "error", "rendered": "boom"}},
            ]
            stdout = "\n".join(json.dumps(message) for message in messages)
            tests, bins, errors = run_consumer.parse_artifacts(stdout, build_root)
            self.assertEqual([item.key for item in tests], ["alpha-funs", "beta-funs"])
            self.assertEqual([item.relpath for item in bins], ["target/aarch64-apple-darwin/debug/alpha"])
            self.assertTrue(all(run_consumer.macho_arm64(item.path) for item in tests + bins))
            self.assertEqual(errors, ["boom"])

    def test_artifact_with_missing_manifest_gets_unknown_package(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "build"
            exe = self.write_executable(root, "target/aarch64-apple-darwin/debug/deps/x", macho_header())
            messages = [{"reason": "compiler-artifact", "executable": str(exe), "manifest_path": "/missing/Cargo.toml",
                         "target": {"name": "x", "kind": ["test"]}, "profile": {"test": True}}]
            tests, _bins, _errors = run_consumer.parse_artifacts(json.dumps(messages[0]), root)
            self.assertEqual(tests[0].package, "unknown")


class LibtestParsingTests(unittest.TestCase):
    def test_parses_results_ignored_should_panic_and_summary(self) -> None:
        output = (
            "running 4 tests\n"
            "test a::one ... ok\n"
            "test a::two ... FAILED\n"
            "test a::three ... ignored, needs an external tool\n"
            "test a::panics - should panic ... ok\n"
            "\n"
            "test result: FAILED. 2 passed; 1 failed; 1 ignored; 0 measured; 0 filtered out; finished in 0.01s\n"
        ).encode()
        tests, summaries = run_consumer.parse_libtest(output)
        self.assertEqual(tests, {"a::one": "passed", "a::two": "failed", "a::three": "ignored", "a::panics": "passed"})
        self.assertEqual(len(summaries), 1)
        self.assertEqual(summaries[0]["failed"], 1)

    def test_custom_harness_output_has_no_libtest_results(self) -> None:
        tests, summaries = run_consumer.parse_libtest(b"collector acceptance passed\n")
        self.assertEqual(tests, {})
        self.assertEqual(summaries, [])


class MachoAndSanitizeTests(unittest.TestCase):
    def test_rejects_elf_and_non_arm64(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "elf").write_bytes(b"\x7fELF" + b"x" * 40)
            (root / "x86").write_bytes(macho_header(cputype=0x01000007))
            self.assertFalse(run_consumer.macho_arm64(root / "elf"))
            self.assertFalse(run_consumer.macho_arm64(root / "x86"))
            self.assertFalse(run_consumer.macho_arm64(root / "missing"))

    def test_sanitize_keeps_sortable_key(self) -> None:
        self.assertEqual(run_consumer.sanitize("laputa-hi-lite/api v2"), "laputa-hi-lite-api-v2")


class WorkflowHelperTests(unittest.TestCase):
    def test_prepare_matrix_writes_github_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "github-output"
            output.write_text("", encoding="utf-8")
            self.assertEqual(run_consumer.prepare_matrix("hi-lite,srv", str(output)), 0)
            text = output.read_text(encoding="utf-8")
            self.assertTrue(text.startswith("matrix="))
            matrix = json.loads(text.split("=", 1)[1])
            self.assertEqual([item["name"] for item in matrix], ["hi-lite", "srv"])
            self.assertEqual(matrix[0]["repository"], "laputa-systems/hi-lite")

    def test_ensure_host_bridge_is_idempotent_when_bridge_exists(self) -> None:
        with mock.patch("run_consumer.os.path.islink", return_value=True), mock.patch(
            "run_consumer.os.path.realpath", return_value="/"
        ), mock.patch("run_consumer.subprocess.run") as run:
            self.assertEqual(run_consumer.ensure_host_bridge(), 0)
            run.assert_not_called()

    def test_ensure_host_bridge_runs_sudo_commands(self) -> None:
        completed = mock.Mock(returncode=0, stderr=b"")
        with mock.patch("run_consumer.os.path.islink", return_value=False), mock.patch(
            "run_consumer.subprocess.run", return_value=completed
        ) as run:
            self.assertEqual(run_consumer.ensure_host_bridge(), 0)
            self.assertEqual(run.call_count, 2)
            self.assertEqual(run.call_args_list[0].args[0], ["sudo", "-n", "mkdir", "-p", "/Volumes"])

    def test_resolve_env_path_prefers_argument(self) -> None:
        with mock.patch.dict(os.environ, {"LAUNCHER": "/env/launcher"}):
            self.assertEqual(Path("/arg"), run_consumer.resolve_env_path("/arg", "LAUNCHER", Path("/d")))
            self.assertEqual(Path("/env/launcher"), run_consumer.resolve_env_path("", "LAUNCHER", Path("/d")))
            self.assertEqual(Path("/d"), run_consumer.resolve_env_path("", "MISSING", Path("/d")))


if __name__ == "__main__":
    unittest.main()
