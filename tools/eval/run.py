#!/usr/bin/env python3
"""Executable evaluation loop for the action-macos-27-emulated campaign.

Subcommands: manifest, oracle, baseline, check, ratchet, status, next, preflight.
The evaluator owns the oracle receipts, candidate result validation and ratchet.
"""

import argparse
import base64
import csv
import fnmatch
import hashlib
import json
import os
import re
import shlex
import shutil
import struct
import signal
import subprocess
import sys
import tempfile
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
CASES_DIR = os.path.join(ROOT, "campaign", "cases")
FIXTURES_DIR = os.path.join(CASES_DIR, "fixtures")
ORACLE_DIR = os.path.join(CASES_DIR, "oracle")
ORACLE_INDEX = os.path.join(ORACLE_DIR, "index.tsv")
FIXTURES_MANIFEST = os.path.join(CASES_DIR, "fixtures-manifest.tsv")
BASELINE_DIR = os.path.join(ROOT, "campaign", "baseline")
BASELINE_FILE = os.path.join(BASELINE_DIR, "baseline.json")
WORK_TICKETS = os.path.join(ROOT, "work", "tickets")
TICKET_REPO = "laputa-systems/action-macos-27-emulated"
APPROVED = os.path.join(ROOT, "campaign", "approved.tsv")
IDENTITY_FILE = os.path.join(ROOT, "probes", "oracle", "identity.json")
LEDGERS = {
    "runtime": os.path.join(CASES_DIR, "runtime.tsv"),
    "host": os.path.join(CASES_DIR, "host.tsv"),
    "cross": os.path.join(CASES_DIR, "cross.tsv"),
    "suite": os.path.join(CASES_DIR, "suite.tsv"),
}
SUITES_DIR = os.path.join(CASES_DIR, "suites")
SUITES_INDEX = os.path.join(SUITES_DIR, "index.tsv")
EXCLUSIONS = os.path.join(CASES_DIR, "exclusions.tsv")
NATIVE_ORACLE_SCOPE = os.path.join(CASES_DIR, "native-oracle-scope.tsv")
EVALUATOR_FILES = [
    os.path.join(ROOT, "tools", "eval", "run.py"),
    os.path.join(ROOT, "tools", "eval", "host_cases.py"),
    os.path.join(ROOT, "tools", "eval", "negative_controls.py"),
]
MACHO_MAGIC_64_LE = b"\xcf\xfa\xed\xfe"
STATUS_RUNTIME_PASS = "pass_native"
STATUS_HOST_PASS = "pass_host"
STATUS_CROSS_PASS = "pass_cross"
STATUS_SUITE_PASS = "pass_suite"
STATUS_RELEASE_PASS = "pass_release"
VALID_STATUSES = {
    "pass_native",
    "pass_host",
    "pass_cross",
    "pass_suite",
    STATUS_RELEASE_PASS,
    "incorrect",
    "unsupported",
    "blocked",
    "delegated",
    "untested",
    "excluded",
    "reference_failure",
}
RUNTIME_PROFILES = ("cli", "build", "services", "swift", "packaging")
GATES = ("F0", "F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8", "HP")
KINDS = ("runtime", "host", "cross", "suite")
ALLOWED_NORMALIZE = {"signal_shell_exit"}
RUNTIME_COLUMNS = [
    "case_id",
    "profile",
    "stratum",
    "gate",
    "kind",
    "fixture",
    "fixture_sha256",
    "aux_files",
    "aux_sha256",
    "argv_json",
    "cwd",
    "stdin_b64",
    "env_json",
    "requires_network",
    "normalize",
    "timeout_sec",
    "compare",
    "oracle_receipt",
    "required",
    "notes",
]
HOST_COLUMNS = [
    "case_id",
    "profile",
    "stratum",
    "gate",
    "driver",
    "spec_json",
    "expect_json",
    "timeout_sec",
    "required",
    "notes",
]
CROSS_COLUMNS = [
    "case_id",
    "profile",
    "stratum",
    "gate",
    "driver",
    "source_dir",
    "source_manifest_sha256",
    "build_argv_json",
    "oracle_receipt",
    "required",
    "notes",
]
CROSS_OPTIONAL_DEFAULTS = {
    "out_path": "out/hello_build",
    "run_argv_json": "[]",
    "run_aux_files": "",
    "build_timeout_sec": "120",
    "run_timeout_sec": "30",
}


def cross_opt(row, key):
    value = (row.get(key) or "").strip()
    return value if value else CROSS_OPTIONAL_DEFAULTS[key]


def cross_run_argv(row):
    raw = cross_opt(row, "run_argv_json")
    argv = json.loads(raw) if raw else []
    if not isinstance(argv, list) or not all(isinstance(a, str) for a in argv):
        raise EvalError(f"{row.get('case_id')}: run_argv_json must be a list of strings")
    return argv


def artifact_kind(path):
    with open(path, "rb") as handle:
        header = handle.read(32)
    if header[:4] == b"\x7fELF":
        return "elf"
    if len(header) >= 32 and header[:4] == MACHO_MAGIC_64_LE:
        cputype = struct.unpack("<I", header[4:8])[0]
        filetype = struct.unpack("<I", header[12:16])[0]
        if cputype == 0x0100000C and filetype == 2:
            return "macho_arm64"
        return "macho_other"
    return "other"


SUITE_COLUMNS = [
    "case_id",
    "profile",
    "stratum",
    "gate",
    "shard",
    "runner",
    "manifest",
    "manifest_sha256",
    "oracle_receipt",
    "required",
    "notes",
    "timeout_sec",
    "oracle_argv_json",
    "candidate_argv_json",
]
EXCLUSION_COLUMNS = [
    "case_id",
    "profile",
    "reason",
    "native_residual_coverage",
    "owner_approval",
    "notes",
]
NATIVE_ORACLE_COLUMNS = [
    "case_id",
    "test_id",
    "rationale",
    "owner_answer",
    "manifest",
    "manifest_sha256",
    "oracle_receipt",
    "oracle_receipt_sha256",
]


class EvalError(Exception):
    pass


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_tsv(path, columns=None):
    with open(path, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        if columns is not None:
            missing = [c for c in columns if c not in (reader.fieldnames or [])]
            if missing:
                raise EvalError(f"{path}: missing columns {missing}")
        return [{k: (v if v is not None else "") for k, v in row.items()} for row in reader]


def write_tsv(path, columns, rows):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=columns, delimiter="\t", lineterminator="\n")
        w.writeheader()
        for row in rows:
            w.writerow({c: row.get(c, "") for c in columns})


def rel_to_root(path):
    return os.path.relpath(path, ROOT)


def load_ledger(kind):
    path = LEDGERS[kind]
    if not os.path.exists(path):
        return []
    if kind == "runtime":
        return read_tsv(path, RUNTIME_COLUMNS)
    if kind == "host":
        return read_tsv(path, HOST_COLUMNS)
    if kind == "suite":
        return read_tsv(path, SUITE_COLUMNS)
    return read_tsv(path, CROSS_COLUMNS)


def load_all_ledgers():
    return {k: load_ledger(k) for k in ("runtime", "host", "cross", "suite")}


def read_native_oracle_scope(path=None):
    path = path or NATIVE_ORACLE_SCOPE
    if not os.path.exists(path):
        return []
    rel = rel_to_root(path)
    with open(path, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        fields = reader.fieldnames or []
        if fields != NATIVE_ORACLE_COLUMNS:
            raise EvalError(f"{rel}: unexpected native-oracle scope columns {fields}")
        rows = []
        for raw in reader:
            if None in raw or set(raw.keys()) != set(NATIVE_ORACLE_COLUMNS):
                raise EvalError(f"{rel}: malformed native-oracle scope row (unknown or missing fields)")
            row = {k: (v if v is not None else "") for k, v in raw.items()}
            for col in NATIVE_ORACLE_COLUMNS:
                if not row[col].strip():
                    raise EvalError(f"{rel}: {row['case_id'] or '<missing case_id>'}: empty {col}")
            rows.append(row)
    seen = set()
    for row in rows:
        key = (row["case_id"], row["test_id"])
        if key in seen:
            raise EvalError(f"{rel}: duplicate native-oracle entry {row['case_id']}::{row['test_id']}")
        seen.add(key)
    return rows


def native_oracle_ids(case_id, scope=None):
    rows = read_native_oracle_scope() if scope is None else scope
    return {row["test_id"] for row in rows if row["case_id"] == case_id}


def suite_manifest_test_ids(row):
    path = os.path.join(ROOT, row["manifest"])
    if not os.path.exists(path):
        raise EvalError(f"{row['case_id']}: suite manifest missing: {row['manifest']}")
    with open(path, "r", encoding="utf-8") as mf:
        mdoc = json.load(mf)
    ids = mdoc.get("test_ids")
    if not isinstance(ids, list):
        raise EvalError(f"{row['case_id']}: suite manifest has no test_ids")
    return set(ids)


def native_oracle_scope_checked(by_kind):
    scope = read_native_oracle_scope()
    manifest_ids = {}
    for entry in scope:
        cid = entry["case_id"]
        row = by_kind["suite"].get(cid)
        if row is None:
            raise EvalError(f"native-oracle scope references unknown suite case: {cid}")
        if row.get("profile") == "host-provisioning":
            raise EvalError(f"{cid}: native-oracle scope duplicates host-provisioning profile coverage")
        if cid not in manifest_ids:
            manifest_ids[cid] = suite_manifest_test_ids(row)
        if entry["test_id"] not in manifest_ids[cid]:
            raise EvalError(f"{cid}: native-oracle test ID not in frozen manifest: {entry['test_id']}")
    return scope


def oracle_index():
    if not os.path.exists(ORACLE_INDEX):
        return {}
    rows = read_tsv(ORACLE_INDEX, ["case_id", "receipt", "sha256", "oracle_epoch"])
    out = {}
    for row in rows:
        out[row["case_id"]] = row
    return out


def load_oracle_receipt(case_id):
    src = os.path.join(ORACLE_DIR, case_id + ".json")
    if not os.path.exists(src):
        raise EvalError(f"missing oracle receipt for {case_id}: {src}")
    with open(src, "rb") as f:
        raw = f.read()
    return json.loads(raw.decode("utf-8")), sha256_bytes(raw)


def fixtures_manifest_rows():
    rows = []
    for base, dirs, files in os.walk(FIXTURES_DIR):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__")
        for name in sorted(files):
            path = os.path.join(base, name)
            rel = os.path.relpath(path, FIXTURES_DIR).replace(os.sep, "/")
            rows.append({"path": rel, "bytes": str(os.path.getsize(path)), "sha256": sha256_file(path)})
    rows.sort(key=lambda r: r["path"])
    return rows


def manifest_digest():
    if not os.path.exists(FIXTURES_MANIFEST):
        return "missing"
    return sha256_file(FIXTURES_MANIFEST)


def oracle_index_digest():
    if not os.path.exists(ORACLE_INDEX):
        return "missing"
    return sha256_file(ORACLE_INDEX)


def identity():
    if not os.path.exists(IDENTITY_FILE):
        raise EvalError(f"missing oracle identity: {IDENTITY_FILE}")
    with open(IDENTITY_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def identity_digest():
    return sha256_file(IDENTITY_FILE)


COMPAT_DIR = os.path.join(ROOT, "runtime", "compat")
COMPAT_LIB = os.path.join(COMPAT_DIR, "bin", "libdarwin27compat.dylib")
COMPAT_SHA = os.path.join(COMPAT_DIR, "binary.sha256")


def compat_digest():
    if not os.path.exists(COMPAT_LIB):
        raise EvalError(f"missing compat library: {rel_to_root(COMPAT_LIB)}")
    if not os.path.exists(COMPAT_SHA):
        raise EvalError(f"missing compat digest: {rel_to_root(COMPAT_SHA)}")
    with open(COMPAT_SHA, encoding="utf-8") as f:
        fields = f.read().split()
    recorded = fields[0] if fields else ""
    actual = sha256_file(COMPAT_LIB)
    if recorded != actual:
        raise EvalError(f"compat library digest mismatch: {rel_to_root(COMPAT_LIB)} is {actual}, binary.sha256 records {recorded or '<empty>'}")
    return actual


def compat_scope():
    path = os.path.join(COMPAT_DIR, "scope.json")
    if not os.path.exists(path):
        raise EvalError(f"missing compat scope record: {rel_to_root(path)}")
    with open(path, "r", encoding="utf-8") as f:
        doc = json.load(f)
    if not isinstance(doc, dict) or not isinstance(doc.get("page_size_scope"), str):
        raise EvalError("compat scope record is malformed")
    return doc["page_size_scope"]


def evaluator_digest():
    parts = []
    for path in EVALUATOR_FILES:
        if os.path.exists(path):
            parts.append(f"{rel_to_root(path)}:{sha256_file(path)}")
    return sha256_bytes(("\n".join(parts) + "\n").encode())


def corpus_digest():
    parts = []
    for path in (
        LEDGERS["runtime"],
        LEDGERS["host"],
        LEDGERS["cross"],
        LEDGERS["suite"],
        SUITES_INDEX,
        EXCLUSIONS,
        FIXTURES_MANIFEST,
        ORACLE_INDEX,
    ):
        digest = sha256_file(path) if os.path.exists(path) else "missing"
        parts.append(f"{rel_to_root(path)}:{digest}")
    return sha256_bytes(("\n".join(parts) + "\n").encode())


def parse_json_field(value, field, case_id):
    if value == "":
        return None
    try:
        return json.loads(value)
    except ValueError as exc:
        raise EvalError(f"{case_id}: invalid JSON in {field}: {exc}")


def aux_map(row):
    files = [p for p in row.get("aux_files", "").split(";") if p]
    hashes = [p for p in row.get("aux_sha256", "").split(";") if p]
    if len(files) != len(hashes):
        raise EvalError(f"{row['case_id']}: aux_files/aux_sha256 count mismatch")
    return dict(zip(files, hashes))


def case_oracle_paths(row):
    case_id = row["case_id"]
    rec_path = row.get("oracle_receipt") or os.path.join("campaign", "cases", "oracle", case_id + ".json")
    return rec_path


def verify_fixture_macho(path, case_id):
    with open(path, "rb") as f:
        magic = f.read(4)
    if magic != MACHO_MAGIC_64_LE:
        raise EvalError(f"{case_id}: fixture is not a 64-bit little-endian Mach-O: {path}")


def stage_case(row, work_parent):
    case_dir = tempfile.mkdtemp(prefix="case-", dir=work_parent)
    shutil.copytree(os.path.join(FIXTURES_DIR, "bin"), os.path.join(case_dir, "bin"))
    shutil.copytree(os.path.join(FIXTURES_DIR, "malformed"), os.path.join(case_dir, "malformed"))
    if row["kind"] == "fixture":
        fixture = row["fixture"]
        exe = os.path.join(case_dir, fixture)
        if not os.path.exists(exe):
            raise EvalError(f"{row['case_id']}: fixture missing after staging: {fixture}")
        if sha256_file(exe) != row["fixture_sha256"]:
            raise EvalError(f"{row['case_id']}: staged fixture hash mismatch")
        verify_fixture_macho(exe, row["case_id"])
        for rel, expected in aux_map(row).items():
            path = os.path.join(case_dir, rel)
            if not os.path.exists(path):
                raise EvalError(f"{row['case_id']}: aux file missing: {rel}")
            if sha256_file(path) != expected:
                raise EvalError(f"{row['case_id']}: aux hash mismatch: {rel}")
    return case_dir


def run_process(cmd, cwd, env, stdin_bytes, timeout):
    start = time.monotonic()
    proc = subprocess.Popen(
        cmd,
        cwd=cwd,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    timed_out = False
    try:
        out, err = proc.communicate(input=stdin_bytes, timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        try:
            out, err = proc.communicate(timeout=10.0)
        except subprocess.TimeoutExpired:
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                try:
                    if stream is not None:
                        stream.close()
                except OSError:
                    pass
            try:
                proc.kill()
            except OSError:
                pass
            proc.wait(timeout=5.0)
            out, err = b"", b""
    duration = round((time.monotonic() - start) * 1000.0, 3)
    rc = proc.returncode
    if timed_out:
        rc = None
    return {
        "rc": rc,
        "stdout": out,
        "stderr": err,
        "timed_out": timed_out,
        "duration_ms": duration,
    }


def split_exit_signal(rc, normalize):
    if rc is None:
        return {"exit_code": None, "signal": None}
    if rc < 0:
        return {"exit_code": None, "signal": -rc}
    if "signal_shell_exit" in normalize and rc > 128:
        return {"exit_code": None, "signal": rc - 128}
    return {"exit_code": rc, "signal": None}


def fixture_argv(row):
    if row["kind"] != "fixture":
        raise EvalError(f"{row['case_id']}: unsupported kind for runtime fixture execution: {row['kind']}")
    fixture = row["fixture"].replace(os.sep, "/")
    exe = "./" + fixture
    args = json.loads(row["argv_json"]) if row["argv_json"] else []
    return [exe] + [str(a) for a in args]


def oracle_env(row):
    env = json.loads(row["env_json"]) if row["env_json"] else {}
    if not isinstance(env, dict):
        raise EvalError(f"{row['case_id']}: env_json must be an object")
    return {str(k): str(v) for k, v in env.items()}


def decode_stdin(row):
    raw = row.get("stdin_b64", "")
    return base64.b64decode(raw) if raw else b""


def verify_oracle_receipt_matches_ledger(row, receipt, receipt_sha, index_entry):
    case_id = row["case_id"]
    if index_entry is None:
        raise EvalError(f"{case_id}: not present in oracle index")
    if index_entry["sha256"] != receipt_sha:
        raise EvalError(f"{case_id}: oracle receipt hash differs from index")
    if receipt.get("case_id") != case_id:
        raise EvalError(f"{case_id}: receipt case_id mismatch")
    if receipt.get("fixture_sha256") != row["fixture_sha256"]:
        raise EvalError(f"{case_id}: receipt fixture hash differs from ledger")
    if receipt.get("argv") != fixture_argv(row):
        raise EvalError(f"{case_id}: receipt argv differs from ledger")
    if receipt.get("env_json") != oracle_env(row):
        raise EvalError(f"{case_id}: receipt env differs from ledger")
    if receipt.get("stdin_sha256") != (sha256_bytes(decode_stdin(row)) if decode_stdin(row) else None):
        raise EvalError(f"{case_id}: receipt stdin hash differs from ledger")
    if list(receipt.get("aux_sha256", {}).items()) != sorted(aux_map(row).items()):
        raise EvalError(f"{case_id}: receipt aux hashes differ from ledger")


def verify_cross_receipt_matches_ledger(row, receipt, receipt_sha, index_entry):
    case_id = row["case_id"]
    if index_entry is None:
        raise EvalError(f"{case_id}: not present in oracle index")
    if index_entry["sha256"] != receipt_sha:
        raise EvalError(f"{case_id}: cross oracle receipt hash differs from index")
    if receipt.get("case_id") != case_id:
        raise EvalError(f"{case_id}: cross receipt case_id mismatch")
    if receipt.get("kind") != "cross_oracle":
        raise EvalError(f"{case_id}: cross receipt kind mismatch")
    if receipt.get("source_manifest_sha256") != row["source_manifest_sha256"]:
        raise EvalError(f"{case_id}: cross receipt source manifest differs from ledger")
    build_argv = json.loads(row["build_argv_json"]) if row["build_argv_json"] else []
    if receipt.get("build_argv") != build_argv:
        raise EvalError(f"{case_id}: cross receipt build argv differs from ledger")
    if receipt.get("out_path") != cross_opt(row, "out_path").replace("\\", "/"):
        raise EvalError(f"{case_id}: cross receipt out_path differs from ledger")
    if receipt.get("run_argv") != cross_run_argv(row):
        raise EvalError(f"{case_id}: cross receipt run argv differs from ledger")
    ident = identity()
    if receipt.get("oracle_epoch") != ident["oracle_epoch"]:
        raise EvalError(f"{case_id}: cross receipt oracle epoch mismatch")
    if receipt.get("oracle_identity_sha256") != identity_digest():
        raise EvalError(f"{case_id}: cross receipt oracle identity hash mismatch")


SUITE_FAILED_OUTCOMES = ("failed", "timed_out", "cancelled", "not_executed")


def suite_normalize_summary(summary):
    text = str(summary or "")
    return re.sub(r"finished in [0-9.]+s", "finished in <T>", text)


SUITE_SUMMARY_RE = re.compile(
    r"^test result: (ok|FAILED)\. (\d+) passed; (\d+) failed; (\d+) ignored; (\d+) measured; (\d+) filtered out"
)


def suite_summary_counts(summary):
    match = SUITE_SUMMARY_RE.match(str(summary or ""))
    if not match:
        return None
    return {
        "status": match.group(1),
        "passed": int(match.group(2)),
        "failed": int(match.group(3)),
        "ignored": int(match.group(4)),
        "measured": int(match.group(5)),
        "filtered": int(match.group(6)),
    }


def suite_summary_explained_by_allowed_failures(oracle_summary, candidate_summary, allowed_failure_count):
    o = suite_summary_counts(oracle_summary)
    c = suite_summary_counts(candidate_summary)
    if not o or not c or allowed_failure_count <= 0:
        return False
    return (
        c["failed"] == o["failed"] + allowed_failure_count
        and c["passed"] == o["passed"] - allowed_failure_count
        and c["ignored"] == o["ignored"]
        and c["measured"] == o["measured"]
        and c["filtered"] == o["filtered"]
        and c["status"] == ("FAILED" if c["failed"] else "ok")
        and o["status"] == ("FAILED" if o["failed"] else "ok")
    )

SUITE_VOLATILE_KEYS = {
    "target", "status", "duration_ms", "artifact_sha256", "artifact_size", "artifact_exists",
    "cache_dir", "evidence_note", "error", "runs_duration_ms", "delegated",
}


def suite_manifest_digest(row):
    path = os.path.join(ROOT, row["manifest"])
    if not os.path.exists(path):
        raise EvalError(f"{row['case_id']}: suite manifest missing: {row['manifest']}")
    return sha256_file(path)


def verify_suite_receipt_matches_ledger(row, receipt, receipt_sha, index_entry):
    case_id = row["case_id"]
    if index_entry is None:
        raise EvalError(f"{case_id}: not present in oracle index")
    if index_entry["sha256"] != receipt_sha:
        raise EvalError(f"{case_id}: suite oracle receipt hash differs from index")
    if receipt.get("case_id") != case_id:
        raise EvalError(f"{case_id}: suite receipt case_id mismatch")
    if receipt.get("kind") != "suite_oracle":
        raise EvalError(f"{case_id}: suite receipt kind mismatch")
    if receipt.get("runner") != row["runner"]:
        raise EvalError(f"{case_id}: suite receipt runner differs from ledger")
    if receipt.get("manifest_sha256") != row["manifest_sha256"]:
        raise EvalError(f"{case_id}: suite receipt manifest differs from ledger")
    if receipt.get("oracle_argv_sha256") != sha256_bytes(json.dumps(json.loads(row["oracle_argv_json"]), sort_keys=True).encode()):
        raise EvalError(f"{case_id}: suite receipt oracle argv differs from ledger")
    if suite_manifest_digest(row) != row["manifest_sha256"]:
        raise EvalError(f"{case_id}: suite manifest file hash differs from ledger")
    ident = identity()
    if receipt.get("oracle_epoch") != ident["oracle_epoch"]:
        raise EvalError(f"{case_id}: suite receipt oracle epoch mismatch")
    if receipt.get("oracle_identity_sha256") != identity_digest():
        raise EvalError(f"{case_id}: suite receipt oracle identity hash mismatch")
    if not isinstance(receipt.get("oracle_entry"), dict):
        raise EvalError(f"{case_id}: suite receipt has no oracle entry")


def suite_oracle_compare(runner, oracle_entry, candidate_entry, allowed_ids=None):
    """Return a list of comparison problems between an oracle entry and a candidate entry.

    IDs in ``allowed_ids`` are native-oracle covered: the candidate may fail them (and
    the corresponding harness run may exit nonzero) instead of matching the oracle.
    """
    allowed = set(allowed_ids or ())
    problems = []
    if runner == "xsh_suite":
        o = oracle_entry.get("per_test")
        c = candidate_entry.get("per_test")
        if not isinstance(o, dict) or not isinstance(c, dict):
            return ["per-test map missing"]
        oset, cset = set(o), set(c)
        if oset != cset:
            problems.append(f"test ID set differs (missing {len(oset - cset)}, extra {len(cset - oset)})")
        oracle_failed = {k for k, v in o.items() if v in SUITE_FAILED_OUTCOMES}
        for tid in sorted(allowed & oset & cset):
            if o[tid] != c[tid] and c[tid] not in SUITE_FAILED_OUTCOMES:
                problems.append(f"native-oracle test ID {tid} matches neither the oracle nor a failure ({c.get(tid)!r})")
        worsened = sorted(k for k in (oset & cset) if k not in oracle_failed and k not in allowed and o[k] != c[k])
        if worsened:
            problems.append(f"{len(worsened)} test outcomes differ from oracle (first {worsened[:3]})")
        candidate_failed = set(candidate_entry.get("failed_ids") or [])
        reported_failed = sorted(candidate_failed - allowed)
        expected_failed = sorted(k for k in (cset & oracle_failed) if c.get(k) in SUITE_FAILED_OUTCOMES and k not in allowed)
        if reported_failed != expected_failed:
            problems.append("failed test ID set differs from the native Mac oracle")
        not_oracle_failed = sorted(k for k in candidate_failed if k not in oracle_failed and k not in allowed)
        if not_oracle_failed:
            problems.append(f"candidate failed IDs the oracle passed (first {not_oracle_failed[:3]})")
        for key in ("missing_ids", "extra_ids"):
            if candidate_entry.get(key):
                problems.append(f"{key} non-empty ({len(candidate_entry[key])})")
        counts = candidate_entry.get("counts") or {}
        if counts.get("missing") or counts.get("extra"):
            problems.append("missing or extra test IDs present")
        for key in ("timed_out", "cancelled", "not_executed"):
            if counts.get(key):
                problems.append(f"{key} tests present ({counts.get(key)})")
        oruns = {r.get("key"): r for r in oracle_entry.get("runs") or []}
        cruns = {r.get("key"): r for r in candidate_entry.get("runs") or []}
        if set(oruns) != set(cruns):
            problems.append("run set differs from oracle")
        candidate_failed_outcomes = {k for k, v in c.items() if v in SUITE_FAILED_OUTCOMES}
        failure_explained = bool(candidate_failed_outcomes) and candidate_failed_outcomes <= (oracle_failed | allowed)
        for key, orun in sorted(oruns.items()):
            crun = cruns.get(key)
            if crun is None:
                continue
            if (crun.get("exit_code") == 0) != (orun.get("exit_code") == 0):
                if not (failure_explained and orun.get("exit_code") == 0 and not crun.get("timed_out")):
                    problems.append(f"run {key} exit_code={crun.get('exit_code')} differs from oracle {orun.get('exit_code')}")
            if crun.get("timed_out") and not orun.get("timed_out"):
                problems.append(f"run {key} timed out")
        if candidate_entry.get("manifest_sha256") != oracle_entry.get("manifest_sha256"):
            problems.append("manifest digest differs")
        if candidate_entry.get("test_ids_sha256") != oracle_entry.get("test_ids_sha256"):
            problems.append("manifest test_id digest differs")
    elif runner == "usr_suite":
        cid = oracle_entry.get("case_id")
        allowed_failed = set()
        if cid == "usr.suite.hook_release.v1":
            ot = oracle_entry.get("test_ids")
            ct = candidate_entry.get("test_ids")
            if not isinstance(ot, dict) or not isinstance(ct, dict):
                problems.append("hook test-ID map differs from oracle")
            else:
                map_differs = False
                for tid in sorted(set(ot) | set(ct)):
                    if tid not in ot or tid not in ct:
                        map_differs = True
                        break
                    if ct[tid] == ot[tid]:
                        continue
                    if tid in allowed and ct[tid] == "failed":
                        allowed_failed.add(tid)
                        continue
                    map_differs = True
                    break
                if map_differs:
                    problems.append("hook test-ID map differs from oracle")
        oc = {c.get("step"): c for c in oracle_entry.get("commands") or []}
        cc = {c.get("step"): c for c in candidate_entry.get("commands") or []}
        if set(oc) != set(cc):
            problems.append("command steps differ")
        for step, ocmd in oc.items():
            ccmd = cc.get(step)
            if ccmd is None:
                continue
            rc_differs = ccmd.get("rc") != ocmd.get("rc")
            timed_out = bool(ccmd.get("timed_out"))
            if step == "cargo_test" and allowed_failed and rc_differs and not timed_out and ocmd.get("rc") == 0:
                continue
            if rc_differs or timed_out:
                problems.append(f"step {step} rc={ccmd.get('rc')} timed_out={ccmd.get('timed_out')}")
        if cid == "usr.suite.hook_release.v1":
            if candidate_entry.get("test_id_count") != oracle_entry.get("test_id_count"):
                problems.append("hook test-ID count differs")
            if suite_normalize_summary(candidate_entry.get("test_summary")) != suite_normalize_summary(oracle_entry.get("test_summary")):
                if not suite_summary_explained_by_allowed_failures(
                    oracle_entry.get("test_summary"), candidate_entry.get("test_summary"), len(allowed_failed)
                ):
                    problems.append("hook test summary differs")
            if candidate_entry.get("version_stdout_sha256") != oracle_entry.get("version_stdout_sha256"):
                problems.append("version stdout differs from oracle")
            if candidate_entry.get("grep_ok") is not True:
                problems.append("version grep failed")
            if candidate_entry.get("artifact_macho_arm64") is not True:
                problems.append("usr-hook artifact is not ARM64 Mach-O")
            for key in ("cargo_test_exit", "cargo_build_exit", "version_exit"):
                if key in oracle_entry and candidate_entry.get(key) != oracle_entry.get(key):
                    problems.append(f"{key} differs from oracle")
        elif cid == "usr.suite.hook_notices.v1":
            for key in ("xsh_asset_bytes", "xsh_asset_sha256"):
                if candidate_entry.get(key) != oracle_entry.get(key):
                    problems.append(f"{key} differs from oracle")
        elif cid == "usr.suite.sync_fresh_home.v1":
            for key in ("metadata_sha256", "metadata_problem"):
                if candidate_entry.get(key) != oracle_entry.get(key):
                    problems.append(f"{key} differs from oracle")
            orep = oracle_entry.get("report") or {}
            crep = candidate_entry.get("report") or {}
            for key in ("summary_lines", "task_lines_sha256", "link_count", "links_sha256", "launcher_count", "launchers_sha256", "body_sha256", "progress_count"):
                if crep.get(key) != orep.get(key):
                    problems.append(f"report.{key} differs from oracle")
        elif cid == "usr.suite.library_bootstrap.v1":
            onorm = oracle_entry.get("stdout_norm") or {}
            cnorm = candidate_entry.get("stdout_norm") or {}
            for key in ("sha256", "basenames"):
                if cnorm.get(key) != onorm.get(key):
                    problems.append(f"stdout_norm.{key} differs from oracle")
            if candidate_entry.get("cache") != oracle_entry.get("cache"):
                problems.append("cache verification differs from oracle")
        else:
            problems.append(f"unknown usr suite case {cid}")
        if candidate_entry.get("source_manifest_sha256") != oracle_entry.get("source_manifest_sha256"):
            problems.append("source manifest digest differs")
    elif runner == "release_suite":
        cid = oracle_entry.get("case_id")
        if cid != candidate_entry.get("case_id"):
            problems.append("release case_id differs")
        if cid == "xsh.release.pipeline.v1":
            if candidate_entry.get("target") == "candidate":
                build = candidate_entry.get("build") or {}
                if build.get("build_ok") is not True:
                    problems.append("release build did not pass")
                closure = build.get("closure") or {}
                allow = (oracle_entry.get("policy") or {}).get("allowlists") or {}
                for product in ("xsh", "xsht"):
                    cp = closure.get(product) or {}
                    if cp.get("ok") is not True:
                        problems.append(f"{product}: strict closure audit not ok")
                    elif cp.get("dynamic_lookup_ordinal_imports") != 0:
                        problems.append(f"{product}: dynamic_lookup_ordinal_imports={cp.get('dynamic_lookup_ordinal_imports')}")
                groups = {}
                for lib, count in ((closure.get("xsh") or {}).get("import_groups") or {}).items():
                    short = os.path.basename(str(lib)).split(".")[0]
                    groups[short] = groups.get(short, 0) + count
                for name, info in sorted(allow.items()):
                    if groups.get(name, 0) != info.get("count"):
                        problems.append(f"xsh import group {name} count {groups.get(name, 0)} != allowlist {info.get('count')}")
                arts = build.get("artifacts") or {}
                for key in ("xsh", "xsht", "platform_archive", "core_archive", "SHA256SUMS"):
                    artifact = arts.get(key) or {}
                    if not (isinstance(artifact, dict)
                            and isinstance(artifact.get("sha256"), str)
                            and re.fullmatch("[0-9a-f]{64}", artifact["sha256"])
                            and type(artifact.get("size")) is int and artifact["size"] > 0):
                        problems.append(f"missing release artifact {key}")
            elif release_receipt_snapshot(oracle_entry) != release_receipt_snapshot(candidate_entry):
                problems.append("oracle policy invariants differ on replay")
        elif cid == "xsh.release.native_hardware.v1":
            if candidate_entry.get("target") == "candidate":
                if candidate_entry.get("artifact_sha256") != oracle_entry.get("artifact_sha256"):
                    problems.append("artifact sha256 differs from native receipt artifact_sha256")
                if candidate_entry.get("artifact_size") != oracle_entry.get("artifact_size"):
                    problems.append("artifact size differs from native receipt")
                receipt = os.path.join(ORACLE_DIR, cid + ".release-receipt.json")
                if candidate_entry.get("receipt_sha256") != sha256_file(receipt):
                    problems.append("native receipt digest differs")
                closure = candidate_entry.get("closure") or {}
                if closure.get("ok") is not True:
                    problems.append("artifact strict closure audit not ok")
                elif closure.get("dynamic_lookup_ordinal_imports") != 0:
                    problems.append(f"artifact has dynamic_lookup_ordinal_imports={closure.get('dynamic_lookup_ordinal_imports')}")
            elif release_receipt_snapshot(oracle_entry) != release_receipt_snapshot(candidate_entry):
                problems.append("native hardware oracle replay differs")
        elif cid == "xsh.release.parity.v1":
            if candidate_entry.get("target") == "candidate":
                if candidate_entry.get("artifact_sha256") != oracle_entry.get("artifact_sha256"):
                    problems.append("guest artifact sha256 differs from the Mac-executed artifact")
                g = candidate_entry.get("guest") or {}
                checks = candidate_entry.get("checks") or {}
                for check in ("workload_exit_0", "workload_stdout_oracle", "startup_exit_0",
                              "xshi_smoke_ok", "workload_matches_native", "startup_matches_native",
                              "xshi_matches_native"):
                    if checks.get(check) is not True:
                        problems.append(f"missing or failed guest check {check}")
                native, _ = load_oracle_receipt("xsh.release.native_hardware.v1")
                for run in ("workload", "startup", "xshi_smoke"):
                    if (g.get(run) or {}).get("stdout_sha256") != native["oracle_entry"]["native"][run]["stdout_sha256"]:
                        problems.append(f"guest {run} stdout differs from native run")
                if (g.get("xshi_smoke") or {}).get("exit_code") != 0:
                    problems.append("guest xshi smoke exit_code != 0")
                if (g.get("workload") or {}).get("stdout_sha256") != oracle_entry.get("reference_stdout_sha256"):
                    problems.append("guest workload stdout differs from oracle")
                if (g.get("workload") or {}).get("exit_code") != 0:
                    problems.append("guest workload exit_code != 0")
                if (g.get("startup") or {}).get("exit_code") != 0:
                    problems.append("guest startup exit_code != 0")
                if (g.get("xshi_smoke") or {}).get("stdout") != "ok\n":
                    problems.append("guest xshi smoke stdout != ok")
            elif release_receipt_snapshot(oracle_entry) != release_receipt_snapshot(candidate_entry):
                problems.append("parity oracle replay differs")
        else:
            problems.append(f"unknown release suite case {cid}")
    else:
        problems.append(f"unknown suite runner {runner}")
    return problems


def suite_entry_status_ok(runner, entry):
    if runner == "xsh_suite":
        return entry.get("execution") == "guest" and entry.get("target") == "candidate"
    if runner == "usr_suite":
        return entry.get("status") == "pass_usr" and entry.get("target") == "candidate"
    if runner == "release_suite":
        return entry.get("status") == STATUS_RELEASE_PASS and entry.get("target") == "candidate" and not entry.get("delegated")
    return False


def suite_argvs(row, for_oracle, out_path, work_dir):
    raw = row["oracle_argv_json"] if for_oracle else row["candidate_argv_json"]
    if not raw:
        raise EvalError(f"{row['case_id']}: suite row has no {'oracle' if for_oracle else 'candidate'} argv")
    argv = json.loads(raw)
    outdir = os.path.join(work_dir, "out")
    os.makedirs(outdir, exist_ok=True)
    out = []
    for token in argv:
        out.append(token.replace("{out}", out_path).replace("{outdir}", outdir).replace("{work}", work_dir).replace("{workdir}", work_dir))
    return out


def find_suite_entry(result_path, case_id):
    if not os.path.exists(result_path) and not os.path.isdir(result_path):
        outdir_candidate = os.path.join(os.path.dirname(result_path), "out", case_id + ".json")
        if os.path.exists(outdir_candidate):
            with open(outdir_candidate, "r", encoding="utf-8") as f:
                return json.load(f)
    if os.path.isdir(result_path):
        candidate = os.path.join(result_path, case_id + ".json")
        if not os.path.exists(candidate):
            raise EvalError(f"{case_id}: suite runner wrote no result file in {result_path}")
        with open(candidate, "r", encoding="utf-8") as f:
            return json.load(f)
    if not os.path.exists(result_path):
        raise EvalError(f"{case_id}: suite runner wrote no result file")
    with open(result_path, "r", encoding="utf-8") as f:
        doc = json.load(f)
    if isinstance(doc, dict) and doc.get("case_id") == case_id and "results" not in doc:
        return doc
    for entry in doc.get("results") or []:
        if entry.get("case_id") == case_id:
            return entry
    raise EvalError(f"{case_id}: suite runner result has no entry for the case")


def _suite_strip_volatile(value):
    if isinstance(value, dict):
        return {
            k: _suite_strip_volatile(v)
            for k, v in value.items()
            if k not in SUITE_VOLATILE_KEYS and k not in ("duration_ms", "stdout_tail", "stderr_tail")
        }
    if isinstance(value, list):
        return [_suite_strip_volatile(v) for v in value]
    return value


def suite_receipt_compare_snapshot(entry):
    return _suite_strip_volatile(entry)


def release_receipt_snapshot(entry):
    if isinstance(entry, dict):
        return {
            k: release_receipt_snapshot(v)
            for k, v in entry.items()
            if k not in ("duration_ms", "stdout_tail", "stderr_tail", "delegated", "build_seconds")
        }
    if isinstance(entry, list):
        return [release_receipt_snapshot(v) for v in entry]
    return entry


def tree_digest(directory):
    parts = []
    for base, dirs, files in os.walk(directory):
        dirs[:] = sorted(d for d in dirs if d not in ("out", "__pycache__"))
        for name in sorted(files):
            path = os.path.join(base, name)
            rel = os.path.relpath(path, directory).replace(os.sep, "/")
            parts.append(f"{rel}:{sha256_file(path)}")
    return sha256_bytes(("\n".join(parts) + "\n").encode())


def cmd_manifest(args):
    rows = fixtures_manifest_rows()
    write_tsv(FIXTURES_MANIFEST, ["path", "bytes", "sha256"], rows)
    print(f"wrote {rel_to_root(FIXTURES_MANIFEST)} with {len(rows)} files")
    return 0


def cmd_oracle(args):
    ident = identity()
    if os.uname().sysname != "Darwin":
        raise EvalError("oracle receipts must be recorded on the macOS oracle host")
    identity_py = os.path.join(ROOT, "probes", "oracle", "identity.py")
    p = subprocess.run([sys.executable, identity_py, "--verify", IDENTITY_FILE], capture_output=True, text=True)
    if p.returncode != 0:
        raise EvalError(f"current host does not match oracle identity: {p.stdout}{p.stderr}")
    manifest_rows = fixtures_manifest_rows()
    if not os.path.exists(FIXTURES_MANIFEST):
        raise EvalError("fixtures manifest missing; run `make manifest` first")
    recorded = {r["path"]: r for r in read_tsv(FIXTURES_MANIFEST, ["path", "bytes", "sha256"])}
    actual = {r["path"]: r for r in manifest_rows}
    if recorded != actual:
        raise EvalError("fixtures manifest differs from files; run `make manifest` and review")
    os.makedirs(ORACLE_DIR, exist_ok=True)
    ident_sha = identity_digest()
    runtime_rows = load_ledger("runtime")
    index_rows = []
    cases_filter = getattr(args, "cases", "") or ""
    prev_all = oracle_index() if cases_filter else {}

    filter_patterns = [p.strip() for p in cases_filter.split(",") if p.strip()]

    def skipped_by_filter(row):
        if not filter_patterns or any(fnmatch.fnmatchcase(row["case_id"], pat) for pat in filter_patterns):
            return False
        entry = prev_all.get(row["case_id"])
        if entry:
            index_rows.append({"case_id": row["case_id"], "receipt": entry["receipt"], "sha256": entry["sha256"], "oracle_epoch": entry["oracle_epoch"]})
        return True

    with tempfile.TemporaryDirectory(prefix="f0-oracle-") as work:
        for row in runtime_rows:
            if row.get("required", "yes") != "yes":
                continue
            if skipped_by_filter(row):
                continue
            case_id = row["case_id"]
            case_dir = stage_case(row, work)
            try:
                exe = os.path.join(case_dir, row["fixture"])
                cmd = fixture_argv(row)
                env = oracle_env(row)
                stdin_bytes = decode_stdin(row)
                timeout = float(row["timeout_sec"])
                normalize = [t for t in row["normalize"].split(";") if t]
                result = run_process(cmd, case_dir, env, stdin_bytes, timeout)
                if result["timed_out"]:
                    raise EvalError(f"{case_id}: oracle run timed out")
                if sha256_file(exe) != row["fixture_sha256"]:
                    raise EvalError(f"{case_id}: oracle run modified fixture")
                for rel, expected in aux_map(row).items():
                    if sha256_file(os.path.join(case_dir, rel)) != expected:
                        raise EvalError(f"{case_id}: oracle run modified aux file {rel}")
                es = split_exit_signal(result["rc"], normalize)
                receipt = {
                    "schema": "action-macos-27.oracle-receipt.v1",
                    "case_id": case_id,
                    "oracle_epoch": ident["oracle_epoch"],
                    "oracle_identity_sha256": ident_sha,
                    "fixture": row["fixture"],
                    "fixture_sha256": row["fixture_sha256"],
                    "aux_sha256": {k: aux_map(row)[k] for k in sorted(aux_map(row))},
                    "argv": cmd,
                    "env_json": env,
                    "stdin_sha256": sha256_bytes(stdin_bytes) if stdin_bytes else None,
                    "normalize": sorted(normalize),
                    "exit_code": es["exit_code"],
                    "signal": es["signal"],
                    "stdout_sha256": sha256_bytes(result["stdout"]),
                    "stderr_sha256": sha256_bytes(result["stderr"]),
                    "stdout_b64": base64.b64encode(result["stdout"]).decode("ascii"),
                    "stderr_b64": base64.b64encode(result["stderr"]).decode("ascii"),
                }
                if case_id == "cli.macho.self_hash.v1":
                    if row["fixture_sha256"] not in result["stdout"].decode("utf-8", "replace"):
                        raise EvalError(f"{case_id}: self_hash output does not contain fixture hash")
                path = os.path.join(ORACLE_DIR, case_id + ".json")
                blob = (json.dumps(receipt, indent=2, sort_keys=True) + "\n").encode("utf-8")
                existing = open(path, "rb").read() if os.path.exists(path) else None
                if existing is not None and existing != blob and not getattr(args, "force", False):
                    raise EvalError(f"{case_id}: oracle receipt changed on re-record (volatile oracle behavior?)")
                with open(path, "wb") as f:
                    f.write(blob)
                index_rows.append(
                    {
                        "case_id": case_id,
                        "receipt": rel_to_root(path),
                        "sha256": sha256_bytes(blob),
                        "oracle_epoch": ident["oracle_epoch"],
                    }
                )
            finally:
                shutil.rmtree(case_dir, ignore_errors=True)
        for row in load_ledger("cross"):
            if row.get("required", "yes") != "yes":
                continue
            if skipped_by_filter(row):
                continue
            case_id = row["case_id"]
            src_dir = os.path.join(FIXTURES_DIR, row["source_dir"])
            manifest_sha = tree_digest(src_dir)
            if manifest_sha != row["source_manifest_sha256"]:
                raise EvalError(f"{case_id}: source manifest hash differs from ledger")
            existing_path = os.path.join(ORACLE_DIR, case_id + ".json")
            prev_entry = oracle_index().get(case_id)
            if os.path.exists(existing_path) and prev_entry is not None:
                with open(existing_path, "rb") as f:
                    blob = f.read()
                if sha256_bytes(blob) != prev_entry["sha256"]:
                    raise EvalError(f"{case_id}: cross oracle receipt hash differs from index")
                receipt = json.loads(blob.decode("utf-8"))
                try:
                    verify_cross_receipt_matches_ledger(row, receipt, sha256_bytes(blob), prev_entry)
                except EvalError:
                    if not getattr(args, "force", False):
                        raise
                else:
                    index_rows.append({"case_id": case_id, "receipt": rel_to_root(existing_path), "sha256": sha256_bytes(blob), "oracle_epoch": ident["oracle_epoch"]})
                    continue
            build_dir = tempfile.mkdtemp(prefix="cross-", dir=work)
            try:
                shutil.copytree(src_dir, os.path.join(build_dir, "src"))
                build_argv = json.loads(row["build_argv_json"]) if row["build_argv_json"] else []
                rendered = [a.replace("{build_dir}", build_dir) for a in build_argv]
                benv = dict(os.environ)
                benv["CC"] = "clang"
                benv["TARGET"] = "arm64-apple-macos27.0"
                benv.pop("SDKROOT", None)
                binres = run_process(rendered, build_dir, benv, b"", float(cross_opt(row, "build_timeout_sec")))
                if binres["timed_out"] or binres["rc"] != 0:
                    raise EvalError(f"{case_id}: oracle cross build failed rc={binres['rc']} {binres['stderr'][-300:]}")
                out_rel = cross_opt(row, "out_path").replace("\\", "/")
                out_bin = os.path.join(build_dir, out_rel)
                if not os.path.isfile(out_bin) or artifact_kind(out_bin) != "macho_arm64":
                    raise EvalError(f"{case_id}: oracle cross artifact missing or not ARM64 Mach-O: {out_rel}")
                run_argv = cross_run_argv(row)
                runres = run_process([out_bin] + run_argv, build_dir, {}, b"", float(cross_opt(row, "run_timeout_sec")))
                if runres["timed_out"]:
                    raise EvalError(f"{case_id}: oracle cross artifact timed out")
                es = split_exit_signal(runres["rc"], [])
                receipt = {
                    "schema": "action-macos-27.oracle-receipt.v1",
                    "kind": "cross_oracle",
                    "case_id": case_id,
                    "oracle_epoch": ident["oracle_epoch"],
                    "oracle_identity_sha256": ident_sha,
                    "source_manifest_sha256": manifest_sha,
                    "build_argv": build_argv,
                    "out_path": out_rel,
                    "run_argv": run_argv,
                    "exit_code": es["exit_code"],
                    "signal": es["signal"],
                    "stdout_sha256": sha256_bytes(runres["stdout"]),
                    "stderr_sha256": sha256_bytes(runres["stderr"]),
                    "stdout_b64": base64.b64encode(runres["stdout"]).decode("ascii"),
                    "stderr_b64": base64.b64encode(runres["stderr"]).decode("ascii"),
                }
                path = os.path.join(ORACLE_DIR, case_id + ".json")
                blob = (json.dumps(receipt, indent=2, sort_keys=True) + "\n").encode("utf-8")
                existing = open(path, "rb").read() if os.path.exists(path) else None
                if existing is not None and existing != blob and not getattr(args, "force", False):
                    raise EvalError(f"{case_id}: cross oracle receipt changed on re-record")
                with open(path, "wb") as f:
                    f.write(blob)
                index_rows.append({"case_id": case_id, "receipt": rel_to_root(path), "sha256": sha256_bytes(blob), "oracle_epoch": ident["oracle_epoch"]})
            finally:
                shutil.rmtree(build_dir, ignore_errors=True)
        prev_idx = oracle_index()
        for row in load_ledger("suite"):
            if row.get("required", "yes") != "yes":
                continue
            if skipped_by_filter(row):
                continue
            case_id = row["case_id"]
            if suite_manifest_digest(row) != row["manifest_sha256"]:
                raise EvalError(f"{case_id}: suite manifest file hash differs from ledger")
            existing_path = os.path.join(ORACLE_DIR, case_id + ".json")
            if os.path.exists(existing_path) and case_id in prev_idx:
                with open(existing_path, "rb") as f:
                    blob = f.read()
                if sha256_bytes(blob) != prev_idx[case_id]["sha256"]:
                    raise EvalError(f"{case_id}: suite oracle receipt hash differs from index")
                receipt = json.loads(blob.decode("utf-8"))
                try:
                    verify_suite_receipt_matches_ledger(row, receipt, sha256_bytes(blob), prev_idx[case_id])
                except EvalError:
                    if not getattr(args, "force", False):
                        raise
                else:
                    index_rows.append({"case_id": case_id, "receipt": rel_to_root(existing_path), "sha256": sha256_bytes(blob), "oracle_epoch": ident["oracle_epoch"]})
                    continue
            work_dir = tempfile.mkdtemp(prefix="suite-oracle-", dir=work)
            try:
                out_path = os.path.join(work_dir, "result.json")
                argv = suite_argvs(row, True, out_path, work_dir)
                res = run_process(argv, ROOT, dict(os.environ), b"", float(row["timeout_sec"] or 3600) + 60.0)
                if res["timed_out"] or res["rc"] != 0:
                    raise EvalError(f"{case_id}: suite oracle runner failed rc={res['rc']} timed_out={res['timed_out']} {res['stderr'][-400:].decode('utf-8', 'replace')}")
                entry = find_suite_entry(out_path, case_id)
                if entry.get("error"):
                    raise EvalError(f"{case_id}: suite oracle entry has error: {entry.get('error')}")
                receipt = {
                    "schema": "action-macos-27.suite-oracle-receipt.v1",
                    "kind": "suite_oracle",
                    "case_id": case_id,
                    "runner": row["runner"],
                    "profile": row["profile"],
                    "manifest": row["manifest"],
                    "manifest_sha256": row["manifest_sha256"],
                    "oracle_epoch": ident["oracle_epoch"],
                    "oracle_identity_sha256": ident_sha,
                    "oracle_argv_sha256": sha256_bytes(json.dumps(json.loads(row["oracle_argv_json"]), sort_keys=True).encode()),
                    "oracle_entry": release_receipt_snapshot(entry) if row["runner"] == "release_suite" else suite_receipt_compare_snapshot(entry),
                }
                path = os.path.join(ORACLE_DIR, case_id + ".json")
                blob = (json.dumps(receipt, indent=2, sort_keys=True) + "\n").encode("utf-8")
                existing = open(path, "rb").read() if os.path.exists(path) else None
                if existing is not None and existing != blob and not getattr(args, "force", False):
                    raise EvalError(f"{case_id}: suite oracle receipt changed on re-record")
                with open(path, "wb") as f:
                    f.write(blob)
                index_rows.append({"case_id": case_id, "receipt": rel_to_root(path), "sha256": sha256_bytes(blob), "oracle_epoch": ident["oracle_epoch"]})
            finally:
                shutil.rmtree(work_dir, ignore_errors=True)
        index_rows.sort(key=lambda r: r["case_id"])
        write_tsv(ORACLE_INDEX, ["case_id", "receipt", "sha256", "oracle_epoch"], index_rows)
        print(f"recorded {len(index_rows)} oracle receipts in {rel_to_root(ORACLE_DIR)}")
    return 0


def make_baseline_doc(accepted=None, candidate_sha=None):
    ident = identity()
    ledgers = load_all_ledgers()
    runtime_by_profile = {}
    for row in ledgers["runtime"]:
        if row.get("required", "yes") != "yes":
            continue
        runtime_by_profile.setdefault(row["profile"], []).append(row["case_id"])
    for profile in runtime_by_profile:
        runtime_by_profile[profile].sort()
    host_ids = sorted(row["case_id"] for row in ledgers["host"] if row.get("required", "yes") == "yes")
    cross_ids = sorted(row["case_id"] for row in ledgers["cross"] if row.get("required", "yes") == "yes")
    suite_by_profile = {}
    for row in ledgers["suite"]:
        if row.get("required", "yes") != "yes":
            continue
        suite_by_profile.setdefault(row["profile"], []).append(row["case_id"])
    for profile in suite_by_profile:
        suite_by_profile[profile].sort()
    if accepted is None:
        accepted = {"runtime": [], "host": [], "cross": [], "suite": []}
    return {
        "schema": "action-macos-27.baseline.v1",
        "generated_by": "tools/eval/run.py",
        "epoch": ident["oracle_epoch"],
        "oracle_identity_sha256": identity_digest(),
        "corpus_sha256": corpus_digest(),
        "oracle_index_sha256": oracle_index_digest(),
        "fixtures_manifest_sha256": manifest_digest(),
        "evaluator_sha256": evaluator_digest(),
        "candidate_sha": candidate_sha,
        "accepted": {
            "runtime": sorted(accepted.get("runtime", [])),
            "host": sorted(accepted.get("host", [])),
            "cross": sorted(accepted.get("cross", [])),
            "suite": sorted(accepted.get("suite", [])),
        },
        "denominator": {
            "runtime": runtime_by_profile,
            "host": host_ids,
            "cross": cross_ids,
            "suite": suite_by_profile,
        },
    }


def write_baseline(doc):
    os.makedirs(BASELINE_DIR, exist_ok=True)
    with open(BASELINE_FILE, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=2, sort_keys=True)
        f.write("\n")


def load_baseline(path=None):
    path = path or BASELINE_FILE
    if not os.path.exists(path):
        raise EvalError(f"baseline missing: {path}; run `make baseline` on the oracle host")
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def cmd_baseline(args):
    ident = identity()
    if os.uname().sysname != "Darwin":
        raise EvalError("the initial baseline is generated on the macOS oracle host")
    if os.path.exists(BASELINE_FILE) and not args.force:
        existing = load_baseline()
        if existing.get("accepted", {}).get("runtime") or existing.get("accepted", {}).get("host") or existing.get("accepted", {}).get("cross"):
            raise EvalError("baseline already has accepted cases; use ratchet --update to change it")
    prev = load_baseline() if os.path.exists(BASELINE_FILE) else None
    cmd_oracle(args)
    accepted = None
    if prev is not None and getattr(args, "preserve_accepted", False):
        ledgers = load_all_ledgers()
        accepted = {"runtime": [], "host": [], "cross": [], "suite": []}
        for kind in KINDS:
            valid = {r["case_id"] for r in ledgers[kind] if r.get("required", "yes") == "yes"}
            accepted[kind] = sorted(c for c in prev.get("accepted", {}).get(kind, []) if c in valid)
    doc = make_baseline_doc(accepted)
    write_baseline(doc)
    print(
        "wrote baseline: runtime={} host={} cross={} suite={} accepted={}".format(
            sum(len(v) for v in doc["denominator"]["runtime"].values()),
            len(doc["denominator"]["host"]),
            len(doc["denominator"]["cross"]),
            sum(len(v) for v in doc["denominator"]["suite"].values()),
            {k: len(v) for k, v in doc["accepted"].items()},
        )
    )
    return 0


def select_cases(rows, selector):
    if not selector or selector in ("all", "*"):
        return list(rows)
    patterns = [p.strip() for p in selector.split(",") if p.strip()]
    selected = []
    seen = set()
    for row in rows:
        for pat in patterns:
            if fnmatch.fnmatchcase(row["case_id"], pat):
                if row["case_id"] not in seen:
                    selected.append(row)
                    seen.add(row["case_id"])
                break
    if not selected and patterns:
        raise EvalError(f"no cases matched selector: {selector}")
    return selected


def candidate_env(row, case_dir):
    env = {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "HOME": case_dir,
        "TMPDIR": os.path.join(case_dir, "tmp"),
        "LANG": "C.UTF-8",
    }
    os.makedirs(env["TMPDIR"], exist_ok=True)
    env.update(oracle_env(row))
    env["GITHUB_TOKEN"] = "f0-fake-token-must-not-leak"
    env["ACTIONS_RUNTIME_TOKEN"] = "f0-fake-runtime-token-must-not-leak"
    env["SSH_AUTH_SOCK"] = "/nonexistent/f0.sock"
    return env


def compare_with_oracle(receipt, result, normalize, case_id):
    es = split_exit_signal(result["rc"], normalize)
    problems = []
    if es["exit_code"] != receipt["exit_code"]:
        problems.append(f"exit_code {es['exit_code']} != {receipt['exit_code']}")
    if es["signal"] != receipt["signal"]:
        problems.append(f"signal {es['signal']} != {receipt['signal']}")
    if result["timed_out"]:
        problems.append("timeout")
    out_sha = sha256_bytes(result["stdout"])
    err_sha = sha256_bytes(result["stderr"])
    if out_sha != receipt["stdout_sha256"]:
        problems.append(f"stdout hash differs ({out_sha[:12]} != {receipt['stdout_sha256'][:12]})")
    if err_sha != receipt["stderr_sha256"]:
        problems.append(f"stderr hash differs ({err_sha[:12]} != {receipt['stderr_sha256'][:12]})")
    return problems, es, out_sha, err_sha


def candidate_command(launcher, row):
    env_items = sorted(oracle_env(row).items())
    cmd = [launcher, "run"]
    timeout_sec = (row.get("timeout_sec") or "").strip()
    if timeout_sec:
        cmd += ["--timeout", str(max(1, int(float(timeout_sec))))]
    for k, v in env_items:
        cmd += ["--env", f"{k}={v}"]
    cmd += ["--"] + fixture_argv(row)
    return cmd


def check_runtime_candidate(row, args, oracle_entry, oracle_rec, work, results):
    case_id = row["case_id"]
    normalize = [t for t in row["normalize"].split(";") if t]
    case_dir = None
    try:
        case_dir = stage_case(row, work)
        exe = os.path.join(case_dir, row["fixture"])
        stdin_bytes = decode_stdin(row)
        row_timeout = float(row["timeout_sec"])
        timeout = args.timeout_override if args.timeout_override else row_timeout + 15.0
        cmd = candidate_command(args.launcher, row)
        env = candidate_env(row, case_dir)
        try:
            result = run_process(cmd, case_dir, env, stdin_bytes, timeout)
        except OSError as exc:
            results.append(
                {
                    "case_id": case_id,
                    "status": "incorrect",
                    "target": "candidate",
                    "exit_code": None,
                    "signal": None,
                    "stdout_sha256": None,
                    "stderr_sha256": None,
                    "oracle_receipt_sha256": oracle_entry["sha256"] if oracle_entry else None,
                    "fixture_sha256": row["fixture_sha256"],
                    "fixture_sha256_after": None,
                    "error": f"launcher_error: {exc}",
                    "delegated": False,
                }
            )
            return
        after_sha = sha256_file(exe) if os.path.exists(exe) else "missing"
        aux_modified = []
        for rel, expected in aux_map(row).items():
            path = os.path.join(case_dir, rel)
            actual = sha256_file(path) if os.path.exists(path) else "missing"
            if actual != expected:
                aux_modified.append(rel)
        fixture_modified = after_sha != row["fixture_sha256"] or bool(aux_modified)
        problems, es, out_sha, err_sha = compare_with_oracle(oracle_rec, result, normalize, case_id)
        entry = {
            "case_id": case_id,
            "status": STATUS_RUNTIME_PASS,
            "target": "candidate",
            "exit_code": es["exit_code"],
            "signal": es["signal"],
            "stdout_sha256": out_sha,
            "stderr_sha256": err_sha,
            "stdout_len": len(result["stdout"]),
            "stderr_len": len(result["stderr"]),
            "oracle_receipt_sha256": oracle_entry["sha256"],
            "fixture_sha256": row["fixture_sha256"],
            "fixture_sha256_after": after_sha,
            "duration_ms": result["duration_ms"],
            "compat_sha256": compat_digest(),
            "compat_page_size_scope": compat_scope(),
            "error": "",
            "delegated": False,
        }
        if result["timed_out"]:
            entry["status"] = "incorrect"
            entry["error"] = "timeout"
        elif fixture_modified:
            entry["status"] = "incorrect"
            entry["error"] = "fixture_modified_or_substituted"
        elif problems:
            entry["status"] = "incorrect"
            entry["error"] = "; ".join(problems)
        if entry["status"] != STATUS_RUNTIME_PASS:
            entry["stdout_preview"] = result["stdout"][:400].decode("utf-8", "replace")
            entry["stderr_preview"] = result["stderr"][:400].decode("utf-8", "replace")
        results.append(entry)
    except EvalError as exc:
        results.append(
            {
                "case_id": case_id,
                "status": "incorrect",
                "target": "candidate",
                "exit_code": None,
                "signal": None,
                "stdout_sha256": None,
                "stderr_sha256": None,
                "oracle_receipt_sha256": oracle_entry["sha256"] if oracle_entry else None,
                "fixture_sha256": row["fixture_sha256"],
                "error": str(exc),
                "delegated": False,
            }
        )
    finally:
        if case_dir:
            shutil.rmtree(case_dir, ignore_errors=True)


def verify_cross_oracle_row(case_id, row, receipt, receipt_sha, entry):
    verify_cross_receipt_matches_ledger(row, receipt, receipt_sha, entry)


def check_cross_oracle(row, work):
    case_id = row["case_id"]
    receipt, receipt_sha = load_oracle_receipt(case_id)
    entry = oracle_index().get(case_id)
    try:
        verify_cross_oracle_row(case_id, row, receipt, receipt_sha, entry)
    except EvalError as exc:
        return {"case_id": case_id, "status": "reference_failure", "target": "oracle", "error": str(exc), "delegated": False}
    src_dir = os.path.join(FIXTURES_DIR, row["source_dir"])
    if tree_digest(src_dir) != row["source_manifest_sha256"]:
        return {"case_id": case_id, "status": "reference_failure", "target": "oracle", "error": "source manifest hash mismatch", "delegated": False}
    build_dir = tempfile.mkdtemp(prefix="cross-oracle-", dir=work)
    try:
        shutil.copytree(src_dir, os.path.join(build_dir, "src"))
        build_argv = json.loads(row["build_argv_json"]) if row["build_argv_json"] else []
        rendered = [a.replace("{build_dir}", build_dir) for a in build_argv]
        benv = dict(os.environ)
        benv["CC"] = "clang"
        benv["TARGET"] = "arm64-apple-macos27.0"
        benv.pop("SDKROOT", None)
        binres = run_process(rendered, build_dir, benv, b"", float(cross_opt(row, "build_timeout_sec")))
        if binres["timed_out"] or binres["rc"] != 0:
            return {"case_id": case_id, "status": "reference_failure", "target": "oracle", "error": f"oracle cross build failed rc={binres['rc']}", "delegated": False}
        out_rel = cross_opt(row, "out_path").replace("\\", "/")
        out_bin = os.path.join(build_dir, out_rel)
        if not os.path.isfile(out_bin) or artifact_kind(out_bin) != "macho_arm64":
            return {"case_id": case_id, "status": "reference_failure", "target": "oracle", "error": "oracle cross artifact missing or not ARM64 Mach-O", "delegated": False}
        run_argv = cross_run_argv(row)
        runres = run_process([out_bin] + run_argv, build_dir, {}, b"", float(cross_opt(row, "run_timeout_sec")))
        if runres["timed_out"]:
            return {"case_id": case_id, "status": "reference_failure", "target": "oracle", "error": "oracle cross artifact timed out", "delegated": False}
        es = split_exit_signal(runres["rc"], [])
        ok = (
            es["exit_code"] == receipt["exit_code"]
            and es["signal"] == receipt["signal"]
            and sha256_bytes(runres["stdout"]) == receipt["stdout_sha256"]
            and sha256_bytes(runres["stderr"]) == receipt["stderr_sha256"]
        )
        return {
            "case_id": case_id,
            "status": "pass_cross" if ok else "reference_failure",
            "target": "oracle",
            "exit_code": es["exit_code"],
            "signal": es["signal"],
            "stdout_sha256": sha256_bytes(runres["stdout"]),
            "stderr_sha256": sha256_bytes(runres["stderr"]),
            "contract_sha256": sha256_bytes(row["oracle_receipt"].encode()),
            "delegated": False,
            "error": "" if ok else "cross oracle replay differs from receipt",
        }
    finally:
        shutil.rmtree(build_dir, ignore_errors=True)


def check_cross_candidate(row, args, oracle_entry, oracle_rec, work, results):
    case_id = row["case_id"]
    base = {
        "case_id": case_id,
        "target": "candidate",
        "kind": "cross",
        "contract_sha256": sha256_bytes(row["oracle_receipt"].encode()),
        "source_manifest_sha256": row["source_manifest_sha256"],
        "oracle_receipt_sha256": oracle_entry["sha256"],
        "delegated": False,
    }
    src_dir = os.path.join(FIXTURES_DIR, row["source_dir"])
    if tree_digest(src_dir) != row["source_manifest_sha256"]:
        results.append(dict(base, status="reference_failure", error="cross source manifest hash mismatch"))
        return
    build_dir = tempfile.mkdtemp(prefix="cross-cand-", dir=work)
    try:
        shutil.copytree(src_dir, os.path.join(build_dir, "src"))
        build_argv = json.loads(row["build_argv_json"]) if row["build_argv_json"] else []
        rendered = [a.replace("{build_dir}", build_dir) for a in build_argv]
        benv = dict(os.environ)
        benv["CC"] = os.path.join(ROOT, "toolchain", "zigcc")
        benv["TARGET"] = "arm64-apple-macos27.0"
        benv.pop("SDKROOT", None)
        build_timeout = float(cross_opt(row, "build_timeout_sec"))
        binres = run_process(rendered, build_dir, benv, b"", build_timeout)
        if binres["timed_out"] or binres["rc"] != 0:
            results.append(dict(base, status="incorrect", error=f"cross_build_failed rc={binres['rc']} timed_out={binres['timed_out']}", build_stderr_tail=binres["stderr"][-400:].decode("utf-8", "replace")))
            return
        out_rel = cross_opt(row, "out_path").replace("\\", "/")
        if out_rel.startswith("/") or ".." in out_rel.split("/"):
            results.append(dict(base, status="incorrect", error="cross_artifact_path_invalid"))
            return
        out_bin = os.path.join(build_dir, out_rel)
        if not os.path.isfile(out_bin):
            results.append(dict(base, status="incorrect", error="cross_artifact_missing"))
            return
        kind = artifact_kind(out_bin)
        artifact_sha = sha256_file(out_bin)
        if kind != "macho_arm64":
            results.append(dict(base, status="incorrect", error=f"cross_artifact_not_macho_arm64 ({kind})", artifact_sha256=artifact_sha, artifact_macho_verified=False))
            return
        run_argv = cross_run_argv(row)
        run_timeout = float(cross_opt(row, "run_timeout_sec"))
        case_dir = tempfile.mkdtemp(prefix="cross-guest-", dir=work)
        try:
            staged_bin = os.path.join(case_dir, out_rel)
            os.makedirs(os.path.dirname(staged_bin), exist_ok=True)
            shutil.copyfile(out_bin, staged_bin)
            os.chmod(staged_bin, 0o755)
            for rel in [p for p in cross_opt(row, "run_aux_files").split(";") if p]:
                src = os.path.join(build_dir, rel)
                dst = os.path.join(case_dir, rel)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copyfile(src, dst)
            env = {
                "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
                "HOME": case_dir,
                "TMPDIR": os.path.join(case_dir, "tmp"),
                "LANG": "C.UTF-8",
            }
            os.makedirs(env["TMPDIR"], exist_ok=True)
            cmd = [args.launcher, "run", "--timeout", str(int(run_timeout)), "--", "./" + out_rel] + run_argv
            started = time.monotonic()
            try:
                result = run_process(cmd, case_dir, env, b"", run_timeout + 30.0)
            except OSError as exc:
                results.append(dict(base, status="incorrect", error=f"launcher_error: {exc}", artifact_sha256=artifact_sha, artifact_macho_verified=True))
                return
            problems, es, out_sha, err_sha = compare_with_oracle(oracle_rec, result, [], case_id)
            staged_after = sha256_file(staged_bin) if os.path.exists(staged_bin) else "missing"
            entry = dict(
                base,
                status=STATUS_CROSS_PASS,
                exit_code=es["exit_code"],
                signal=es["signal"],
                stdout_sha256=out_sha,
                stderr_sha256=err_sha,
                stdout_len=len(result["stdout"]),
                stderr_len=len(result["stderr"]),
                artifact_sha256=artifact_sha,
                artifact_size=os.path.getsize(out_bin),
                artifact_macho_verified=True,
                artifact_sha256_after=staged_after,
                compat_sha256=compat_digest(),
                compat_page_size_scope=compat_scope(),
                build_duration_ms=binres["duration_ms"],
                duration_ms=round((time.monotonic() - started) * 1000.0 + binres["duration_ms"], 3),
                error="",
            )
            if result["timed_out"]:
                entry["status"] = "incorrect"
                entry["error"] = "timeout"
            elif staged_after != artifact_sha:
                entry["status"] = "incorrect"
                entry["error"] = "artifact_modified_or_substituted"
            elif problems:
                entry["status"] = "incorrect"
                entry["error"] = "; ".join(problems)
            if entry["status"] != STATUS_CROSS_PASS:
                entry["stdout_preview"] = result["stdout"][:400].decode("utf-8", "replace")
                entry["stderr_preview"] = result["stderr"][:400].decode("utf-8", "replace")
            results.append(entry)
        finally:
            shutil.rmtree(case_dir, ignore_errors=True)
    finally:
        shutil.rmtree(build_dir, ignore_errors=True)


def check_runtime_oracle(row, args, oracle_entry, oracle_rec, work, results):
    case_id = row["case_id"]
    normalize = [t for t in row["normalize"].split(";") if t]
    case_dir = stage_case(row, work)
    try:
        result = run_process(fixture_argv(row), case_dir, oracle_env(row), decode_stdin(row), float(row["timeout_sec"]))
        problems, es, out_sha, err_sha = compare_with_oracle(oracle_rec, result, normalize, case_id)
        entry = {
            "case_id": case_id,
            "status": STATUS_RUNTIME_PASS,
            "target": "oracle",
            "exit_code": es["exit_code"],
            "signal": es["signal"],
            "stdout_sha256": out_sha,
            "stderr_sha256": err_sha,
            "oracle_receipt_sha256": oracle_entry["sha256"],
            "fixture_sha256": row["fixture_sha256"],
            "duration_ms": result["duration_ms"],
            "error": "; ".join(problems),
            "delegated": False,
        }
        if problems or result["timed_out"]:
            entry["status"] = "reference_failure"
        results.append(entry)
    finally:
        shutil.rmtree(case_dir, ignore_errors=True)


def suite_runner_detail(runner, candidate):
    detail = {"runner_error": str(candidate.get("error") or "")[:300]}
    guest = candidate.get("guest")
    if isinstance(guest, dict):
        detail["guest"] = {k: guest.get(k) for k in ("rc", "duration_ms", "timed_out")}
        detail["guest"]["stderr_preview"] = str(guest.get("stderr_preview") or "")[:400]
    cmds = candidate.get("commands")
    if isinstance(cmds, list):
        detail["commands"] = [
            {
                "step": c.get("step"),
                "rc": c.get("rc"),
                "timed_out": c.get("timed_out"),
                "stderr_tail": str(c.get("stderr_tail") or "")[:300],
                "stdout_tail": str(c.get("stdout_tail") or "")[:200],
            }
            for c in cmds
        ]
    for key in ("notices_rc", "cargo_version_rc", "version_rc", "grep_rc", "step_a_rc", "step_b_rc", "metadata_problem", "cache", "xsh_asset_sha256"):
        if key in candidate:
            detail[key] = candidate[key]
    runs = candidate.get("runs")
    if isinstance(runs, list):
        detail["runs"] = [
            {
                "key": r.get("key"),
                "exit_code": r.get("exit_code"),
                "timed_out": r.get("timed_out"),
                "stdout_tail": str(r.get("stdout_tail") or "")[-1200:],
                "stderr_tail": str(r.get("stderr_tail") or "")[-600:],
            }
            for r in runs
        ][:6]
    for key in ("notices_stdout", "notices_stderr", "step_a_stderr_preview", "step_b_stderr_preview", "version_stdout", "stdout_norm", "tests_guest_stdout_preview", "test_summary", "guest_id", "guest_ps"):
        if key in candidate:
            detail[key] = str(candidate.get(key))[:6000 if key in ("guest_ps",) else 400]
    return detail


def check_suite_case(row, args, oracle_entry, oracle_rec, work, results):
    case_id = row["case_id"]
    runner = row["runner"]
    allowed_ids = native_oracle_ids(case_id) if args.target == "candidate" else set()
    entry_base = {
        "case_id": case_id,
        "kind": "suite",
        "runner": runner,
        "shard": row.get("shard", ""),
        "profile": row["profile"],
        "manifest_sha256": row["manifest_sha256"],
        "oracle_receipt_sha256": oracle_entry["sha256"],
        "contract_sha256": sha256_bytes(row["oracle_receipt"].encode()),
        "compat_sha256": compat_digest(),
        "compat_page_size_scope": compat_scope(),
        "delegated": False,
    }
    work_dir = tempfile.mkdtemp(prefix="suite-check-", dir=work)
    try:
        out_path = os.path.join(work_dir, "result.json")
        try:
            argv = suite_argvs(row, args.target == "oracle", out_path, work_dir)
        except EvalError as exc:
            results.append(dict(entry_base, status="reference_failure", error=str(exc)))
            return
        timeout = float(row["timeout_sec"] or 3600) + 120.0
        started = time.monotonic()
        res = run_process(argv, ROOT, dict(os.environ), b"", timeout)
        elapsed_ms = round((time.monotonic() - started) * 1000.0, 1)
        candidate = None
        if res["timed_out"] or res["rc"] != 0:
            detail = ""
            extra = {}
            partial = None
            try:
                partial = find_suite_entry(out_path, case_id)
                detail = f" runner_entry_status={partial.get('status')} error={str(partial.get('error'))[:200]}"
                extra["runner_detail"] = suite_runner_detail(runner, partial)
            except EvalError:
                detail = f" stderr={res['stderr'][-300:].decode('utf-8', 'replace')}"
            tolerant_runner_exit = (
                not res["timed_out"] and bool(allowed_ids) and runner == "usr_suite"
                and partial is not None and partial.get("status") == "incorrect"
                and partial.get("error") == "hook_release mismatch"
            )
            if not tolerant_runner_exit:
                sys.stderr.write(f"suite runner failure detail {case_id}: {json.dumps(extra, sort_keys=True)[:1500]}\n")
                results.append(dict(entry_base, status="incorrect", target=args.target, error=f"suite runner failed rc={res['rc']} timed_out={res['timed_out']}{detail}", duration_ms=elapsed_ms, **extra))
                return
            candidate = partial
        if candidate is None:
            try:
                candidate = find_suite_entry(out_path, case_id)
            except EvalError as exc:
                results.append(dict(entry_base, status="incorrect", target=args.target, error=str(exc), duration_ms=elapsed_ms))
                return
        pass_status = STATUS_RELEASE_PASS if runner == "release_suite" else STATUS_SUITE_PASS
        if args.target == "oracle":
            problems = []
            if candidate.get("error"):
                problems.append(f"oracle entry error: {str(candidate.get('error'))[:200]}")
            problems.extend(suite_oracle_compare(runner, oracle_rec["oracle_entry"], candidate))
            results.append(dict(
                entry_base,
                status=pass_status if not problems else "reference_failure",
                target="oracle",
                error="" if not problems else "; ".join(problems),
                duration_ms=elapsed_ms,
                test_ids_sha256=candidate.get("test_ids_sha256"),
                counts=candidate.get("counts"),
            ))
            return
        tolerant_invalid = (
            bool(allowed_ids) and runner == "usr_suite"
            and candidate.get("status") == "incorrect" and candidate.get("error") == "hook_release mismatch"
        )
        problems = []
        if candidate.get("error") and not tolerant_invalid:
            problems.append(f"runner error: {str(candidate.get('error'))[:200]}")
        if not suite_entry_status_ok(runner, candidate) and not tolerant_invalid:
            problems.append(f"status is not a suite pass (got {candidate.get('status')!r})")
        if runner == "xsh_suite" and candidate.get("manifest_sha256") != row["manifest_sha256"]:
            problems.append("manifest digest differs from ledger")
        problems.extend(suite_oracle_compare(runner, oracle_rec["oracle_entry"], candidate, allowed_ids))
        failed_ids = candidate.get("failed_ids")
        if failed_ids is None and runner == "usr_suite":
            test_ids = candidate.get("test_ids")
            if isinstance(test_ids, dict):
                failed_ids = sorted(k for k, v in test_ids.items() if v == "failed")
        entry = dict(
            entry_base,
            status=pass_status if not problems else "incorrect",
            target="candidate",
            execution=candidate.get("execution"),
            error="; ".join(problems),
            duration_ms=elapsed_ms,
            test_ids_sha256=candidate.get("test_ids_sha256"),
            counts=candidate.get("counts"),
            failed_ids=(failed_ids or [])[:50],
            missing_ids=(candidate.get("missing_ids") or [])[:50],
            extra_ids=(candidate.get("extra_ids") or [])[:50],
        )
        if runner == "release_suite":
            for key in ("artifact_sha256", "artifact_size", "artifact_name", "receipt_sha256",
                        "closure", "build", "guest", "checks"):
                if key in candidate:
                    entry[key] = candidate[key]
        if problems:
            entry["runner_detail"] = suite_runner_detail(runner, candidate)
        results.append(entry)
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def cmd_check(args):
    suite = args.suite
    if suite == "all":
        kinds = list(KINDS)
    else:
        kinds = [suite]
    results = []
    oracle_idx = oracle_index()
    if args.target == "oracle":
        if os.uname().sysname != "Darwin":
            raise EvalError("oracle replay must run on the macOS oracle host")
        identity_py = os.path.join(ROOT, "probes", "oracle", "identity.py")
        p = subprocess.run([sys.executable, identity_py, "--verify", IDENTITY_FILE], capture_output=True, text=True)
        if p.returncode != 0:
            raise EvalError(f"current host does not match oracle identity: {p.stdout}{p.stderr}")
    with tempfile.TemporaryDirectory(prefix="f0-check-") as work:
        for kind in kinds:
            rows = select_cases(load_ledger(kind), args.cases)
            if kind == "suite" and getattr(args, "shard", ""):
                rows = [r for r in rows if r.get("shard") == args.shard]
                if not rows:
                    raise EvalError(f"no suite cases in shard {args.shard}")
            for row in rows:
                case_id = row["case_id"]
                if kind == "runtime":
                    if row["required"] != "yes":
                        continue
                    entry = oracle_idx.get(case_id)
                    if entry is None:
                        results.append(
                            {
                                "case_id": case_id,
                                "status": "blocked",
                                "target": args.target,
                                "error": "missing oracle receipt",
                                "delegated": False,
                            }
                        )
                        continue
                    receipt, receipt_sha = load_oracle_receipt(case_id)
                    if receipt_sha != entry["sha256"]:
                        results.append(
                            {
                                "case_id": case_id,
                                "status": "reference_failure",
                                "target": args.target,
                                "error": "oracle receipt hash mismatch",
                                "delegated": False,
                            }
                        )
                        continue
                    if args.target == "oracle":
                        check_runtime_oracle(row, args, entry, receipt, work, results)
                    else:
                        if not args.launcher:
                            results.append(
                                {
                                    "case_id": case_id,
                                    "status": "blocked",
                                    "target": "candidate",
                                    "error": "no_backend",
                                    "delegated": False,
                                }
                            )
                        else:
                            check_runtime_candidate(row, args, entry, receipt, work, results)
                elif kind == "host":
                    if row["required"] != "yes":
                        continue
                    if args.target == "oracle":
                        raise EvalError("host cases have no oracle replay; run TARGET=candidate with LAUNCHER")
                    driver = row["driver"]
                    if not args.launcher:
                        results.append(
                            {
                                "case_id": case_id,
                                "status": "blocked",
                                "target": "candidate",
                                "error": "no_backend",
                                "delegated": False,
                            }
                        )
                        continue
                    host_driver = os.path.join(ROOT, "tools", "eval", "host_cases.py")
                    if not os.path.exists(host_driver):
                        results.append(
                            {
                                "case_id": case_id,
                                "status": "blocked",
                                "target": "candidate",
                                "error": "host_case_driver_missing",
                                "delegated": False,
                            }
                        )
                        continue
                    p = subprocess.run(
                        [
                            sys.executable,
                            host_driver,
                            "--driver",
                            driver,
                            "--spec",
                            row["spec_json"],
                            "--expect",
                            row["expect_json"],
                            "--launcher",
                            args.launcher,
                        ],
                        capture_output=True,
                        text=True,
                    )
                    try:
                        payload = json.loads(p.stdout)
                    except ValueError:
                        payload = {"status": "blocked", "error": f"driver output invalid: {p.stderr[:200]}"}
                    payload["case_id"] = case_id
                    payload["target"] = "candidate"
                    payload["driver"] = driver
                    payload["driver_sha256"] = sha256_file(host_driver) if os.path.exists(host_driver) else None
                    payload.setdefault("delegated", False)
                    results.append(payload)
                elif kind == "cross":
                    if args.target == "oracle":
                        results.append(check_cross_oracle(row, work))
                    else:
                        if row["required"] != "yes":
                            continue
                        entry = oracle_idx.get(case_id)
                        if entry is None:
                            results.append({"case_id": case_id, "status": "blocked", "target": "candidate", "error": "missing oracle receipt", "delegated": False})
                            continue
                        receipt, receipt_sha = load_oracle_receipt(case_id)
                        if receipt_sha != entry["sha256"]:
                            results.append({"case_id": case_id, "status": "reference_failure", "target": "candidate", "error": "oracle receipt hash mismatch", "delegated": False})
                            continue
                        try:
                            verify_cross_receipt_matches_ledger(row, receipt, receipt_sha, entry)
                        except EvalError as exc:
                            results.append({"case_id": case_id, "status": "reference_failure", "target": "candidate", "error": str(exc), "delegated": False})
                            continue
                        if not args.launcher:
                            results.append({"case_id": case_id, "status": "blocked", "target": "candidate", "error": "no_backend", "delegated": False})
                            continue
                        check_cross_candidate(row, args, entry, receipt, work, results)
                elif kind == "suite":
                    if row["required"] != "yes":
                        continue
                    entry = oracle_idx.get(case_id)
                    if entry is None:
                        results.append({"case_id": case_id, "status": "blocked", "target": args.target, "error": "missing oracle receipt", "delegated": False})
                        continue
                    receipt, receipt_sha = load_oracle_receipt(case_id)
                    try:
                        verify_suite_receipt_matches_ledger(row, receipt, receipt_sha, entry)
                    except EvalError as exc:
                        results.append({"case_id": case_id, "status": "reference_failure", "target": args.target, "error": str(exc), "delegated": False})
                        continue
                    check_suite_case(row, args, entry, receipt, work, results)
    selected_ids = [r["case_id"] for r in results]
    if len(selected_ids) != len(set(selected_ids)):
        raise EvalError("duplicate case IDs selected")
    doc = {
        "schema": "action-macos-27.results.v1",
        "target": "oracle" if args.target == "oracle" else "candidate",
        "suite": ",".join(kinds),
        "candidate_sha": args.candidate_sha,
        "corpus_sha256": corpus_digest(),
        "evaluator_sha256": evaluator_digest(),
        "results": results,
    }
    out = args.out or os.path.join(ROOT, ".work", "results.json")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=2, sort_keys=True)
        f.write("\n")
    counts = {}
    for r in results:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    print(json.dumps({"out": out, "target": doc["target"], "counts": counts}, sort_keys=True))
    if args.target == "oracle":
        bad = sum(v for k, v in counts.items() if k not in (STATUS_RUNTIME_PASS, STATUS_CROSS_PASS, STATUS_SUITE_PASS, STATUS_RELEASE_PASS))
        return 0 if bad == 0 else 1
    bad = sum(v for k, v in counts.items() if k not in (STATUS_RUNTIME_PASS, STATUS_HOST_PASS, STATUS_CROSS_PASS, STATUS_SUITE_PASS, STATUS_RELEASE_PASS))
    return 0 if bad == 0 else 1


def cmd_merge(args):
    docs = []
    for path in args.inputs:
        with open(path, "r", encoding="utf-8") as f:
            docs.append((path, json.load(f)))
    if not docs:
        raise EvalError("merge needs at least one results file")
    first = docs[0][1]
    for key in ("schema", "target", "candidate_sha", "corpus_sha256", "evaluator_sha256"):
        val = first.get(key)
        for path, doc in docs[1:]:
            if doc.get(key) != val:
                raise EvalError(f"merge: {key} differs between results files ({path})")
    if first.get("schema") != "action-macos-27.results.v1":
        raise EvalError("merge: results schema mismatch")
    merged = []
    seen = set()
    for _path, doc in docs:
        for entry in doc.get("results") or []:
            cid = entry.get("case_id")
            if cid in seen:
                raise EvalError(f"merge: duplicate case_id {cid}")
            seen.add(cid)
            merged.append(entry)
    merged.sort(key=lambda r: r.get("case_id", ""))
    out_doc = dict(first)
    out_doc["results"] = merged
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(out_doc, f, indent=2, sort_keys=True)
        f.write("\n")
    counts = {}
    for r in merged:
        counts[r.get("status")] = counts.get(r.get("status"), 0) + 1
    print(json.dumps({"out": args.out, "results": len(merged), "counts": counts}, sort_keys=True))
    return 0


def valid_pass_for_result(kind, row, res, oracle_idx):
    case_id = row["case_id"]
    if res.get("target") != "candidate":
        return False, "result target is not candidate"
    if res.get("delegated"):
        return False, "delegated result cannot count as pass"
    if kind == "runtime":
        if res.get("status") != STATUS_RUNTIME_PASS:
            return False, "status is not pass_native"
        if res.get("compat_sha256") != compat_digest():
            return False, "compat library digest mismatch"
        entry = oracle_idx.get(case_id)
        if not entry:
            return False, "missing oracle index entry"
        if res.get("oracle_receipt_sha256") != entry["sha256"]:
            return False, "forged receipt: oracle receipt hash mismatch"
        if res.get("fixture_sha256") != row["fixture_sha256"]:
            return False, "forged result: fixture hash mismatch"
        if res.get("fixture_sha256_after") != row["fixture_sha256"]:
            return False, "fixture modified or substituted"
        receipt, receipt_sha = load_oracle_receipt(case_id)
        if receipt_sha != entry["sha256"]:
            return False, "oracle receipt tampered"
        if res.get("stdout_sha256") != receipt["stdout_sha256"]:
            return False, "forged result: stdout hash differs from oracle"
        if res.get("stderr_sha256") != receipt["stderr_sha256"]:
            return False, "forged result: stderr hash differs from oracle"
        if res.get("error"):
            return False, f"result carries error: {res.get('error')}"
        if res.get("signal") is not None:
            es = {"exit_code": None, "signal": res.get("signal")}
        else:
            es = {"exit_code": res.get("exit_code"), "signal": None}
        if es["exit_code"] != receipt["exit_code"] or es["signal"] != receipt["signal"]:
            return False, "forged result: exit/signal differs from oracle"
        return True, ""
    if kind == "host":
        if res.get("status") != STATUS_HOST_PASS:
            return False, "status is not pass_host"
        if res.get("contract_sha256") != sha256_bytes(row["expect_json"].encode()):
            return False, "host contract digest mismatch"
        if res.get("driver") != row["driver"]:
            return False, "host driver mismatch"
        driver_sha = sha256_file(os.path.join(ROOT, "tools", "eval", "host_cases.py"))
        if res.get("driver_sha256") != driver_sha:
            return False, "host driver digest mismatch"
        checks = res.get("checks")
        if not isinstance(checks, dict) or not checks or not all(checks.values()):
            return False, "host checks missing or failed"
        return True, ""
    if kind == "suite":
        want_status = STATUS_RELEASE_PASS if row["runner"] == "release_suite" else STATUS_SUITE_PASS
        if res.get("status") != want_status:
            return False, f"status is not {want_status}"
        if res.get("contract_sha256") != sha256_bytes(row["oracle_receipt"].encode()):
            return False, "suite contract digest mismatch"
        if res.get("manifest_sha256") != row["manifest_sha256"]:
            return False, "suite manifest digest mismatch"
        if res.get("runner") != row["runner"]:
            return False, "suite runner mismatch"
        if res.get("delegated"):
            return False, "delegated result cannot count as pass"
        entry = oracle_idx.get(case_id)
        if not entry or res.get("oracle_receipt_sha256") != entry["sha256"]:
            return False, "forged receipt: oracle receipt hash mismatch"
        if res.get("compat_sha256") != compat_digest():
            return False, "compat library digest mismatch"
        if res.get("error"):
            return False, f"result carries error: {res.get('error')}"
        if row["runner"] == "xsh_suite" and res.get("execution") != "guest":
            return False, "suite result did not execute in the guest"
        receipt, receipt_sha = load_oracle_receipt(case_id)
        if receipt_sha != entry["sha256"]:
            return False, "oracle receipt tampered"
        if receipt.get("manifest_sha256") != row["manifest_sha256"]:
            return False, "oracle receipt manifest mismatch"
        allowed_ids = native_oracle_ids(case_id)
        candidate_failed = set(res.get("failed_ids") or [])
        if row["runner"] == "xsh_suite":
            oracle_per_test = (receipt.get("oracle_entry") or {}).get("per_test") or {}
            oracle_failed = {k for k, v in oracle_per_test.items() if v in SUITE_FAILED_OUTCOMES}
            if not candidate_failed <= (oracle_failed | allowed_ids):
                return False, "candidate failed test IDs the oracle passed"
        counts = res.get("counts")
        if isinstance(counts, dict):
            for key in ("missing", "extra", "timed_out", "cancelled", "not_executed"):
                if counts.get(key):
                    return False, f"suite counts report {key}={counts.get(key)}"
            if row["runner"] == "xsh_suite":
                if counts.get("failed", 0) != len(candidate_failed):
                    return False, f"suite counts report failed={counts.get('failed')} but lists {len(candidate_failed)} failed IDs"
            elif counts.get("failed"):
                if not candidate_failed <= allowed_ids or counts.get("failed") != len(candidate_failed):
                    return False, f"suite counts report failed={counts.get('failed')}"
        if res.get("missing_ids") or res.get("extra_ids"):
            return False, "suite result lists missing/extra test IDs"
        if row["runner"] != "xsh_suite":
            unlisted = sorted(candidate_failed - allowed_ids)
            if unlisted:
                return False, "suite result lists failed test IDs"
        if row["runner"] == "release_suite":
            oracle_entry = receipt.get("oracle_entry") or {}
            problems = suite_oracle_compare(row["runner"], oracle_entry, res, allowed_ids)
            if problems:
                return False, "; ".join(problems)
            if oracle_entry.get("artifact_sha256") is not None:
                if res.get("artifact_sha256") != oracle_entry.get("artifact_sha256"):
                    return False, "release artifact sha256 differs from the oracle receipt"
                if oracle_entry.get("artifact_size") is not None and res.get("artifact_size") != oracle_entry.get("artifact_size"):
                    return False, "release artifact size differs from the oracle receipt"
            closure = res.get("closure")
            if isinstance(closure, dict):
                if closure.get("ok") is not True or closure.get("dynamic_lookup_ordinal_imports") != 0:
                    return False, "release artifact strict closure audit not ok"
        return True, ""
    if res.get("status") != STATUS_CROSS_PASS:
        return False, "status is not pass_cross"
    if res.get("contract_sha256") != sha256_bytes(row["oracle_receipt"].encode()):
        return False, "cross contract digest mismatch"
    if res.get("source_manifest_sha256") != row["source_manifest_sha256"]:
        return False, "cross source manifest digest mismatch"
    if res.get("delegated"):
        return False, "delegated result cannot count as pass"
    entry = oracle_idx.get(case_id)
    if not entry or res.get("oracle_receipt_sha256") != entry["sha256"]:
        return False, "forged receipt: oracle receipt hash mismatch"
    if res.get("artifact_macho_verified") is not True:
        return False, "cross artifact is not verified ARM64 Mach-O"
    asha = res.get("artifact_sha256")
    if not isinstance(asha, str) or not re.fullmatch(r"[0-9a-f]{64}", asha):
        return False, "cross artifact digest missing"
    if res.get("artifact_sha256_after") != asha:
        return False, "cross artifact modified or substituted"
    if res.get("compat_sha256") != compat_digest():
        return False, "compat library digest mismatch"
    receipt, receipt_sha = load_oracle_receipt(case_id)
    if receipt_sha != entry["sha256"]:
        return False, "oracle receipt tampered"
    if res.get("stdout_sha256") != receipt["stdout_sha256"]:
        return False, "forged result: stdout hash differs from oracle"
    if res.get("stderr_sha256") != receipt["stderr_sha256"]:
        return False, "forged result: stderr hash differs from oracle"
    if res.get("error"):
        return False, f"result carries error: {res.get('error')}"
    if res.get("signal") is not None:
        es = {"exit_code": None, "signal": res.get("signal")}
    else:
        es = {"exit_code": res.get("exit_code"), "signal": None}
    if es["exit_code"] != receipt["exit_code"] or es["signal"] != receipt["signal"]:
        return False, "forged result: exit/signal differs from oracle"
    return True, ""


def cmd_ratchet(args):
    baseline = load_baseline(args.baseline)
    if getattr(args, "launcher", ""):
        if not args.candidate_sha:
            raise EvalError("ratchet --launcher requires --candidate-sha")
        check_args = argparse.Namespace(
            target="candidate",
            suite=getattr(args, "suite", "runtime"),
            cases=getattr(args, "cases", ""),
            launcher=args.launcher,
            out=args.results,
            candidate_sha=args.candidate_sha,
            timeout_override=getattr(args, "timeout_override", 0),
        )
        cmd_check(check_args)
    if not os.path.exists(args.results):
        raise EvalError(f"results file missing: {args.results}")
    with open(args.results, "r", encoding="utf-8") as f:
        doc = json.load(f)
    if doc.get("schema") != "action-macos-27.results.v1":
        raise EvalError("results schema mismatch")
    if doc.get("target") != "candidate":
        raise EvalError("only candidate results may ratchet (oracle results are not candidate progress)")
    if doc.get("evaluator_sha256") != evaluator_digest():
        raise EvalError("results evaluator_sha256 differs from current evaluator; rerun make check")
    if doc.get("corpus_sha256") != corpus_digest():
        raise EvalError("corpus digest differs from frozen baseline; new epoch or tamper")
    cand = doc.get("candidate_sha")
    if not isinstance(cand, str) or not re.fullmatch(r"[0-9a-f]{40}", cand):
        raise EvalError("results candidate_sha must be a 40-hex commit SHA")
    if args.candidate_sha and cand != args.candidate_sha:
        raise EvalError("results candidate_sha differs from expected candidate")
    ledgers = load_all_ledgers()
    by_kind = {
        "runtime": {r["case_id"]: r for r in ledgers["runtime"] if r["required"] == "yes"},
        "host": {r["case_id"]: r for r in ledgers["host"] if r["required"] == "yes"},
        "cross": {r["case_id"]: r for r in ledgers["cross"] if r["required"] == "yes"},
        "suite": {r["case_id"]: r for r in ledgers["suite"] if r["required"] == "yes"},
    }
    native_oracle_scope_checked(by_kind)
    oracle_idx = oracle_index()
    seen = set()
    results = doc.get("results")
    if not isinstance(results, list):
        raise EvalError("results must be a list")
    parsed = {}
    for res in results:
        cid = res.get("case_id")
        if not cid:
            raise EvalError("result entry missing case_id")
        if cid in seen:
            raise EvalError(f"duplicate case_id in results: {cid}")
        seen.add(cid)
        kind = None
        for k, mapping in by_kind.items():
            if cid in mapping:
                kind = k
                break
        if kind is None:
            raise EvalError(f"unknown case_id in results: {cid}")
        if res.get("status") not in VALID_STATUSES:
            raise EvalError(f"{cid}: invalid status {res.get('status')}")
        parsed[cid] = (kind, res)
    accepted_new = {"runtime": [], "host": [], "cross": [], "suite": []}
    failures = []
    for cid, (kind, res) in sorted(parsed.items()):
        if res.get("status", "").startswith("pass_"):
            ok, why = valid_pass_for_result(kind, by_kind[kind][cid], res, oracle_idx)
            if not ok:
                failures.append(f"{cid}: {why}")
            else:
                accepted_new[kind].append(cid)
    if failures:
        raise EvalError("invalid passing results: " + "; ".join(failures))
    for kind in KINDS:
        for cid in baseline.get("accepted", {}).get(kind, []):
            if cid not in parsed:
                raise EvalError(f"regression: accepted case missing from results: {cid}")
            _, res = parsed[cid]
            ok, why = valid_pass_for_result(kind, by_kind[kind][cid], res, oracle_idx)
            if not ok:
                raise EvalError(f"regression: accepted case no longer passes: {cid} ({why})")
    for kind in KINDS:
        for cid in baseline.get("accepted", {}).get(kind, []):
            if cid not in accepted_new[kind]:
                accepted_new[kind].append(cid)
    executed = sum(1 for _, res in parsed.values() if res.get("status") not in ("blocked", "untested"))
    if executed == 0:
        raise EvalError("no candidate cases executed (all results blocked/untested); nothing to ratchet")
    if args.update:
        missing = []
        for kind, mapping in by_kind.items():
            for cid in sorted(mapping):
                if cid not in parsed:
                    missing.append(cid)
        if missing:
            raise EvalError("full sweep required for baseline update; missing: " + ", ".join(missing[:10]))
        newdoc = make_baseline_doc(accepted_new, doc.get("candidate_sha"))
        write_baseline(newdoc)
        print(json.dumps({"baseline_updated": True, "accepted": {k: len(v) for k, v in accepted_new.items()}}, sort_keys=True))
    else:
        gains = {}
        for kind in KINDS:
            old = set(baseline.get("accepted", {}).get(kind, []))
            gains[kind] = sorted(set(accepted_new[kind]) - old)
        print(json.dumps({"ratchet": "ok", "executed": executed, "accepted": {k: len(v) for k, v in accepted_new.items()}, "new_passes": {k: len(v) for k, v in gains.items()}}, sort_keys=True))
    return 0


def cmd_gate(args):
    if args.phase not in GATES:
        raise EvalError(f"unknown gate phase {args.phase}")
    if not os.path.exists(args.results):
        raise EvalError(f"results file missing: {args.results}")
    with open(args.results, "r", encoding="utf-8") as f:
        doc = json.load(f)
    if doc.get("schema") != "action-macos-27.results.v1":
        raise EvalError("results schema mismatch")
    if doc.get("target") != "candidate":
        raise EvalError("gate needs candidate results")
    if doc.get("evaluator_sha256") != evaluator_digest():
        raise EvalError("results evaluator_sha256 differs from current evaluator; rerun make check")
    if doc.get("corpus_sha256") != corpus_digest():
        raise EvalError("results corpus digest differs from frozen baseline; new epoch or tamper")
    cand = doc.get("candidate_sha")
    if not isinstance(cand, str) or not re.fullmatch(r"[0-9a-f]{40}", cand):
        raise EvalError("results candidate_sha must be a 40-hex commit SHA")
    if args.candidate_sha and cand != args.candidate_sha:
        raise EvalError("results candidate_sha differs from expected candidate")
    baseline = load_baseline(args.baseline)
    ledgers = load_all_ledgers()
    by_kind = {
        "runtime": {r["case_id"]: r for r in ledgers["runtime"] if r["required"] == "yes"},
        "host": {r["case_id"]: r for r in ledgers["host"] if r["required"] == "yes"},
        "cross": {r["case_id"]: r for r in ledgers["cross"] if r["required"] == "yes"},
        "suite": {r["case_id"]: r for r in ledgers["suite"] if r["required"] == "yes"},
    }
    native_scope = native_oracle_scope_checked(by_kind)
    oracle_idx = oracle_index()
    results = {}
    for res in doc.get("results") or []:
        cid = res.get("case_id")
        if not cid:
            raise EvalError("result entry missing case_id")
        if cid in results:
            raise EvalError(f"duplicate case_id in results: {cid}")
        results[cid] = res
    expected = {}
    for kind in KINDS:
        for cid in baseline.get("accepted", {}).get(kind, []):
            expected[cid] = kind
    for kind in KINDS:
        for cid, row in by_kind[kind].items():
            if row.get("gate") == args.phase:
                expected[cid] = kind
    missing = sorted(cid for cid in expected if cid not in results)
    failing = []
    for cid in sorted(expected):
        if cid not in results:
            continue
        kind = expected[cid]
        res = results[cid]
        ok, why = valid_pass_for_result(kind, by_kind[kind][cid], res, oracle_idx)
        if not ok:
            failing.append({"case_id": cid, "kind": kind, "gate": by_kind[kind][cid].get("gate"), "status": res.get("status"), "why": why})
    ok = not missing and not failing
    alongside = []
    for kind in KINDS:
        for cid in sorted(by_kind[kind]):
            row = by_kind[kind][cid]
            if row.get("gate") != "HP":
                continue
            res = results.get(cid)
            if res is None:
                alongside.append({"case_id": cid, "kind": kind, "status": "missing"})
                continue
            good, why = valid_pass_for_result(kind, row, res, oracle_idx)
            entry = {"case_id": cid, "kind": kind, "status": res.get("status"), "pass": good}
            if not good:
                entry["why"] = why
            alongside.append(entry)
    native_oracle = []
    for scope_entry in native_scope:
        cid = scope_entry["case_id"]
        tid = scope_entry["test_id"]
        res = results.get(cid)
        if res is None:
            native_oracle.append({"case_id": cid, "test_id": tid, "status": "missing", "pass": False, "why": "case result missing"})
            continue
        good, why = valid_pass_for_result("suite", by_kind["suite"][cid], res, oracle_idx)
        failed = tid in (res.get("failed_ids") or [])
        if failed:
            status = "failed"
        elif good:
            status = "passed"
        else:
            status = str(res.get("status") or "unknown")
        entry = {"case_id": cid, "test_id": tid, "status": status, "pass": good}
        if not good:
            entry["why"] = why
        elif failed:
            entry["why"] = "native-oracle covered failure"
        native_oracle.append(entry)
    print(
        json.dumps(
            {
                "gate": "ok" if ok else "fail",
                "phase": args.phase,
                "candidate_sha": cand,
                "expected": len(expected),
                "passed": len(expected) - len(missing) - len(failing),
                "missing": missing,
                "failing": failing,
                "host_provisioning": alongside,
                "native_oracle": native_oracle,
            },
            sort_keys=True,
        )
    )
    return 0 if ok else 1


LEGACY_UNIT_RE = re.compile(r"^(F[0-8]-[0-9]{2}):\s*")
TICKET_ID_RE = re.compile(r"^AMAC-[1-9][0-9]*$")
RESERVATION_RE = re.compile(
    r"Reservation: base_sha=([0-9a-f]{40}) scope=(\S+) worker=(\S+) expires_at=(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z)"
)
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")


def load_work_records():
    records = []
    if not os.path.isdir(WORK_TICKETS):
        return records
    for name in sorted(os.listdir(WORK_TICKETS)):
        if not name.endswith(".json"):
            continue
        path = os.path.join(WORK_TICKETS, name)
        with open(path, "r", encoding="utf-8") as f:
            doc = json.load(f)
        if not isinstance(doc, dict):
            raise EvalError(f"{name}: work record must be a JSON object")
        doc["_file"] = name
        records.append(doc)
    return records


def parse_reservation(doc):
    text = doc.get("problem") or ""
    matches = list(RESERVATION_RE.finditer(text))
    if not matches:
        return None
    if len(matches) > 1:
        raise EvalError(f"{doc['ref']['id']}: multiple reservations recorded")
    match = matches[0]
    scope = match.group(2)
    if scope != ",".join(doc.get("scope") or []):
        raise EvalError(f"{doc['ref']['id']}: reservation scope differs from ticket scope")
    return {"base_sha": match.group(1), "scope": scope, "worker": match.group(3), "expires_at": match.group(4)}


def load_tickets():
    """Read work/tickets and map each typed ticket to its campaign queue state."""
    tickets = []
    seen = set()
    for doc in load_work_records():
        if doc.get("kind") != "ticket":
            continue
        ref = doc.get("ref") or {}
        tid = ref.get("id")
        if ref.get("repo") != TICKET_REPO or not isinstance(tid, str) or not TICKET_ID_RE.fullmatch(tid):
            raise EvalError(f"{doc['_file']}: invalid ticket reference")
        if tid in seen:
            raise EvalError(f"duplicate ticket id {tid}")
        seen.add(tid)
        if doc.get("version") != 2 or doc.get("campaign") != "darwin-ci":
            raise EvalError(f"{tid}: expected a version 2 darwin-ci ticket")
        deps = []
        for dep in doc.get("depends_on") or []:
            if not isinstance(dep, dict) or dep.get("repo") != TICKET_REPO or not isinstance(dep.get("id"), str):
                raise EvalError(f"{tid}: dependency outside {TICKET_REPO}")
            deps.append(dep["id"])
        scope = doc.get("scope") or []
        if not isinstance(scope, list) or not scope or len(set(scope)) != len(scope):
            raise EvalError(f"{tid}: invalid scope")
        capabilities = doc.get("capabilities") or []
        state = doc.get("state")
        resolution = doc.get("resolution")
        reservation = parse_reservation(doc) if state == "open" else None
        if state == "closed":
            completion = doc.get("completion")
            if resolution == "done" and isinstance(completion, dict) and isinstance(completion.get("revision"), str):
                state_name = "accepted"
            elif resolution == "cancelled":
                state_name = "cancelled"
            else:
                raise EvalError(f"{tid}: closed ticket needs resolution done with a completion receipt")
        elif state == "open":
            if reservation is not None:
                state_name = "claimed"
            elif "parked" in capabilities:
                state_name = "parked"
            elif capabilities:
                state_name = "blocked"
            else:
                state_name = "proposed"
        else:
            raise EvalError(f"{tid}: bad ticket state {state}")
        match = LEGACY_UNIT_RE.match(doc.get("title") or "")
        legacy = match.group(1) if match else None
        tickets.append(
            {
                "id": tid,
                "legacy": legacy,
                "phase": legacy.split("-")[0] if legacy else None,
                "title": doc.get("title") or "",
                "state": state,
                "resolution": resolution,
                "state_name": state_name,
                "scope": scope,
                "depends_on": deps,
                "capabilities": capabilities,
                "reservation": reservation,
                "done_when": doc.get("done_when") or [],
                "doc": doc,
            }
        )
    ids = {t["id"] for t in tickets}
    legacy_ids = [t["legacy"] for t in tickets if t["legacy"]]
    if len(legacy_ids) != len(set(legacy_ids)):
        raise EvalError("duplicate legacy unit ID in ticket titles")
    for t in tickets:
        for dep in t["depends_on"]:
            if dep not in ids:
                raise EvalError(f"{t['id']}: unknown dependency {dep}")
    return tickets


def ticket_tag(ticket):
    return ticket["legacy"] or ticket["id"]


def ticket_scope_text(ticket):
    return ",".join(ticket["scope"])


def load_approved():
    if not os.path.exists(APPROVED):
        return []
    return read_tsv(APPROVED, ["phase", "status", "source", "date"])


def cmd_status(args):
    tickets = load_tickets()
    approved = load_approved()
    base = load_baseline() if os.path.exists(BASELINE_FILE) else None
    print(f"epoch: {identity()['oracle_epoch']}")
    print("approved phases: " + (", ".join(r["phase"] for r in approved if r["status"] == "approved") or "none"))
    state_counts = {}
    for t in tickets:
        state_counts[t["state_name"]] = state_counts.get(t["state_name"], 0) + 1
    print("queue: " + " ".join(f"{k}={v}" for k, v in sorted(state_counts.items())))
    by_id = {t["id"]: t for t in tickets}
    for t in tickets:
        if t["phase"] == "F0":
            deps = ",".join(ticket_tag(by_id[d]) for d in t["depends_on"]) or "-"
            print(f"  {ticket_tag(t)}: {t['state_name']} depends={deps} scope={ticket_scope_text(t)}")
    for t in sorted(tickets, key=ticket_tag):
        if t["state_name"] == "claimed":
            r = t["reservation"]
            print(f"  claim {ticket_tag(t)}: worker={r['worker']} base={r['base_sha'][:12]} expires={r['expires_at']} scope={r['scope']}")
    if base:
        for kind in KINDS:
            acc = base["accepted"][kind]
            if kind == "runtime":
                den = base["denominator"]["runtime"]
                print("runtime accepted: " + " ".join(f"{p}={len([i for i in ids if i in acc])}/{len(ids)}" for p, ids in sorted(den.items())))
            elif kind == "suite":
                den = base["denominator"].get("suite", {})
                print("suite accepted: " + (" ".join(f"{p}={len([i for i in ids if i in acc])}/{len(ids)}" for p, ids in sorted(den.items())) or "0/0"))
            else:
                den = base["denominator"][kind]
                print(f"{kind} accepted: {len([i for i in den if i in acc])}/{len(den)}")
        print(f"baseline candidate_sha: {base.get('candidate_sha')}")
    else:
        print("baseline: missing")
    return 0


def cmd_next(args):
    tickets = load_tickets()
    claims = {t["id"]: t for t in tickets if t["state_name"] == "claimed"}
    approved = {r["phase"] for r in load_approved() if r["status"] == "approved"}
    by_id = {t["id"]: t for t in tickets}
    accepted = {t["id"] for t in tickets if t["state_name"] == "accepted"}
    ready = []
    for t in tickets:
        if t["state_name"] in ("accepted", "parked", "blocked", "claimed"):
            continue
        if t["phase"] not in approved:
            continue
        if any(d not in accepted for d in t["depends_on"]):
            continue
        ready.append(t)
    if not ready:
        active = sorted(claims, key=lambda cid: ticket_tag(claims[cid]))
        if active:
            print(
                "ACTIVE_CLAIMS: "
                + ",".join(f"{ticket_tag(claims[cid])}({ticket_scope_text(claims[cid])})" for cid in active)
            )
        unapproved = sorted(
            {t["phase"] for t in tickets if t["state_name"] not in ("accepted",) and t["phase"] and t["phase"] not in approved}
        )
        if active:
            print(f"STOP: claimed units still open ({','.join(ticket_tag(claims[cid]) for cid in active)}); no unclaimed ready unit")
            return 2
        if unapproved:
            print(f"STOP: milestone checkpoint; owner approval required for {','.join(unapproved)}")
            return 2
        print("STOP: no ready unit in approved phases")
        return 2
    ready.sort(key=lambda t: (unlocks_count(t["legacy"] or t["id"]), ticket_tag(t)))
    best = ready[-1]
    deps = ",".join(ticket_tag(by_id[d]) for d in best["depends_on"]) or "-"
    print(f"NEXT {ticket_tag(best)} phase={best['phase']} scope={ticket_scope_text(best)}")
    print(f"closing_set={'; '.join(best['done_when'])}")
    print(f"depends_on={deps} ready_candidates={','.join(ticket_tag(t) for t in ready)}")
    return 0


def unlocks_count(unit_id):
    path = os.path.join(ROOT, "campaign", "ledger", "unlocks.tsv")
    if not os.path.exists(path):
        return 0
    rows = read_tsv(path, ["unit", "case_globs", "notes"])
    for row in rows:
        if row["unit"] == unit_id:
            globs = [g for g in row["case_globs"].split(";") if g]
            count = 0
            for kind in KINDS:
                for row2 in load_ledger(kind):
                    if row2.get("required") != "yes":
                        continue
                    if any(fnmatch.fnmatchcase(row2["case_id"], g) for g in globs):
                        count += 1
            return count
    return 0


def validate_work_tickets(tickets, check):
    docs = load_work_records()
    campaigns = {d.get("id"): d for d in docs if d.get("kind") == "campaign"}
    gates = {d.get("id"): d for d in docs if d.get("kind") == "gate"}
    by_id = {t["id"]: t for t in tickets}
    for doc in docs:
        kind = doc.get("kind")
        name = doc["_file"]
        if kind == "ticket":
            tid = (doc.get("ref") or {}).get("id")
            check(name == f"{tid}.json", f"work/tickets/{name}: filename does not match ticket id {tid}")
            check(doc.get("version") == 2, f"{tid}: ticket version must be 2")
            check((doc.get("ref") or {}).get("repo") == TICKET_REPO, f"{tid}: wrong ticket repository")
            check(doc.get("campaign") == "darwin-ci", f"{tid}: wrong campaign")
            check(isinstance(doc.get("title"), str) and bool(doc["title"].strip()), f"{tid}: missing title")
            check(doc.get("state") in ("open", "closed"), f"{tid}: bad state")
            check(doc.get("priority") in ("P0", "P1", "P2", "P3", "P4"), f"{tid}: bad priority")
            for key in ("problem", "recommendation"):
                value = doc.get(key)
                if value is not None:
                    check(
                        isinstance(value, str) and bool(value.strip()) and "\n" not in value and len(value.encode()) <= 2000,
                        f"{tid}: invalid {key}",
                    )
            done_when = doc.get("done_when")
            check(
                isinstance(done_when, list) and 0 < len(done_when) <= 20 and len(set(done_when)) == len(done_when),
                f"{tid}: invalid done_when",
            )
            if isinstance(done_when, list):
                for item in done_when:
                    check(
                        isinstance(item, str) and bool(item.strip()) and "\n" not in item and len(item.encode()) <= 2000,
                        f"{tid}: invalid done_when item",
                    )
            scope = doc.get("scope")
            check(isinstance(scope, list) and bool(scope), f"{tid}: missing scope")
            if isinstance(scope, list):
                for path in scope:
                    parts = path.split("/") if isinstance(path, str) else [""]
                    check(
                        isinstance(path, str) and bool(path) and "\\" not in path
                        and all(p not in ("", ".", "..", ".git") for p in parts),
                        f"{tid}: invalid scope path {path!r}",
                    )
            capabilities = doc.get("capabilities") or []
            check(
                isinstance(capabilities, list) and all(isinstance(c, str) and NAME_RE.fullmatch(c) for c in capabilities),
                f"{tid}: invalid capabilities",
            )
            seen_deps = set()
            for dep in doc.get("depends_on") or []:
                check(
                    isinstance(dep, dict) and dep.get("repo") == TICKET_REPO and dep.get("id") in by_id,
                    f"{tid}: invalid dependency {dep}",
                )
                if isinstance(dep, dict) and isinstance(dep.get("id"), str):
                    seen_deps.add(dep["id"])
            check(len(seen_deps) == len(doc.get("depends_on") or []), f"{tid}: duplicate dependency")
            if doc.get("state") == "closed":
                resolution = doc.get("resolution")
                completion = doc.get("completion")
                if resolution == "cancelled":
                    check(completion is None, f"{tid}: cancelled ticket has a completion receipt")
                else:
                    check(resolution == "done", f"{tid}: closed ticket resolution must be done")
                    check(isinstance(completion, dict), f"{tid}: closed ticket needs a completion receipt")
                    if isinstance(completion, dict):
                        revision = completion.get("revision")
                        check(
                            isinstance(revision, str) and bool(re.fullmatch(r"[0-9a-f]{40}", revision or "")),
                            f"{tid}: completion revision must be a 40-hex commit",
                        )
                        verified = completion.get("verified")
                        check(
                            isinstance(verified, str) and bool(verified.strip()) and "\n" not in verified
                            and len(verified.encode()) <= 2000,
                            f"{tid}: invalid completion receipt",
                        )
                check(not capabilities, f"{tid}: closed ticket cannot declare capabilities")
            else:
                check(doc.get("resolution") is None and doc.get("completion") is None, f"{tid}: open ticket must not be resolved")
        elif kind == "campaign":
            check(doc.get("version") == 1, f"work/tickets/{name}: campaign version must be 1")
            check(isinstance(doc.get("id"), str) and bool(NAME_RE.fullmatch(doc["id"])), f"work/tickets/{name}: invalid campaign id")
            check(doc.get("disposition") in ("active", "paused", "retired"), f"work/tickets/{name}: invalid campaign disposition")
            required = doc.get("required_tickets")
            check(isinstance(required, list) and bool(required), f"work/tickets/{name}: campaign needs required_tickets")
            required_ids = set()
            for ref in required or []:
                check(
                    isinstance(ref, dict) and ref.get("repo") == TICKET_REPO and ref.get("id") in by_id,
                    f"work/tickets/{name}: invalid required ticket {ref}",
                )
                if isinstance(ref, dict):
                    required_ids.add(ref.get("id"))
            for t in tickets:
                if t["doc"].get("campaign") == doc.get("id"):
                    check(t["id"] in required_ids, f"{t['id']}: missing from campaign {doc.get('id')} required_tickets")
            gate_ids = doc.get("gate_ids")
            check(isinstance(gate_ids, list) and bool(gate_ids), f"work/tickets/{name}: campaign needs gate_ids")
            for gid in gate_ids or []:
                check(gid in gates, f"work/tickets/{name}: unknown gate {gid}")
        elif kind == "gate":
            check(doc.get("version") == 1, f"work/tickets/{name}: gate version must be 1")
            check(isinstance(doc.get("id"), str) and bool(NAME_RE.fullmatch(doc["id"])), f"work/tickets/{name}: invalid gate id")
            targets = doc.get("targets")
            check(
                isinstance(targets, list) and bool(targets)
                and all(isinstance(x, str) and NAME_RE.fullmatch(x) for x in targets),
                f"work/tickets/{name}: invalid gate targets",
            )
            check(isinstance(doc.get("tool"), str) and bool(doc["tool"].strip()), f"work/tickets/{name}: missing gate tool")
        else:
            check(False, f"work/tickets/{name}: unexpected record kind {kind}")
    campaign = campaigns.get("darwin-ci")
    if campaign:
        roots = campaign.get("scope") or []
        for t in tickets:
            for path in t["scope"]:
                check(any(path == r or path.startswith(r + "/") for r in roots), f"{t['id']}: scope {path} outside campaign scope")
    visiting, done = set(), set()

    def walk(tid, stack):
        if tid in done:
            return
        if tid in visiting:
            check(False, f"dependency cycle: {' -> '.join(stack + [tid])}")
            return
        visiting.add(tid)
        for dep in by_id[tid]["depends_on"]:
            if dep in by_id:
                walk(dep, stack + [tid])
        visiting.discard(tid)
        done.add(tid)

    for t in tickets:
        walk(t["id"], [])
    for t in tickets:
        doc = t["doc"]
        has_marker = "Reservation:" in (doc.get("problem") or "")
        if t["state"] == "open" and t["state_name"] == "claimed":
            check(t["reservation"] is not None, f"{t['id']}: claimed ticket has no parsed reservation")
        if t["state"] == "open" and has_marker and t["reservation"] is None:
            check(False, f"{t['id']}: malformed reservation text")
        if t["state"] == "closed" and has_marker:
            check(False, f"{t['id']}: closed ticket still records a reservation")


def cmd_preflight(args):
    errors = []
    warnings = []
    notes = []

    def check(cond, msg):
        if not cond:
            errors.append(msg)

    for kind, path in LEDGERS.items():
        check(os.path.exists(path), f"missing ledger {rel_to_root(path)}")
    check(os.path.exists(EXCLUSIONS), "missing exclusions.tsv")
    check(os.path.exists(FIXTURES_MANIFEST), "missing fixtures manifest")
    check(os.path.exists(IDENTITY_FILE), "missing oracle identity")
    check(os.path.exists(BASELINE_FILE), "missing baseline")
    check(os.path.exists(COMPAT_SHA), "missing compat digest runtime/compat/binary.sha256")
    if os.path.exists(COMPAT_LIB) and os.path.exists(COMPAT_SHA):
        try:
            compat_digest()
        except EvalError as exc:
            check(False, str(exc))
    else:
        check(os.path.exists(COMPAT_LIB), "missing compat library runtime/compat/bin/libdarwin27compat.dylib")
    if errors:
        for e in errors:
            print(f"ERROR: {e}")
        return 1
    # fixtures manifest
    recorded = read_tsv(FIXTURES_MANIFEST, ["path", "bytes", "sha256"])
    actual = fixtures_manifest_rows()
    check(recorded == actual, "fixtures manifest differs from files (run make manifest when intended)")
    ident = identity()
    ident_sha = identity_digest()
    idx_rows = read_tsv(ORACLE_INDEX, ["case_id", "receipt", "sha256", "oracle_epoch"])
    idx = {r["case_id"]: r for r in idx_rows}
    check(len(idx) == len(idx_rows), "duplicate case_id in oracle index")
    ledgers = load_all_ledgers()
    all_ids = {}
    for kind in KINDS:
        cols = {"runtime": RUNTIME_COLUMNS, "host": HOST_COLUMNS, "cross": CROSS_COLUMNS, "suite": SUITE_COLUMNS}[kind]
        for row in ledgers[kind]:
            missing_cols = [c for c in cols if c not in row]
            check(not missing_cols, f"{kind} row missing columns: {missing_cols}")
            cid = row["case_id"]
            check(cid not in all_ids, f"duplicate case_id across ledgers: {cid}")
            all_ids[cid] = kind
            check(row["required"] in ("yes", "no"), f"{cid}: required must be yes/no")
            check(row["gate"] in GATES, f"{cid}: bad gate {row['gate']}")
    # runtime ledger
    for row in ledgers["runtime"]:
        cid = row["case_id"]
        normalize = [t for t in row["normalize"].split(";") if t]
        check(all(t in ALLOWED_NORMALIZE for t in normalize), f"{cid}: unknown normalize token")
        if row["required"] != "yes":
            continue
        check(row["profile"] in RUNTIME_PROFILES, f"{cid}: bad profile")
        check(row["kind"] in ("fixture",), f"{cid}: unsupported runtime kind {row['kind']}")
        fixture = os.path.join(FIXTURES_DIR, row["fixture"])
        check(os.path.exists(fixture), f"{cid}: fixture missing {row['fixture']}")
        if os.path.exists(fixture):
            check(sha256_file(fixture) == row["fixture_sha256"], f"{cid}: fixture hash mismatch")
            with open(fixture, "rb") as f:
                check(f.read(4) == MACHO_MAGIC_64_LE, f"{cid}: fixture is not Mach-O")
        try:
            argv = json.loads(row["argv_json"]) if row["argv_json"] else []
            check(isinstance(argv, list) and all(isinstance(a, str) for a in argv), f"{cid}: argv_json not string list")
        except ValueError:
            check(False, f"{cid}: invalid argv_json")
        try:
            env = json.loads(row["env_json"]) if row["env_json"] else {}
            check(isinstance(env, dict), f"{cid}: env_json not object")
        except ValueError:
            check(False, f"{cid}: invalid env_json")
        try:
            base64.b64decode(row["stdin_b64"]) if row["stdin_b64"] else b""
        except Exception:
            check(False, f"{cid}: invalid stdin_b64")
        for rel, expected in aux_map(row).items():
            p = os.path.join(FIXTURES_DIR, rel)
            check(os.path.exists(p), f"{cid}: aux missing {rel}")
            if os.path.exists(p):
                check(sha256_file(p) == expected, f"{cid}: aux hash mismatch {rel}")
        entry = idx.get(cid)
        check(entry is not None, f"{cid}: missing oracle index entry")
        if entry:
            rec_path = os.path.join(ROOT, entry["receipt"])
            check(os.path.exists(rec_path), f"{cid}: oracle receipt file missing")
            if os.path.exists(rec_path):
                rec, rsha = load_oracle_receipt(cid)
                check(rsha == entry["sha256"], f"{cid}: oracle receipt hash mismatch")
                check(rec.get("oracle_epoch") == ident["oracle_epoch"], f"{cid}: oracle epoch mismatch")
                check(rec.get("oracle_identity_sha256") == ident_sha, f"{cid}: oracle identity hash mismatch")
                try:
                    verify_oracle_receipt_matches_ledger(row, rec, rsha, entry)
                except EvalError as exc:
                    check(False, str(exc))
    # host ledger
    host_drivers = set()
    host_driver_path = os.path.join(ROOT, "tools", "eval", "host_cases.py")
    if os.path.exists(host_driver_path):
        src = open(host_driver_path, encoding="utf-8").read()
        block = re.search(r"DRIVERS = \{(.*?)\n\}", src, re.S)
        if block:
            host_drivers.update(re.findall(r'"([a-z0-9_]+)"\s*:', block.group(1)))
    for row in ledgers["host"]:
        cid = row["case_id"]
        if row["required"] != "yes":
            continue
        check(row["profile"] == "host", f"{cid}: host profile must be host")
        try:
            spec = json.loads(row["spec_json"])
            check(isinstance(spec, dict), f"{cid}: spec_json not object")
        except ValueError:
            check(False, f"{cid}: invalid spec_json")
        try:
            expect = json.loads(row["expect_json"])
            check(isinstance(expect, dict) and bool(expect), f"{cid}: expect_json must be nonempty object")
        except ValueError:
            check(False, f"{cid}: invalid expect_json")
        if args.require_host_drivers:
            check(row["driver"] in host_drivers, f"{cid}: host driver missing: {row['driver']}")
    # cross ledger
    for row in ledgers["cross"]:
        cid = row["case_id"]
        if row["required"] != "yes":
            continue
        check(row["profile"] == "build", f"{cid}: cross profile must be build")
        src_dir = os.path.join(FIXTURES_DIR, row["source_dir"])
        check(os.path.isdir(src_dir), f"{cid}: cross source dir missing")
        if os.path.isdir(src_dir):
            check(tree_digest(src_dir) == row["source_manifest_sha256"], f"{cid}: cross source manifest hash mismatch")
        out_rel = cross_opt(row, "out_path").replace("\\", "/")
        check(not out_rel.startswith("/") and ".." not in out_rel.split("/"), f"{cid}: cross out_path must be relative inside the build dir")
        try:
            cross_run_argv(row)
        except EvalError as exc:
            check(False, str(exc))
        for key in ("build_timeout_sec", "run_timeout_sec"):
            try:
                check(float(cross_opt(row, key)) > 0, f"{cid}: {key} must be positive")
            except ValueError:
                check(False, f"{cid}: {key} must be a number")
        entry = idx.get(cid)
        if entry:
            rec_path = os.path.join(ROOT, entry["receipt"])
            check(os.path.exists(rec_path), f"{cid}: cross oracle receipt missing")
            if os.path.exists(rec_path):
                rec, rsha = load_oracle_receipt(cid)
                check(rsha == entry["sha256"], f"{cid}: cross oracle receipt hash mismatch")
                check(rec.get("oracle_epoch") == ident["oracle_epoch"], f"{cid}: cross oracle epoch mismatch")
                check(rec.get("oracle_identity_sha256") == ident_sha, f"{cid}: cross oracle identity hash mismatch")
                try:
                    verify_cross_receipt_matches_ledger(row, rec, rsha, entry)
                except EvalError as exc:
                    check(False, str(exc))
        else:
            check(False, f"{cid}: cross case missing oracle receipt")
    # suite ledger
    suite_index_rows = read_tsv(SUITES_INDEX, ["case_id", "manifest", "sha256", "test_id_count", "test_ids_sha256"]) if os.path.exists(SUITES_INDEX) else []
    check(os.path.exists(SUITES_INDEX), "missing suite manifest index campaign/cases/suites/index.tsv")
    suite_idx = {}
    for row2 in suite_index_rows:
        suite_idx[row2["case_id"]] = row2
        mpath = os.path.join(ROOT, row2["manifest"])
        check(os.path.exists(mpath), f"{row2['case_id']}: suite manifest missing {row2['manifest']}")
        if os.path.exists(mpath):
            check(sha256_file(mpath) == row2["sha256"], f"{row2['case_id']}: suite manifest hash differs from suites/index.tsv")
            with open(mpath, "r", encoding="utf-8") as mf:
                mdoc = json.load(mf)
            ids = mdoc.get("test_ids")
            check(isinstance(ids, list) and str(len(ids)) == row2["test_id_count"], f"{row2['case_id']}: suite manifest test_id_count mismatch")
            if isinstance(ids, list):
                digest = sha256_bytes(("\n".join(ids) + "\n").encode()) if ids else sha256_bytes(b"")
                check(digest == row2["test_ids_sha256"], f"{row2['case_id']}: suite manifest test_ids_sha256 mismatch")
                check(ids == sorted(ids), f"{row2['case_id']}: suite manifest test_ids are not sorted")
    for row in ledgers["suite"]:
        cid = row["case_id"]
        if row["required"] != "yes":
            continue
        check(row["profile"] in ("xsh", "usr", "release", "host-provisioning"), f"{cid}: suite profile must be xsh, usr, release or host-provisioning")
        if row["profile"] == "host-provisioning":
            check(row["gate"] == "HP", f"{cid}: host-provisioning profile cases use gate HP")
        elif row["gate"] == "HP":
            check(False, f"{cid}: gate HP is reserved for the host-provisioning profile")
        check(row["runner"] in ("xsh_suite", "usr_suite", "release_suite"), f"{cid}: unknown suite runner {row['runner']}")
        idxrow = suite_idx.get(cid)
        check(idxrow is not None, f"{cid}: missing suites/index.tsv entry")
        if idxrow is not None:
            check(idxrow["manifest"] == row["manifest"], f"{cid}: suite manifest path differs from index")
            check(idxrow["sha256"] == row["manifest_sha256"], f"{cid}: suite manifest_sha256 differs from index")
        mpath = os.path.join(ROOT, row["manifest"])
        if os.path.exists(mpath):
            check(sha256_file(mpath) == row["manifest_sha256"], f"{cid}: suite manifest file hash mismatch")
        try:
            oargv = json.loads(row["oracle_argv_json"])
            cargv = json.loads(row["candidate_argv_json"])
            check(isinstance(oargv, list) and oargv and isinstance(cargv, list) and cargv, f"{cid}: suite argv_json must be non-empty lists")
        except ValueError:
            check(False, f"{cid}: suite argv_json is not valid JSON")
        entry = idx.get(cid)
        if entry:
            rec_path = os.path.join(ROOT, entry["receipt"])
            check(os.path.exists(rec_path), f"{cid}: suite oracle receipt missing")
            if os.path.exists(rec_path):
                rec, rsha = load_oracle_receipt(cid)
                check(rsha == entry["sha256"], f"{cid}: suite oracle receipt hash mismatch")
                check(rec.get("oracle_epoch") == ident["oracle_epoch"], f"{cid}: suite oracle epoch mismatch")
                check(rec.get("oracle_identity_sha256") == ident_sha, f"{cid}: suite oracle identity hash mismatch")
                try:
                    verify_suite_receipt_matches_ledger(row, rec, rsha, entry)
                except EvalError as exc:
                    check(False, str(exc))
        else:
            check(False, f"{cid}: suite case missing oracle receipt")
    # native-oracle scope record
    check(os.path.exists(NATIVE_ORACLE_SCOPE), "missing native-oracle scope record campaign/cases/native-oracle-scope.tsv")
    native_scope_rows = []
    if os.path.exists(NATIVE_ORACLE_SCOPE):
        try:
            native_scope_rows = read_native_oracle_scope()
        except EvalError as exc:
            check(False, str(exc))
    suite_by_id = {r["case_id"]: r for r in ledgers["suite"]}
    for scope_entry in native_scope_rows:
        cid = scope_entry["case_id"]
        tid = scope_entry["test_id"]
        row = suite_by_id.get(cid)
        check(row is not None, f"{cid}: native-oracle scope references an unknown suite case")
        if row is None:
            continue
        check(row["required"] == "yes", f"{cid}: native-oracle scope case is not a required suite case")
        check(row["profile"] != "host-provisioning", f"{cid}: native-oracle scope duplicates host-provisioning profile coverage")
        check(scope_entry["manifest"] == row["manifest"], f"{cid}: native-oracle manifest path differs from frozen suite ledger")
        check(scope_entry["manifest_sha256"] == row["manifest_sha256"], f"{cid}: native-oracle manifest digest differs from frozen suite ledger")
        mpath = os.path.join(ROOT, row["manifest"])
        if os.path.exists(mpath):
            check(sha256_file(mpath) == scope_entry["manifest_sha256"], f"{cid}: native-oracle manifest digest differs from file")
            with open(mpath, "r", encoding="utf-8") as mf:
                mdoc = json.load(mf)
            ids = mdoc.get("test_ids") if isinstance(mdoc, dict) else None
            check(isinstance(ids, list) and tid in ids, f"{cid}: native-oracle test ID not in frozen manifest: {tid}")
        else:
            check(False, f"{cid}: native-oracle manifest missing {row['manifest']}")
        check(scope_entry["oracle_receipt"] == row["oracle_receipt"], f"{cid}: native-oracle receipt path differs from frozen suite ledger")
        idx_entry = idx.get(cid)
        check(idx_entry is not None and scope_entry["oracle_receipt_sha256"] == idx_entry["sha256"], f"{cid}: native-oracle oracle evidence digest differs from oracle index")
        rec_path = os.path.join(ROOT, scope_entry["oracle_receipt"])
        check(os.path.exists(rec_path), f"{cid}: native-oracle receipt missing: {scope_entry['oracle_receipt']}")
        if os.path.exists(rec_path):
            check(sha256_file(rec_path) == scope_entry["oracle_receipt_sha256"], f"{cid}: native-oracle receipt digest differs from file")
            rec, _ = load_oracle_receipt(cid)
            oracle_e = rec.get("oracle_entry") if isinstance(rec, dict) else None
            oracle_e = oracle_e if isinstance(oracle_e, dict) else {}
            if row["runner"] == "xsh_suite":
                outcome = (oracle_e.get("per_test") or {}).get(tid)
                check(outcome is not None and outcome not in SUITE_FAILED_OUTCOMES, f"{cid}: native-oracle receipt does not record {tid} as passed")
            elif row["runner"] == "usr_suite":
                outcome = (oracle_e.get("test_ids") or {}).get(tid)
                check(outcome == "ok", f"{cid}: native-oracle receipt does not record {tid} as ok")
            else:
                check(False, f"{cid}: native-oracle scope runner {row['runner']} has no per-test oracle evidence")
    # exclusions
    excl_rows = read_tsv(EXCLUSIONS, EXCLUSION_COLUMNS)
    excl_seen = set()
    pending_excl = 0
    for row in excl_rows:
        cid = row["case_id"]
        check(cid not in excl_seen, f"duplicate exclusion {cid}")
        excl_seen.add(cid)
        check(cid not in all_ids, f"excluded case also in ledger: {cid}")
        check(bool(row["reason"].strip()), f"{cid}: exclusion needs reason")
        check(bool(row["native_residual_coverage"].strip()), f"{cid}: exclusion needs native_residual_coverage")
        check(row["owner_approval"] in ("pending", "approved"), f"{cid}: bad owner_approval")
        if row["owner_approval"] != "approved":
            pending_excl += 1
    if pending_excl:
        warnings.append(f"{pending_excl} exclusions await owner approval (must be approved at checkpoint)")
    # baseline consistency
    base = load_baseline()
    check(base.get("epoch") == ident["oracle_epoch"], "baseline epoch mismatch")
    check(base.get("oracle_identity_sha256") == ident_sha, "baseline identity hash mismatch")
    check(base.get("corpus_sha256") == corpus_digest(), "baseline corpus digest mismatch (corpus changed without new baseline)")
    check(base.get("oracle_index_sha256") == oracle_index_digest(), "baseline oracle index mismatch")
    check(base.get("fixtures_manifest_sha256") == manifest_digest(), "baseline fixtures manifest mismatch")
    check(base.get("evaluator_sha256") == evaluator_digest(), "baseline evaluator digest mismatch")
    for kind in KINDS:
        acc = base["accepted"][kind]
        check(acc == sorted(acc), f"baseline accepted {kind} not sorted")
        check(len(acc) == len(set(acc)), f"baseline accepted {kind} has duplicates")
        for cid in acc:
            check(cid in all_ids and all_ids[cid] == kind, f"baseline accepted unknown {kind} case {cid}")
    runtime_den = base["denominator"]["runtime"]
    expected_den = {}
    for row in ledgers["runtime"]:
        if row["required"] == "yes":
            expected_den.setdefault(row["profile"], []).append(row["case_id"])
    for p in expected_den:
        expected_den[p].sort()
    check(runtime_den == expected_den, "baseline runtime denominator differs from frozen runtime ledger")
    check(base["denominator"]["host"] == sorted(r["case_id"] for r in ledgers["host"] if r["required"] == "yes"), "baseline host denominator mismatch")
    check(base["denominator"]["cross"] == sorted(r["case_id"] for r in ledgers["cross"] if r["required"] == "yes"), "baseline cross denominator mismatch")
    suite_den = {}
    for row in ledgers["suite"]:
        if row.get("required", "yes") == "yes":
            suite_den.setdefault(row["profile"], []).append(row["case_id"])
    for profile in suite_den:
        suite_den[profile].sort()
    check(base["denominator"].get("suite", {}) == suite_den, "baseline suite denominator mismatch")
    # queue: typed tickets in work/tickets/
    approved = load_approved()
    approved_phases = [r["phase"] for r in approved if r["status"] == "approved"]
    if "F0" not in approved_phases:
        errors.append("F0 is not recorded as owner-approved")
    try:
        tickets = load_tickets()
    except (EvalError, ValueError, OSError) as exc:
        check(False, f"work/tickets: {exc}")
        tickets = []
    else:
        check(bool(tickets), "work/tickets has no tickets")
        validate_work_tickets(tickets, check)
    pending_claims = [ticket_tag(t) for t in tickets if t["state_name"] == "claimed"]
    if pending_claims:
        notes.append("active claims: " + ",".join(sorted(pending_claims)))
    # negative controls
    nc = os.path.join(ROOT, "tools", "eval", "negative_controls.py")
    check(os.path.exists(nc), "missing negative_controls.py")
    if os.path.exists(nc) and not args.skip_negative_controls:
        p = subprocess.run([sys.executable, nc, "--root", ROOT], capture_output=True, text=True, timeout=180)
        notes.append("negative_controls: " + (p.stdout.strip().splitlines()[-1] if p.stdout.strip() else p.stderr.strip()[:200]))
        check(p.returncode == 0, f"negative controls failed: {p.stdout[-800:]}{p.stderr[-400:]}")
    for w in warnings:
        print(f"WARN: {w}")
    for n in notes:
        print(f"NOTE: {n}")
    if errors:
        for e in errors:
            print(f"ERROR: {e}")
        print(f"PREFLIGHT FAIL: {len(errors)} error(s)")
        return 1
    print("PREFLIGHT OK")
    return 0


def cmd_info(args):
    print(
        json.dumps(
            {
                "epoch": identity()["oracle_epoch"],
                "corpus_sha256": corpus_digest(),
                "oracle_identity_sha256": identity_digest(),
                "oracle_index_sha256": oracle_index_digest(),
                "fixtures_manifest_sha256": manifest_digest(),
                "evaluator_sha256": evaluator_digest(),
                "compat_sha256": compat_digest(),
                "compat_page_size_scope": compat_scope(),
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("manifest")
    mg = sub.add_parser("merge")
    mg.add_argument("--out", required=True)
    mg.add_argument("inputs", nargs="+")
    o = sub.add_parser("oracle")
    o.add_argument("--force", action="store_true")
    o.add_argument("--cases", default="")
    b = sub.add_parser("baseline")
    b.add_argument("--force", action="store_true")
    b.add_argument("--preserve-accepted", action="store_true")
    c = sub.add_parser("check")
    c.add_argument("--target", choices=("candidate", "oracle"), default="candidate")
    c.add_argument("--suite", choices=("runtime", "host", "cross", "suite", "all"), default="runtime")
    c.add_argument("--cases", default="")
    c.add_argument("--shard", default="")
    c.add_argument("--launcher", default="")
    c.add_argument("--out", default="")
    c.add_argument("--candidate-sha", default=None)
    c.add_argument("--timeout-override", type=float, default=0)
    r = sub.add_parser("ratchet")
    r.add_argument("--results", default=os.path.join(ROOT, ".work", "results.json"))
    r.add_argument("--baseline", default=None)
    r.add_argument("--update", action="store_true")
    r.add_argument("--launcher", default="")
    r.add_argument("--candidate-sha", default=None)
    r.add_argument("--suite", choices=("runtime", "host", "cross", "suite", "all"), default="runtime")
    r.add_argument("--cases", default="")
    r.add_argument("--timeout-override", type=float, default=0)
    g = sub.add_parser("gate")
    g.add_argument("--phase", required=True, choices=GATES)
    g.add_argument("--results", default=os.path.join(ROOT, ".work", "results.json"))
    g.add_argument("--candidate-sha", default="")
    g.add_argument("--baseline", default=None)
    sub.add_parser("status")
    sub.add_parser("next")
    p = sub.add_parser("preflight")
    p.add_argument("--skip-negative-controls", action="store_true")
    p.add_argument("--require-host-drivers", action="store_true")
    sub.add_parser("info")
    args = ap.parse_args()
    try:
        if args.cmd == "manifest":
            return cmd_manifest(args)
        if args.cmd == "oracle":
            return cmd_oracle(args)
        if args.cmd == "baseline":
            return cmd_baseline(args)
        if args.cmd == "check":
            return cmd_check(args)
        if args.cmd == "ratchet":
            return cmd_ratchet(args)
        if args.cmd == "gate":
            return cmd_gate(args)
        if args.cmd == "status":
            return cmd_status(args)
        if args.cmd == "next":
            return cmd_next(args)
        if args.cmd == "preflight":
            return cmd_preflight(args)
        if args.cmd == "info":
            return cmd_info(args)
        if args.cmd == "merge":
            return cmd_merge(args)
    except EvalError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
