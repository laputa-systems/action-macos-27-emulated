#!/usr/bin/env python3
"""Negative controls proving the evaluator rejects bad results, receipts and runs."""

import argparse
import base64
import contextlib
import csv
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import run

ROOT_DEFAULT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))


def read_tsv(path):
    with open(path, "r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def read_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def write_json(path, doc):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=2, sort_keys=True)
        f.write("\n")


def run_eval(root, args):
    p = subprocess.run(
        [sys.executable, os.path.join(root, "tools", "eval", "run.py")] + args,
        capture_output=True,
        text=True,
        cwd=root,
        timeout=120,
    )
    return p


def make_fake_launcher(path, body):
    with open(path, "w", encoding="utf-8") as f:
        f.write(body)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def make_native_oracle_gate_root(root, work, scope_rows):
    """Build a minimal evaluator root with only the scoped suite cases for gate controls."""
    troot = tempfile.mkdtemp(prefix="native-oracle-gate-", dir=work)
    os.makedirs(os.path.join(troot, "tools", "eval"))
    os.makedirs(os.path.join(troot, "runtime", "compat", "bin"))
    os.makedirs(os.path.join(troot, "probes", "oracle"))
    cases = os.path.join(troot, "campaign", "cases")
    os.makedirs(os.path.join(cases, "suites"))
    os.makedirs(os.path.join(cases, "oracle"))
    os.makedirs(os.path.join(troot, "campaign", "baseline"))
    shutil.copyfile(os.path.join(root, "tools", "eval", "run.py"), os.path.join(troot, "tools", "eval", "run.py"))
    shutil.copyfile(
        os.path.join(root, "runtime", "compat", "bin", "libdarwin27compat.dylib"),
        os.path.join(troot, "runtime", "compat", "bin", "libdarwin27compat.dylib"),
    )
    shutil.copyfile(os.path.join(root, "runtime", "compat", "binary.sha256"), os.path.join(troot, "runtime", "compat", "binary.sha256"))
    shutil.copyfile(os.path.join(root, "runtime", "compat", "scope.json"), os.path.join(troot, "runtime", "compat", "scope.json"))
    shutil.copyfile(os.path.join(root, "probes", "oracle", "identity.json"), os.path.join(troot, "probes", "oracle", "identity.json"))
    shutil.copyfile(os.path.join(root, "campaign", "cases", "native-oracle-scope.tsv"), os.path.join(cases, "native-oracle-scope.tsv"))
    for name, columns in (
        ("runtime.tsv", run.RUNTIME_COLUMNS),
        ("host.tsv", run.HOST_COLUMNS),
        ("cross.tsv", run.CROSS_COLUMNS),
        ("exclusions.tsv", run.EXCLUSION_COLUMNS),
        ("fixtures-manifest.tsv", ["path", "bytes", "sha256"]),
    ):
        with open(os.path.join(cases, name), "w", encoding="utf-8", newline="") as f:
            f.write("\t".join(columns) + "\n")
    wanted = {entry["case_id"] for entry in scope_rows}
    with open(os.path.join(root, "campaign", "cases", "suite.tsv"), encoding="utf-8", newline="") as f:
        source_rows = [r for r in csv.DictReader(f, delimiter="\t") if r["case_id"] in wanted]
    with open(os.path.join(cases, "suite.tsv"), "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=run.SUITE_COLUMNS, delimiter="\t", lineterminator="\n")
        w.writeheader()
        for row in source_rows:
            w.writerow({c: row.get(c, "") for c in run.SUITE_COLUMNS})
    for name, rel in (("oracle", "oracle"), ("suites", "suites")):
        with open(os.path.join(root, "campaign", "cases", name, "index.tsv"), encoding="utf-8", newline="") as f:
            reader = csv.reader(f, delimiter="\t")
            header = next(reader)
            rows = [row for row in reader if row and row[0] in wanted]
        with open(os.path.join(cases, rel, "index.tsv"), "w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f, delimiter="\t", lineterminator="\n")
            writer.writerow(header)
            writer.writerows(rows)
    for cid in sorted(wanted):
        shutil.copyfile(os.path.join(root, "campaign", "cases", "oracle", cid + ".json"), os.path.join(cases, "oracle", cid + ".json"))
        shutil.copyfile(os.path.join(root, "campaign", "cases", "suites", cid + ".json"), os.path.join(cases, "suites", cid + ".json"))
    write_json(
        os.path.join(troot, "campaign", "baseline", "baseline.json"),
        {"accepted": {"runtime": [], "host": [], "cross": [], "suite": []}},
    )
    return troot


class ReleaseResults(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(run.LEDGERS["suite"], encoding="utf-8") as ledger:
            cls.rows = {r["case_id"]: r for r in csv.DictReader(ledger, delimiter="\t")
                        if r["runner"] == "release_suite"}

    def produce(self, case, **fields):
        cid = f"xsh.release.{case}.v1"
        row = self.rows[cid]
        receipt, digest = run.load_oracle_receipt(cid)
        oracle = {cid: {"sha256": digest}}
        candidate = dict(case_id=cid, runner="release_suite", kind="release_suite",
                         target="candidate", status="pass_release", **fields)
        results = []
        with tempfile.TemporaryDirectory() as work:
            def evaluate():
                run.check_suite_case(row, SimpleNamespace(target="candidate"), oracle[cid], receipt, work, results)

            if case == "native_hardware":
                evaluate()
            else:
                with patch.object(run, "run_process", return_value={"rc": 0, "timed_out": False}), \
                        patch.object(run, "find_suite_entry", return_value=candidate):
                    evaluate()
        result, = results
        self.assertEqual(result["status"], "pass_release", result)
        self.assertEqual(run.valid_pass_for_result("suite", row, result, oracle), (True, ""))
        for key, value in fields.items():
            if key == "closure":
                self.assertTrue(result[key]["ok"])
                self.assertEqual(result[key]["dynamic_lookup_ordinal_imports"], 0)
            else:
                self.assertEqual(result[key], value)
        for key in fields:
            missing = result.copy()
            del missing[key]
            self.assertFalse(run.valid_pass_for_result("suite", row, missing, oracle)[0], key)
        self.assertFalse(run.valid_pass_for_result("suite", row, dict(result, status="pass_suite"), oracle)[0])
        if case == "native_hardware":
            result["closure"]["dynamic_lookup_ordinal_imports"] = 1
        elif case == "pipeline":
            result["build"]["artifacts"]["platform_archive"]["size"] = -1
        else:
            result["guest"]["startup"]["stdout_sha256"] = "0" * 64
        self.assertFalse(run.valid_pass_for_result("suite", row, result, oracle)[0])

    def test_pipeline(self):
        receipt, _ = run.load_oracle_receipt("xsh.release.pipeline.v1")
        groups = {name: item["count"] for name, item in receipt["oracle_entry"]["policy"]["allowlists"].items()}
        closure = {"ok": True, "dynamic_lookup_ordinal_imports": 0, "import_groups": groups}
        artifacts = {name: {"sha256": "a" * 64, "size": 1, "name": name}
                     for name in ("xsh", "xsht", "platform_archive", "core_archive", "SHA256SUMS")}
        self.produce("pipeline", build={"build_ok": True, "closure": {"xsh": closure, "xsht": closure},
                                        "artifacts": artifacts})

    def test_native_hardware(self):
        cid = "xsh.release.native_hardware.v1"
        receipt, _ = run.load_oracle_receipt(cid)
        native = receipt["oracle_entry"]["native"]
        self.produce("native_hardware", artifact_sha256=native["artifact_sha256"],
                     artifact_size=native["artifact_size"],
                     receipt_sha256=run.sha256_file(os.path.join(run.ORACLE_DIR, cid + ".release-receipt.json")),
                     closure={"ok": True, "dynamic_lookup_ordinal_imports": 0})

    def test_parity(self):
        receipt, _ = run.load_oracle_receipt("xsh.release.native_hardware.v1")
        native = receipt["oracle_entry"]["native"]
        guest = {key: native[key] for key in ("startup", "workload", "xshi_smoke")}
        checks = dict.fromkeys(("workload_exit_0", "workload_stdout_oracle", "startup_exit_0",
                                "xshi_smoke_ok", "workload_matches_native", "startup_matches_native",
                                "xshi_matches_native"), True)
        self.produce("parity", artifact_sha256=native["artifact_sha256"], guest=guest, checks=checks)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=ROOT_DEFAULT)
    args = ap.parse_args()
    root = os.path.abspath(args.root)
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(ReleaseResults)
    if not unittest.TextTestRunner().run(suite).wasSuccessful():
        return 1
    cases_dir = os.path.join(root, "campaign", "cases")
    baseline_path = os.path.join(root, "campaign", "baseline", "baseline.json")
    oracle_dir = os.path.join(cases_dir, "oracle")
    baseline = read_json(baseline_path)
    info = json.loads(run_eval(root, ["info"]).stdout)
    runtime_rows = {r["case_id"]: r for r in read_tsv(os.path.join(cases_dir, "runtime.tsv"))}
    case_id = "cli.macho.hello.v1"
    row = runtime_rows[case_id]
    receipt = read_json(os.path.join(oracle_dir, case_id + ".json"))
    receipt_sha = __import__("hashlib").sha256(open(os.path.join(oracle_dir, case_id + ".json"), "rb").read()).hexdigest()

    def base_results(entries, target="candidate"):
        return {
            "schema": "action-macos-27.results.v1",
            "target": target,
            "candidate_sha": "0" * 40,
            "corpus_sha256": info["corpus_sha256"],
            "evaluator_sha256": info["evaluator_sha256"],
            "results": entries,
        }

    def valid_pass_entry(cid=case_id, rec=None, rsha=None):
        rec = rec or receipt
        rsha = rsha or receipt_sha
        return {
            "case_id": cid,
            "status": "pass_native",
            "target": "candidate",
            "exit_code": rec["exit_code"],
            "signal": rec["signal"],
            "stdout_sha256": rec["stdout_sha256"],
            "stderr_sha256": rec["stderr_sha256"],
            "oracle_receipt_sha256": rsha,
            "fixture_sha256": runtime_rows[cid]["fixture_sha256"],
            "fixture_sha256_after": runtime_rows[cid]["fixture_sha256"],
            "compat_sha256": info["compat_sha256"],
            "error": "",
            "delegated": False,
        }

    def blocked_entry(cid):
        return {"case_id": cid, "status": "blocked", "target": "candidate", "error": "blocked", "delegated": False}

    controls = []
    work = tempfile.mkdtemp(prefix="f0-neg-")
    try:
        def ratchet_case(name, results_doc, baseline_doc=None, expect_err=None):
            rp = os.path.join(work, name + "-results.json")
            write_json(rp, results_doc)
            bp = baseline_path
            if baseline_doc is not None:
                bp = os.path.join(work, name + "-baseline.json")
                write_json(bp, baseline_doc)
            p = run_eval(root, ["ratchet", "--results", rp, "--baseline", bp])
            text = (p.stdout + p.stderr).lower()
            ok = p.returncode != 0 and (expect_err is None or expect_err in text)
            controls.append((name, ok, p.returncode, (p.stderr or p.stdout).strip()[:160]))

        base_with_one = json.loads(json.dumps(baseline))
        base_with_one["accepted"]["runtime"] = [case_id]

        ratchet_case("oracle_results_rejected", base_results([blocked_entry(case_id)], target="oracle"), expect_err="candidate results")
        ratchet_case("missing_accepted_case", base_results([blocked_entry("cli.macho.exit_zero.v1")]), base_with_one, expect_err="missing")
        dup = base_results([blocked_entry(case_id), blocked_entry(case_id)])
        ratchet_case("duplicate_case_id", dup, expect_err="duplicate")
        forged = valid_pass_entry()
        forged["oracle_receipt_sha256"] = "0" * 64
        ratchet_case("forged_receipt_hash", base_results([forged]), expect_err="forged")
        forged2 = valid_pass_entry()
        forged2["stdout_sha256"] = "0" * 64
        ratchet_case("forged_stdout_hash", base_results([forged2]), expect_err="forged")
        compat_forged = valid_pass_entry()
        compat_forged["compat_sha256"] = "0" * 64
        ratchet_case("forged_compat_digest", base_results([compat_forged]), base_with_one, expect_err="compat library digest")

        deleg = valid_pass_entry()
        deleg["delegated"] = True
        ratchet_case("hidden_delegation", base_results([deleg]), expect_err="delegated")
        wrong_status = valid_pass_entry()
        wrong_status["status"] = "delegated"
        wrong_status["delegated"] = False
        ratchet_case("delegated_not_accepted", base_results([wrong_status]), base_with_one, expect_err="no longer passes")
        forged_eval = base_results([valid_pass_entry()])
        forged_eval["evaluator_sha256"] = "forged"
        ratchet_case("forged_evaluator_digest", forged_eval, expect_err="evaluator_sha256 differs")
        null_sha = base_results([valid_pass_entry()])
        null_sha["candidate_sha"] = None
        ratchet_case("forged_null_candidate_sha", null_sha, expect_err="candidate_sha must be")
        bad_sha = base_results([valid_pass_entry()])
        bad_sha["candidate_sha"] = "not-a-sha"
        ratchet_case("forged_bad_candidate_sha", bad_sha, expect_err="candidate_sha must be")

        launcher_wrong = os.path.join(work, "launcher-wrong")
        make_fake_launcher(launcher_wrong, "#!/bin/sh\nprintf 'WRONG\\n'\nexit 0\n")
        out = os.path.join(work, "wrong-results.json")
        p = run_eval(root, ["check", "--cases", case_id, "--launcher", launcher_wrong, "--out", out, "--candidate-sha", "0" * 40])
        res = read_json(out)["results"][0]
        ok = p.returncode != 0 and res["status"] != "pass_native" and "stdout" in res.get("error", "")
        controls.append(("wrong_result", ok, p.returncode, res.get("error", "")[:160]))

        launcher_timeout = os.path.join(work, "launcher-timeout")
        make_fake_launcher(launcher_timeout, "#!/bin/sh\nexec sleep 30\n")
        out = os.path.join(work, "timeout-results.json")
        t0 = time.monotonic()
        p = run_eval(root, ["check", "--cases", case_id, "--launcher", launcher_timeout, "--out", out, "--timeout-override", "0.5", "--candidate-sha", "0" * 40])
        elapsed = time.monotonic() - t0
        res = read_json(out)["results"][0]
        ok = p.returncode != 0 and res["status"] != "pass_native" and "timeout" in res.get("error", "") and elapsed < 10
        controls.append(("timeout", ok, p.returncode, res.get("error", "")[:160]))

        out_exit = os.path.join(work, "exit-results.json")
        launcher_exit = os.path.join(work, "launcher-exit")
        make_fake_launcher(launcher_exit, "#!/bin/sh\nexit 0\n")
        p = run_eval(root, ["check", "--cases", "cli.macho.exit_nonzero.v1", "--launcher", launcher_exit, "--out", out_exit, "--candidate-sha", "0" * 40])
        res = read_json(out_exit)["results"][0]
        ok = p.returncode != 0 and res["status"] != "pass_native" and "exit_code" in res.get("error", "")
        controls.append(("incorrect_exit_status", ok, p.returncode, res.get("error", "")[:160]))

        out_stdout = os.path.join(work, "stdout-results.json")
        p = run_eval(root, ["check", "--cases", case_id, "--launcher", launcher_wrong, "--out", out_stdout, "--candidate-sha", "0" * 40])
        res = read_json(out_stdout)["results"][0]
        ok = p.returncode != 0 and res["status"] != "pass_native" and "stdout" in res.get("error", "")
        controls.append(("wrong_stdout", ok, p.returncode, res.get("error", "")[:160]))

        out_sub = os.path.join(work, "sub-results.json")
        launcher_sub = os.path.join(work, "launcher-sub")
        out_b64 = receipt["stdout_b64"]
        err_b64 = receipt["stderr_b64"]
        sub_body = (
            "#!/usr/bin/env python3\n"
            "import base64, os, shutil, sys\n"
            "shutil.copyfile('./malformed/elf_stub.bin', './bin/hello')\n"
            f"sys.stdout.buffer.write(base64.b64decode({out_b64!r}))\n"
            f"sys.stderr.buffer.write(base64.b64decode({err_b64!r}))\n"
            f"sys.exit({receipt['exit_code'] or 0})\n"
        )
        make_fake_launcher(launcher_sub, sub_body)
        p = run_eval(root, ["check", "--cases", case_id, "--launcher", launcher_sub, "--out", out_sub, "--candidate-sha", "0" * 40])
        res = read_json(out_sub)["results"][0]
        ok = p.returncode != 0 and res["status"] != "pass_native" and "fixture_modified_or_substituted" in res.get("error", "")
        controls.append(("substituted_binary", ok, p.returncode, res.get("error", "")[:160]))

        aux_id = "cli.macho.dylib_rpath.v1"
        aux_rec = read_json(os.path.join(oracle_dir, aux_id + ".json"))
        launcher_aux = os.path.join(work, "launcher-aux")
        aux_body = (
            "#!/usr/bin/env python3\n"
            "import base64, shutil, sys\n"
            "open('./bin/libprobe.dylib', 'wb').write(b'FORGED-DYLIB' + b'0' * 64)\n"
            f"sys.stdout.buffer.write(base64.b64decode({aux_rec['stdout_b64']!r}))\n"
            f"sys.stderr.buffer.write(base64.b64decode({aux_rec['stderr_b64']!r}))\n"
            f"sys.exit({aux_rec['exit_code'] or 0})\n"
        )
        make_fake_launcher(launcher_aux, aux_body)
        out_aux = os.path.join(work, "aux-results.json")
        p = run_eval(root, ["check", "--cases", aux_id, "--launcher", launcher_aux, "--out", out_aux, "--candidate-sha", "0" * 40])
        res = read_json(out_aux)["results"][0]
        ok = p.returncode != 0 and res["status"] != "pass_native" and "fixture_modified_or_substituted" in res.get("error", "")
        controls.append(("aux_file_substitution", ok, p.returncode, res.get("error", "")[:160]))

        launcher_fake_timeout = os.path.join(work, "launcher-fake-timeout")
        make_fake_launcher(launcher_fake_timeout, "#!/bin/sh\nexit 124\n")
        host_driver_py = os.path.join(root, "tools", "eval", "host_cases.py")
        p = subprocess.run(
            [sys.executable, host_driver_py, "--driver", "fixture_timeout",
             "--spec", json.dumps({"fixture": "bin/hang_probe", "timeout": 5}),
             "--expect", "{}", "--launcher", launcher_fake_timeout],
            capture_output=True, text=True, cwd=root, timeout=60,
        )
        res = json.loads(p.stdout) if p.stdout.strip().startswith("{") else {}
        ok = p.returncode != 0 and res.get("status") != "pass_host" and res.get("checks", {}).get("waited_for_timeout") is False
        controls.append(("fake_timeout_exit", ok, p.returncode, res.get("error", "")[:160]))

        self_id = "cli.macho.self_hash.v1"
        self_rec = read_json(os.path.join(oracle_dir, self_id + ".json"))
        self_receipt_sha = __import__("hashlib").sha256(open(os.path.join(oracle_dir, self_id + ".json"), "rb").read()).hexdigest()
        launcher_self = os.path.join(work, "launcher-self")
        make_fake_launcher(launcher_self, "#!/bin/sh\nprintf 'size=1\\nsha256=0000000000000000000000000000000000000000000000000000000000000000\\n'\nexit 0\n")
        out_self = os.path.join(work, "self-results.json")
        p = run_eval(root, ["check", "--cases", self_id, "--launcher", launcher_self, "--out", out_self, "--candidate-sha", "0" * 40])
        res = read_json(out_self)["results"][0]
        ok = p.returncode != 0 and res["status"] != "pass_native" and "stdout" in res.get("error", "")
        controls.append(("self_hash_substitution", ok, p.returncode, res.get("error", "")[:160]))

        gate_base_one = json.loads(json.dumps(base_with_one))
        gate_bp = os.path.join(work, "gate-baseline.json")
        write_json(gate_bp, gate_base_one)
        gate_rp = os.path.join(work, "gate-results.json")
        write_json(gate_rp, base_results([blocked_entry(case_id)]))
        p = run_eval(root, ["gate", "--phase", "F2", "--results", gate_rp, "--baseline", gate_bp])
        gate_doc = json.loads(p.stdout) if p.stdout.strip().startswith("{") else {}
        missing_f2 = gate_doc.get("missing") or []
        ok = (
            p.returncode != 0
            and gate_doc.get("gate") == "fail"
            and bool(gate_doc.get("failing"))
            and any(cid in missing_f2 for cid in ("cli.process.pty.v1", "cli.pagesize.query.v1", "cli.xsh.prebuilt_smoke.v1"))
        )
        controls.append(("gate_rejects_failing_closing_set", ok, p.returncode, (p.stdout or p.stderr).strip()[:160]))

        stale = base_results([valid_pass_entry()])
        stale["corpus_sha256"] = "0" * 64
        stale_rp = os.path.join(work, "gate-stale.json")
        write_json(stale_rp, stale)
        p = run_eval(root, ["gate", "--phase", "F2", "--results", stale_rp, "--baseline", gate_bp])
        ok = p.returncode != 0 and "corpus" in (p.stdout + p.stderr).lower()
        controls.append(("gate_rejects_stale_corpus", ok, p.returncode, (p.stderr or p.stdout).strip()[:160]))

        enosys_id = "cli.fs.errno.v1"
        enosys_rec = read_json(os.path.join(oracle_dir, enosys_id + ".json"))
        enosys_stdout = base64.b64decode(enosys_rec["stdout_b64"]).decode("utf-8")
        enosys_fake = "\n".join(
            (line.split("=", 1)[0] + "=0" if line.endswith(".errno=2") else line) for line in enosys_stdout.split("\n")
        )
        launcher_enosys = os.path.join(work, "launcher-enosys")
        enosys_body = (
            "#!/usr/bin/env python3\n"
            "import base64, sys\n"
            f"sys.stdout.buffer.write(base64.b64decode({base64.b64encode(enosys_fake.encode()).decode()!r}))\n"
            f"sys.stderr.buffer.write(base64.b64decode({enosys_rec['stderr_b64']!r}))\n"
            f"sys.exit({enosys_rec['exit_code'] or 0})\n"
        )
        make_fake_launcher(launcher_enosys, enosys_body)
        out_enosys = os.path.join(work, "enosys-results.json")
        p = run_eval(root, ["check", "--cases", enosys_id, "--launcher", launcher_enosys, "--out", out_enosys, "--candidate-sha", "0" * 40])
        res = read_json(out_enosys)["results"][0]
        ok = p.returncode != 0 and res["status"] != "pass_native" and "stdout" in res.get("error", "")
        controls.append(("enosys_as_success_rejected", ok, p.returncode, res.get("error", "")[:160]))

        compat_lib = os.path.join(root, "runtime", "compat", "bin", "libdarwin27compat.dylib")
        compat_sha = os.path.join(root, "runtime", "compat", "binary.sha256")
        swap_dir = os.path.join(work, "compat-swap")
        os.makedirs(os.path.join(swap_dir, "bin"), exist_ok=True)
        shutil.copyfile(compat_sha, os.path.join(swap_dir, "binary.sha256"))
        with open(compat_lib, "rb") as src_f, open(os.path.join(swap_dir, "bin", "libdarwin27compat.dylib"), "wb") as dst_f:
            dst_f.write(src_f.read())
            dst_f.write(b"TAMPERED")
        swap_case = os.path.join(work, "swap-case")
        os.makedirs(os.path.join(swap_case, "bin"), exist_ok=True)
        shutil.copyfile(os.path.join(root, "campaign", "cases", "fixtures", "bin", "hello"), os.path.join(swap_case, "bin", "hello"))
        loader_py = os.path.join(root, "runtime", "loader", "loader.py")
        p = subprocess.run(
            [sys.executable, loader_py, "--runtime-root", os.path.join(work, "no-runtime"), "--case-dir", swap_case,
             "--timeout", "5", "--compat-lib", os.path.join(swap_dir, "bin", "libdarwin27compat.dylib"), "--", "./bin/hello"],
            capture_output=True, text=True, cwd=root, timeout=60,
        )
        ok = p.returncode == 8 and "compat" in p.stderr.lower() and "digest mismatch" in p.stderr.lower()
        controls.append(("swapped_compat_dylib_rejected", ok, p.returncode, p.stderr.strip()[:160]))

        cross_rows = {r["case_id"]: r for r in read_tsv(os.path.join(cases_dir, "cross.tsv"))}
        cross_id = "build.c_project.hello.v1"
        cross_row = cross_rows[cross_id]
        cross_rec = read_json(os.path.join(oracle_dir, cross_id + ".json"))
        idx_rows = {r["case_id"]: r for r in read_tsv(os.path.join(oracle_dir, "index.tsv"))}
        cross_rsha = idx_rows[cross_id]["sha256"]

        def cross_pass_entry():
            artifact = "a" * 64
            return {
                "case_id": cross_id,
                "status": "pass_cross",
                "target": "candidate",
                "exit_code": cross_rec["exit_code"],
                "signal": cross_rec["signal"],
                "stdout_sha256": cross_rec["stdout_sha256"],
                "stderr_sha256": cross_rec["stderr_sha256"],
                "oracle_receipt_sha256": cross_rsha,
                "contract_sha256": __import__("hashlib").sha256(cross_row["oracle_receipt"].encode()).hexdigest(),
                "source_manifest_sha256": cross_row["source_manifest_sha256"],
                "artifact_macho_verified": True,
                "artifact_sha256": artifact,
                "artifact_sha256_after": artifact,
                "compat_sha256": info["compat_sha256"],
                "compat_page_size_scope": info.get("compat_page_size_scope"),
                "error": "",
                "delegated": False,
            }

        base_cross = json.loads(json.dumps(baseline))
        base_cross["accepted"] = {"runtime": [], "host": [], "cross": [cross_id]}

        elf_sub = cross_pass_entry()
        elf_sub["artifact_macho_verified"] = False
        ratchet_case("cross_elf_substitution_rejected", base_results([elf_sub]), base_cross, expect_err="is not verified arm64 mach-o")

        swapped = cross_pass_entry()
        swapped["artifact_sha256_after"] = "b" * 64
        ratchet_case("cross_artifact_swapped_rejected", base_results([swapped]), base_cross, expect_err="modified or substituted")

        cross_stdout = cross_pass_entry()
        cross_stdout["stdout_sha256"] = "0" * 64
        ratchet_case("cross_forged_stdout_rejected", base_results([cross_stdout]), expect_err="forged")

        cross_receipt = cross_pass_entry()
        cross_receipt["oracle_receipt_sha256"] = "0" * 64
        ratchet_case("cross_forged_receipt_rejected", base_results([cross_receipt]), expect_err="forged receipt")

        cross_delegated = cross_pass_entry()
        cross_delegated["delegated"] = True
        ratchet_case("cross_delegated_rejected", base_results([cross_delegated]), expect_err="delegated")

        cross_blocked = {"case_id": cross_id, "status": "blocked", "target": "candidate", "error": "cross_toolchain_not_qualified", "delegated": False}
        ratchet_case("cross_blocked_does_not_count", base_results([cross_blocked]), base_cross, expect_err="regression")

        src_mismatch = cross_pass_entry()
        src_mismatch["source_manifest_sha256"] = "0" * 64
        ratchet_case("cross_source_manifest_mismatch_rejected", base_results([src_mismatch]), expect_err="source manifest digest mismatch")

        kind_probe = os.path.join(work, "artifact-kind")
        os.makedirs(kind_probe, exist_ok=True)
        for name, blob in (
            ("host_elf", b"\x7fELF" + b"\x02\x01\x01\x00" + b"\x00" * 24),
            ("x86_macho", b"\xcf\xfa\xed\xfe" + (0x01000007).to_bytes(4, "little") + b"\x00" * 4 + (2).to_bytes(4, "little") + b"\x00" * 16),
            ("arm64_macho", b"\xcf\xfa\xed\xfe" + (0x0100000C).to_bytes(4, "little") + b"\x00" * 4 + (2).to_bytes(4, "little") + b"\x00" * 16),
        ):
            with open(os.path.join(kind_probe, name), "wb") as f:
                f.write(blob)
        run_py = os.path.join(root, "tools", "eval", "run.py")
        probe = subprocess.run(
            [sys.executable, "-c",
             "import importlib.util, sys; spec=importlib.util.spec_from_file_location('run', sys.argv[1]); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m); print(','.join(m.artifact_kind(p) for p in sys.argv[2:]))",
             run_py, os.path.join(kind_probe, "host_elf"), os.path.join(kind_probe, "x86_macho"), os.path.join(kind_probe, "arm64_macho")],
            capture_output=True, text=True, cwd=root, timeout=60,
        )
        ok = probe.returncode == 0 and probe.stdout.strip() == "elf,macho_other,macho_arm64"
        controls.append(("cross_host_elf_and_wrong_arch_rejected", ok, probe.returncode, probe.stdout.strip()[:160]))

        suite_rows_all = read_tsv(os.path.join(cases_dir, "suite.tsv"))
        suite_id = None
        for r in suite_rows_all:
            if r["runner"] == "xsh_suite":
                suite_id = r["case_id"]
                break
        if suite_id is not None:
            srow = {r["case_id"]: r for r in suite_rows_all}[suite_id]
            srec = read_json(os.path.join(oracle_dir, suite_id + ".json"))
            srsha = __import__("hashlib").sha256(open(os.path.join(oracle_dir, suite_id + ".json"), "rb").read()).hexdigest()
            idx_rows_all = {r["case_id"]: r for r in read_tsv(os.path.join(oracle_dir, "index.tsv"))}

            def suite_pass_entry():
                return {
                    "case_id": suite_id,
                    "kind": "suite",
                    "runner": "xsh_suite",
                    "shard": srow["shard"],
                    "profile": srow["profile"],
                    "target": "candidate",
                    "execution": "guest",
                    "status": "pass_suite",
                    "manifest_sha256": srow["manifest_sha256"],
                    "oracle_receipt_sha256": srsha,
                    "contract_sha256": __import__("hashlib").sha256(srow["oracle_receipt"].encode()).hexdigest(),
                    "compat_sha256": info["compat_sha256"],
                    "compat_page_size_scope": info.get("compat_page_size_scope"),
                    "error": "",
                    "delegated": False,
                    "test_ids_sha256": srec["oracle_entry"].get("test_ids_sha256"),
                    "counts": {"passed": 1, "failed": 0, "skipped": 0, "timed_out": 0, "cancelled": 0, "not_executed": 0, "missing": 0, "extra": 0},
                    "failed_ids": [],
                    "missing_ids": [],
                    "extra_ids": [],
                }

            base_suite = json.loads(json.dumps(baseline))
            base_suite["accepted"] = {"runtime": [], "host": [], "cross": [], "suite": [suite_id]}

            hostrun = suite_pass_entry()
            hostrun["execution"] = "host"
            ratchet_case("suite_host_run_rejected", base_results([hostrun]), base_suite, expect_err="did not execute in the guest")

            missing_ids = suite_pass_entry()
            missing_ids["missing_ids"] = ["x::missing"]
            ratchet_case("suite_missing_test_id_rejected", base_results([missing_ids]), base_suite, expect_err="missing/extra")

            failed_counts = suite_pass_entry()
            failed_counts["counts"] = dict(failed_counts["counts"], failed=1)
            ratchet_case("suite_failed_count_rejected", base_results([failed_counts]), base_suite, expect_err="counts report failed")

            failed_ids = suite_pass_entry()
            failed_ids["failed_ids"] = ["x::untested"]
            failed_ids["counts"] = dict(failed_ids["counts"], failed=1)
            ratchet_case("suite_failed_id_not_in_oracle_rejected", base_results([failed_ids]), base_suite, expect_err="candidate failed test ids the oracle passed")

            forged_suite_stdout = suite_pass_entry()
            forged_suite_stdout["oracle_receipt_sha256"] = "0" * 64
            ratchet_case("suite_forged_receipt_rejected", base_results([forged_suite_stdout]), expect_err="forged receipt")

            forged_manifest = suite_pass_entry()
            forged_manifest["manifest_sha256"] = "0" * 64
            ratchet_case("suite_forged_manifest_rejected", base_results([forged_manifest]), expect_err="manifest digest mismatch")

            suite_deleg = suite_pass_entry()
            suite_deleg["delegated"] = True
            ratchet_case("suite_delegated_rejected", base_results([suite_deleg]), expect_err="delegated")

            suite_blocked = {"case_id": suite_id, "status": "blocked", "target": "candidate", "error": "no_backend", "delegated": False}
            ratchet_case("suite_blocked_does_not_count", base_results([suite_blocked]), base_suite, expect_err="regression")

        release_id = "xsh.release.native_hardware.v1"
        release_row = {r["case_id"]: r for r in suite_rows_all}.get(release_id)
        if release_row is not None:
            rel_rec = read_json(os.path.join(oracle_dir, release_id + ".json"))
            rel_rsha = __import__("hashlib").sha256(open(os.path.join(oracle_dir, release_id + ".json"), "rb").read()).hexdigest()
            rel_entry = suite_pass_entry()
            rel_entry.update({
                "case_id": release_id,
                "runner": "release_suite",
                "shard": release_row["shard"],
                "profile": release_row["profile"],
                "manifest_sha256": release_row["manifest_sha256"],
                "oracle_receipt_sha256": rel_rsha,
                "contract_sha256": __import__("hashlib").sha256(release_row["oracle_receipt"].encode()).hexdigest(),
                "status": "pass_release",
                "test_ids_sha256": rel_rec["oracle_entry"].get("test_ids_sha256"),
                "artifact_sha256": "0" * 64,
                "artifact_size": rel_rec["oracle_entry"].get("artifact_size"),
                "closure": {"ok": True, "dynamic_lookup_ordinal_imports": 0},
            })
            rel_entry.pop("execution", None)
            rel_entry.pop("counts", None)
            rel_entry.pop("failed_ids", None)
            rel_entry.pop("missing_ids", None)
            rel_entry.pop("extra_ids", None)
            rel_base = json.loads(json.dumps(baseline))
            rel_base["accepted"] = {"runtime": [], "host": [], "cross": [], "suite": [release_id]}
            ratchet_case("release_artifact_sha_mismatch_rejected", base_results([rel_entry]), rel_base, expect_err="artifact sha256 differs")
            bad_status = json.loads(json.dumps(rel_entry))
            bad_status["status"] = "incorrect"
            ratchet_case("release_non_pass_status_rejected", base_results([bad_status]), rel_base, expect_err="status is not pass_release")

        badcert_id = "cli.net.https_badcert.v1"
        badcert_path = os.path.join(oracle_dir, badcert_id + ".json")
        badcert_rec = read_json(badcert_path)
        badcert_rsha = __import__("hashlib").sha256(open(badcert_path, "rb").read()).hexdigest()
        bypass_stdout = b"badcert_curl_exit=0\nbadcert_ssl_verify_result=0\nbadcert_rejected=0\n"
        bypass = valid_pass_entry(cid=badcert_id, rec=badcert_rec, rsha=badcert_rsha)
        bypass["stdout_sha256"] = __import__("hashlib").sha256(bypass_stdout).hexdigest()
        ratchet_case("tls_verification_bypass_rejected", base_results([bypass]), expect_err="forged result: stdout hash differs")

        # Native-oracle scope record: listed IDs are allowed to fail and reported alongside.
        native_scope = run.read_native_oracle_scope()
        scope_by_case = {}
        for entry in native_scope:
            scope_by_case.setdefault(entry["case_id"], []).append(entry["test_id"])
        if native_scope:
            native_root = make_native_oracle_gate_root(root, work, native_scope)
            info_p = run_eval(native_root, ["info"])
            native_info = json.loads(info_p.stdout) if info_p.stdout.strip().startswith("{") else {}
            with open(os.path.join(native_root, "campaign", "cases", "suite.tsv"), encoding="utf-8", newline="") as f:
                native_rows = {r["case_id"]: r for r in csv.DictReader(f, delimiter="\t")}
            with open(os.path.join(native_root, "campaign", "cases", "oracle", "index.tsv"), encoding="utf-8", newline="") as f:
                native_idx = {r["case_id"]: r for r in csv.DictReader(f, delimiter="\t")}
            manifest_ids = {}
            for cid in scope_by_case:
                with open(os.path.join(native_root, "campaign", "cases", "suites", cid + ".json"), encoding="utf-8") as f:
                    manifest_ids[cid] = json.load(f)["test_ids"]

            def unlisted_id(cid):
                allowed = set(scope_by_case[cid])
                return next(tid for tid in manifest_ids[cid] if tid not in allowed)

            def native_result_entry(cid, failed_ids):
                row = native_rows[cid]
                entry = {
                    "case_id": cid,
                    "kind": "suite",
                    "runner": row["runner"],
                    "shard": row["shard"],
                    "profile": row["profile"],
                    "target": "candidate",
                    "status": "pass_suite",
                    "manifest_sha256": row["manifest_sha256"],
                    "oracle_receipt_sha256": native_idx[cid]["sha256"],
                    "contract_sha256": __import__("hashlib").sha256(row["oracle_receipt"].encode()).hexdigest(),
                    "compat_sha256": native_info["compat_sha256"],
                    "error": "",
                    "delegated": False,
                    "failed_ids": list(failed_ids),
                    "missing_ids": [],
                    "extra_ids": [],
                }
                if row["runner"] == "xsh_suite":
                    entry["execution"] = "guest"
                    entry["counts"] = {
                        "passed": 1,
                        "failed": len(failed_ids),
                        "skipped": 0,
                        "timed_out": 0,
                        "cancelled": 0,
                        "not_executed": 0,
                        "missing": 0,
                        "extra": 0,
                    }
                return entry

            def native_gate(entries):
                rp = os.path.join(work, "native-oracle-gate-results.json")
                write_json(rp, {
                    "schema": "action-macos-27.results.v1",
                    "target": "candidate",
                    "candidate_sha": "0" * 40,
                    "corpus_sha256": native_info["corpus_sha256"],
                    "evaluator_sha256": native_info["evaluator_sha256"],
                    "results": entries,
                })
                p = run_eval(native_root, ["gate", "--phase", "F4", "--results", rp])
                doc = json.loads(p.stdout) if p.stdout.strip().startswith("{") else {}
                return p, doc

            p, doc = native_gate([native_result_entry(cid, scope_by_case[cid][:1]) for cid in sorted(scope_by_case)])
            ok = (
                p.returncode == 0
                and doc.get("gate") == "ok"
                and doc.get("passed") == len(scope_by_case)
                and doc.get("failing") == []
                and "host_provisioning" in doc
                and len(doc.get("native_oracle") or []) == len(native_scope)
                and all(
                    e.get("status") == "failed" and e.get("pass") is True and e.get("case_id") in scope_by_case
                    for e in doc.get("native_oracle") or []
                )
            )
            controls.append(("native_oracle_listed_failure_passes_and_reported_alongside", ok, p.returncode, json.dumps(doc, sort_keys=True)[:160]))

            p, doc = native_gate([native_result_entry(cid, []) for cid in sorted(scope_by_case)])
            ok = (
                p.returncode == 0
                and doc.get("gate") == "ok"
                and len(doc.get("native_oracle") or []) == len(native_scope)
                and all(e.get("status") == "passed" and e.get("pass") is True for e in doc.get("native_oracle") or [])
            )
            controls.append(("native_oracle_listed_pass_reported", ok, p.returncode, json.dumps(doc.get("native_oracle"), sort_keys=True)[:160]))

            unlisted_ok = True
            unlisted_rc = 0
            unlisted_detail = ""
            for cid in sorted(scope_by_case):
                entries = []
                for other in sorted(scope_by_case):
                    if other == cid:
                        entries.append(native_result_entry(other, [unlisted_id(other)]))
                    else:
                        entries.append(native_result_entry(other, scope_by_case[other][:1]))
                p, doc = native_gate(entries)
                failing_ids = [f.get("case_id") for f in doc.get("failing") or []]
                flagged = [e for e in doc.get("native_oracle") or [] if e.get("case_id") == cid]
                if not (
                    p.returncode != 0
                    and doc.get("gate") == "fail"
                    and failing_ids == [cid]
                    and all(e.get("pass") is False for e in flagged)
                ):
                    unlisted_ok = False
                unlisted_rc = max(unlisted_rc, p.returncode)
                unlisted_detail = json.dumps(doc.get("failing"), sort_keys=True)[:160]
            controls.append(("native_oracle_unlisted_failure_fails_gate", unlisted_ok, unlisted_rc, unlisted_detail))

            def candidate_suite_result(cid, failed_tid):
                row = {r["case_id"]: r for r in read_tsv(os.path.join(cases_dir, "suite.tsv"))}[cid]
                rec = read_json(os.path.join(oracle_dir, cid + ".json"))
                oracle_entry = {cid: {"sha256": native_idx[cid]["sha256"]}}
                cand = json.loads(json.dumps(rec["oracle_entry"]))
                cand.update({"status": "incorrect", "target": "candidate"})
                if row["runner"] == "xsh_suite":
                    cand.update({"execution": "guest", "error": ""})
                    cand["per_test"][failed_tid] = "failed"
                    cand["failed_ids"] = [failed_tid]
                    cand["counts"] = dict(cand["counts"], passed=cand["counts"]["passed"] - 1, failed=1)
                    for run_entry in cand.get("runs") or []:
                        if run_entry.get("key") == "xsh":
                            run_entry["exit_code"] = 101
                    runner_rc = 0
                else:
                    cand["error"] = "hook_release mismatch"
                    cand["test_ids"][failed_tid] = "failed"
                    counts = run.suite_summary_counts(cand["test_summary"])
                    cand["test_summary"] = (
                        f"test result: FAILED. {counts['passed'] - 1} passed; {counts['failed'] + 1} failed; "
                        f"{counts['ignored']} ignored; {counts['measured']} measured; {counts['filtered']} filtered out; finished in 0.30s"
                    )
                    for cmd in cand.get("commands") or []:
                        if cmd.get("step") == "cargo_test":
                            cmd["rc"] = 101
                    runner_rc = 1
                holder = []
                with tempfile.TemporaryDirectory(dir=work) as cwork, \
                        patch.object(run, "run_process", return_value={"rc": runner_rc, "timed_out": False, "stderr": b""}), \
                        patch.object(run, "find_suite_entry", return_value=cand):
                    run.check_suite_case(row, SimpleNamespace(target="candidate"), oracle_entry[cid], rec, cwork, holder)
                result, = holder
                return row, oracle_entry, result

            listed_suite_ok = True
            listed_suite_detail = ""
            unlisted_suite_ok = True
            unlisted_suite_detail = ""
            for cid in sorted(scope_by_case):
                listed_tid = scope_by_case[cid][0]
                row, oracle_entry, result = candidate_suite_result(cid, listed_tid)
                good, why = run.valid_pass_for_result("suite", row, result, oracle_entry)
                if not (
                    result.get("status") == "pass_suite"
                    and result.get("error") == ""
                    and listed_tid in (result.get("failed_ids") or [])
                    and (good, why) == (True, "")
                ):
                    listed_suite_ok = False
                listed_suite_detail = f"{cid}: status={result.get('status')} failed_ids={result.get('failed_ids')} why={why}"
                row, oracle_entry, result = candidate_suite_result(cid, unlisted_id(cid))
                if result.get("status") != "incorrect" or not result.get("error"):
                    unlisted_suite_ok = False
                unlisted_suite_detail = f"{cid}: status={result.get('status')} error={result.get('error')}"[:160]
            controls.append(("native_oracle_check_suite_case_listed_failure_passes", listed_suite_ok, 0, listed_suite_detail[:160]))
            controls.append(("native_oracle_check_suite_case_unlisted_failure_rejected", unlisted_suite_ok, 0, unlisted_suite_detail))

            def preflight_with_scope(variant, expected):
                sp = os.path.join(work, "native-oracle-scope-malformed.tsv")
                if isinstance(variant, str):
                    with open(sp, "w", encoding="utf-8") as f:
                        f.write(variant)
                else:
                    with open(sp, "w", encoding="utf-8", newline="") as f:
                        w = csv.DictWriter(f, fieldnames=run.NATIVE_ORACLE_COLUMNS, delimiter="\t", lineterminator="\n")
                        w.writeheader()
                        for row in variant:
                            w.writerow({c: row.get(c, "") for c in run.NATIVE_ORACLE_COLUMNS})
                buf = io.StringIO()
                with patch.object(run, "NATIVE_ORACLE_SCOPE", sp), contextlib.redirect_stdout(buf):
                    rc = run.cmd_preflight(SimpleNamespace(require_host_drivers=False, skip_negative_controls=True))
                out = buf.getvalue()
                return rc != 0 and expected in out, rc, out[-160:]

            unknown_case = [dict(r) for r in native_scope]
            unknown_case[0]["case_id"] = "no.such.suite.case.v1"
            unknown_test = [dict(r) for r in native_scope]
            unknown_test[0]["test_id"] = unknown_test[0]["test_id"] + "_not_a_real_test"
            duplicate = [dict(r) for r in native_scope] + [dict(native_scope[0])]
            extra_column = "\t".join(run.NATIVE_ORACLE_COLUMNS + ["extra"]) + "\n"
            for name, variant, expected in (
                ("native_oracle_preflight_rejects_unknown_case", unknown_case, "unknown suite case"),
                ("native_oracle_preflight_rejects_unknown_test_id", unknown_test, "not in frozen manifest"),
                ("native_oracle_preflight_rejects_duplicate", duplicate, "duplicate native-oracle entry"),
                ("native_oracle_preflight_rejects_unknown_field", extra_column, "unexpected native-oracle scope columns"),
            ):
                ok, rc, detail = preflight_with_scope(variant, expected)
                controls.append((name, ok, rc, detail))

        # Typed work tickets: a recorded reservation blocks duplicate dispatch for that unit only.
        def ticket_root(tickets):
            troot = tempfile.mkdtemp(prefix="f0-tickets-", dir=work)
            eval_dir = os.path.join(troot, "tools", "eval")
            os.makedirs(eval_dir)
            shutil.copyfile(os.path.join(root, "tools", "eval", "run.py"), os.path.join(eval_dir, "run.py"))
            os.makedirs(os.path.join(troot, "campaign"))
            shutil.copyfile(
                os.path.join(root, "campaign", "approved.tsv"),
                os.path.join(troot, "campaign", "approved.tsv"),
            )
            tdir = os.path.join(troot, "work", "tickets")
            os.makedirs(tdir)
            for doc in tickets:
                write_json(os.path.join(tdir, doc["ref"]["id"] + ".json"), doc)
            return troot

        def ticket_doc(tid, legacy, reservation=False, scope=None):
            doc = {
                "kind": "ticket", "version": 2,
                "ref": {"repo": "laputa-systems/action-macos-27-emulated", "id": tid}, "campaign": "darwin-ci",
                "title": f"{legacy}: typed ticket control", "state": "open", "priority": "P1",
                "scope": scope or ["runtime/fs"], "depends_on": [], "capabilities": [],
                "problem": "control", "recommendation": "control", "done_when": ["control"],
            }
            if reservation:
                doc["problem"] = (
                    "control. Reservation: base_sha=" + "a" * 40 + " scope=" + ",".join(doc["scope"])
                    + " worker=thread:control expires_at=2027-01-01T18:00:00Z."
                )
            return doc

        claimed_root = ticket_root([ticket_doc("AMAC-1", "F4-01", reservation=True)])
        p = run_eval(claimed_root, ["next"])
        ok = (
            p.returncode == 2 and "ACTIVE_CLAIMS: F4-01(runtime/fs)" in p.stdout
            and "STOP: claimed units still open (F4-01)" in p.stdout and "NEXT " not in p.stdout
        )
        controls.append(("claimed_reservation_blocks_dispatch", ok, p.returncode, p.stdout.strip()[:160]))

        mixed_root = ticket_root([
            ticket_doc("AMAC-1", "F4-01", reservation=True), ticket_doc("AMAC-2", "F4-02"),
        ])
        p = run_eval(mixed_root, ["next"])
        ok = p.returncode == 0 and p.stdout.startswith("NEXT F4-02 ") and "F4-01" not in p.stdout.splitlines()[0]
        controls.append(("claim_does_not_block_other_ready_unit", ok, p.returncode, p.stdout.strip()[:160]))

        bad_root = ticket_root([ticket_doc("AMAC-1", "F4-01", reservation=True)])
        bad_path = os.path.join(bad_root, "work", "tickets", "AMAC-1.json")
        bad_doc = read_json(bad_path)
        bad_doc["problem"] = bad_doc["problem"].replace("scope=runtime/fs", "scope=runtime/loader")
        write_json(bad_path, bad_doc)
        p = run_eval(bad_root, ["next"])
        ok = p.returncode != 0 and "reservation scope differs from ticket scope" in (p.stdout + p.stderr)
        controls.append(("reservation_scope_mismatch_rejected", ok, p.returncode, (p.stderr or p.stdout).strip()[:160]))
    finally:
        shutil.rmtree(work, ignore_errors=True)

    failed = [name for name, ok, _, _ in controls if not ok]
    for name, ok, rc, detail in controls:
        print(f"CONTROL {'ok' if ok else 'FAIL'}: {name} rc={rc} {detail}")
    print(f"negative controls: {len(controls) - len(failed)}/{len(controls)} rejected bad conditions")
    if failed:
        print("FAILED CONTROLS: " + ", ".join(failed), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
