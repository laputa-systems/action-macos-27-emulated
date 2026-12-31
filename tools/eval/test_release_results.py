"""Exercise the release runner boundary with the frozen oracle receipts."""

import csv
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import run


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


if __name__ == "__main__":
    unittest.main()
