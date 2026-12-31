import ast
import copy
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(os.path.dirname(HERE))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import manifest_tool as mt

MANIFEST_PATH = os.path.join(REPO_ROOT, "runtime", "manifest", "manifest.json")
TOOL_PATH = os.path.join(REPO_ROOT, "runtime", "manifest", "manifest_tool.py")
RECEIPT_2604 = os.path.join(REPO_ROOT, "probes", "host", "receipts", "ubuntu-26.04-arm-51984669813.json")
RECEIPT_2404 = os.path.join(REPO_ROOT, "probes", "host", "receipts", "ubuntu-24.04-arm-51985285898.json")
ORACLE_IDENTITY = os.path.join(REPO_ROOT, "probes", "oracle", "identity.json")
REFERENCES_TSV = os.path.join(REPO_ROOT, "campaign", "references.tsv")
PINNED_DARLING = "af248d074a2530bc9780edc629a79494b89b616f"
ACTION_SHA = "75247360b29105e74877642ceb8eb1087881ba92"


def load_manifest():
    with open(MANIFEST_PATH, "r", encoding="utf-8") as handle:
        return json.load(handle)


def clone_manifest():
    return copy.deepcopy(load_manifest())


def refresh_digests(doc, bind_runtime_value=True):
    rd = doc["runtime_digest"]
    rd["definition_digest"] = mt.compute_runtime_definition_digest(doc)
    if bind_runtime_value and rd.get("status") == "built":
        rd["value"] = rd["definition_digest"]
    doc["manifest_digest"] = mt.compute_manifest_digest(doc)
    return doc


def refresh_receipt_digest(receipt):
    receipt["receipt_digest"] = mt.compute_receipt_digest(receipt)
    return receipt


def write_json(directory, name, doc):
    path = os.path.join(directory, name)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(doc, handle, indent=2, sort_keys=True)
        handle.write("\n")
    return path


def run_tool(args, env=None):
    return subprocess.run(
        [sys.executable, TOOL_PATH] + list(args),
        capture_output=True,
        text=True,
        timeout=180,
        env=env,
        cwd=REPO_ROOT,
    )


def facts_from_probe_receipt(path):
    with open(path, "r", encoding="utf-8") as handle:
        receipt = json.load(handle)
    env = receipt["env"]
    match = re.search(r"^Mem:\s+(\d+)", receipt["free"]["stdout"], re.M)
    ram_bytes = int(match.group(1))
    platform = receipt["platform"]
    cpuinfo = receipt["cpuinfo"]
    ns_map = {"user": "user", "user_root": "user_map_root", "mount": "mount", "pid_fork": "pid", "net": "net"}
    namespaces = {}
    for source_name, facts_name in ns_map.items():
        entry = receipt["namespaces"][source_name]
        namespaces[facts_name] = {
            "ran": True,
            "rc": entry["rc"],
            "ok": entry["rc"] == 0,
            "stderr": (entry.get("stderr") or "").strip()[:200],
        }
    image_os = env.get("ImageOS")
    sysctls = receipt.get("sysctls", {})
    return {
        "schema": mt.SCHEMA_FACTS,
        "facts_version": 1,
        "collected_by": "tests derived from probes/host/receipts/%s" % os.path.basename(path),
        "uname": {
            "system": platform["system"],
            "node": "runner",
            "release": platform["release"],
            "version": platform["version"],
            "machine": platform["machine"],
            "raw": receipt["uname"]["stdout"].strip(),
        },
        "arch": {"raw": platform["machine"], "normalized": mt.normalize_arch(platform["machine"])},
        "page_size_bytes": platform["page_size"],
        "page_size_sources": {"sysconf_SC_PAGE_SIZE": platform["page_size"], "getconf_PAGESIZE": platform["page_size"]},
        "kernel": {"system": platform["system"], "release": platform["release"], "version": platform["version"]},
        "cpu": {
            "source": "/proc/cpuinfo",
            "available": True,
            "implementer": cpuinfo["implementer"],
            "part": cpuinfo["part"],
            "model_name": cpuinfo["model_name"],
            "flags": list(cpuinfo["flags"]),
            "features": list(cpuinfo["features"]),
            "lse_flag": cpuinfo["lse_flag"],
            "atomics_flag": "atomics" in cpuinfo["features"],
            "pac_flags": list(cpuinfo["pac_flags"]),
        },
        "memory": {"total_bytes": ram_bytes, "source": "free -b total (derived from pinned probe receipt)"},
        "disk": {
            key: {k: value[k] for k in ("path", "total_bytes", "free_bytes") if k in value}
            for key, value in receipt["disk"].items()
        },
        "proc_status": {"available": True, "fields": dict(receipt["proc_status"])},
        "seccomp": {
            "available": True,
            "mode": int(receipt["proc_status"]["Seccomp"]),
            "filters": int(receipt["proc_status"]["Seccomp_filters"]),
            "mode_meaning": "disabled",
            "source": "/proc/self/status",
        },
        "capabilities": {
            "cap_eff": receipt["proc_status"]["CapEff"],
            "cap_prm": receipt["proc_status"]["CapPrm"],
            "cap_bnd": receipt["proc_status"]["CapBnd"],
            "no_new_privs": receipt["proc_status"]["NoNewPrivs"],
            "auxv": dict(receipt["auxv"], available=True),
            "lse_flag": cpuinfo["lse_flag"],
            "pac_flags": list(cpuinfo["pac_flags"]),
        },
        "namespaces": {"probed": True, "unshare": "/usr/bin/unshare", "results": namespaces},
        "userns_sysctls": {
            "kernel.apparmor_restrict_unprivileged_userns": sysctls.get("kernel.apparmor_restrict_unprivileged_userns", "1"),
            "kernel.unprivileged_userns_clone": sysctls.get("kernel.unprivileged_userns_clone", "1"),
            "user.max_user_namespaces": sysctls.get("user.max_user_namespaces", "58304"),
        },
        "lsm": receipt.get("lsm"),
        "sudo": {
            "probed": True,
            "available": receipt["sudo_mount"]["sudo_n_true"]["rc"] == 0,
            "rc": receipt["sudo_mount"]["sudo_n_true"]["rc"],
            "policy": "least-privilege: DARLING_NONROOT -> DARLING_ROOTLESS -> narrow reviewed sudo exception only if needed",
        },
        "binfmt_misc": {
            "available": True,
            "entries": (receipt["binfmt_misc"]["stdout"] or "").split(),
            "registered": [x for x in (receipt["binfmt_misc"]["stdout"] or "").split() if x not in ("register", "status")],
        },
        "kvm": {"present": receipt["kvm"]["exists"], "required": False},
        "tools": {},
        "runner": {
            "env": {
                "RUNNER": {key: env[key] for key in sorted(env) if key.startswith("RUNNER_")},
                "IMAGE": {"ImageOS": image_os, "ImageVersion": env.get("ImageVersion")},
                "GITHUB_NAMES": sorted(key for key in env if key.startswith("GITHUB_")),
            },
            "runner_os": env.get("RUNNER_OS"),
            "runner_arch": env.get("RUNNER_ARCH"),
            "runner_environment": env.get("RUNNER_ENVIRONMENT"),
            "runner_name": env.get("RUNNER_NAME"),
            "image_os": image_os,
            "image_version": env.get("ImageVersion"),
            "qualified_label_candidate": mt.RUNNER_LABEL_BY_IMAGE.get(image_os),
        },
        "os_release": dict(receipt.get("os_release", {}), available=True),
    }


def qualified_2604_facts():
    return facts_from_probe_receipt(RECEIPT_2604)


def qualified_2404_facts():
    return facts_from_probe_receipt(RECEIPT_2404)


def macos_facts():
    facts = qualified_2604_facts()
    facts["uname"] = {
        "system": "Darwin",
        "node": "sentry",
        "release": "27.3.0",
        "version": "Darwin Kernel Version 27.3.0: Sat Nov 14 16:59:30 PST 2026; root:xnu-13432.61.2~6/RELEASE_ARM64_T6050",
        "machine": "arm64",
        "raw": "Darwin sentry 27.3.0 Darwin Kernel Version 27.3.0 arm64",
    }
    facts["arch"] = {"raw": "arm64", "normalized": "arm64"}
    facts["page_size_bytes"] = 16384
    facts["page_size_sources"] = {"sysconf_SC_PAGE_SIZE": 16384, "getconf_PAGESIZE": 16384}
    facts["cpu"] = {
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
        "reason": "/proc/cpuinfo is not available on Darwin; CPU LSE/PAC flags are unknown",
    }
    facts["namespaces"] = {"probed": False, "reason": "namespace probes require Linux unshare; host is Darwin", "results": {}}
    facts["userns_sysctls"] = {
        "kernel.apparmor_restrict_unprivileged_userns": None,
        "kernel.unprivileged_userns_clone": None,
        "user.max_user_namespaces": None,
    }
    facts["sudo"] = {"probed": False, "available": None, "rc": None, "reason": "sudo probe skipped on non-Linux host", "policy": "least-privilege"}
    facts["runner"] = {
        "env": {"RUNNER": {}, "IMAGE": {}, "GITHUB_NAMES": []},
        "runner_os": None,
        "runner_arch": None,
        "runner_environment": None,
        "runner_name": None,
        "image_os": None,
        "image_version": None,
        "qualified_label_candidate": None,
    }
    return facts


def make_built_manifest(root):
    os.makedirs(os.path.join(root, "probes", "oracle"), exist_ok=True)
    os.makedirs(os.path.join(root, "probes", "host", "receipts"), exist_ok=True)
    os.makedirs(os.path.join(root, "campaign"), exist_ok=True)
    shutil.copyfile(ORACLE_IDENTITY, os.path.join(root, "probes", "oracle", "identity.json"))
    shutil.copyfile(RECEIPT_2604, os.path.join(root, "probes", "host", "receipts", os.path.basename(RECEIPT_2604)))
    shutil.copyfile(RECEIPT_2404, os.path.join(root, "probes", "host", "receipts", os.path.basename(RECEIPT_2404)))
    shutil.copyfile(REFERENCES_TSV, os.path.join(root, "campaign", "references.tsv"))
    doc = clone_manifest()
    payloads = {
        "darling-macos-side-image": b"fixture darling macos side image payload\n",
        "darling-host-arm64": b"fixture darling host arm64 payload\n",
        "darling-license-notices": b"fixture darling license notices payload\n",
    }
    cache_dir = os.path.join(root, "cache")
    os.makedirs(cache_dir)
    for art in doc["runtime"]["artifacts"]:
        data = payloads[art["name"]]
        rel = "cache/%s.tar.xz" % art["name"]
        with open(os.path.join(root, rel), "wb") as handle:
            handle.write(data)
        sha = hashlib.sha256(data).hexdigest()
        art["size_bytes"] = len(data)
        art["sha256"] = sha
        art["path"] = rel
        art["status"] = "built"
        art["retrieval"] = {
            "status": "immutable",
            "immutable": True,
            "coordinate": "file-cache://fixture/%s/%s" % (art["name"], sha),
        }
    doc["runtime"]["build_status"] = "built"
    doc["runtime"]["toolchain"] = {
        "status": "built",
        "digest": "sha256:" + "1" * 64,
        "identity": {"name": "fixture-toolchain", "source_commit": PINNED_DARLING},
        "source_commit": PINNED_DARLING,
        "source_repository": doc["backend"]["repository"],
        "note": "fixture toolchain identity",
    }
    doc["runtime"]["sdk_sysroot"] = {
        "status": "built",
        "digest": "sha256:" + "2" * 64,
        "identity": {"kind": "fixture-darling-macos-side-image"},
        "kind": "darling-macos-side-image",
        "apple_sdk": False,
        "path": None,
        "source_commit": PINNED_DARLING,
        "note": "fixture sdk/sysroot identity",
    }
    doc["runtime_digest"]["status"] = "built"
    refresh_digests(doc)
    return doc


class ManifestValidationTests(unittest.TestCase):
    def test_repo_manifest_validates(self):
        doc = load_manifest()
        errors, summary = mt.validate_manifest_doc(doc, root=REPO_ROOT)
        self.assertEqual(errors, [])
        self.assertEqual(summary["manifest_digest"], doc["manifest_digest"])
        refs = {entry["path"] for entry in summary["references_verified"]}
        self.assertIn("probes/oracle/identity.json", refs)
        self.assertIn("probes/host/receipts/ubuntu-26.04-arm-51984669813.json", refs)
        self.assertIn("probes/host/receipts/ubuntu-24.04-arm-51985285898.json", refs)
        proc = run_tool(["validate", "--manifest", "runtime/manifest/manifest.json"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        output = json.loads(proc.stdout)
        self.assertTrue(output["ok"])
        self.assertEqual(output["schema"], mt.SCHEMA_MANIFEST)

    def test_manifest_structure_and_honest_pending_fields(self):
        doc = load_manifest()
        self.assertEqual(doc["schema"], "action-macos-27.runtime-manifest.v1")
        self.assertEqual(doc["backend"]["repository"], "laputa-systems/darling")
        self.assertEqual(doc["backend"]["commit"], PINNED_DARLING)
        self.assertEqual(doc["backend"]["license"]["spdx"], "GPL-3.0")
        self.assertTrue(doc["backend"]["license"]["redistribution_claim"])
        self.assertEqual(doc["backend"]["license"]["legal_review"], "approved")
        self.assertEqual(doc["fallback_count"], 0)
        self.assertEqual(doc["target"]["oracle_epoch"], "darwin27.3.1-26C91")
        self.assertEqual(doc["target"]["oracle_page_size_bytes"], 16384)
        self.assertEqual(doc["target"]["host_page_size_bytes"], 4096)
        self.assertEqual(doc["target"]["page_size_comparison"], "required_never_normalized")
        self.assertFalse(doc["target"]["apple_sdk_sysroot"]["present"])
        self.assertFalse(doc["target"]["apple_sdk_sysroot"]["required"])
        with open(ORACLE_IDENTITY, "r", encoding="utf-8") as handle:
            identity = json.load(handle)
        with open(ORACLE_IDENTITY, "rb") as handle:
            identity_sha = hashlib.sha256(handle.read()).hexdigest()
        self.assertEqual(identity["oracle_epoch"], doc["target"]["oracle_epoch"])
        self.assertEqual(doc["target"]["oracle_identity"]["sha256"], identity_sha)
        self.assertEqual(doc["runtime_digest"]["status"], "built")
        self.assertEqual(doc["runtime_digest"]["value"], doc["runtime_digest"]["definition_digest"])
        self.assertTrue(doc["runtime_digest"]["definition_digest"].startswith("sha256:"))
        self.assertEqual(doc["runtime"]["build_status"], "built")
        self.assertEqual({a["name"] for a in doc["runtime"]["artifacts"]}, {"darling-macos-side-image", "darling-host-arm64", "darling-license-notices"})
        for art in doc["runtime"]["artifacts"]:
            self.assertEqual(art["status"], "built")
            self.assertIsInstance(art["size_bytes"], int)
            self.assertEqual(len(art["sha256"]), 64)
            self.assertEqual(art["retrieval"]["status"], "immutable")
            self.assertTrue(art["retrieval"]["coordinate"].startswith("https://github.com/laputa-systems/darling/releases/download/runtime-dev-af248d07/"))
        trial = doc["runtime"]["trial_reference"]
        self.assertEqual(trial["status"], "trial_only_not_pinned")
        self.assertNotEqual(trial["commit"], PINNED_DARLING)
        for art in trial["artifacts"]:
            self.assertEqual(art["status"], "trial_only_not_pinned")
        self.assertEqual(doc["runtime"]["toolchain"]["status"], "built")
        self.assertTrue(doc["runtime"]["toolchain"]["digest"].startswith("sha256:"))
        self.assertIsInstance(doc["runtime"]["toolchain"]["identity"], dict)
        self.assertEqual(doc["runtime"]["sdk_sysroot"]["status"], "built")
        self.assertFalse(doc["runtime"]["sdk_sysroot"]["apple_sdk"])
        self.assertEqual(doc["runtime"]["execution_modes"]["selection_order"], mt.EXECUTION_MODE_ORDER)
        self.assertEqual(doc["runtime"]["execution_modes"]["status"], "pending_launcher_selection")
        policy = doc["host_requirements"]["policy"]
        self.assertEqual(policy["os"], "Linux")
        self.assertEqual(policy["architecture"], "aarch64")
        self.assertEqual(policy["page_size_bytes"], 4096)
        self.assertEqual(policy["qualified_runner_labels"], ["ubuntu-26.04-arm", "ubuntu-24.04-arm"])
        self.assertEqual(policy["min_ram_bytes"], 16000000000)
        self.assertEqual(policy["min_free_disk_bytes"], 20000000000)
        self.assertTrue(policy["require_cpu_lse"])
        self.assertFalse(policy["require_kvm"])
        self.assertFalse(policy["require_passwordless_sudo"])
        self.assertFalse(policy["require_unprivileged_userns"])
        self.assertIn("apparmor", policy["apparmor_userns_restriction"].lower())
        observed_labels = {obs["runner_label"] for obs in doc["host_requirements"]["observed_receipts"]}
        self.assertEqual(observed_labels, {"ubuntu-26.04-arm", "ubuntu-24.04-arm"})
        self.assertEqual([item["id"] for item in doc["forbidden_content"]], list(mt.FORBIDDEN_CONTENT_IDS))
        for item in doc["forbidden_content"]:
            self.assertTrue(item["blocked"])
            self.assertFalse(item["ingested"])
        divergence_ids = {gap["case_id"] for gap in doc["target"]["identity_divergences_open"]}
        self.assertIn("cli.identity.uname_sysctl.v1", divergence_ids)
        self.assertIn("swift.hello.v1", divergence_ids)

    def test_license_review_state_consistency(self):
        doc = clone_manifest()
        doc["backend"]["license"]["legal_review"] = "open"
        doc["backend"]["license"].pop("legal_review_decision", None)
        doc["manifest_digest"] = mt.compute_manifest_digest(doc)
        doc["runtime_digest"]["definition_digest"] = mt.compute_runtime_definition_digest(doc)
        doc["runtime_digest"]["value"] = doc["runtime_digest"]["definition_digest"]
        doc["manifest_digest"] = mt.compute_manifest_digest(doc)
        errors, _ = mt.validate_manifest_doc(doc, root=None)
        self.assertTrue(any("redistribution_claim must be false while legal_review is 'open'" in err for err in errors), errors)
        doc = clone_manifest()
        doc["backend"]["license"].pop("legal_review_decision", None)
        doc["manifest_digest"] = mt.compute_manifest_digest(doc)
        errors, _ = mt.validate_manifest_doc(doc, root=None)
        self.assertTrue(any("legal_review_decision" in err for err in errors), errors)
        doc = clone_manifest()
        doc["backend"]["license"]["legal_review"] = "pending"
        doc["manifest_digest"] = mt.compute_manifest_digest(doc)
        errors, _ = mt.validate_manifest_doc(doc, root=None)
        self.assertTrue(any("legal_review must be 'open'" in err for err in errors), errors)

    def test_tampered_manifest_digest_rejected(self):
        doc = clone_manifest()
        doc["backend"]["license"]["dev_trial_compliance"] = "tampered without refreshing the digest"
        errors, _ = mt.validate_manifest_doc(doc, root=None)
        self.assertTrue(any("manifest_digest mismatch" in err for err in errors), errors)
        doc = clone_manifest()
        doc["runtime"]["sdk_sysroot"]["note"] = "tampered runtime definition"
        doc["manifest_digest"] = mt.compute_manifest_digest(doc)
        errors, _ = mt.validate_manifest_doc(doc, root=None)
        self.assertTrue(any("runtime_digest.definition_digest mismatch" in err for err in errors), errors)

    def test_tampered_artifact_and_built_digests_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            built = make_built_manifest(tmp)
            errors, summary = mt.validate_manifest_doc(built, root=tmp)
            self.assertEqual(errors, [])
            self.assertEqual(len(summary["artifact_files_verified"]), 3)
            artifact_path = os.path.join(tmp, "cache", "darling-macos-side-image.tar.xz")
            with open(artifact_path, "ab") as handle:
                handle.write(b"tampered")
            errors, _ = mt.validate_manifest_doc(built, root=tmp)
            self.assertTrue(any("artifact darling-macos-side-image size mismatch" in err for err in errors), errors)
            self.assertTrue(any("artifact darling-macos-side-image sha256 mismatch" in err for err in errors), errors)
            manifest_path = write_json(tmp, "built-manifest.json", built)
            proc = run_tool(["validate", "--manifest", manifest_path, "--root", tmp])
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("sha256 mismatch", proc.stderr)
        with tempfile.TemporaryDirectory() as tmp:
            built = make_built_manifest(tmp)
            built["runtime"]["artifacts"][0]["sha256"] = "0" * 64
            refresh_digests(built)
            errors, _ = mt.validate_manifest_doc(built, root=tmp)
            self.assertTrue(any("artifact darling-macos-side-image sha256 mismatch" in err for err in errors), errors)
        with tempfile.TemporaryDirectory() as tmp:
            built = make_built_manifest(tmp)
            built["runtime_digest"]["value"] = "sha256:" + "9" * 64
            built["manifest_digest"] = mt.compute_manifest_digest(built)
            errors, _ = mt.validate_manifest_doc(built, root=tmp)
            self.assertTrue(any("runtime_digest.value mismatch" in err for err in errors), errors)

    def test_missing_required_field_rejected(self):
        for path in (("backend", "commit"), ("fallback_count",), ("runtime_digest", "definition_digest"), ("target", "oracle_identity", "sha256")):
            doc = clone_manifest()
            cursor = doc
            for key in path[:-1]:
                cursor = cursor[key]
            del cursor[path[-1]]
            doc["manifest_digest"] = mt.compute_manifest_digest(doc)
            errors, _ = mt.validate_manifest_doc(doc, root=None)
            self.assertTrue(errors, "expected errors for missing %s" % ".".join(path))
            joined = "; ".join(errors)
            self.assertIn(path[-1], joined)
        doc = clone_manifest()
        del doc["host_requirements"]["policy"]["page_size_bytes"]
        doc["manifest_digest"] = mt.compute_manifest_digest(doc)
        errors, _ = mt.validate_manifest_doc(doc, root=None)
        self.assertTrue(any("page_size_bytes" in err for err in errors), errors)
        proc = run_tool(["validate", "--manifest", "/nonexistent/manifest.json"])
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("manifest_tool: validate:", proc.stderr)

    def test_fallback_count_nonzero_rejected(self):
        for bad in (1, -1, 2, False, "0", None):
            doc = clone_manifest()
            doc["fallback_count"] = bad
            refresh_digests(doc)
            errors, _ = mt.validate_manifest_doc(doc, root=None)
            self.assertTrue(any("fallback_count" in err for err in errors), (bad, errors))
        with tempfile.TemporaryDirectory() as tmp:
            doc = clone_manifest()
            doc["fallback_count"] = 1
            refresh_digests(doc)
            path = write_json(tmp, "bad-manifest.json", doc)
            proc = run_tool(["validate", "--manifest", path])
            self.assertEqual(proc.returncode, 1)
            self.assertIn("fallback_count", proc.stderr)

    def test_pending_marker_and_forbidden_content_rules(self):
        doc = clone_manifest()
        doc["runtime"]["artifacts"][0]["status"] = "pending_build"
        refresh_digests(doc)
        errors, _ = mt.validate_manifest_doc(doc, root=None)
        self.assertTrue(any("sha256 must be null while status is pending_build" in err for err in errors), errors)
        doc = clone_manifest()
        doc["runtime_digest"]["status"] = "pending_build"
        doc["runtime_digest"]["value"] = "sha256:" + "a" * 64
        refresh_digests(doc, bind_runtime_value=False)
        errors, _ = mt.validate_manifest_doc(doc, root=None)
        self.assertTrue(any("runtime_digest.value must be null" in err for err in errors), errors)
        doc = clone_manifest()
        doc["forbidden_content"][0]["ingested"] = True
        refresh_digests(doc)
        errors, _ = mt.validate_manifest_doc(doc, root=None)
        self.assertTrue(any("forbidden content can never be declared allowed or ingested" in err for err in errors), errors)
        doc = clone_manifest()
        doc["forbidden_content"] = doc["forbidden_content"][1:]
        refresh_digests(doc)
        errors, _ = mt.validate_manifest_doc(doc, root=None)
        self.assertTrue(any("apple-firmware-ipsw" in err for err in errors), errors)
        doc = clone_manifest()
        doc["target"]["apple_sdk_sysroot"]["present"] = True
        refresh_digests(doc)
        errors, _ = mt.validate_manifest_doc(doc, root=None)
        self.assertTrue(any("Apple SDK/sysroot content is forbidden" in err for err in errors), errors)
        doc = clone_manifest()
        doc["runtime"]["trial_reference"]["artifacts"][0]["status"] = "built"
        refresh_digests(doc)
        errors, _ = mt.validate_manifest_doc(doc, root=None)
        self.assertTrue(any("trial_only_not_pinned" in err for err in errors), errors)
        doc = clone_manifest()
        doc["runtime"]["artifacts"][0]["role"] = "Apple Xcode SDK firmware bundle"
        refresh_digests(doc)
        errors, _ = mt.validate_manifest_doc(doc, root=None)
        self.assertTrue(any("forbidden content marker" in err for err in errors), errors)

    def test_pin_mismatch_with_references_rejected(self):
        doc = clone_manifest()
        doc["backend"]["commit"] = "1" * 40
        doc["runtime"]["toolchain"]["source_commit"] = "1" * 40
        for art in doc["runtime"]["artifacts"]:
            art["source_commit"] = "1" * 40
        doc["runtime"]["sdk_sysroot"]["source_commit"] = "1" * 40
        refresh_digests(doc)
        errors, _ = mt.validate_manifest_doc(doc, root=REPO_ROOT)
        self.assertTrue(any("does not match campaign/references.tsv" in err for err in errors), errors)


class FactsAndDoctorTests(unittest.TestCase):
    def test_qualified_ubuntu_2604_facts_pass_doctor(self):
        facts = qualified_2604_facts()
        manifest = load_manifest()
        report = mt.evaluate_host(facts, manifest)
        self.assertTrue(report["qualified"], [k for k, v in report["checks"].items() if not v["ok"]])
        self.assertEqual(
            set(report["checks"]),
            {"facts_schema", "host_os", "architecture", "page_size", "runner_label", "memory", "disk_free", "cpu_lse"},
        )
        for name, entry in report["checks"].items():
            self.assertTrue(entry["ok"], name)
            self.assertIn("expected", entry)
            self.assertIn("actual", entry)
            self.assertIn("reason", entry)
        self.assertTrue(report["recommendations"])
        self.assertTrue(any("DARLING_NONROOT" in item for item in report["recommendations"]))
        self.assertTrue(any("AppArmor" in item for item in report["recommendations"]))
        self.assertTrue(any("/dev/kvm" in item for item in report["recommendations"]))
        with tempfile.TemporaryDirectory() as tmp:
            path = write_json(tmp, "facts-2604.json", facts)
            proc = run_tool(["doctor", "--facts", path])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            output = json.loads(proc.stdout)
            self.assertTrue(output["qualified"])

    def test_qualified_ubuntu_2404_facts_pass_doctor(self):
        facts = qualified_2404_facts()
        report = mt.evaluate_host(facts, load_manifest())
        self.assertTrue(report["qualified"], [k for k, v in report["checks"].items() if not v["ok"]])
        with tempfile.TemporaryDirectory() as tmp:
            path = write_json(tmp, "facts-2404.json", facts)
            proc = run_tool(["doctor", "--facts", path])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue(json.loads(proc.stdout)["qualified"])

    def test_macos_16k_facts_fail_doctor(self):
        facts = macos_facts()
        report = mt.evaluate_host(facts, load_manifest())
        self.assertFalse(report["qualified"])
        self.assertFalse(report["checks"]["host_os"]["ok"])
        self.assertFalse(report["checks"]["page_size"]["ok"])
        self.assertIn("16384", report["checks"]["page_size"]["reason"])
        self.assertFalse(report["checks"]["cpu_lse"]["ok"])
        self.assertFalse(report["checks"]["runner_label"]["ok"])
        self.assertTrue(any("Darwin" in item for item in report["recommendations"]))
        with tempfile.TemporaryDirectory() as tmp:
            path = write_json(tmp, "facts-macos.json", facts)
            proc = run_tool(["doctor", "--facts", path])
            self.assertEqual(proc.returncode, 1)
            output = json.loads(proc.stdout)
            self.assertFalse(output["qualified"])

    def test_linux_16k_page_mismatch_fails_doctor(self):
        facts = qualified_2604_facts()
        facts["page_size_bytes"] = 16384
        facts["page_size_sources"] = {"sysconf_SC_PAGE_SIZE": 16384, "getconf_PAGESIZE": 16384}
        report = mt.evaluate_host(facts, load_manifest())
        self.assertFalse(report["qualified"])
        failed = sorted(name for name, entry in report["checks"].items() if not entry["ok"])
        self.assertEqual(failed, ["page_size"])
        self.assertIn("16384", report["checks"]["page_size"]["reason"])

    def test_unknown_and_malformed_facts_fail_closed(self):
        manifest = load_manifest()
        for facts in ({}, {"schema": "unknown"}, {"schema": mt.SCHEMA_FACTS}):
            report = mt.evaluate_host(facts, manifest)
            self.assertFalse(report["qualified"], facts)
        partial = qualified_2604_facts()
        partial["page_size_bytes"] = None
        partial["memory"] = {"total_bytes": None}
        partial["disk"] = {}
        partial["cpu"] = {"available": False, "lse_flag": None, "features": [], "flags": []}
        partial["runner"] = {}
        report = mt.evaluate_host(partial, manifest)
        self.assertFalse(report["qualified"])
        for name in ("page_size", "memory", "disk_free", "cpu_lse", "runner_label"):
            self.assertFalse(report["checks"][name]["ok"], name)
        x64 = qualified_2604_facts()
        x64["uname"]["machine"] = "x86_64"
        x64["arch"] = {"raw": "x86_64", "normalized": "x86_64"}
        report = mt.evaluate_host(x64, manifest)
        self.assertFalse(report["qualified"])
        self.assertFalse(report["checks"]["architecture"]["ok"])
        wrong_label = qualified_2604_facts()
        wrong_label["runner"]["qualified_label_candidate"] = "ubuntu-latest"
        report = mt.evaluate_host(wrong_label, manifest)
        self.assertFalse(report["qualified"])
        self.assertFalse(report["checks"]["runner_label"]["ok"])
        low_mem = qualified_2604_facts()
        low_mem["memory"]["total_bytes"] = 8000000000
        report = mt.evaluate_host(low_mem, manifest)
        self.assertFalse(report["qualified"])
        self.assertFalse(report["checks"]["memory"]["ok"])
        low_disk = qualified_2604_facts()
        for entry in low_disk["disk"].values():
            entry["free_bytes"] = 1000000000
        report = mt.evaluate_host(low_disk, manifest)
        self.assertFalse(report["qualified"])
        self.assertFalse(report["checks"]["disk_free"]["ok"])

    def test_facts_collector_live_schema_and_runner_env_secrets(self):
        facts = mt.collect_facts()
        self.assertEqual(facts["schema"], mt.SCHEMA_FACTS)
        self.assertIn("system", facts["uname"])
        self.assertIsInstance(facts["page_size_bytes"], int)
        self.assertGreater(facts["page_size_bytes"], 0)
        fake_env = {
            "RUNNER_OS": "Linux",
            "RUNNER_ARCH": "ARM64",
            "RUNNER_SECRET_TOKEN": "runner-secret-value",
            "RUNNER_ENVIRONMENT": "github-hosted",
            "ImageOS": "ubuntu26-arm64",
            "ImageVersion": "20261213.214.1",
            "GITHUB_TOKEN": "github-secret-value",
            "GITHUB_SHA": "deadbeef",
            "PATH": os.environ.get("PATH", ""),
        }
        facts = mt.collect_facts(env=fake_env)
        dumped = json.dumps(facts, sort_keys=True)
        self.assertNotIn("runner-secret-value", dumped)
        self.assertNotIn("github-secret-value", dumped)
        self.assertNotIn("deadbeef", dumped)
        self.assertEqual(facts["runner"]["runner_os"], "Linux")
        self.assertEqual(facts["runner"]["image_os"], "ubuntu26-arm64")
        self.assertEqual(facts["runner"]["qualified_label_candidate"], "ubuntu-26.04-arm")
        self.assertIn("GITHUB_TOKEN", facts["runner"]["env"]["GITHUB_NAMES"])
        self.assertNotIn("RUNNER_SECRET_TOKEN", facts["runner"]["env"]["RUNNER"])

    def test_facts_cli_on_current_host_never_leaks_secrets(self):
        env = dict(os.environ)
        env["GITHUB_TOKEN"] = "cli-secret-token-value"
        env["RUNNER_SECRET_TOKEN"] = "cli-runner-secret-value"
        real_run = subprocess.run

        def tracking_run(cmd, *args, **kwargs):
            self.assertIsInstance(cmd, list)
            self.assertTrue(all(isinstance(item, str) for item in cmd))
            self.assertNotEqual(kwargs.get("shell"), True)
            base = os.path.basename(cmd[0])
            self.assertNotIn(base, ("curl", "wget", "ssh", "nc", "ncat", "scp", "rsync", "sftp", "telnet"))
            return real_run(cmd, *args, **kwargs)

        with tempfile.TemporaryDirectory() as tmp:
            out_path = os.path.join(tmp, "facts.json")
            with mock.patch.object(mt.subprocess, "run", side_effect=tracking_run):
                proc = run_tool(["facts", "--out", out_path], env=env)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertNotIn("cli-secret-token-value", proc.stdout)
            self.assertNotIn("cli-runner-secret-value", proc.stdout)
            with open(out_path, "r", encoding="utf-8") as handle:
                text = handle.read()
            self.assertNotIn("cli-secret-token-value", text)
            self.assertNotIn("cli-runner-secret-value", text)
            facts = json.loads(text)
            self.assertEqual(facts["schema"], mt.SCHEMA_FACTS)
            proc = run_tool(["doctor", "--facts", out_path])
            self.assertIn(proc.returncode, (0, 1))
            self.assertTrue(proc.stdout.strip().startswith("{"))
            self.assertIn("qualified", json.loads(proc.stdout))


class CapabilitiesTests(unittest.TestCase):
    def test_capabilities_unqualified_host_marks_profiles_honestly(self):
        facts = macos_facts()
        report = mt.build_capabilities(facts, load_manifest())
        self.assertEqual(report["schema"], mt.SCHEMA_CAPABILITIES)
        self.assertFalse(report["host"]["qualified"])
        self.assertEqual(set(report["profiles"]), set(mt.PROFILE_NAMES))
        for name, profile in report["profiles"].items():
            self.assertEqual(profile["status"], "unqualified_host", name)
            self.assertFalse(profile["supported"])
            self.assertIn("host_qualification", profile["blocked_by"])
        with tempfile.TemporaryDirectory() as tmp:
            path = write_json(tmp, "facts-macos.json", facts)
            proc = run_tool(["capabilities", "--facts", path])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            output = json.loads(proc.stdout)
            self.assertFalse(output["host"]["qualified"])
            self.assertIn("arm64", proc.stdout.lower())
            self.assertIn("page", proc.stdout.lower())

    def test_capabilities_qualified_host_still_unproven(self):
        facts = qualified_2604_facts()
        report = mt.build_capabilities(facts, load_manifest())
        self.assertTrue(report["host"]["qualified"])
        self.assertEqual(report["runtime"]["pending_fields"], ["runtime.execution_modes.selected"])
        self.assertEqual(report["runtime"]["profile_qualification_evidence"], "none_recorded")
        for name, profile in report["profiles"].items():
            self.assertEqual(profile["status"], "unproven", name)
            self.assertFalse(profile["supported"])
            self.assertEqual(profile["blocked_by"], ["launcher_and_profile_qualification_evidence"])
            self.assertTrue(profile["reason"])
        self.assertNotIn('"supported": true', json.dumps(report, sort_keys=True))
        with tempfile.TemporaryDirectory() as tmp:
            path = write_json(tmp, "facts-2604.json", facts)
            proc = run_tool(["capabilities", "--facts", path])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            output = json.loads(proc.stdout)
            self.assertTrue(output["host"]["qualified"])
            self.assertFalse(output["profiles"]["cli"]["supported"])

    def test_capabilities_unknown_facts_unqualified(self):
        report = mt.build_capabilities({}, load_manifest())
        self.assertFalse(report["host"]["qualified"])
        for profile in report["profiles"].values():
            self.assertEqual(profile["status"], "unqualified_host")
            self.assertFalse(profile["supported"])


class ReceiptTests(unittest.TestCase):
    def make_receipt(self):
        return mt.build_receipt(load_manifest(), ACTION_SHA, qualified_2604_facts())

    def test_receipt_required_fields_and_validation(self):
        receipt = self.make_receipt()
        self.assertEqual(receipt["schema"], "action-macos-27.receipt.v1")
        for key in mt.HOST_RECEIPT_FIELDS_V1_KEYS:
            self.assertIn(key, receipt)
        self.assertEqual(receipt["action_sha"], ACTION_SHA)
        self.assertEqual(receipt["backend_sha"], PINNED_DARLING)
        self.assertEqual(receipt["runtime_digest"], load_manifest()["runtime_digest"]["value"])
        self.assertEqual(receipt["runtime_digest_status"], "built")
        self.assertEqual(receipt["receipt_status"], "built_runtime")
        self.assertEqual(receipt["fallback_count"], 0)
        self.assertEqual(receipt["target"]["oracle_epoch"], "darwin27.3.1-26C91")
        self.assertEqual(receipt["host_facts"]["schema"], mt.SCHEMA_FACTS)
        self.assertTrue(receipt["host_qualified"])
        self.assertFalse(receipt["sdk_sysroot_identity"]["apple_sdk"])
        self.assertEqual(receipt["sdk_sysroot_identity"]["status"], "built")
        self.assertEqual(receipt["toolchain_digests"]["status"], "built")
        self.assertTrue(receipt["toolchain_digests"]["digest"].startswith("sha256:"))
        self.assertEqual([a["name"] for a in receipt["artifact_hashes"]], [a["name"] for a in load_manifest()["runtime"]["artifacts"]])
        for art in receipt["artifact_hashes"]:
            self.assertEqual(art["status"], "built")
            self.assertEqual(len(art["sha256"]), 64)
            self.assertIsInstance(art["size_bytes"], int)
        self.assertEqual(receipt["test_ids_results"], {"status": "pending", "results": []})
        self.assertIsNone(receipt["timings"])
        self.assertEqual(receipt["receipt_digest"], mt.compute_receipt_digest(receipt))
        self.assertEqual(mt.validate_receipt_doc(receipt, manifest=load_manifest()), [])
        self.assertEqual(mt.validate_receipt_doc(receipt), [])
        self.assertEqual(receipt, self.make_receipt())

    def test_receipt_cli_roundtrip(self):
        facts = qualified_2604_facts()
        with tempfile.TemporaryDirectory() as tmp:
            facts_path = write_json(tmp, "facts.json", facts)
            out_path = os.path.join(tmp, "receipt.json")
            proc = run_tool(["receipt", "--manifest", MANIFEST_PATH, "--action-sha", ACTION_SHA, "--facts", facts_path, "--out", out_path])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            receipt = json.loads(proc.stdout)
            with open(out_path, "r", encoding="utf-8") as handle:
                self.assertEqual(json.load(handle), receipt)
            for key in mt.HOST_RECEIPT_FIELDS_V1_KEYS:
                self.assertIn(key, receipt)
            self.assertEqual(receipt["fallback_count"], 0)
            proc = run_tool(["validate-receipt", "--receipt", out_path, "--manifest", MANIFEST_PATH])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            output = json.loads(proc.stdout)
            self.assertTrue(output["ok"])
            self.assertTrue(output["manifest_checked"])
            self.assertEqual(output["fallback_count"], 0)
            proc = run_tool(["validate-receipt", "--receipt", out_path])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            proc = run_tool(["receipt", "--manifest", MANIFEST_PATH, "--action-sha", "not-a-sha", "--facts", facts_path])
            self.assertEqual(proc.returncode, 2)

    def test_receipt_missing_required_keys_rejected(self):
        base = self.make_receipt()
        for key in mt.HOST_RECEIPT_FIELDS_V1_KEYS:
            broken = copy.deepcopy(base)
            del broken[key]
            refresh_receipt_digest(broken)
            errors = mt.validate_receipt_doc(broken, manifest=load_manifest())
            self.assertTrue(any(("missing required receipt key %s" % key) in err for err in errors), (key, errors))
            with tempfile.TemporaryDirectory() as tmp:
                path = write_json(tmp, "bad-receipt.json", broken)
                proc = run_tool(["validate-receipt", "--receipt", path, "--manifest", MANIFEST_PATH])
                self.assertEqual(proc.returncode, 1)
                self.assertIn(key, proc.stderr)
        for key in ("host_facts", "sdk_sysroot_identity", "toolchain_digests", "artifact_hashes", "test_ids_results", "timings", "receipt_digest"):
            broken = copy.deepcopy(base)
            del broken[key]
            errors = mt.validate_receipt_doc(broken)
            self.assertTrue(any(("missing required receipt key %s" % key) in err for err in errors), (key, errors))

    def test_receipt_fallback_mismatch_rejected(self):
        base = self.make_receipt()
        for bad in (1, 2, False, "0", None):
            broken = copy.deepcopy(base)
            broken["fallback_count"] = bad
            refresh_receipt_digest(broken)
            errors = mt.validate_receipt_doc(broken, manifest=load_manifest())
            self.assertTrue(any("fallback_count" in err for err in errors), (bad, errors))
        broken = copy.deepcopy(base)
        broken["fallback_count"] = 1
        errors = mt.validate_receipt_doc(broken)
        self.assertTrue(any("fallback_count" in err for err in errors), errors)
        self.assertTrue(any("receipt_digest mismatch" in err for err in errors), errors)
        manifest = load_manifest()
        manifest_fb = copy.deepcopy(manifest)
        manifest_fb["fallback_count"] = 1
        refresh_digests(manifest_fb)
        broken = copy.deepcopy(base)
        broken["fallback_count"] = 1
        refresh_receipt_digest(broken)
        errors = mt.validate_receipt_doc(broken, manifest=manifest_fb)
        self.assertTrue(any("fallback_count must be 0" in err for err in errors), errors)

    def test_receipt_forged_or_mismatched_digests_rejected(self):
        base = self.make_receipt()
        manifest = load_manifest()
        tampered = copy.deepcopy(base)
        tampered["backend_sha"] = "7" * 40
        refresh_receipt_digest(tampered)
        errors = mt.validate_receipt_doc(tampered, manifest=manifest)
        self.assertTrue(any("backend_sha mismatch" in err for err in errors), errors)
        tampered = copy.deepcopy(base)
        tampered["backend_sha"] = "7" * 40
        errors = mt.validate_receipt_doc(tampered, manifest=manifest)
        self.assertTrue(any("receipt_digest mismatch" in err for err in errors), errors)
        tampered = copy.deepcopy(base)
        tampered["runtime_definition_digest"] = "sha256:" + "8" * 64
        refresh_receipt_digest(tampered)
        errors = mt.validate_receipt_doc(tampered, manifest=manifest)
        self.assertTrue(any("runtime_definition_digest mismatch" in err for err in errors), errors)
        tampered = copy.deepcopy(base)
        tampered["manifest_digest"] = "sha256:" + "6" * 64
        refresh_receipt_digest(tampered)
        errors = mt.validate_receipt_doc(tampered, manifest=manifest)
        self.assertTrue(any("manifest_digest mismatch" in err for err in errors), errors)
        tampered = copy.deepcopy(base)
        tampered["artifact_hashes"][0] = {
            "name": "darling-macos-side-image",
            "size_bytes": 1,
            "sha256": "b" * 64,
            "status": "built",
            "retrieval": {"status": "immutable", "immutable": True, "coordinate": "file-cache://forged"},
        }
        refresh_receipt_digest(tampered)
        errors = mt.validate_receipt_doc(tampered, manifest=manifest)
        self.assertTrue(any("artifact_hashes mismatch" in err for err in errors), errors)
        tampered = copy.deepcopy(base)
        tampered["runtime_digest"] = "sha256:" + "5" * 64
        refresh_receipt_digest(tampered)
        errors = mt.validate_receipt_doc(tampered, manifest=manifest)
        self.assertTrue(any("runtime_digest mismatch" in err for err in errors), errors)
        tampered = copy.deepcopy(base)
        tampered["runtime_digest_status"] = "pending_build"
        tampered["receipt_status"] = "pending_runtime_build"
        refresh_receipt_digest(tampered)
        errors = mt.validate_receipt_doc(tampered, manifest=manifest)
        self.assertTrue(any("runtime_digest_status mismatch" in err for err in errors), errors)
        tampered = copy.deepcopy(base)
        tampered["host_facts"] = macos_facts()
        refresh_receipt_digest(tampered)
        errors = mt.validate_receipt_doc(tampered, manifest=manifest)
        self.assertTrue(any("host_facts are not qualified" in err for err in errors), errors)
        tampered = copy.deepcopy(base)
        tampered["host_qualified"] = False
        refresh_receipt_digest(tampered)
        errors = mt.validate_receipt_doc(tampered)
        self.assertTrue(any("host_qualified must be true" in err for err in errors), errors)
        with tempfile.TemporaryDirectory() as tmp:
            tampered = copy.deepcopy(base)
            tampered["backend_sha"] = "7" * 40
            refresh_receipt_digest(tampered)
            path = write_json(tmp, "forged.json", tampered)
            proc = run_tool(["validate-receipt", "--receipt", path, "--manifest", MANIFEST_PATH])
            self.assertEqual(proc.returncode, 1)
            self.assertIn("backend_sha mismatch", proc.stderr)

    def test_receipt_refused_on_unqualified_host(self):
        facts = macos_facts()
        with self.assertRaises(mt.ToolError) as ctx:
            mt.build_receipt(load_manifest(), ACTION_SHA, facts)
        self.assertIn("not qualified", str(ctx.exception))
        with tempfile.TemporaryDirectory() as tmp:
            facts_path = write_json(tmp, "facts.json", facts)
            out_path = os.path.join(tmp, "receipt.json")
            proc = run_tool(["receipt", "--manifest", MANIFEST_PATH, "--action-sha", ACTION_SHA, "--facts", facts_path, "--out", out_path])
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(proc.stdout, "")
            self.assertIn("not qualified", proc.stderr)
            self.assertFalse(os.path.exists(out_path))

    def test_built_runtime_receipt_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            built = make_built_manifest(tmp)
            manifest_path = write_json(tmp, "built-manifest.json", built)
            facts_path = write_json(tmp, "facts.json", qualified_2604_facts())
            out_path = os.path.join(tmp, "receipt.json")
            proc = run_tool(["receipt", "--manifest", manifest_path, "--action-sha", ACTION_SHA, "--facts", facts_path, "--out", out_path])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            receipt = json.loads(proc.stdout)
            self.assertEqual(receipt["runtime_digest"], built["runtime_digest"]["value"])
            self.assertEqual(receipt["runtime_digest_status"], "built")
            self.assertEqual(receipt["receipt_status"], "built_runtime")
            self.assertEqual(receipt["sdk_sysroot_identity"]["status"], "built")
            for art in receipt["artifact_hashes"]:
                self.assertEqual(art["status"], "built")
                self.assertRegex(art["sha256"], mt.HEX64)
            self.assertEqual(mt.validate_receipt_doc(receipt, manifest=built), [])
            proc = run_tool(["validate-receipt", "--receipt", out_path, "--manifest", manifest_path])
            self.assertEqual(proc.returncode, 0, proc.stderr)


class OfflineAndStdlibTests(unittest.TestCase):
    def test_only_stdlib_imports_and_no_network_calls_in_source(self):
        with open(TOOL_PATH, "r", encoding="utf-8") as handle:
            source = handle.read()
        tree = ast.parse(source)
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    imported.add(node.module.split(".")[0])
        self.assertEqual(imported, {"argparse", "hashlib", "json", "os", "re", "shutil", "subprocess", "sys"})
        forbidden_modules = {
            "socket",
            "urllib",
            "urllib2",
            "urllib3",
            "requests",
            "http",
            "httplib",
            "ftplib",
            "smtplib",
            "telnetlib",
            "ssl",
            "xmlrpc",
            "asyncio",
            "aiohttp",
            "websocket",
            "paramiko",
        }
        self.assertEqual(imported & forbidden_modules, set())
        for token in ("urllib", "requests", "socket", "http.client", "https://", "http://", "shell=True"):
            self.assertNotIn(token, source)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "run":
                for keyword in node.keywords:
                    self.assertFalse(keyword.arg == "shell" and isinstance(keyword.value, ast.Constant) and keyword.value.value is True)

    def test_facts_collector_invokes_only_local_non_network_commands(self):
        real_run = subprocess.run
        seen = []

        def tracking_run(cmd, *args, **kwargs):
            self.assertIsInstance(cmd, list)
            self.assertTrue(all(isinstance(item, str) for item in cmd))
            self.assertNotEqual(kwargs.get("shell"), True)
            base = os.path.basename(cmd[0])
            self.assertNotIn(base, ("curl", "wget", "ssh", "nc", "ncat", "scp", "rsync", "sftp", "telnet"))
            seen.append(list(cmd))
            return real_run(cmd, *args, **kwargs)

        with mock.patch.object(mt.subprocess, "run", side_effect=tracking_run):
            facts = mt.collect_facts()
        self.assertTrue(seen)
        self.assertEqual(facts["schema"], mt.SCHEMA_FACTS)


if __name__ == "__main__":
    unittest.main()
