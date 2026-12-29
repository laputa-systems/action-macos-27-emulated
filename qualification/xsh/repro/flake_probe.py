#!/usr/bin/env python3
"""Repeated targeted probes for the F4 rotating flake class (lane F4-14).

Each probe reproduces one flaky-class member under the frozen case's guest
execution contract (same staging, guest shim and loader invocation as
qualification/xsh/scripts/run_suite.py, which this module imports) but selects
a single test ID and repeats it. Every attempt records the guest rc, duration,
per-test outcomes, failed IDs and the failure blocks, and keeps the complete
guest stdout/stderr.

Probes (select with --probes, comma separated; default all):

  lib_unlisted            xsh lib tests *spawn_closes_unlisted_descriptors*
  lib_process             xsh lib tests runtime::process::tests::
  lib_integration_storm   xsh integration signals storm cleanup test
  lib_integration_term    xsh integration sigterm-after-stream test
  lib_parity_catchup      xshi_parity catchup::fatal_crash_signal test
  lib_parity_editor       xshi_parity editor::repeated_stop_resume test
  lib_journal             xsh-root journal test binary
  lib_descriptors         oxish-client descriptors test binary
  lib_soundness           xsh-fuzz soundness test binary
  top_bpm                 scripts.top binding-publication-matrix flaky ID
  top_scalar_routes       scripts.top scalar-routes-live-contexts flaky ID
  top_signal_hook         scripts.top signal-hook-publication flaky ID
  top_regrouped_cancel    scripts.top process-regrouped-cancel pipeline ID
  top_rotating_load       the four top IDs concurrently under load
  stdlib_sparse           stdlib fs_prims sparse copy ID (sampled)
  stdlib_fifo             stdlib FIFO copy/redirect IDs
  stdlib_daemon           stdlib unix_daemon startup-signal ID
  stdlib_module           stdlib module retained-schema callback ID
  fd_inherit_probe        guest C probe: posix_spawn CLOEXEC_DEFAULT descriptors
  orphan_probe            guest C probe: orphan zombie reap visibility window
  rusage_probe            guest C probe: proc_pid_rusage footprint sampling

Usage:
  python3 qualification/xsh/repro/flake_probe.py --probes all \
      --runtime-root /opt/darling --out .work/tmp/flake-probe
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO, "qualification", "xsh", "scripts"))
import run_suite as rs  # noqa: E402

SRC_ROOT = "/tmp/f4-01/xsh-src"
ARTIFACTS = "/tmp/f4-01/artifacts.jsonl"
PRODUCTS = os.path.join(SRC_ROOT, "target", "aarch64-apple-darwin", "verification")
CASE_ROOT = "/tmp/f4-01/runs"
LOADER = os.path.join(REPO, "runtime", "loader", "loader.py")
SHIM_DIR = "/tmp/f4-01/bin"
ENV_EXTRA = [
    ("XSH_CODEGEN", "llvm"),
    ("XSH_DEV_LINKER", "system"),
    ("SSL_CERT_FILE", "/etc/ssl/cert.pem"),
]
LIBTEST_BLOCK = re.compile(r"^---- (.*?) stdout ----\n(.*?)(?=^---- |^failures:|\Z)", re.M | re.S)
XSHT_BLOCK = re.compile(r"^---- (.*?) ----\n(.*?)(?=^---- |^test result:|\Z)", re.M | re.S)

# Probe table. `kind` selects the runner below.
PROBES = {
    "lib_unlisted": {
        "kind": "libtest", "package": "xsh", "target_kind": "lib", "target": "xsh",
        "args": ["spawn_closes_unlisted_descriptors"], "repeat": 15, "timeout": 120,
    },
    "lib_process": {
        "kind": "libtest", "package": "xsh", "target_kind": "lib", "target": "xsh",
        "args": ["runtime::process::tests::"], "repeat": 2, "timeout": 240,
    },
    "lib_integration_storm": {
        "kind": "libtest", "package": "xsh", "target_kind": "test", "target": "integration",
        "args": ["signal_storm_leaves_no_orphans_and_runs_cleanup_once_in_order"],
        "repeat": 3, "timeout": 240,
    },
    "lib_integration_term": {
        "kind": "libtest", "package": "xsh", "target_kind": "test", "target": "integration",
        "args": ["sigterm_after_stream_output_cancels_descendants_and_reports_cleanup_failure"],
        "repeat": 3, "timeout": 240,
    },
    "lib_parity_catchup": {
        "kind": "libtest", "package": "xsh", "target_kind": "test", "target": "xshi_parity",
        "args": ["--test-threads=4", "catchup::fatal_crash_signal_during_a_command_restores_the_outer_terminal"],
        "repeat": 5, "timeout": 180,
    },
    "lib_parity_editor": {
        "kind": "libtest", "package": "xsh", "target_kind": "test", "target": "xshi_parity",
        "args": ["--test-threads=4", "editor::repeated_stop_resume_preserves_command_boundaries"],
        "repeat": 5, "timeout": 180,
    },
    "lib_journal": {
        "kind": "libtest", "package": "xsh-root", "target_kind": "test", "target": "journal",
        "args": [], "repeat": 30, "timeout": 120,
    },
    "lib_descriptors": {
        "kind": "libtest", "package": "oxish-client", "target_kind": "test", "target": "descriptors",
        "args": [], "repeat": 15, "timeout": 120,
    },
    "lib_soundness": {
        "kind": "libtest", "package": "xsh-fuzz", "target_kind": "test", "target": "soundness",
        "args": [], "repeat": 3, "timeout": 900,
    },
    "top_bpm": {
        "kind": "xsht",
        "ids": ["tests/xsh/binding-publication-matrix.xsh::test_published_list_readers_in_plain_profile_and_trace"],
        "repeat": 3, "jobs": 1, "per_test_timeout": "120s", "timeout": 700,
    },
    "top_scalar_routes": {
        "kind": "xsht",
        "ids": ["tests/xsh/scalar-routes-live-contexts.xsh::test_an_owned_child_is_fed_and_its_signal_is_served_during_scalar_work"],
        "repeat": 5, "jobs": 1, "per_test_timeout": "120s", "timeout": 140,
    },
    "top_signal_hook": {
        "kind": "xsht",
        "ids": ["tests/xsh/signal-hook-publication.xsh::test_a_hook_delivered_during_in_place_statements"],
        "repeat": 5, "jobs": 1, "per_test_timeout": "120s", "timeout": 140,
    },
    "top_regrouped_cancel": {
        "kind": "xsht",
        "ids": ["tests/xsh/process-regrouped-cancel.xsh::test_pipeline_cancellation_stops_a_regrouped_first_stage"],
        "repeat": 10, "jobs": 1, "per_test_timeout": "120s", "timeout": 140,
    },
    "top_rotating_load": {
        "kind": "xsht_load",
        "ids": [
            "tests/xsh/binding-publication-matrix.xsh::test_published_list_readers_in_plain_profile_and_trace",
            "tests/xsh/scalar-routes-live-contexts.xsh::test_an_owned_child_is_fed_and_its_signal_is_served_during_scalar_work",
            "tests/xsh/signal-hook-publication.xsh::test_a_hook_delivered_during_in_place_statements",
            "tests/xsh/process-regrouped-cancel.xsh::test_pipeline_cancellation_stops_a_regrouped_first_stage",
        ],
        "repeat": 3, "jobs": 1, "per_test_timeout": "120s", "timeout": 700, "parallel": 4,
    },
    "stdlib_sparse": {
        "kind": "xsht",
        "ids": ["tests/xsh/stdlib/fs_prims.xsh::test_copy_file_sparse_always_turns_zero_blocks_into_holes"],
        "repeat": 1, "jobs": 1, "per_test_timeout": "120s", "timeout": 150, "sampled": True,
    },
    "stdlib_fifo": {
        "kind": "xsht",
        "ids": [
            "tests/xsh/stdlib/fs_prims.xsh::test_copy_file_streams_fifo_bytes_and_refuses_same_fifo_without_a_writer",
            "tests/xsh/stdlib/fs_prims.xsh::test_copy_file_streams_every_byte_to_a_fifo_destination",
            "tests/xsh/stdlib/process.xsh::test_fifo_redirect_waits_end_on_signals_and_run_the_hook",
        ],
        "repeat": 2, "jobs": 1, "per_test_timeout": "120s", "timeout": 700,
    },
    "stdlib_daemon": {
        "kind": "xsht",
        "ids": ["tests/xsh/stdlib/unix_daemon.xsh::test_daemon_start_forwards_startup_signals_the_worker_receives_after_setup"],
        "repeat": 5, "jobs": 1, "per_test_timeout": "120s", "timeout": 140,
    },
    "stdlib_module": {
        "kind": "xsht",
        "ids": ["tests/xsh/stdlib/module.xsh::test_module_contract_retained_schema_callback_crosses_programs"],
        "repeat": 3, "jobs": 1, "per_test_timeout": "120s", "timeout": 140,
    },
    "fd_inherit_probe": {
        "kind": "cprobe", "source": "fd_inherit_probe.c", "repeat": 2, "timeout": 60,
    },
    "orphan_probe": {
        "kind": "cprobe", "source": "probe_session.c", "repeat": 1, "timeout": 60,
    },
    "rusage_probe": {
        "kind": "cprobe", "source": "rusage_probe.c", "repeat": 1, "timeout": 90,
    },
}


def trim_block(text, limit=8000):
    if len(text) <= limit:
        return text
    half = limit // 2
    return text[:half] + "\n...[trimmed]...\n" + text[-half:]


def blocks_from(text, pattern):
    found = {}
    for match in pattern.finditer(text):
        name = match.group(1).strip()
        body = match.group(2)
        if name in found and len(found[name]) >= len(body):
            continue
        found[name] = trim_block(body)
    return found


def test_line_summary(text):
    lines = []
    for line in text.splitlines():
        if line.startswith("test result:") or line.startswith("running "):
            lines.append(line)
    return lines


def cap_saved(text, limit=8 * 1024 * 1024):
    data = text.encode("utf-8", "replace")
    if len(data) <= limit:
        return data
    half = limit // 2
    return data[:half] + b"\n...[saved output trimmed]...\n" + data[-half:]


def make_runner_args(runtime_root):
    return argparse.Namespace(loader=LOADER, runtime_root=runtime_root, zig="")


def load_binaries():
    if not os.path.isfile(ARTIFACTS) or not os.path.isdir(PRODUCTS):
        raise SystemExit(
            "XSH verification products are missing; run "
            "sh qualification/xsh/scripts/candidate_run.sh build .work/tmp/prebuild first"
        )
    return rs.load_artifacts(ARTIFACTS)


def resolve_binary(artifacts, probe):
    package, kind, target = probe["package"], probe["target_kind"], probe["target"]
    key = rs.cases.test_binary_key(kind, target, package)
    artifact = artifacts.get((package, kind, key))
    if artifact is None:
        raise SystemExit(f"no built executable for {package} {kind} {key}")
    return key, artifact["executable"]


def write_attempt(probe_dir, index, stdout_text, stderr_text):
    with open(os.path.join(probe_dir, "attempt-%02d-stdout.txt" % index), "wb") as handle:
        handle.write(cap_saved(stdout_text))
    with open(os.path.join(probe_dir, "attempt-%02d-stderr.txt" % index), "wb") as handle:
        handle.write(cap_saved(stderr_text, 1024 * 1024))


def build_host_sampler():
    out = os.path.join(SHIM_DIR, "host_sampler")
    source = os.path.join(REPO, "qualification", "xsh", "repro", "host_sampler.c")
    if os.path.isfile(out) and os.path.getmtime(out) >= os.path.getmtime(source):
        return out
    os.makedirs(SHIM_DIR, exist_ok=True)
    subprocess.run(
        ["zig", "cc", "-O2", "-Wall", "-o", out, source], check=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    return out


def build_guest_probe(source_name):
    out = os.path.join(SHIM_DIR, os.path.splitext(source_name)[0])
    source = os.path.join(REPO, "qualification", "xsh", "repro", source_name)
    if not os.path.isfile(source):
        raise SystemExit(f"missing guest probe source {source}")
    os.makedirs(SHIM_DIR, exist_ok=True)
    proc = subprocess.run(
        [os.path.join(REPO, "toolchain", "zigcc"), "-O1", "-Wall", "-o", out, source],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    if proc.returncode != 0:
        raise SystemExit(
            "guest probe build failed: " + proc.stderr.decode("utf-8", "replace")[-2000:]
        )
    return out


class ProbeRunner:
    def __init__(self, runtime_root, out_dir, only_arch=None):
        self.args = make_runner_args(runtime_root)
        self.runtime_root = runtime_root
        self.out_dir = out_dir
        self.artifacts = load_binaries()
        rs.build_guest_shim(SHIM_DIR, "")

    def run(self, name, spec, repeat=None, timeout=None):
        kind = spec["kind"]
        if kind == "libtest":
            return self.run_libtest(name, spec, repeat, timeout)
        if kind == "xsht":
            return self.run_xsht(name, spec, repeat, timeout)
        if kind == "xsht_load":
            return self.run_xsht_load(name, spec, repeat, timeout)
        if kind == "cprobe":
            return self.run_cprobe(name, spec, repeat, timeout)
        raise SystemExit(f"unknown probe kind {kind}")

    def run_libtest(self, name, spec, repeat, timeout):
        key, executable = resolve_binary(self.artifacts, spec)
        probe_dir = os.path.join(self.out_dir, name)
        os.makedirs(probe_dir, exist_ok=True)
        attempts = []
        for index in range(repeat or spec["repeat"]):
            case_dir = rs.prepare_case_dir(CASE_ROOT, "fp-%s-%02d" % (name, index))
            rs.stage_binary(case_dir, key, executable)
            started = time.monotonic()
            res = rs.run_guest_binary(
                self.args, case_dir, "bin/" + key, list(spec["args"]),
                timeout or spec["timeout"], ENV_EXTRA,
            )
            elapsed = round((time.monotonic() - started) * 1000.0, 1)
            text = res["stdout"].decode("utf-8", "replace")
            err = res["stderr"].decode("utf-8", "replace")
            write_attempt(probe_dir, index, res["stdout"], res["stderr"])
            per_test = rs.parse_libtest(text, key)
            failed = sorted(k for k, v in per_test.items() if v == "failed")
            attempts.append({
                "attempt": index,
                "rc": res["rc"],
                "timed_out": res["timed_out"],
                "duration_ms": elapsed,
                "parsed": len(per_test),
                "failed": failed,
                "summary": test_line_summary(text),
                "blocks": blocks_from(text, LIBTEST_BLOCK),
                "stderr_tail": err[-1000:],
            })
            shutil.rmtree(case_dir, ignore_errors=True)
            print(json.dumps({"probe": name, "attempt": index, "rc": res["rc"], "failed": failed,
                              "duration_ms": elapsed}, sort_keys=True), flush=True)
            self.write_results(probe_dir, name, spec, attempts)
        return attempts

    def guest_xsht_argv(self, case_dir, spec, ids):
        events = os.path.join(case_dir, ".tmp", "events.jsonl")
        argv = ["test", "--events-jsonl", rs.guest_visible(events)]
        argv += ["--jobs", str(spec.get("jobs", 1))]
        if spec.get("per_test_timeout"):
            argv += ["--timeout", spec["per_test_timeout"]]
        for test_id in ids:
            argv += ["--exact-id", test_id]
        argv += list(spec.get("extra_args", []))
        return argv, events

    def stage_xsht(self, case_dir):
        xsht = os.path.join(PRODUCTS, "xsht")
        xsh = os.path.join(PRODUCTS, "xsh")
        for binary in (xsht, xsh):
            if not os.path.isfile(binary):
                raise SystemExit(f"missing product binary {binary}")
        rs.stage_binary(case_dir, "xsht", xsht)
        rs.stage_binary(case_dir, "xsh", xsh)

    def run_xsht(self, name, spec, repeat, timeout):
        probe_dir = os.path.join(self.out_dir, name)
        os.makedirs(probe_dir, exist_ok=True)
        attempts = []
        for index in range(repeat or spec["repeat"]):
            case_dir = rs.prepare_case_dir(CASE_ROOT, "fp-%s-%02d" % (name, index))
            self.stage_xsht(case_dir)
            argv, events = self.guest_xsht_argv(case_dir, spec, spec["ids"])
            sampled = spec.get("sampled", False)
            sampler = None
            samples_path = os.path.join(probe_dir, "attempt-%02d-proc-samples.txt" % index)
            if sampled:
                sampler_bin = build_host_sampler()
                sampler = subprocess.Popen(
                    [sampler_bin, samples_path, "250", str((timeout or spec["timeout"]) + 10)],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
            started = time.monotonic()
            res = rs.run_guest_binary(
                self.args, case_dir, "bin/xsht", argv, timeout or spec["timeout"], ENV_EXTRA,
            )
            elapsed = round((time.monotonic() - started) * 1000.0, 1)
            if sampler is not None:
                sampler.terminate()
                try:
                    sampler.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    sampler.kill()
            text = res["stdout"].decode("utf-8", "replace")
            err = res["stderr"].decode("utf-8", "replace")
            write_attempt(probe_dir, index, res["stdout"], res["stderr"])
            parsed, reasons, summary = rs.parse_events_file(events)
            events_copy = os.path.join(probe_dir, "attempt-%02d-events.jsonl" % index)
            if os.path.isfile(events):
                shutil.copyfile(events, events_copy)
            outcomes = parsed or {}
            failed = sorted(k for k, v in outcomes.items() if v != "passed")
            attempts.append({
                "attempt": index,
                "rc": res["rc"],
                "timed_out": res["timed_out"],
                "duration_ms": elapsed,
                "outcomes": outcomes,
                "failed": failed,
                "summary": summary,
                "blocks": blocks_from(text, XSHT_BLOCK),
                "stderr_tail": err[-1000:],
            })
            shutil.rmtree(case_dir, ignore_errors=True)
            print(json.dumps({"probe": name, "attempt": index, "rc": res["rc"],
                              "duration_ms": elapsed, "failed": failed}, sort_keys=True), flush=True)
            self.write_results(probe_dir, name, spec, attempts)
        return attempts

    def run_xsht_load(self, name, spec, repeat, timeout):
        """Run `parallel` concurrent xsht processes, each with the probe's IDs."""
        probe_dir = os.path.join(self.out_dir, name)
        os.makedirs(probe_dir, exist_ok=True)
        attempts = []
        for index in range(repeat or spec["repeat"]):
            procs = []
            started = time.monotonic()
            for lane in range(spec.get("parallel", 4)):
                case_dir = rs.prepare_case_dir(CASE_ROOT, "fp-%s-%02d-%d" % (name, index, lane))
                self.stage_xsht(case_dir)
                shim = os.path.join(case_dir, "bin", "f401_shim")
                shutil.copyfile(os.path.join(SHIM_DIR, "f401_shim"), shim)
                os.chmod(shim, 0o755)
                argv, events = self.guest_xsht_argv(case_dir, spec, spec["ids"])
                guest_bin = rs.guest_visible(os.path.join(case_dir, "bin", "xsht"))
                cmd = [
                    sys.executable, LOADER, "--runtime-root", self.runtime_root,
                    "--case-dir", case_dir, "--timeout", str(timeout or spec["timeout"]),
                    "--mode", "nonroot",
                ]
                for env_name, env_value in ENV_EXTRA:
                    cmd += ["--env", "%s=%s" % (env_name, env_value)]
                cmd += ["--", "./bin/f401_shim", guest_bin, *argv]
                env = dict(os.environ)
                env.update({"HOME": os.path.join(case_dir, ".home"), "TMPDIR": os.path.join(case_dir, ".tmp"), "LANG": "C.UTF-8"})
                proc = subprocess.Popen(
                    cmd, cwd=case_dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                )
                procs.append((lane, case_dir, events, proc))
            lanes = []
            for lane, case_dir, events, proc in procs:
                try:
                    out, err = proc.communicate(timeout=(timeout or spec["timeout"]) + 180)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    out, err = proc.communicate()
                lanes.append(self.record_lane(probe_dir, index, lane, proc.returncode, out, err, events))
                shutil.rmtree(case_dir, ignore_errors=True)
            elapsed = round((time.monotonic() - started) * 1000.0, 1)
            failed = sorted({tid for lane in lanes for tid in lane["failed"]})
            attempts.append({"attempt": index, "duration_ms": elapsed, "lanes": lanes, "failed": failed})
            print(json.dumps({"probe": name, "attempt": index, "duration_ms": elapsed, "failed": failed},
                             sort_keys=True), flush=True)
            self.write_results(probe_dir, name, spec, attempts)
        return attempts

    def record_lane(self, probe_dir, index, lane, rc, out, err, events):
        text = out.decode("utf-8", "replace")
        err_text = err.decode("utf-8", "replace")
        base = "attempt-%02d-lane-%d" % (index, lane)
        with open(os.path.join(probe_dir, base + "-stdout.txt"), "wb") as handle:
            handle.write(cap_saved(out))
        with open(os.path.join(probe_dir, base + "-stderr.txt"), "wb") as handle:
            handle.write(cap_saved(err, 1024 * 1024))
        parsed, _reasons, summary = rs.parse_events_file(events)
        if os.path.isfile(events):
            shutil.copyfile(events, os.path.join(probe_dir, base + "-events.jsonl"))
        outcomes = parsed or {}
        return {
            "lane": lane,
            "rc": rc,
            "outcomes": outcomes,
            "failed": sorted(k for k, v in outcomes.items() if v != "passed"),
            "summary": summary,
            "blocks": blocks_from(text, XSHT_BLOCK),
            "stderr_tail": err_text[-1000:],
        }

    def run_cprobe(self, name, spec, repeat, timeout):
        binary = build_guest_probe(spec["source"])
        probe_dir = os.path.join(self.out_dir, name)
        os.makedirs(probe_dir, exist_ok=True)
        attempts = []
        for index in range(repeat or spec["repeat"]):
            case_dir = rs.prepare_case_dir(CASE_ROOT, "fp-%s-%02d" % (name, index))
            key = os.path.splitext(spec["source"])[0]
            rs.stage_binary(case_dir, key, binary)
            started = time.monotonic()
            res = rs.run_guest_binary(
                self.args, case_dir, "bin/" + key, list(spec.get("args", [])),
                timeout or spec["timeout"], ENV_EXTRA,
            )
            elapsed = round((time.monotonic() - started) * 1000.0, 1)
            text = res["stdout"].decode("utf-8", "replace")
            err = res["stderr"].decode("utf-8", "replace")
            write_attempt(probe_dir, index, res["stdout"], res["stderr"])
            attempts.append({
                "attempt": index,
                "rc": res["rc"],
                "timed_out": res["timed_out"],
                "duration_ms": elapsed,
                "stdout": text[-8000:],
                "stderr_tail": err[-2000:],
            })
            shutil.rmtree(case_dir, ignore_errors=True)
            print(json.dumps({"probe": name, "attempt": index, "rc": res["rc"],
                              "duration_ms": elapsed}, sort_keys=True), flush=True)
            self.write_results(probe_dir, name, spec, attempts)
        return attempts

    def write_results(self, probe_dir, name, spec, attempts):
        with open(os.path.join(probe_dir, "results.json"), "w", encoding="utf-8") as handle:
            json.dump({"probe": name, "spec": spec, "attempts": attempts}, handle, indent=1, sort_keys=True)
            handle.write("\n")


def select_probes(selection):
    if selection == "all":
        return list(PROBES)
    names = []
    for part in selection.split(","):
        part = part.strip()
        if not part:
            continue
        if part not in PROBES:
            raise SystemExit(f"unknown probe {part}; known: {', '.join(PROBES)}")
        names.append(part)
    return names


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--probes", default="all")
    parser.add_argument("--runtime-root", default=os.environ.get("MACOS27_RUNTIME_ROOT", "/opt/darling"))
    parser.add_argument("--out", required=True)
    parser.add_argument("--repeat", type=int, default=0, help="override every probe's repeat count")
    parser.add_argument("--timeout", type=int, default=0, help="override every probe's loader timeout")
    args = parser.parse_args()

    os.makedirs(args.out, exist_ok=True)
    runner = ProbeRunner(args.runtime_root, args.out)
    summary = {}
    for name in select_probes(args.probes):
        spec = PROBES[name]
        attempts = runner.run(name, spec, args.repeat or None, args.timeout or None)
        failing = [a.get("attempt") for a in attempts if a.get("failed")]
        summary[name] = {
            "attempts": len(attempts),
            "failing_attempts": failing,
            "repeat": args.repeat or spec["repeat"],
        }
        print(json.dumps({"probe_done": name, "attempts": len(attempts),
                          "failing": failing}, sort_keys=True), flush=True)
    with open(os.path.join(args.out, "summary.json"), "w", encoding="utf-8") as handle:
        json.dump(summary, handle, indent=1, sort_keys=True)
        handle.write("\n")
    print(json.dumps({"summary": summary}, sort_keys=True))


if __name__ == "__main__":
    main()
