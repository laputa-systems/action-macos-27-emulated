#!/usr/bin/env python3
"""Runtime manifest, host facts, qualification, capabilities and receipt tool.

Stdlib only and offline: the tool never opens a network connection and invokes
only local utilities. Python 3.9+ compatible.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

SCHEMA_MANIFEST = "action-macos-27.runtime-manifest.v1"
SCHEMA_FACTS = "action-macos-27.host-facts.v1"
SCHEMA_RECEIPT = "action-macos-27.receipt.v1"
SCHEMA_CAPABILITIES = "action-macos-27.capabilities.v1"

HEX40 = re.compile(r"^[0-9a-f]{40}$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")
SHA256_TAGGED = re.compile(r"^sha256:[0-9a-f]{64}$")

ORACLE_IDENTITY_PATH = "probes/oracle/identity.json"
REFERENCES_TSV_PATH = "campaign/references.tsv"
OPEN_RUNTIME_DONOR_ROLE = "open-runtime-donor"
APPROVED_BACKEND_REPOSITORIES = ("darlinghq/darling", "laputa-systems/darling")

DEFAULT_MANIFEST = os.path.join(os.path.dirname(os.path.abspath(__file__)), "manifest.json")

EXECUTION_MODE_ORDER = ["DARLING_NONROOT", "DARLING_ROOTLESS", "narrow_reviewed_sudo_exception"]

FORBIDDEN_CONTENT_IDS = (
    "apple-firmware-ipsw",
    "apple-xcode",
    "apple-sdk-sysroot",
    "owngoal-code-assets",
)
FORBIDDEN_ARTIFACT_MARKERS = ("ipsw", "xcode", "owngoal", "idroid", "apple", "firmware")

MANIFEST_REQUIRED_KEYS = (
    "schema",
    "manifest_version",
    "backend",
    "target",
    "runtime",
    "runtime_digest",
    "host_requirements",
    "forbidden_content",
    "fallback_count",
    "manifest_digest",
)

RECEIPT_REQUIRED_KEYS = (
    "schema",
    "action_sha",
    "backend_sha",
    "runtime_digest",
    "target",
    "fallback_count",
    "host_facts",
    "sdk_sysroot_identity",
    "toolchain_digests",
    "artifact_hashes",
    "test_ids_results",
    "timings",
    "manifest_schema",
    "manifest_digest",
    "runtime_digest_status",
    "runtime_definition_digest",
    "receipt_status",
    "host_qualified",
    "execution_mode",
    "receipt_digest",
)
HOST_RECEIPT_FIELDS_V1_KEYS = ("action_sha", "backend_sha", "runtime_digest", "target", "fallback_count")

PROFILE_NAMES = ("cli", "build", "services", "swift", "packaging")
PROFILE_NOTES = {
    "cli": ["F1-02 Mach-O loader, dylib, TLS and exit cases are not implemented in F1-01", "F2 ABI cases are unproven; cli.identity.uname_sysctl.v1 stays an expected gap (Darling reports 26.4/25E246/4K vs oracle 27.3/26C62/16K)"],
    "build": ["F3 cross-toolchain and native build-script execution have not started", "no lawful cross sysroot or toolchain digest is pinned"],
    "services": ["F5 launchd/XPC/bootstrap surface is not admitted yet"],
    "swift": ["F5 Swift/Foundation is not admitted; swift.hello reports Swift major 26 vs oracle 27 (open identity gap)"],
    "packaging": ["F3 packaging and Mach-O validation cases have not started"],
}

RUNNER_LABEL_BY_IMAGE = {
    "ubuntu26-arm64": "ubuntu-26.04-arm",
    "ubuntu24-arm64": "ubuntu-24.04-arm",
}
SENSITIVE_ENV_MARKERS = ("TOKEN", "SECRET", "KEY", "PASSWORD", "CREDENTIAL", "COOKIE")

TOOL_NAMES = (
    "python3",
    "git",
    "unshare",
    "setpriv",
    "sudo",
    "gcc",
    "g++",
    "clang",
    "cmake",
    "ninja",
    "rustc",
    "cargo",
    "node",
    "go",
    "docker",
    "podman",
    "zstd",
    "xz",
    "curl",
    "jq",
    "jaq",
    "capsh",
    "make",
    "mount",
    "findmnt",
    "bwrap",
)
TOOL_VERSION_ARGS = {"go": ["version"], "capsh": ["--version"]}
TOOL_VERSION_SKIP = ("curl",)

NAMESPACE_PROBES = (
    ("user", ["unshare", "--user", "true"]),
    ("user_map_root", ["unshare", "--user", "--map-root-user", "true"]),
    ("mount", ["unshare", "--mount", "true"]),
    ("pid", ["unshare", "--pid", "--fork", "true"]),
    ("net", ["unshare", "--net", "true"]),
)

PROC_STATUS_WANTED = (
    "Seccomp",
    "Seccomp_filters",
    "NoNewPrivs",
    "CapInh",
    "CapPrm",
    "CapEff",
    "CapBnd",
    "CapAmb",
    "Cpus_allowed_list",
    "Mems_allowed_list",
)


class ToolError(Exception):
    pass


def is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def is_nonempty_str(value):
    return isinstance(value, str) and len(value) > 0


def canonical_json(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def tagged_digest(obj):
    return "sha256:" + hashlib.sha256(canonical_json(obj)).hexdigest()


def compute_manifest_digest(doc):
    body = {k: v for k, v in doc.items() if k != "manifest_digest"}
    return tagged_digest(body)


def compute_runtime_definition_digest(doc):
    body = {
        "backend": doc.get("backend"),
        "target": doc.get("target"),
        "runtime": doc.get("runtime"),
    }
    return tagged_digest(body)


def compute_receipt_digest(doc):
    body = {k: v for k, v in doc.items() if k != "receipt_digest"}
    return tagged_digest(body)


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def dumps_json(doc):
    return json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=True) + "\n"


def load_json(path):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except OSError as exc:
        raise ToolError("cannot read %s: %s" % (path, exc))
    except ValueError as exc:
        raise ToolError("invalid JSON in %s: %s" % (path, exc))


def write_text(path, text):
    parent = os.path.dirname(os.path.abspath(path))
    if parent and not os.path.isdir(parent):
        raise ToolError("output directory does not exist: %s" % parent)
    try:
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
    except OSError as exc:
        raise ToolError("cannot write %s: %s" % (path, exc))


def _is_safe_relative_path(path):
    if not is_nonempty_str(path) or os.path.isabs(path) or path.startswith("/") or "\\" in path:
        return False
    parts = path.split("/")
    return all(part not in ("", ".", "..") for part in parts)


def infer_root(manifest_path):
    manifest_dir = os.path.dirname(os.path.abspath(manifest_path))
    if os.path.basename(manifest_dir) == "manifest" and os.path.basename(os.path.dirname(manifest_dir)) == "runtime":
        return os.path.dirname(os.path.dirname(manifest_dir))
    return None


def collect_pending_fields(doc):
    pending = []
    runtime = doc.get("runtime") if isinstance(doc, dict) else None
    if isinstance(runtime, dict):
        for art in runtime.get("artifacts") or []:
            if isinstance(art, dict) and art.get("status") == "pending_build":
                name = art.get("name")
                for field in ("size_bytes", "sha256", "retrieval.coordinate", "path"):
                    pending.append("runtime.artifacts[%s].%s" % (name, field))
        tc = runtime.get("toolchain")
        if isinstance(tc, dict) and tc.get("status") == "pending_build":
            pending.extend(["runtime.toolchain.identity", "runtime.toolchain.digest"])
        sd = runtime.get("sdk_sysroot")
        if isinstance(sd, dict) and sd.get("status") == "pending_build":
            pending.extend(["runtime.sdk_sysroot.identity", "runtime.sdk_sysroot.digest"])
        em = runtime.get("execution_modes")
        if isinstance(em, dict) and em.get("status") == "pending_launcher_selection":
            pending.append("runtime.execution_modes.selected")
    rd = doc.get("runtime_digest")
    if isinstance(rd, dict) and rd.get("status") == "pending_build":
        pending.append("runtime_digest.value")
    return sorted(pending)


def _check(ok, expected, actual, reason):
    return {"ok": bool(ok), "expected": expected, "actual": actual, "reason": reason}


def _require_keys(obj, keys, prefix, errors):
    if not isinstance(obj, dict):
        errors.append("%s must be an object" % prefix)
        return False
    ok = True
    for key in keys:
        if key not in obj:
            errors.append("%s.%s is required" % (prefix, key))
            ok = False
    return ok


def _verify_relative_file(root, rel_path, expected_sha256, what, errors, summary):
    if not _is_safe_relative_path(rel_path):
        errors.append("%s path %r must be a relative path under the repository root without '..'" % (what, rel_path))
        return None
    full = os.path.join(root, rel_path)
    if not os.path.isfile(full):
        errors.append("reference check: %s file %s is missing under root %s" % (what, rel_path, root))
        return None
    actual = sha256_file(full)
    summary["references_verified"].append({"path": rel_path, "sha256": actual})
    if actual != expected_sha256:
        errors.append("reference check: %s file %s sha256 mismatch: manifest %s actual %s" % (what, rel_path, expected_sha256, actual))
    return full


def _validate_backend(backend, errors):
    if not _require_keys(backend, ("name", "kind", "repository", "commit", "pin_reference", "pin_provenance", "license", "execution"), "backend", errors):
        return
    if backend.get("name") != "darling":
        errors.append("backend.name must be 'darling' (the approved default redistributable candidate)")
    if backend.get("repository") not in APPROVED_BACKEND_REPOSITORIES:
        errors.append("backend.repository must be one of %r, got %r" % (APPROVED_BACKEND_REPOSITORIES, backend.get("repository")))
    commit = backend.get("commit")
    if not isinstance(commit, str) or not HEX40.match(commit):
        errors.append("backend.commit must be 40 lowercase hex characters")
    license_obj = backend.get("license")
    if _require_keys(license_obj, ("spdx", "redistribution_claim", "legal_review", "dev_trial_compliance", "source_notice_blobs", "submodule_count"), "backend.license", errors):
        if license_obj.get("spdx") != "GPL-3.0":
            errors.append("backend.license.spdx must be 'GPL-3.0', got %r" % (license_obj.get("spdx"),))
        review = license_obj.get("legal_review")
        if review == "open":
            if license_obj.get("redistribution_claim") is not False:
                errors.append("backend.license.redistribution_claim must be false while legal_review is 'open'")
        elif review == "approved":
            if license_obj.get("redistribution_claim") is not True:
                errors.append("backend.license.redistribution_claim must be true once legal_review is 'approved'")
            if not is_nonempty_str(license_obj.get("legal_review_decision")):
                errors.append("backend.license.legal_review_decision must name the owner decision when legal_review is 'approved'")
        else:
            errors.append("backend.license.legal_review must be 'open' (pending owner sign-off) or 'approved' (owner sign-off recorded)")
        if not is_nonempty_str(license_obj.get("dev_trial_compliance")):
            errors.append("backend.license.dev_trial_compliance must be a non-empty string")
        blobs = license_obj.get("source_notice_blobs")
        if _require_keys(blobs, ("LICENSE", "THIRD-PARTY-NOTICES.md", ".gitmodules"), "backend.license.source_notice_blobs", errors):
            for key in ("LICENSE", "THIRD-PARTY-NOTICES.md", ".gitmodules"):
                value = blobs.get(key)
                if not isinstance(value, str) or not HEX40.match(value):
                    errors.append("backend.license.source_notice_blobs.%s must be a 40-hex git blob id" % key)
        if not is_int(license_obj.get("submodule_count")) or license_obj.get("submodule_count") <= 0:
            errors.append("backend.license.submodule_count must be a positive integer")
    execution = backend.get("execution")
    if _require_keys(execution, ("default_unprivileged", "namespace_policy", "silent_privilege_escalation", "host_toolchain_deletion"), "backend.execution", errors):
        if execution.get("default_unprivileged") is not True:
            errors.append("backend.execution.default_unprivileged must be true")
        if execution.get("silent_privilege_escalation") is not False:
            errors.append("backend.execution.silent_privilege_escalation must be false")
        if execution.get("host_toolchain_deletion") is not False:
            errors.append("backend.execution.host_toolchain_deletion must be false")
        if execution.get("namespace_policy") != EXECUTION_MODE_ORDER:
            errors.append("backend.execution.namespace_policy must equal %r" % (EXECUTION_MODE_ORDER,))


def _validate_references_pin(backend, root, errors):
    path = os.path.join(root, REFERENCES_TSV_PATH)
    if not os.path.isfile(path):
        errors.append("reference check: %s is missing under root %s" % (REFERENCES_TSV_PATH, root))
        return
    try:
        with open(path, "r", encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except OSError as exc:
        errors.append("reference check: cannot read %s: %s" % (REFERENCES_TSV_PATH, exc))
        return
    if not lines:
        errors.append("reference check: %s is empty" % REFERENCES_TSV_PATH)
        return
    header = lines[0].split("\t")
    row = None
    for line in lines[1:]:
        if not line.strip():
            continue
        fields = line.split("\t")
        record = dict(zip(header, fields))
        if record.get("role") == OPEN_RUNTIME_DONOR_ROLE:
            row = record
            break
    if row is None:
        errors.append("reference check: %s has no %s row" % (REFERENCES_TSV_PATH, OPEN_RUNTIME_DONOR_ROLE))
        return
    if row.get("repository") != backend.get("repository") or row.get("commit") != backend.get("commit"):
        errors.append(
            "reference check: backend pin %s@%s does not match %s %s=%s@%s"
            % (backend.get("repository"), backend.get("commit"), REFERENCES_TSV_PATH, OPEN_RUNTIME_DONOR_ROLE, row.get("repository"), row.get("commit"))
        )


def _validate_target(target, root, errors, summary):
    keys = (
        "architecture",
        "os",
        "os_version",
        "oracle_epoch",
        "oracle_release",
        "oracle_build",
        "oracle_page_size_bytes",
        "host_page_size_bytes",
        "page_size_comparison",
        "identity_divergences_open",
        "oracle_identity",
        "apple_sdk_sysroot",
    )
    if not _require_keys(target, keys, "target", errors):
        return
    expectations = (
        ("architecture", "arm64"),
        ("os", "Darwin"),
        ("os_version", "27"),
        ("oracle_epoch", "darwin27.3.1-26C91"),
        ("oracle_release", "27.3.0"),
        ("oracle_build", "26C91"),
        ("page_size_comparison", "required_never_normalized"),
    )
    for key, value in expectations:
        if target.get(key) != value:
            errors.append("target.%s must be %r, got %r" % (key, value, target.get(key)))
    if not is_int(target.get("oracle_page_size_bytes")) or target.get("oracle_page_size_bytes") != 16384:
        errors.append("target.oracle_page_size_bytes must be 16384 (oracle epoch darwin27.3.1-26C91)")
    if not is_int(target.get("host_page_size_bytes")) or target.get("host_page_size_bytes") != 4096:
        errors.append("target.host_page_size_bytes must be 4096 (qualified Linux runner page size)")
    divergences = target.get("identity_divergences_open")
    if not isinstance(divergences, list) or not divergences:
        errors.append("target.identity_divergences_open must be a non-empty list of open gaps")
    else:
        seen_ids = set()
        for idx, gap in enumerate(divergences):
            if not _require_keys(gap, ("case_id", "gate", "oracle", "observed_runtime", "note"), "target.identity_divergences_open[%d]" % idx, errors):
                continue
            if not is_nonempty_str(gap.get("case_id")) or not is_nonempty_str(gap.get("gate")):
                errors.append("target.identity_divergences_open[%d] requires non-empty case_id and gate" % idx)
            else:
                seen_ids.add(gap.get("case_id"))
        for required_id in ("cli.identity.uname_sysctl.v1", "swift.hello.v1"):
            if required_id not in seen_ids:
                errors.append("target.identity_divergences_open must keep %s visible" % required_id)
    oracle = target.get("oracle_identity")
    if _require_keys(oracle, ("path", "relative_to", "schema", "sha256", "digest_rule", "must_match"), "target.oracle_identity", errors):
        rel_path = oracle.get("path")
        if rel_path != ORACLE_IDENTITY_PATH:
            errors.append("target.oracle_identity.path must be %r, got %r" % (ORACLE_IDENTITY_PATH, rel_path))
        if oracle.get("relative_to") != "repository_root":
            errors.append("target.oracle_identity.relative_to must be 'repository_root'")
        if oracle.get("schema") != "action-macos-27.oracle-identity.v1":
            errors.append("target.oracle_identity.schema must be 'action-macos-27.oracle-identity.v1'")
        if not is_nonempty_str(oracle.get("digest_rule")):
            errors.append("target.oracle_identity.digest_rule must be a non-empty string")
        pinned_sha = oracle.get("sha256")
        if not isinstance(pinned_sha, str) or not HEX64.match(pinned_sha):
            errors.append("target.oracle_identity.sha256 must be 64 lowercase hex characters")
        must_match = oracle.get("must_match")
        must_keys = ("oracle_epoch", "arch", "page_size", "os_product_version", "os_build_version")
        if _require_keys(must_match, must_keys, "target.oracle_identity.must_match", errors):
            expected = {
                "oracle_epoch": target.get("oracle_epoch"),
                "arch": "arm64",
                "page_size": 16384,
                "os_product_version": "27.3.1",
                "os_build_version": "26C91",
            }
            for key in must_keys:
                if must_match.get(key) != expected[key]:
                    errors.append("target.oracle_identity.must_match.%s must be %r, got %r" % (key, expected[key], must_match.get(key)))
        if root and _is_safe_relative_path(rel_path) and isinstance(pinned_sha, str) and HEX64.match(pinned_sha):
            full = _verify_relative_file(root, rel_path, pinned_sha, "oracle identity", errors, summary)
            if full is not None:
                try:
                    with open(full, "r", encoding="utf-8") as handle:
                        identity = json.load(handle)
                except (OSError, ValueError) as exc:
                    errors.append("reference check: oracle identity %s is unreadable JSON: %s" % (rel_path, exc))
                    identity = None
                if isinstance(identity, dict):
                    if identity.get("schema") != oracle.get("schema"):
                        errors.append("reference check: oracle identity schema %r does not match %r" % (identity.get("schema"), oracle.get("schema")))
                    if isinstance(must_match, dict):
                        for key in must_keys:
                            if identity.get(key) != must_match.get(key):
                                errors.append("reference check: oracle identity %s=%r does not match manifest must_match %r" % (key, identity.get(key), must_match.get(key)))
    apple = target.get("apple_sdk_sysroot")
    if _require_keys(apple, ("required", "present", "note"), "target.apple_sdk_sysroot", errors):
        if apple.get("required") is not False or apple.get("present") is not False:
            errors.append("target.apple_sdk_sysroot.required and .present must be false: Apple SDK/sysroot content is forbidden")
        if not is_nonempty_str(apple.get("note")):
            errors.append("target.apple_sdk_sysroot.note must be a non-empty string")


def _validate_artifact(art, idx, names, errors, state):
    prefix = "runtime.artifacts[%d]" % idx
    keys = ("name", "role", "source_commit", "size_bytes", "sha256", "retrieval", "path", "status")
    if not _require_keys(art, keys, prefix, errors):
        return
    name = art.get("name")
    if not is_nonempty_str(name):
        errors.append("%s.name must be a non-empty string" % prefix)
    elif name in names:
        errors.append("%s.name %r is duplicated" % (prefix, name))
    else:
        names.add(name)
    if not is_nonempty_str(art.get("role")):
        errors.append("%s.role must be a non-empty string" % prefix)
    source_commit = art.get("source_commit")
    if not isinstance(source_commit, str) or not HEX40.match(source_commit):
        errors.append("%s.source_commit must be 40 lowercase hex characters" % prefix)
    status = art.get("status")
    if status not in ("pending_build", "built"):
        errors.append("%s.status must be 'pending_build' or 'built'; trial_only_not_pinned artifacts are not allowed in runtime.artifacts" % prefix)
    retrieval = art.get("retrieval")
    if not _require_keys(retrieval, ("status", "immutable", "coordinate"), "%s.retrieval" % prefix, errors):
        retrieval = {}
    coordinate = retrieval.get("coordinate")
    for field_name in (name, art.get("role"), coordinate, art.get("path")):
        if isinstance(field_name, str):
            lowered = field_name.lower()
            for marker in FORBIDDEN_ARTIFACT_MARKERS:
                if marker in lowered:
                    errors.append("%s references forbidden content marker %r in %r" % (prefix, marker, field_name))
    path = art.get("path")
    if path is not None and not _is_safe_relative_path(path):
        errors.append("%s.path must be a relative path under the repository root without '..'" % prefix)
    if status == "pending_build":
        state["pending"] = True
        if art.get("size_bytes") is not None:
            errors.append("%s.size_bytes must be null while status is pending_build" % prefix)
        if art.get("sha256") is not None:
            errors.append("%s.sha256 must be null while status is pending_build" % prefix)
        if path is not None:
            errors.append("%s.path must be null while status is pending_build" % prefix)
        if retrieval.get("status") != "pending_build":
            errors.append("%s.retrieval.status must be 'pending_build' while status is pending_build" % prefix)
        if retrieval.get("immutable") is not True:
            errors.append("%s.retrieval.immutable must be true" % prefix)
        if retrieval.get("coordinate") is not None:
            errors.append("%s.retrieval.coordinate must be null while status is pending_build" % prefix)
    elif status == "built":
        state["built"] = state.get("built", 0) + 1
        size = art.get("size_bytes")
        if not is_int(size) or size < 0:
            errors.append("%s.size_bytes must be a non-negative integer when status is built" % prefix)
        sha = art.get("sha256")
        if not isinstance(sha, str) or not HEX64.match(sha):
            errors.append("%s.sha256 must be 64 lowercase hex characters when status is built" % prefix)
        if retrieval.get("status") != "immutable":
            errors.append("%s.retrieval.status must be 'immutable' when status is built" % prefix)
        if retrieval.get("immutable") is not True:
            errors.append("%s.retrieval.immutable must be true" % prefix)
        if not is_nonempty_str(coordinate):
            errors.append("%s.retrieval.coordinate must be a resolved immutable coordinate when status is built" % prefix)
        elif isinstance(coordinate, str):
            low = coordinate.lower()
            if low in ("latest", "main", "master") or "/latest" in low or "latest/" in low or "refs/heads/" in low:
                errors.append("%s.retrieval.coordinate %r must be immutable, not a mutable ref" % (prefix, coordinate))


def _validate_build_component(obj, prefix, errors, kind):
    if not isinstance(obj, dict):
        errors.append("%s must be an object" % prefix)
        return None
    status = obj.get("status")
    if status == "pending_build":
        if obj.get("digest") is not None:
            errors.append("%s.digest must be null while status is pending_build" % prefix)
        if obj.get("identity") is not None:
            errors.append("%s.identity must be null while status is pending_build" % prefix)
    elif status == "built":
        digest = obj.get("digest")
        if not isinstance(digest, str) or not (HEX64.match(digest) or SHA256_TAGGED.match(digest)):
            errors.append("%s.digest must be 64 hex characters or sha256:<64 hex> when status is built" % prefix)
        identity = obj.get("identity")
        if not (is_nonempty_str(identity) or isinstance(identity, dict)):
            errors.append("%s.identity must be recorded when status is built" % prefix)
    else:
        errors.append("%s.status must be 'pending_build' or 'built', got %r" % (prefix, status))
        return None
    if kind == "sdk_sysroot":
        if obj.get("apple_sdk") is not False:
            errors.append("%s.apple_sdk must be false: the SDK/sysroot identity is the Darling macOS-side image, never an Apple SDK" % prefix)
        if not is_nonempty_str(obj.get("kind")):
            errors.append("%s.kind must be a non-empty string" % prefix)
    if not is_nonempty_str(obj.get("note")):
        errors.append("%s.note must be a non-empty string" % prefix)
    source_commit = obj.get("source_commit")
    if source_commit is not None and (not isinstance(source_commit, str) or not HEX40.match(source_commit)):
        errors.append("%s.source_commit must be 40 lowercase hex characters" % prefix)
    return status


def _validate_trial_reference(trial, pinned_commit, artifact_names, errors):
    if trial is None:
        return
    prefix = "runtime.trial_reference"
    if not isinstance(trial, dict):
        errors.append("%s must be an object" % prefix)
        return
    keys = ("status", "note", "nightly", "commit", "run_id", "artifacts")
    if not _require_keys(trial, keys, prefix, errors):
        return
    if trial.get("status") != "trial_only_not_pinned":
        errors.append("%s.status must be 'trial_only_not_pinned'" % prefix)
    if not is_nonempty_str(trial.get("note")):
        errors.append("%s.note must be a non-empty string" % prefix)
    commit = trial.get("commit")
    if not isinstance(commit, str) or not HEX40.match(commit):
        errors.append("%s.commit must be 40 lowercase hex characters" % prefix)
    elif commit == pinned_commit:
        errors.append("%s.commit must differ from the pinned backend.commit; trial artifacts are not the pinned build" % prefix)
    if not is_int(trial.get("run_id")):
        errors.append("%s.run_id must be an integer" % prefix)
    arts = trial.get("artifacts")
    if not isinstance(arts, list) or not arts:
        errors.append("%s.artifacts must be a non-empty list" % prefix)
        return
    for idx, art in enumerate(arts):
        ap = "%s.artifacts[%d]" % (prefix, idx)
        if not _require_keys(art, ("name", "size_bytes", "sha256", "status"), ap, errors):
            continue
        if not is_nonempty_str(art.get("name")):
            errors.append("%s.name must be a non-empty string" % ap)
        elif art.get("name") in artifact_names:
            errors.append("%s.name %r collides with a pinned runtime artifact name" % (ap, art.get("name")))
        if not is_int(art.get("size_bytes")) or art.get("size_bytes") < 0:
            errors.append("%s.size_bytes must be a non-negative integer" % ap)
        sha = art.get("sha256")
        if not isinstance(sha, str) or not HEX64.match(sha):
            errors.append("%s.sha256 must be 64 lowercase hex characters" % ap)
        if art.get("status") != "trial_only_not_pinned":
            errors.append("%s.status must be 'trial_only_not_pinned'" % ap)


def _validate_runtime(runtime, backend_commit, backend_repository, errors):
    state = {"pending": False, "built": 0, "toolchain_status": None, "sdk_status": None}
    if not _require_keys(runtime, ("build_status", "artifacts", "trial_reference", "toolchain", "sdk_sysroot", "execution_modes"), "runtime", errors):
        return state
    if runtime.get("build_status") not in ("pending_build", "built"):
        errors.append("runtime.build_status must be 'pending_build' or 'built'")
    artifacts = runtime.get("artifacts")
    names = set()
    if not isinstance(artifacts, list) or not artifacts:
        errors.append("runtime.artifacts must be a non-empty list")
    else:
        for idx, art in enumerate(artifacts):
            _validate_artifact(art, idx, names, errors, state)
    _validate_trial_reference(runtime.get("trial_reference"), backend_commit, names, errors)
    toolchain = runtime.get("toolchain")
    tc_keys = ("status", "digest", "identity", "source_commit", "source_repository", "note")
    if _require_keys(toolchain, tc_keys, "runtime.toolchain", errors):
        if toolchain.get("source_repository") != backend_repository:
            errors.append("runtime.toolchain.source_repository must equal backend.repository %r" % (backend_repository,))
        if toolchain.get("source_commit") != backend_commit:
            errors.append("runtime.toolchain.source_commit must equal backend.commit")
        state["toolchain_status"] = _validate_build_component(toolchain, "runtime.toolchain", errors, "toolchain")
    sdk = runtime.get("sdk_sysroot")
    sdk_keys = ("status", "digest", "identity", "kind", "apple_sdk", "path", "source_commit", "note")
    if _require_keys(sdk, sdk_keys, "runtime.sdk_sysroot", errors):
        if sdk.get("source_commit") is not None and sdk.get("source_commit") != backend_commit:
            errors.append("runtime.sdk_sysroot.source_commit must equal backend.commit when recorded")
        if sdk.get("path") is not None and not _is_safe_relative_path(sdk.get("path")):
            errors.append("runtime.sdk_sysroot.path must be a relative path under the repository root without '..'")
        state["sdk_status"] = _validate_build_component(sdk, "runtime.sdk_sysroot", errors, "sdk_sysroot")
    em = runtime.get("execution_modes")
    em_keys = ("selection_order", "selected", "status", "silent_privilege_escalation", "host_toolchain_deletion", "note")
    if _require_keys(em, em_keys, "runtime.execution_modes", errors):
        if em.get("selection_order") != EXECUTION_MODE_ORDER:
            errors.append("runtime.execution_modes.selection_order must equal %r" % (EXECUTION_MODE_ORDER,))
        if em.get("silent_privilege_escalation") is not False:
            errors.append("runtime.execution_modes.silent_privilege_escalation must be false")
        if em.get("host_toolchain_deletion") is not False:
            errors.append("runtime.execution_modes.host_toolchain_deletion must be false")
        status = em.get("status")
        selected = em.get("selected")
        if status == "pending_launcher_selection":
            if selected is not None:
                errors.append("runtime.execution_modes.selected must be null while status is pending_launcher_selection")
        elif status == "selected":
            if selected not in EXECUTION_MODE_ORDER:
                errors.append("runtime.execution_modes.selected must be one of %r when status is selected" % (EXECUTION_MODE_ORDER,))
        else:
            errors.append("runtime.execution_modes.status must be 'pending_launcher_selection' or 'selected'")
        if not is_nonempty_str(em.get("note")):
            errors.append("runtime.execution_modes.note must be a non-empty string")
    if state["pending"] and runtime.get("build_status") == "built":
        errors.append("runtime.build_status cannot be 'built' while an artifact is pending_build")
    if (not state["pending"]) and state.get("built", 0) > 0 and runtime.get("build_status") != "built":
        errors.append("runtime.build_status must be 'built' when every artifact is built")
    return state


def _validate_runtime_digest(doc, runtime_state, errors):
    rd = doc.get("runtime_digest")
    keys = ("algorithm", "status", "value", "definition_digest", "digest_rule", "pending_marker")
    if not _require_keys(rd, keys, "runtime_digest", errors):
        return
    if rd.get("algorithm") != "sha256":
        errors.append("runtime_digest.algorithm must be 'sha256'")
    if rd.get("pending_marker") != "pending_build":
        errors.append("runtime_digest.pending_marker must be 'pending_build'")
    if not is_nonempty_str(rd.get("digest_rule")):
        errors.append("runtime_digest.digest_rule must be a non-empty string")
    computed = compute_runtime_definition_digest(doc)
    definition = rd.get("definition_digest")
    if not isinstance(definition, str) or not SHA256_TAGGED.match(definition):
        errors.append("runtime_digest.definition_digest must be 'sha256:<64 hex>'")
    elif definition != computed:
        errors.append("runtime_digest.definition_digest mismatch: recorded %s computed %s (runtime identity changed without refreshing the digest)" % (definition, computed))
    status = rd.get("status")
    value = rd.get("value")
    all_built = bool(runtime_state.get("built", 0) > 0 and not runtime_state.get("pending"))
    if status == "pending_build":
        if value is not None:
            errors.append("runtime_digest.value must be null while status is pending_build")
        if all_built:
            errors.append("runtime_digest.status must be 'built' once every artifact is built")
    elif status == "built":
        if not isinstance(value, str) or not SHA256_TAGGED.match(value):
            errors.append("runtime_digest.value must be 'sha256:<64 hex>' when status is built")
        elif value != computed:
            errors.append("runtime_digest.value mismatch: recorded %s computed %s" % (value, computed))
        if not all_built:
            errors.append("runtime_digest.status 'built' requires every artifact to be built")
        if runtime_state.get("toolchain_status") != "built":
            errors.append("runtime_digest.status 'built' requires runtime.toolchain.status 'built'")
        if runtime_state.get("sdk_status") != "built":
            errors.append("runtime_digest.status 'built' requires runtime.sdk_sysroot.status 'built'")
    else:
        errors.append("runtime_digest.status must be 'pending_build' or 'built', got %r" % (status,))


def _parse_free_total(stdout):
    match = re.search(r"^Mem:\s+(\d+)", stdout or "", re.M)
    return int(match.group(1)) if match else None


def _validate_observed_receipt(obs, idx, root, errors, summary):
    prefix = "host_requirements.observed_receipts[%d]" % idx
    keys = (
        "runner_label",
        "run_id",
        "receipt",
        "sha256",
        "image_os",
        "image_version",
        "kernel",
        "page_size_bytes",
        "ram_bytes",
        "free_disk_bytes",
        "cpu",
        "cpu_lse",
        "kvm_present",
        "userns_map_root_blocked",
        "sudo_n_available",
    )
    if not _require_keys(obs, keys, prefix, errors):
        return
    if not is_nonempty_str(obs.get("runner_label")):
        errors.append("%s.runner_label must be a non-empty string" % prefix)
    if not is_int(obs.get("run_id")):
        errors.append("%s.run_id must be an integer" % prefix)
    rel_path = obs.get("receipt")
    pinned_sha = obs.get("sha256")
    if not _is_safe_relative_path(rel_path):
        errors.append("%s.receipt must be a relative path under the repository root without '..'" % prefix)
        return
    if not isinstance(pinned_sha, str) or not HEX64.match(pinned_sha):
        errors.append("%s.sha256 must be 64 lowercase hex characters" % prefix)
        return
    if not root:
        return
    full = _verify_relative_file(root, rel_path, pinned_sha, "observed host receipt", errors, summary)
    if full is None:
        return
    try:
        with open(full, "r", encoding="utf-8") as handle:
            doc = json.load(handle)
    except (OSError, ValueError) as exc:
        errors.append("reference check: observed receipt %s is unreadable JSON: %s" % (rel_path, exc))
        return
    if not isinstance(doc, dict):
        errors.append("reference check: observed receipt %s is not a JSON object" % rel_path)
        return
    if doc.get("schema") != "action-macos-27.host-probe.v1":
        errors.append("reference check: observed receipt %s schema must be action-macos-27.host-probe.v1" % rel_path)
    if doc.get("runner_label") != obs.get("runner_label"):
        errors.append("reference check: observed receipt %s runner_label %r does not match manifest %r" % (rel_path, doc.get("runner_label"), obs.get("runner_label")))
    platform = doc.get("platform") if isinstance(doc.get("platform"), dict) else {}
    if platform.get("system") != "Linux" or platform.get("machine") != "aarch64":
        errors.append("reference check: observed receipt %s must report Linux aarch64" % rel_path)
    if platform.get("page_size") != obs.get("page_size_bytes"):
        errors.append("reference check: observed receipt %s page_size %r does not match manifest page_size_bytes %r" % (rel_path, platform.get("page_size"), obs.get("page_size_bytes")))
    if platform.get("release") != obs.get("kernel"):
        errors.append("reference check: observed receipt %s kernel %r does not match manifest kernel %r" % (rel_path, platform.get("release"), obs.get("kernel")))
    env = doc.get("env") if isinstance(doc.get("env"), dict) else {}
    if env.get("ImageOS") != obs.get("image_os") or env.get("ImageVersion") != obs.get("image_version"):
        errors.append("reference check: observed receipt %s ImageOS/ImageVersion do not match manifest" % rel_path)
    disk_root = ((doc.get("disk") or {}).get("root") or {}).get("free_bytes") if isinstance(doc.get("disk"), dict) else None
    if disk_root != obs.get("free_disk_bytes"):
        errors.append("reference check: observed receipt %s disk root free_bytes %r does not match manifest %r" % (rel_path, disk_root, obs.get("free_disk_bytes")))
    ram = _parse_free_total(((doc.get("free") or {}).get("stdout")) if isinstance(doc.get("free"), dict) else None)
    if ram != obs.get("ram_bytes"):
        errors.append("reference check: observed receipt %s RAM total %r does not match manifest %r" % (rel_path, ram, obs.get("ram_bytes")))
    cpu = doc.get("cpuinfo") if isinstance(doc.get("cpuinfo"), dict) else {}
    if cpu.get("lse_flag") is not obs.get("cpu_lse"):
        errors.append("reference check: observed receipt %s cpuinfo.lse_flag %r does not match manifest %r" % (rel_path, cpu.get("lse_flag"), obs.get("cpu_lse")))
    kvm = doc.get("kvm") if isinstance(doc.get("kvm"), dict) else {}
    if kvm.get("exists") is not obs.get("kvm_present"):
        errors.append("reference check: observed receipt %s kvm.exists %r does not match manifest %r" % (rel_path, kvm.get("exists"), obs.get("kvm_present")))
    sudo_rc = (((doc.get("sudo_mount") or {}).get("sudo_n_true") or {}).get("rc")) if isinstance(doc.get("sudo_mount"), dict) else None
    if (sudo_rc == 0) is not obs.get("sudo_n_available"):
        errors.append("reference check: observed receipt %s sudo -n availability does not match manifest" % rel_path)
    ns = (doc.get("namespaces") or {}).get("user_root") if isinstance(doc.get("namespaces"), dict) else None
    sysctls = doc.get("sysctls") if isinstance(doc.get("sysctls"), dict) else {}
    blocked = isinstance(ns, dict) and ns.get("rc") != 0 and "uid_map" in (ns.get("stderr") or "") and sysctls.get("kernel.apparmor_restrict_unprivileged_userns") == "1"
    if blocked is not obs.get("userns_map_root_blocked"):
        errors.append("reference check: observed receipt %s AppArmor uid_map restriction does not match manifest" % rel_path)


def _validate_host_requirements(hr, root, errors, summary):
    if not _require_keys(hr, ("policy", "observed_receipts", "observed_vs_policy"), "host_requirements", errors):
        return
    policy = hr.get("policy")
    policy_keys = (
        "os",
        "architecture",
        "normalized_arch",
        "page_size_bytes",
        "qualified_runner_labels",
        "kernel_family",
        "min_ram_bytes",
        "min_free_disk_bytes",
        "free_disk_path_preference",
        "require_cpu_lse",
        "require_kvm",
        "require_passwordless_sudo",
        "require_unprivileged_userns",
        "apparmor_userns_restriction",
        "namespace_policy",
    )
    if _require_keys(policy, policy_keys, "host_requirements.policy", errors):
        expectations = (
            ("os", "Linux"),
            ("architecture", "aarch64"),
            ("normalized_arch", "arm64"),
            ("page_size_bytes", 4096),
            ("min_ram_bytes", 16000000000),
            ("min_free_disk_bytes", 20000000000),
        )
        for key, value in expectations:
            actual = policy.get(key)
            if key.startswith("min_") or key == "page_size_bytes":
                if not is_int(actual) or actual != value:
                    errors.append("host_requirements.policy.%s must be %d, got %r" % (key, value, actual))
            elif actual != value:
                errors.append("host_requirements.policy.%s must be %r, got %r" % (key, value, actual))
        labels = policy.get("qualified_runner_labels")
        if not isinstance(labels, list) or "ubuntu-26.04-arm" not in labels or "ubuntu-24.04-arm" not in labels:
            errors.append("host_requirements.policy.qualified_runner_labels must include ubuntu-26.04-arm and ubuntu-24.04-arm")
        pref = policy.get("free_disk_path_preference")
        if not isinstance(pref, list) or not pref or not all(is_nonempty_str(item) for item in pref):
            errors.append("host_requirements.policy.free_disk_path_preference must be a non-empty list of strings")
        if policy.get("require_cpu_lse") is not True:
            errors.append("host_requirements.policy.require_cpu_lse must be true")
        if policy.get("require_kvm") is not False:
            errors.append("host_requirements.policy.require_kvm must be false: /dev/kvm is not required on qualified runners")
        if policy.get("require_passwordless_sudo") is not False:
            errors.append("host_requirements.policy.require_passwordless_sudo must be false: sudo is never required for host qualification")
        if policy.get("require_unprivileged_userns") is not False:
            errors.append("host_requirements.policy.require_unprivileged_userns must be false: AppArmor restricts unprivileged uid maps on qualified runners")
        if not is_nonempty_str(policy.get("apparmor_userns_restriction")):
            errors.append("host_requirements.policy.apparmor_userns_restriction must be a non-empty string")
        ns_policy = policy.get("namespace_policy")
        if _require_keys(ns_policy, ("order", "silent_escalation", "host_toolchain_deletion"), "host_requirements.policy.namespace_policy", errors):
            if ns_policy.get("order") != EXECUTION_MODE_ORDER:
                errors.append("host_requirements.policy.namespace_policy.order must equal %r" % (EXECUTION_MODE_ORDER,))
            if ns_policy.get("silent_escalation") is not False:
                errors.append("host_requirements.policy.namespace_policy.silent_escalation must be false")
            if ns_policy.get("host_toolchain_deletion") is not False:
                errors.append("host_requirements.policy.namespace_policy.host_toolchain_deletion must be false")
        if not is_nonempty_str(policy.get("kernel_family")):
            errors.append("host_requirements.policy.kernel_family must be a non-empty string")
    observed = hr.get("observed_receipts")
    if not isinstance(observed, list) or not observed:
        errors.append("host_requirements.observed_receipts must be a non-empty list")
    else:
        labels_seen = set()
        for idx, obs in enumerate(observed):
            _validate_observed_receipt(obs, idx, root, errors, summary)
            if isinstance(obs, dict) and is_nonempty_str(obs.get("runner_label")):
                labels_seen.add(obs.get("runner_label"))
        if isinstance(policy, dict) and isinstance(policy.get("qualified_runner_labels"), list):
            for label in labels_seen:
                if label not in policy.get("qualified_runner_labels"):
                    errors.append("host_requirements.observed_receipts runner_label %r is not in qualified_runner_labels" % label)
    ovp = hr.get("observed_vs_policy")
    if _require_keys(ovp, ("ram", "free_disk", "kernel", "page_size"), "host_requirements.observed_vs_policy", errors):
        for key in ("ram", "free_disk", "kernel", "page_size"):
            if not is_nonempty_str(ovp.get(key)):
                errors.append("host_requirements.observed_vs_policy.%s must be a non-empty string" % key)


def _validate_forbidden_content(entries, errors):
    if not isinstance(entries, list) or not entries:
        errors.append("forbidden_content must be a non-empty list")
        return
    seen = set()
    for idx, entry in enumerate(entries):
        prefix = "forbidden_content[%d]" % idx
        if not _require_keys(entry, ("id", "description", "blocked", "ingested"), prefix, errors):
            continue
        entry_id = entry.get("id")
        if not is_nonempty_str(entry_id):
            errors.append("%s.id must be a non-empty string" % prefix)
        elif entry_id in seen:
            errors.append("%s.id %r is duplicated" % (prefix, entry_id))
        else:
            seen.add(entry_id)
        if not is_nonempty_str(entry.get("description")):
            errors.append("%s.description must be a non-empty string" % prefix)
        if entry.get("blocked") is not True or entry.get("ingested") is not False:
            errors.append("%s (%r) must declare blocked true and ingested false; forbidden content can never be declared allowed or ingested" % (prefix, entry_id))
        if entry.get("allowed") is True or entry.get("redistributable") is True:
            errors.append("%s (%r) declares forbidden content allowed/redistributable" % (prefix, entry_id))
    for required_id in FORBIDDEN_CONTENT_IDS:
        if required_id not in seen:
            errors.append("forbidden_content must declare %s" % required_id)


def validate_manifest_doc(doc, root=None):
    errors = []
    summary = {"references_verified": [], "artifact_files_verified": []}
    if not isinstance(doc, dict):
        return ["manifest must be a JSON object"], summary
    for key in MANIFEST_REQUIRED_KEYS:
        if key not in doc:
            errors.append("missing required top-level field %s" % key)
    if doc.get("schema") != SCHEMA_MANIFEST:
        errors.append("schema must be %r, got %r" % (SCHEMA_MANIFEST, doc.get("schema")))
    if doc.get("manifest_version") != 1:
        errors.append("manifest_version must be 1")
    if "backend" in doc:
        _validate_backend(doc.get("backend"), errors)
        if root is not None and isinstance(doc.get("backend"), dict):
            _validate_references_pin(doc.get("backend"), root, errors)
    if "target" in doc:
        _validate_target(doc.get("target"), root, errors, summary)
    runtime_state = {}
    if "runtime" in doc and isinstance(doc.get("backend"), dict):
        runtime_state = _validate_runtime(
            doc.get("runtime"), doc.get("backend", {}).get("commit"), doc.get("backend", {}).get("repository"), errors
        )
    elif "runtime" in doc:
        errors.append("runtime cannot be validated without backend.commit")
    if "runtime_digest" in doc:
        _validate_runtime_digest(doc, runtime_state, errors)
    if "host_requirements" in doc:
        _validate_host_requirements(doc.get("host_requirements"), root, errors, summary)
    if "forbidden_content" in doc:
        _validate_forbidden_content(doc.get("forbidden_content"), errors)
    if "fallback_count" in doc:
        fb = doc.get("fallback_count")
        if not is_int(fb):
            errors.append("fallback_count must be the integer 0, got %r" % (fb,))
        elif fb != 0:
            errors.append("fallback_count must be 0 for native execution, got %r" % (fb,))
    if "manifest_digest" in doc:
        recorded = doc.get("manifest_digest")
        if not isinstance(recorded, str) or not SHA256_TAGGED.match(recorded):
            errors.append("manifest_digest must be 'sha256:<64 hex>'")
        else:
            computed = compute_manifest_digest(doc)
            summary["manifest_digest"] = recorded
            if recorded != computed:
                errors.append("manifest_digest mismatch: recorded %s computed %s (manifest content was modified without refreshing manifest_digest)" % (recorded, computed))
    if root is not None and isinstance(doc.get("runtime"), dict):
        artifacts = doc["runtime"].get("artifacts")
        if isinstance(artifacts, list):
            for idx, art in enumerate(artifacts):
                if not isinstance(art, dict):
                    continue
                path = art.get("path")
                if not _is_safe_relative_path(path):
                    continue
                full = os.path.join(root, path)
                if not os.path.isfile(full):
                    continue
                actual_size = os.path.getsize(full)
                actual_sha = sha256_file(full)
                summary["artifact_files_verified"].append({"name": art.get("name"), "path": path, "size_bytes": actual_size, "sha256": actual_sha})
                if is_int(art.get("size_bytes")) and art.get("size_bytes") != actual_size:
                    errors.append("artifact %s size mismatch: manifest %r actual %d (%s)" % (art.get("name"), art.get("size_bytes"), actual_size, path))
                if isinstance(art.get("sha256"), str) and art.get("sha256") != actual_sha:
                    errors.append("artifact %s sha256 mismatch: manifest %s actual %s (%s)" % (art.get("name"), art.get("sha256"), actual_sha, path))
    return errors, summary


def _run_cmd(cmd, timeout):
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=timeout)
        return {"rc": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr, "timed_out": False}
    except subprocess.TimeoutExpired:
        return {"rc": None, "stdout": "", "stderr": "timeout after %.1fs" % timeout, "timed_out": True}
    except OSError as exc:
        return {"rc": None, "stdout": "", "stderr": "%s: %s" % (type(exc).__name__, exc), "timed_out": False}


def _read_text(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError:
        return None


def _parse_int(value):
    if value is None:
        return None
    try:
        return int(str(value).strip())
    except ValueError:
        return None


def normalize_arch(machine):
    if not isinstance(machine, str):
        return None
    low = machine.lower()
    if low in ("aarch64", "arm64"):
        return "arm64"
    if low in ("x86_64", "amd64"):
        return "x86_64"
    return low


def _page_size_facts():
    sysconf_value = None
    try:
        if "SC_PAGE_SIZE" in os.sysconf_names:
            sysconf_value = int(os.sysconf("SC_PAGE_SIZE"))
    except (AttributeError, OSError, ValueError):
        sysconf_value = None
    getconf_value = None
    getconf_path = shutil.which("getconf")
    if getconf_path:
        result = _run_cmd([getconf_path, "PAGESIZE"], timeout=3)
        if result["rc"] == 0:
            getconf_value = _parse_int(result["stdout"])
    value = sysconf_value if sysconf_value is not None else getconf_value
    return value, {"sysconf_SC_PAGE_SIZE": sysconf_value, "getconf_PAGESIZE": getconf_value}


def _cpu_facts(system):
    facts = {
        "source": "/proc/cpuinfo",
        "available": False,
        "implementer": None,
        "part": None,
        "model_name": None,
        "flags": [],
        "features": [],
        "lse_flag": None,
        "atomics_flag": None,
        "pac_flags": [],
    }
    if system != "Linux":
        facts["reason"] = "/proc/cpuinfo is not available on %s; CPU LSE/PAC flags are unknown" % system
        return facts
    text = _read_text("/proc/cpuinfo")
    if text is None:
        facts["reason"] = "/proc/cpuinfo is unreadable"
        return facts
    for line in text.splitlines():
        if line.startswith("model name") and facts["model_name"] is None:
            facts["model_name"] = line.split(":", 1)[1].strip()
        elif line.startswith("Features") and not facts["features"]:
            facts["features"] = line.split(":", 1)[1].split()
        elif line.startswith("flags") and not facts["flags"]:
            facts["flags"] = line.split(":", 1)[1].split()
        elif line.startswith("CPU implementer") and facts["implementer"] is None:
            facts["implementer"] = line.split(":", 1)[1].strip()
        elif line.startswith("CPU part") and facts["part"] is None:
            facts["part"] = line.split(":", 1)[1].strip()
    combined = list(facts["features"]) + list(facts["flags"])
    facts["available"] = True
    facts["atomics_flag"] = "atomics" in combined or "lse" in combined
    facts["lse_flag"] = facts["atomics_flag"]
    facts["pac_flags"] = sorted(set(flag for flag in combined if flag.startswith("pac")))
    return facts


def _memory_facts(system):
    if system == "Linux":
        text = _read_text("/proc/meminfo")
        if text:
            match = re.search(r"^MemTotal:\s+(\d+)\s+kB", text, re.M)
            if match:
                return {"total_bytes": int(match.group(1)) * 1024, "source": "/proc/meminfo MemTotal"}
    if system == "Darwin":
        sysctl_path = shutil.which("sysctl")
        if sysctl_path:
            result = _run_cmd([sysctl_path, "-n", "hw.memsize"], timeout=3)
            value = _parse_int(result["stdout"]) if result["rc"] == 0 else None
            if value is not None:
                return {"total_bytes": value, "source": "sysctl hw.memsize"}
    try:
        if "SC_PHYS_PAGES" in os.sysconf_names and "SC_PAGE_SIZE" in os.sysconf_names:
            total = int(os.sysconf("SC_PHYS_PAGES")) * int(os.sysconf("SC_PAGE_SIZE"))
            return {"total_bytes": total, "source": "sysconf SC_PHYS_PAGES*SC_PAGE_SIZE"}
    except (AttributeError, OSError, ValueError):
        pass
    return {"total_bytes": None, "source": None, "reason": "memory size unavailable"}


def _disk_facts(env):
    paths = [
        ("root", "/"),
        ("workspace", env.get("GITHUB_WORKSPACE") or os.getcwd()),
        ("runner_temp", env.get("RUNNER_TEMP")),
        ("home", os.path.expanduser("~")),
        ("tmp", "/tmp"),
    ]
    out = {}
    for name, path in paths:
        if not path:
            continue
        try:
            stat = os.statvfs(path)
            out[name] = {
                "path": path,
                "total_bytes": stat.f_frsize * stat.f_blocks,
                "free_bytes": stat.f_frsize * stat.f_bavail,
            }
        except OSError as exc:
            out[name] = {"path": path, "error": str(exc)}
    return out


def _proc_status_facts():
    text = _read_text("/proc/self/status")
    if text is None:
        return {"available": False, "fields": {}}
    fields = {}
    for line in text.splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            if key in PROC_STATUS_WANTED:
                fields[key] = value.strip()
    return {"available": True, "fields": fields}


def _seccomp_facts(proc_status):
    fields = proc_status.get("fields", {})
    if not proc_status.get("available") or "Seccomp" not in fields:
        return {"available": False, "mode": None, "filters": None, "mode_meaning": None, "source": "/proc/self/status"}
    mode = _parse_int(fields.get("Seccomp"))
    meanings = {0: "disabled", 1: "strict", 2: "filter"}
    return {
        "available": True,
        "mode": mode,
        "filters": _parse_int(fields.get("Seccomp_filters")),
        "mode_meaning": meanings.get(mode, "unknown"),
        "source": "/proc/self/status",
    }


def _auxv_facts(system):
    if system != "Linux":
        return {"available": False}
    try:
        with open("/proc/self/auxv", "rb") as handle:
            data = handle.read()
    except OSError as exc:
        return {"available": False, "reason": str(exc)}
    values = {"available": True}
    byteorder = sys.byteorder
    for idx in range(0, len(data) - 15, 16):
        kind = int.from_bytes(data[idx : idx + 8], byteorder)
        value = int.from_bytes(data[idx + 8 : idx + 16], byteorder)
        if kind == 16:
            values["AT_HWCAP"] = hex(value)
        elif kind == 26:
            values["AT_HWCAP2"] = hex(value)
        elif kind == 6:
            values["AT_PAGESZ"] = value
        if kind == 0:
            break
    return values


def _namespace_facts(system):
    if system != "Linux":
        return {"probed": False, "reason": "namespace probes require Linux unshare; host is %s" % system, "results": {}}
    unshare_path = shutil.which("unshare")
    if not unshare_path:
        return {"probed": False, "reason": "unshare is not on PATH", "results": {}}
    results = {}
    for name, cmd in NAMESPACE_PROBES:
        argv = [unshare_path] + cmd[1:]
        outcome = _run_cmd(argv, timeout=5)
        rc = outcome["rc"]
        results[name] = {
            "ran": True,
            "rc": rc,
            "ok": rc == 0,
            "stderr": (outcome["stderr"] or "").strip()[:200],
        }
    return {"probed": True, "unshare": unshare_path, "results": results}


def _userns_sysctls():
    out = {}
    names = (
        "kernel.apparmor_restrict_unprivileged_userns",
        "kernel.unprivileged_userns_clone",
        "user.max_user_namespaces",
    )
    for name in names:
        value = _read_text(os.path.join("/proc/sys", *name.split(".")))
        out[name] = value.strip() if value is not None else None
    return out


def _lsm_facts(system):
    if system != "Linux":
        return None
    text = _read_text("/sys/kernel/security/lsm")
    return text.strip() if text is not None else None


def _sudo_facts(system):
    policy = (
        "least-privilege: DARLING_NONROOT first, DARLING_ROOTLESS if unprivileged user namespaces are usable, "
        "narrow reviewed sudo exception only if neither passes the corpus; sudo is never required for host "
        "qualification; no silent privilege escalation; no host toolchain deletion"
    )
    if system != "Linux":
        return {"probed": False, "available": None, "rc": None, "reason": "sudo probe skipped on non-Linux host", "policy": policy}
    sudo_path = shutil.which("sudo")
    if not sudo_path:
        return {"probed": True, "available": False, "rc": None, "reason": "sudo is not on PATH", "policy": policy}
    result = _run_cmd([sudo_path, "-n", "true"], timeout=5)
    return {"probed": True, "available": result["rc"] == 0, "rc": result["rc"], "policy": policy}


def _binfmt_facts(system):
    if system != "Linux":
        return {"available": False, "entries": [], "registered": []}
    directory = "/proc/sys/fs/binfmt_misc"
    try:
        entries = sorted(os.listdir(directory))
    except OSError as exc:
        return {"available": False, "entries": [], "registered": [], "reason": str(exc)}
    return {
        "available": True,
        "entries": entries,
        "registered": [entry for entry in entries if entry not in ("register", "status")],
    }


def _kvm_facts():
    return {
        "present": os.path.exists("/dev/kvm"),
        "required": False,
        "note": "no /dev/kvm requirement; virtualization cases remain native/excluded",
    }


def _tools_facts():
    out = {}
    for name in TOOL_NAMES:
        path = shutil.which(name)
        entry = {"path": path, "version": None}
        if path and name not in TOOL_VERSION_SKIP:
            argv = [path] + TOOL_VERSION_ARGS.get(name, ["--version"])
            result = _run_cmd(argv, timeout=3)
            first_line = ""
            for stream in (result.get("stdout") or "", result.get("stderr") or ""):
                for line in stream.splitlines():
                    if line.strip():
                        first_line = line.strip()
                        break
                if first_line:
                    break
            entry["version"] = first_line[:160] if first_line else None
            entry["version_rc"] = result["rc"]
        out[name] = entry
    return out


def _runner_facts(env):
    runner_env = {}
    for key in sorted(env):
        if key.startswith("RUNNER_"):
            if any(marker in key.upper() for marker in SENSITIVE_ENV_MARKERS):
                continue
            runner_env[key] = env[key]
    image_env = {}
    for key in sorted(env):
        if key in ("ImageOS", "ImageVersion", "IMAGEOS", "IMAGEVERSION"):
            image_env[key] = env[key]
    image_os = env.get("ImageOS") or env.get("IMAGEOS")
    image_version = env.get("ImageVersion") or env.get("IMAGEVERSION")
    github_names = sorted(key for key in env if key.startswith("GITHUB_"))
    return {
        "env": {"RUNNER": runner_env, "IMAGE": image_env, "GITHUB_NAMES": github_names},
        "runner_os": env.get("RUNNER_OS"),
        "runner_arch": env.get("RUNNER_ARCH"),
        "runner_environment": env.get("RUNNER_ENVIRONMENT"),
        "runner_name": env.get("RUNNER_NAME"),
        "image_os": image_os,
        "image_version": image_version,
        "qualified_label_candidate": RUNNER_LABEL_BY_IMAGE.get(image_os) if image_os else None,
    }


def _os_release_facts(system):
    if system != "Linux":
        return {"available": False}
    text = _read_text("/etc/os-release")
    if text is None:
        return {"available": False}
    out = {"available": True}
    for line in text.splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            out[key] = value.strip().strip('"')
    return out


def collect_facts(env=None):
    """Collect host capability facts as an action-macos-27.host-facts.v1 document."""
    env = os.environ if env is None else env
    uname = os.uname()
    system = uname.sysname
    page_size, page_sources = _page_size_facts()
    cpu = _cpu_facts(system)
    proc_status = _proc_status_facts()
    fields = proc_status.get("fields", {})
    return {
        "schema": SCHEMA_FACTS,
        "facts_version": 1,
        "collected_by": "runtime/manifest/manifest_tool.py",
        "uname": {
            "system": system,
            "node": uname.nodename,
            "release": uname.release,
            "version": uname.version,
            "machine": uname.machine,
            "raw": " ".join([system, uname.nodename, uname.release, uname.version, uname.machine]),
        },
        "arch": {"raw": uname.machine, "normalized": normalize_arch(uname.machine)},
        "page_size_bytes": page_size,
        "page_size_sources": page_sources,
        "kernel": {"system": system, "release": uname.release, "version": uname.version},
        "cpu": cpu,
        "memory": _memory_facts(system),
        "disk": _disk_facts(env),
        "proc_status": proc_status,
        "seccomp": _seccomp_facts(proc_status),
        "capabilities": {
            "cap_eff": fields.get("CapEff"),
            "cap_prm": fields.get("CapPrm"),
            "cap_bnd": fields.get("CapBnd"),
            "no_new_privs": fields.get("NoNewPrivs"),
            "auxv": _auxv_facts(system),
            "lse_flag": cpu.get("lse_flag"),
            "pac_flags": list(cpu.get("pac_flags") or []),
        },
        "namespaces": _namespace_facts(system),
        "userns_sysctls": _userns_sysctls(),
        "lsm": _lsm_facts(system),
        "sudo": _sudo_facts(system),
        "binfmt_misc": _binfmt_facts(system),
        "kvm": _kvm_facts(),
        "tools": _tools_facts(),
        "runner": _runner_facts(env),
        "os_release": _os_release_facts(system),
    }


def _safe_get(obj, *keys):
    current = obj
    for key in keys:
        if isinstance(current, dict) and key in current:
            current = current[key]
        else:
            return None
    return current


def evaluate_host(facts, manifest):
    """Evaluate host facts against manifest host requirements; fail closed on unknown facts."""
    policy = manifest["host_requirements"]["policy"]
    checks = {}
    recommendations = []
    facts_dict = facts if isinstance(facts, dict) else {}
    schema = facts_dict.get("schema")
    checks["facts_schema"] = _check(
        schema == SCHEMA_FACTS,
        SCHEMA_FACTS,
        schema,
        "facts schema matches" if schema == SCHEMA_FACTS else "unknown host facts schema %r; fail closed" % (schema,),
    )
    system = _safe_get(facts_dict, "uname", "system")
    machine = _safe_get(facts_dict, "uname", "machine")
    normalized = _safe_get(facts_dict, "arch", "normalized")
    os_ok = system == "Linux"
    if system is None:
        os_reason = "unknown host OS in facts; fail closed"
    elif os_ok:
        os_reason = "Linux host"
    else:
        os_reason = "host is %s, not Linux; only Linux aarch64 4K runners are qualified (use the native macOS oracle for Darwin runs)" % system
    checks["host_os"] = _check(os_ok, "Linux", system, os_reason)
    arch_ok = machine == "aarch64" and normalized == "arm64"
    if machine is None:
        arch_reason = "unknown host architecture in facts; fail closed"
    elif arch_ok:
        arch_reason = "Linux aarch64 (arm64) host"
    else:
        arch_reason = "expected Linux aarch64 (normalized arm64), got uname machine %r normalized %r" % (machine, normalized)
    checks["architecture"] = _check(
        arch_ok,
        {"machine": "aarch64", "normalized": policy.get("normalized_arch", "arm64")},
        {"machine": machine, "normalized": normalized},
        arch_reason,
    )
    page = facts_dict.get("page_size_bytes")
    required_page = policy.get("page_size_bytes", 4096)
    page_ok = is_int(page) and page == required_page
    if page is None or not is_int(page):
        page_reason = "unknown host page size; fail closed"
    elif page_ok:
        page_reason = "host page size %d matches policy 4096; the oracle's 16384 page size is a required comparison, never normalized" % page
    elif page == 16384:
        page_reason = "host page size 16384 (16K) is not the required 4096; the oracle is 16384 and the host must be 4K (required comparison, never normalized)"
    else:
        page_reason = "host page size %r is not required 4096" % (page,)
    checks["page_size"] = _check(
        page_ok,
        {"page_size_bytes": required_page},
        page,
        page_reason,
    )
    runner = facts_dict.get("runner") if isinstance(facts_dict.get("runner"), dict) else {}
    label = runner.get("qualified_label_candidate") or runner.get("runner_label")
    runner_os = runner.get("runner_os")
    runner_arch = runner.get("runner_arch")
    labels = policy.get("qualified_runner_labels", [])
    label_ok = isinstance(label, str) and label in labels
    runner_os_ok = runner_os == "Linux"
    runner_arch_ok = isinstance(runner_arch, str) and runner_arch.upper() == "ARM64"
    runner_ok = label_ok and runner_os_ok and runner_arch_ok
    if not runner or label is None:
        runner_reason = "runner label unknown (no qualified ImageOS/RUNNER_* facts); fail closed"
    elif not label_ok:
        runner_reason = "runner label %r is not one of the qualified labels %r" % (label, labels)
    elif not runner_os_ok:
        runner_reason = "RUNNER_OS is %r, expected Linux" % (runner_os,)
    elif not runner_arch_ok:
        runner_reason = "RUNNER_ARCH is %r, expected ARM64" % (runner_arch,)
    else:
        runner_reason = "qualified runner label %r with RUNNER_OS=Linux and RUNNER_ARCH=ARM64" % label
    checks["runner_label"] = _check(
        runner_ok,
        {"qualified_runner_labels": labels, "runner_os": "Linux", "runner_arch": "ARM64"},
        {
            "label": label,
            "runner_os": runner_os,
            "runner_arch": runner_arch,
            "image_os": runner.get("image_os"),
            "image_version": runner.get("image_version"),
            "runner_environment": runner.get("runner_environment"),
        },
        runner_reason,
    )
    memory_bytes = _safe_get(facts_dict, "memory", "total_bytes")
    min_ram = policy.get("min_ram_bytes", 16000000000)
    memory_ok = is_int(memory_bytes) and memory_bytes >= min_ram
    if memory_bytes is None or not is_int(memory_bytes):
        memory_reason = "unknown total RAM; fail closed"
    elif memory_ok:
        memory_reason = "total RAM %d B meets the 16 GB class minimum %d B" % (memory_bytes, min_ram)
    else:
        memory_reason = "total RAM %d B is below the 16 GB class minimum %d B" % (memory_bytes, min_ram)
    checks["memory"] = _check(memory_ok, {"min_total_bytes": min_ram}, memory_bytes, memory_reason)
    disk = facts_dict.get("disk") if isinstance(facts_dict.get("disk"), dict) else {}
    preference = policy.get("free_disk_path_preference", ["workspace", "runner_temp", "root", "tmp"])
    disk_actual = None
    for name in preference:
        entry = disk.get(name)
        if isinstance(entry, dict) and is_int(entry.get("free_bytes")):
            disk_actual = {"key": name, "path": entry.get("path"), "free_bytes": entry.get("free_bytes")}
            break
    min_disk = policy.get("min_free_disk_bytes", 20000000000)
    disk_ok = disk_actual is not None and disk_actual["free_bytes"] >= min_disk
    if disk_actual is None:
        disk_reason = "unknown free disk space; fail closed"
    elif disk_ok:
        disk_reason = "free disk %d B at %s (%s) meets minimum %d B" % (disk_actual["free_bytes"], disk_actual["path"], disk_actual["key"], min_disk)
    else:
        disk_reason = "free disk %d B at %s (%s) is below minimum %d B" % (disk_actual["free_bytes"], disk_actual["path"], disk_actual["key"], min_disk)
    checks["disk_free"] = _check(
        disk_ok,
        {"min_free_bytes": min_disk, "path_preference": preference},
        disk_actual,
        disk_reason,
    )
    cpu = facts_dict.get("cpu") if isinstance(facts_dict.get("cpu"), dict) else {}
    lse = cpu.get("lse_flag")
    features = cpu.get("features") if isinstance(cpu.get("features"), list) else []
    flags = cpu.get("flags") if isinstance(cpu.get("flags"), list) else []
    atomics_present = "atomics" in features or "atomics" in flags or "lse" in features or "lse" in flags
    lse_ok = lse is True or atomics_present
    if cpu.get("available") is False or (lse is None and not features and not flags):
        lse_reason = "unknown CPU LSE/atomics capability (no /proc/cpuinfo evidence); fail closed"
    elif lse_ok:
        lse_reason = "CPU atomics/LSE present in /proc/cpuinfo"
    else:
        lse_reason = "CPU atomics/LSE flag is not present in /proc/cpuinfo"
    checks["cpu_lse"] = _check(
        bool(lse_ok),
        {"require_cpu_lse": True, "evidence": "atomics or lse in /proc/cpuinfo Features/flags"},
        {"available": cpu.get("available"), "lse_flag": lse, "atomics_present": atomics_present, "pac_flags": cpu.get("pac_flags")},
        lse_reason,
    )
    qualified = all(entry["ok"] for entry in checks.values())

    if not os_ok and system is not None:
        recommendations.append("Host OS %s is not a qualified Linux target; only ubuntu-26.04-arm and ubuntu-24.04-arm Linux aarch64 4K runners qualify." % system)
    if not page_ok and page is not None:
        recommendations.append("Host page size %r does not meet 4096; a 16K host must not be used for the 4K runner path and the 4K/16K difference is never normalized." % (page,))
    if not label_ok or not runner_os_ok or not runner_arch_ok:
        recommendations.append("Runner facts must identify a qualified label (%s) with RUNNER_OS=Linux and RUNNER_ARCH=ARM64; unknown runner facts fail closed." % ", ".join(labels))
    if not memory_ok:
        recommendations.append("Provide at least %d B total RAM (16 GB class)." % min_ram)
    if not disk_ok:
        recommendations.append("Provide at least %d B free disk on the workspace/runner temp path (do not delete unrelated host toolchains)." % min_disk)
    if not lse_ok:
        recommendations.append("CPU LSE/atomics capability must be present in /proc/cpuinfo; aarch64 baseline without LSE is not qualified.")
    recommendations.append(
        "Execution mode order is least-privilege: DARLING_NONROOT=1 (copy prefix, no namespaces/mounts) first, DARLING_ROOTLESS=1 only if unprivileged user namespaces are usable, narrow reviewed sudo exception only if neither passes the corpus."
    )
    apparmor = _safe_get(facts_dict, "userns_sysctls", "kernel.apparmor_restrict_unprivileged_userns")
    ns_map_root = _safe_get(facts_dict, "namespaces", "results", "user_map_root")
    if apparmor == "1" or (isinstance(ns_map_root, dict) and ns_map_root.get("rc") not in (None, 0)):
        recommendations.append(
            "AppArmor restricts unprivileged user namespaces (kernel.apparmor_restrict_unprivileged_userns=%r, unprivileged uid_map fails); DARLING_ROOTLESS is not usable here, so DARLING_NONROOT is the default and no silent privilege escalation is allowed."
            % (apparmor,)
        )
    elif isinstance(ns_map_root, dict) and ns_map_root.get("ok"):
        recommendations.append("Unprivileged user namespaces appear available; DARLING_ROOTLESS may be evaluated only after DARLING_NONROOT.")
    if _safe_get(facts_dict, "sudo", "available") is True:
        recommendations.append("Passwordless sudo is present but not required for qualification; use only a narrow, explicit, reviewed exception if neither DARLING_NONROOT nor DARLING_ROOTLESS passes the corpus.")
    kvm_present = _safe_get(facts_dict, "kvm", "present")
    recommendations.append("No /dev/kvm requirement (present=%r); virtualization cases remain native/excluded and unrelated host toolchains are never deleted." % (kvm_present,))
    return {"qualified": qualified, "checks": checks, "recommendations": recommendations}


def build_capabilities(facts, manifest):
    """Report host facts and honest per-profile capability status; never claim unproven support."""
    doctor = evaluate_host(facts, manifest)
    runtime_digest = manifest.get("runtime_digest", {})
    runtime_status = runtime_digest.get("status")
    runtime_built = runtime_status == "built"
    failed_checks = sorted(name for name, entry in doctor["checks"].items() if not entry["ok"])
    profiles = {}
    for name in PROFILE_NAMES:
        if not doctor["qualified"]:
            status = "unqualified_host"
            reason = "host is not qualified (failed checks: %s); no profile is available on this host" % ", ".join(failed_checks)
            blocked_by = ["host_qualification"]
        elif not runtime_built:
            status = "unproven"
            reason = "host is qualified, but the pinned runtime is not built (runtime_digest.status=%s) and no launcher or profile qualification evidence exists; %s is not claimed supported" % (runtime_status, name)
            blocked_by = ["runtime_build_at_pinned_commit", "launcher_and_profile_qualification_evidence"]
        else:
            status = "unproven"
            reason = "host is qualified and the pinned runtime is built, but no launcher execution or profile qualification receipt is recorded; %s is not claimed supported without proof" % name
            blocked_by = ["launcher_and_profile_qualification_evidence"]
        profiles[name] = {
            "status": status,
            "supported": False,
            "reason": reason,
            "blocked_by": blocked_by,
            "gaps": list(PROFILE_NOTES.get(name, [])),
        }
    facts_dict = facts if isinstance(facts, dict) else {}
    runner = facts_dict.get("runner") if isinstance(facts_dict.get("runner"), dict) else {}
    return {
        "schema": SCHEMA_CAPABILITIES,
        "host_facts": facts,
        "host": {
            "qualified": doctor["qualified"],
            "failed_checks": failed_checks,
            "arch": _safe_get(facts_dict, "arch", "normalized"),
            "machine": _safe_get(facts_dict, "uname", "machine"),
            "page_size_bytes": facts_dict.get("page_size_bytes"),
            "kernel_release": _safe_get(facts_dict, "uname", "release"),
            "runner_label": runner.get("qualified_label_candidate"),
            "image_os": runner.get("image_os"),
            "image_version": runner.get("image_version"),
        },
        "doctor": doctor,
        "runtime": {
            "manifest_schema": manifest.get("schema"),
            "manifest_digest": manifest.get("manifest_digest"),
            "backend": {
                "name": _safe_get(manifest, "backend", "name"),
                "repository": _safe_get(manifest, "backend", "repository"),
                "commit": _safe_get(manifest, "backend", "commit"),
            },
            "target": manifest.get("target"),
            "runtime_digest": runtime_digest,
            "pending_fields": collect_pending_fields(manifest),
            "profile_qualification_evidence": "none_recorded",
        },
        "execution_mode": {
            "selection_order": EXECUTION_MODE_ORDER,
            "selected": manifest.get("runtime", {}).get("execution_modes", {}).get("selected") if isinstance(manifest.get("runtime"), dict) else None,
            "status": manifest.get("runtime", {}).get("execution_modes", {}).get("status") if isinstance(manifest.get("runtime"), dict) else None,
            "policy": "least-privilege: DARLING_NONROOT -> DARLING_ROOTLESS -> narrow reviewed sudo exception only if needed",
            "observed": {
                "apparmor_restrict_unprivileged_userns": _safe_get(facts_dict, "userns_sysctls", "kernel.apparmor_restrict_unprivileged_userns"),
                "unprivileged_userns_clone": _safe_get(facts_dict, "userns_sysctls", "kernel.unprivileged_userns_clone"),
                "user_max_namespaces": _safe_get(facts_dict, "userns_sysctls", "user.max_user_namespaces"),
                "namespace_probe_user": _safe_get(facts_dict, "namespaces", "results", "user"),
                "namespace_probe_user_map_root": _safe_get(facts_dict, "namespaces", "results", "user_map_root"),
                "sudo_n_available": _safe_get(facts_dict, "sudo", "available"),
            },
        },
        "profiles": profiles,
    }


def _validate_test_ids_results(value, errors):
    if not isinstance(value, dict):
        errors.append("test_ids_results must be an object")
        return
    status = value.get("status")
    results = value.get("results")
    if status not in ("pending", "recorded"):
        errors.append("test_ids_results.status must be 'pending' or 'recorded', got %r" % (status,))
    if not isinstance(results, list):
        errors.append("test_ids_results.results must be a list")
        return
    if status == "recorded" and not results:
        errors.append("test_ids_results.status 'recorded' requires at least one result")
    for idx, item in enumerate(results):
        if not isinstance(item, dict) or not is_nonempty_str(item.get("case_id")) or not is_nonempty_str(item.get("status")):
            errors.append("test_ids_results.results[%d] requires non-empty case_id and status" % idx)


def _validate_artifact_hashes_list(value, errors, prefix):
    if not isinstance(value, list) or not value:
        errors.append("%s must be a non-empty list" % prefix)
        return
    for idx, art in enumerate(value):
        ap = "%s[%d]" % (prefix, idx)
        for key in ("name", "size_bytes", "sha256", "status"):
            if not isinstance(art, dict) or key not in art:
                errors.append("%s.%s is required" % (ap, key))
        if not isinstance(art, dict):
            continue
        status = art.get("status")
        if status == "pending_build":
            if art.get("size_bytes") is not None or art.get("sha256") is not None:
                errors.append("%s must have null size_bytes and sha256 while pending_build" % ap)
        elif status == "built":
            if not is_int(art.get("size_bytes")) or art.get("size_bytes") < 0:
                errors.append("%s.size_bytes must be a non-negative integer when built" % ap)
            if not isinstance(art.get("sha256"), str) or not HEX64.match(art.get("sha256")):
                errors.append("%s.sha256 must be 64 lowercase hex characters when built" % ap)
        else:
            errors.append("%s.status must be 'pending_build' or 'built'" % ap)


def validate_receipt_doc(receipt, manifest=None):
    """Validate an action-macos-27.receipt.v1 document; optionally cross-check against a manifest."""
    errors = []
    if not isinstance(receipt, dict):
        return ["receipt must be a JSON object"]
    for key in RECEIPT_REQUIRED_KEYS:
        if key not in receipt:
            if key in HOST_RECEIPT_FIELDS_V1_KEYS:
                errors.append("missing required receipt key %s (host.receipt.fields.v1)" % key)
            else:
                errors.append("missing required receipt key %s" % key)
    if receipt.get("schema") != SCHEMA_RECEIPT:
        errors.append("schema must be %r, got %r" % (SCHEMA_RECEIPT, receipt.get("schema")))
    for key in ("action_sha", "backend_sha"):
        value = receipt.get(key)
        if not isinstance(value, str) or not HEX40.match(value):
            errors.append("%s must be 40 lowercase hex characters" % key)
    fb = receipt.get("fallback_count")
    if not is_int(fb):
        errors.append("fallback_count must be the integer 0, got %r" % (fb,))
    elif fb != 0:
        errors.append("fallback_count must be 0 for native execution, got %r" % (fb,))
    status = receipt.get("runtime_digest_status")
    value = receipt.get("runtime_digest")
    if status == "pending_build":
        if value is not None:
            errors.append("runtime_digest must be null while runtime_digest_status is pending_build")
        if receipt.get("receipt_status") != "pending_runtime_build":
            errors.append("receipt_status must be 'pending_runtime_build' while runtime_digest_status is pending_build")
    elif status == "built":
        if not isinstance(value, str) or not SHA256_TAGGED.match(value):
            errors.append("runtime_digest must be 'sha256:<64 hex>' when runtime_digest_status is built")
        if receipt.get("receipt_status") != "built_runtime":
            errors.append("receipt_status must be 'built_runtime' when runtime_digest_status is built")
    else:
        errors.append("runtime_digest_status must be 'pending_build' or 'built', got %r" % (status,))
    definition = receipt.get("runtime_definition_digest")
    if not isinstance(definition, str) or not SHA256_TAGGED.match(definition):
        errors.append("runtime_definition_digest must be 'sha256:<64 hex>'")
    elif status == "built" and value != definition:
        errors.append("runtime_digest must equal runtime_definition_digest when built")
    if receipt.get("host_qualified") is not True:
        errors.append("host_qualified must be true; unqualified hosts must fail closed instead of minting receipts")
    target = receipt.get("target")
    if not isinstance(target, dict):
        errors.append("target must be an object")
    else:
        for key, expected in (("architecture", "arm64"), ("os", "Darwin"), ("os_version", "27"), ("oracle_epoch", "darwin27.3.1-26C91")):
            if target.get(key) != expected:
                errors.append("target.%s must be %r, got %r" % (key, expected, target.get(key)))
    facts = receipt.get("host_facts")
    if not isinstance(facts, dict) or facts.get("schema") != SCHEMA_FACTS:
        errors.append("host_facts must be an %s object" % SCHEMA_FACTS)
    sdk = receipt.get("sdk_sysroot_identity")
    if not isinstance(sdk, dict) or sdk.get("status") not in ("pending_build", "built"):
        errors.append("sdk_sysroot_identity must be an object with status pending_build or built")
    elif sdk.get("apple_sdk") is not False:
        errors.append("sdk_sysroot_identity.apple_sdk must be false")
    toolchain = receipt.get("toolchain_digests")
    if not isinstance(toolchain, dict) or toolchain.get("status") not in ("pending_build", "built"):
        errors.append("toolchain_digests must be an object with status pending_build or built")
    _validate_artifact_hashes_list(receipt.get("artifact_hashes"), errors, "artifact_hashes")
    _validate_test_ids_results(receipt.get("test_ids_results"), errors)
    timings = receipt.get("timings")
    if timings is not None and not isinstance(timings, dict):
        errors.append("timings must be null or an object")
    recorded_digest = receipt.get("receipt_digest")
    if not isinstance(recorded_digest, str) or not SHA256_TAGGED.match(recorded_digest):
        errors.append("receipt_digest must be 'sha256:<64 hex>'")
    else:
        computed = compute_receipt_digest(receipt)
        if recorded_digest != computed:
            errors.append("receipt_digest mismatch: recorded %s computed %s (receipt content was modified without refreshing receipt_digest)" % (recorded_digest, computed))
    if manifest is not None:
        if receipt.get("manifest_schema") != manifest.get("schema"):
            errors.append("manifest_schema mismatch with manifest")
        if receipt.get("manifest_digest") != manifest.get("manifest_digest"):
            errors.append("manifest_digest mismatch: receipt %r manifest %r" % (receipt.get("manifest_digest"), manifest.get("manifest_digest")))
        backend_commit = _safe_get(manifest, "backend", "commit")
        if receipt.get("backend_sha") != backend_commit:
            errors.append("backend_sha mismatch: receipt %r manifest backend.commit %r" % (receipt.get("backend_sha"), backend_commit))
        if receipt.get("backend_repository") != _safe_get(manifest, "backend", "repository"):
            errors.append("backend_repository mismatch with manifest")
        mrd = manifest.get("runtime_digest") if isinstance(manifest.get("runtime_digest"), dict) else {}
        if receipt.get("runtime_digest") != mrd.get("value"):
            errors.append("runtime_digest mismatch: receipt %r manifest runtime_digest.value %r" % (receipt.get("runtime_digest"), mrd.get("value")))
        if receipt.get("runtime_digest_status") != mrd.get("status"):
            errors.append("runtime_digest_status mismatch with manifest runtime_digest.status")
        if receipt.get("runtime_definition_digest") != mrd.get("definition_digest"):
            errors.append("runtime_definition_digest mismatch with manifest runtime_digest.definition_digest")
        if receipt.get("target") != manifest.get("target"):
            errors.append("target mismatch with manifest target")
        if receipt.get("sdk_sysroot_identity") != _safe_get(manifest, "runtime", "sdk_sysroot"):
            errors.append("sdk_sysroot_identity mismatch with manifest runtime.sdk_sysroot")
        if receipt.get("toolchain_digests") != _safe_get(manifest, "runtime", "toolchain"):
            errors.append("toolchain_digests mismatch with manifest runtime.toolchain")
        if receipt.get("execution_mode") != _safe_get(manifest, "runtime", "execution_modes"):
            errors.append("execution_mode mismatch with manifest runtime.execution_modes")
        expected_artifacts = project_artifact_hashes(manifest)
        if receipt.get("artifact_hashes") != expected_artifacts:
            errors.append("artifact_hashes mismatch with manifest runtime.artifacts")
        if receipt.get("fallback_count") != manifest.get("fallback_count"):
            errors.append("fallback_count mismatch with manifest fallback_count")
        if isinstance(facts, dict) and facts.get("schema") == SCHEMA_FACTS:
            doctor = evaluate_host(facts, manifest)
            if not doctor["qualified"]:
                failed = sorted(name for name, entry in doctor["checks"].items() if not entry["ok"])
                errors.append("host_facts are not qualified against manifest host requirements (failed checks: %s)" % ", ".join(failed))
    return errors


def project_artifact_hashes(manifest):
    runtime = manifest.get("runtime") if isinstance(manifest.get("runtime"), dict) else {}
    artifacts = runtime.get("artifacts") if isinstance(runtime.get("artifacts"), list) else []
    projected = []
    for art in artifacts:
        if isinstance(art, dict):
            projected.append(
                {
                    "name": art.get("name"),
                    "size_bytes": art.get("size_bytes"),
                    "sha256": art.get("sha256"),
                    "status": art.get("status"),
                    "retrieval": art.get("retrieval"),
                }
            )
    return projected


def build_receipt(manifest, action_sha, facts):
    """Build and self-validate an action-macos-27.receipt.v1 document."""
    if not isinstance(action_sha, str) or not HEX40.match(action_sha):
        raise ToolError("action_sha must be 40 lowercase hex characters")
    doctor = evaluate_host(facts, manifest)
    if not doctor["qualified"]:
        failed = sorted(name for name, entry in doctor["checks"].items() if not entry["ok"])
        raise ToolError("host is not qualified; refusing to generate receipt (failed checks: %s)" % ", ".join(failed))
    rd = manifest["runtime_digest"]
    pending_runtime = rd["status"] == "pending_build"
    receipt = {
        "schema": SCHEMA_RECEIPT,
        "action_sha": action_sha,
        "backend_sha": manifest["backend"]["commit"],
        "backend_repository": manifest["backend"]["repository"],
        "runtime_digest": rd["value"],
        "runtime_digest_status": rd["status"],
        "runtime_definition_digest": rd["definition_digest"],
        "receipt_status": "pending_runtime_build" if pending_runtime else "built_runtime",
        "target": manifest["target"],
        "fallback_count": manifest["fallback_count"],
        "manifest_schema": manifest["schema"],
        "manifest_digest": manifest["manifest_digest"],
        "host_qualified": doctor["qualified"],
        "host_facts": facts,
        "sdk_sysroot_identity": manifest["runtime"]["sdk_sysroot"],
        "toolchain_digests": manifest["runtime"]["toolchain"],
        "artifact_hashes": project_artifact_hashes(manifest),
        "test_ids_results": {"status": "pending", "results": []},
        "timings": None,
        "execution_mode": manifest["runtime"]["execution_modes"],
    }
    receipt["receipt_digest"] = compute_receipt_digest(receipt)
    errors = validate_receipt_doc(receipt, manifest=manifest)
    if errors:
        raise ToolError("generated receipt failed validation: %s" % "; ".join(errors))
    return receipt


def _load_valid_manifest(path):
    manifest = load_json(path)
    root = infer_root(path)
    errors, _ = validate_manifest_doc(manifest, root=root)
    if errors:
        raise ToolError("manifest %s is invalid: %s" % (path, "; ".join(errors)))
    return manifest


def cmd_validate(args):
    manifest_path = args.manifest
    try:
        manifest = load_json(manifest_path)
    except ToolError as exc:
        print("manifest_tool: validate: %s" % exc, file=sys.stderr)
        return 2
    root = args.root if args.root is not None else infer_root(manifest_path)
    errors, summary = validate_manifest_doc(manifest, root=root)
    if errors:
        for error in errors:
            print("manifest_tool: validate: %s" % error, file=sys.stderr)
        return 1
    output = {
        "ok": True,
        "manifest": manifest_path,
        "root": root,
        "schema": manifest.get("schema"),
        "manifest_digest": manifest.get("manifest_digest"),
        "runtime_digest": manifest.get("runtime_digest"),
        "pending_fields": collect_pending_fields(manifest),
        "artifact_files_verified": summary.get("artifact_files_verified", []),
        "references_verified": summary.get("references_verified", []),
    }
    print(dumps_json(output), end="")
    return 0


def cmd_facts(args):
    facts = collect_facts()
    text = dumps_json(facts)
    if args.out:
        try:
            write_text(args.out, text)
        except ToolError as exc:
            print("manifest_tool: facts: %s" % exc, file=sys.stderr)
            return 2
    print(text, end="")
    return 0


def _load_facts_for_command(path):
    try:
        facts = load_json(path)
    except ToolError as exc:
        raise ToolError(str(exc))
    if not isinstance(facts, dict):
        raise ToolError("facts %s must be a JSON object" % path)
    return facts


def cmd_doctor(args):
    manifest_path = args.manifest or DEFAULT_MANIFEST
    try:
        manifest = _load_valid_manifest(manifest_path)
        facts = _load_facts_for_command(args.facts)
    except ToolError as exc:
        print("manifest_tool: doctor: %s" % exc, file=sys.stderr)
        return 2
    report = evaluate_host(facts, manifest)
    print(dumps_json(report), end="")
    return 0 if report["qualified"] else 1


def cmd_capabilities(args):
    manifest_path = args.manifest or DEFAULT_MANIFEST
    try:
        manifest = _load_valid_manifest(manifest_path)
        facts = _load_facts_for_command(args.facts)
    except ToolError as exc:
        print("manifest_tool: capabilities: %s" % exc, file=sys.stderr)
        return 2
    report = build_capabilities(facts, manifest)
    print(dumps_json(report), end="")
    return 0


def cmd_receipt(args):
    try:
        manifest = _load_valid_manifest(args.manifest)
    except ToolError as exc:
        print("manifest_tool: receipt: %s" % exc, file=sys.stderr)
        return 2
    if not isinstance(args.action_sha, str) or not HEX40.match(args.action_sha):
        print("manifest_tool: receipt: --action-sha must be 40 lowercase hex characters", file=sys.stderr)
        return 2
    try:
        facts = _load_facts_for_command(args.facts) if args.facts else collect_facts()
    except ToolError as exc:
        print("manifest_tool: receipt: %s" % exc, file=sys.stderr)
        return 2
    try:
        receipt = build_receipt(manifest, args.action_sha, facts)
    except ToolError as exc:
        print("manifest_tool: receipt: %s" % exc, file=sys.stderr)
        return 1
    text = dumps_json(receipt)
    if args.out:
        try:
            write_text(args.out, text)
        except ToolError as exc:
            print("manifest_tool: receipt: %s" % exc, file=sys.stderr)
            return 2
    print(text, end="")
    return 0


def cmd_validate_receipt(args):
    try:
        receipt = load_json(args.receipt)
    except ToolError as exc:
        print("manifest_tool: validate-receipt: %s" % exc, file=sys.stderr)
        return 2
    manifest = None
    if args.manifest:
        try:
            manifest = _load_valid_manifest(args.manifest)
        except ToolError as exc:
            print("manifest_tool: validate-receipt: %s" % exc, file=sys.stderr)
            return 2
    errors = validate_receipt_doc(receipt, manifest=manifest)
    if errors:
        for error in errors:
            print("manifest_tool: validate-receipt: %s" % error, file=sys.stderr)
        return 1
    output = {
        "ok": True,
        "schema": receipt.get("schema"),
        "receipt_digest": receipt.get("receipt_digest"),
        "manifest_checked": manifest is not None,
        "manifest_digest": receipt.get("manifest_digest"),
        "runtime_digest_status": receipt.get("runtime_digest_status"),
        "runtime_digest": receipt.get("runtime_digest"),
        "fallback_count": receipt.get("fallback_count"),
    }
    print(dumps_json(output), end="")
    return 0


def build_parser():
    parser = argparse.ArgumentParser(
        prog="manifest_tool.py",
        description="Runtime manifest, host facts, qualification, capabilities and receipt tool (stdlib only, offline).",
    )
    sub = parser.add_subparsers(dest="command")
    sub.required = True

    p_validate = sub.add_parser("validate", help="validate the runtime manifest, digests and relative references")
    p_validate.add_argument("--manifest", required=True, help="path to runtime manifest JSON")
    p_validate.add_argument("--root", default=None, help="repository root for relative reference and artifact checks")
    p_validate.set_defaults(func=cmd_validate)

    p_facts = sub.add_parser("facts", help="collect host capability facts JSON")
    p_facts.add_argument("--out", default=None, help="also write facts JSON to this path")
    p_facts.set_defaults(func=cmd_facts)

    p_doctor = sub.add_parser("doctor", help="evaluate host facts against manifest host requirements")
    p_doctor.add_argument("--facts", required=True, help="path to host facts JSON")
    p_doctor.add_argument("--manifest", default=None, help="path to runtime manifest JSON (default: sibling manifest.json)")
    p_doctor.set_defaults(func=cmd_doctor)

    p_capabilities = sub.add_parser("capabilities", help="report host facts and honest profile capability status")
    p_capabilities.add_argument("--facts", required=True, help="path to host facts JSON")
    p_capabilities.add_argument("--manifest", default=None, help="path to runtime manifest JSON (default: sibling manifest.json)")
    p_capabilities.set_defaults(func=cmd_capabilities)

    p_receipt = sub.add_parser("receipt", help="generate and validate a receipt JSON on a qualified host")
    p_receipt.add_argument("--manifest", required=True, help="path to runtime manifest JSON")
    p_receipt.add_argument("--action-sha", required=True, help="40-hex SHA of the action commit")
    p_receipt.add_argument("--out", default=None, help="also write receipt JSON to this path")
    p_receipt.add_argument("--facts", default=None, help="host facts JSON to use instead of live collection")
    p_receipt.set_defaults(func=cmd_receipt)

    p_validate_receipt = sub.add_parser("validate-receipt", help="validate a receipt JSON, optionally against a manifest")
    p_validate_receipt.add_argument("--receipt", required=True, help="path to receipt JSON")
    p_validate_receipt.add_argument("--manifest", default=None, help="path to runtime manifest JSON for cross-checks")
    p_validate_receipt.set_defaults(func=cmd_validate_receipt)

    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
