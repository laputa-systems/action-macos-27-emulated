"""Frozen case table for the XSH upstream Darwin suite (F4-01).

Every case replays an upstream selector at the pinned source commit unchanged;
the per-case manifests under qualification/xsh/manifests/ freeze the exact
test IDs each selector selects. This module is data only and is imported by
collect_manifests.py and run_suite.py.
"""

PIN = {
    "repo": "laputa-systems/xsh",
    "commit": "cbfcff1791a41ceecc43db100081303af6355549",
    "archive": "campaign/cases/fixtures/buildxsh/xsh-src.tar.gz",
    "archive_sha256": "48f548139f1f8f88fa2d644e48a629afeecabb4680f77608eb8e6251891cc7b2",
}

TOOLCHAIN = "nightly-2026-11-09"
TARGET = "aarch64-apple-darwin"
CARGO_TEST = ["cargo", "test", "--locked", "--profile", "verification", "--target", TARGET]

# dev/test_workflows.xsh `rust_plan` appends these libtest filters to every
# `-p xsh --test <target>` unit (the `integration` binary holds both modules).
XSH_TARGET_SKIPS = ["--skip", "split::", "--skip", "runtime::coverage::"]

# dev/test_workflows.xsh `xsh_test_targets` on Darwin: fs_transfer is linux-only
# in the upstream CI plan and linux_priv is run only by the privileged Linux
# plan. Both targets exist in Cargo.toml and are still frozen as their own
# cases here; their Darwin manifests show what they select.
RUST_CASES = [
    {
        "case_id": "xsh.suite.rust.integration.v1",
        "short": "rust-integration",
        "package": "xsh",
        "targets": [("test", "integration")],
        "binary_args": {"integration": XSH_TARGET_SKIPS},
        "timeout_sec": 3600,
    },
    {
        "case_id": "xsh.suite.rust.ambient_fs_policy.v1",
        "short": "rust-afp",
        "package": "xsh",
        "targets": [("test", "ambient_fs_policy")],
        "binary_args": {"ambient_fs_policy": XSH_TARGET_SKIPS},
        "timeout_sec": 1200,
    },
    {
        "case_id": "xsh.suite.rust.symbol_plateau.v1",
        "short": "rust-sym",
        "package": "xsh",
        "targets": [("test", "symbol_plateau")],
        "binary_args": {"symbol_plateau": XSH_TARGET_SKIPS},
        "timeout_sec": 600,
    },
    {
        "case_id": "xsh.suite.rust.core_compat_boundaries.v1",
        "short": "rust-ccb",
        "package": "xsh",
        "targets": [("test", "core_compat_boundaries")],
        "binary_args": {"core_compat_boundaries": XSH_TARGET_SKIPS},
        "timeout_sec": 1800,
    },
    {
        "case_id": "xsh.suite.rust.core_compat_extra.v1",
        "short": "rust-cce",
        "package": "xsh",
        "targets": [("test", "core_compat_extra")],
        "binary_args": {"core_compat_extra": XSH_TARGET_SKIPS},
        "timeout_sec": 1800,
    },
    {
        "case_id": "xsh.suite.rust.xshi_cli.v1",
        "short": "rust-xcli",
        "package": "xsh",
        "targets": [("test", "xshi_cli")],
        "binary_args": {"xshi_cli": []},
        "timeout_sec": 1800,
    },
    {
        "case_id": "xsh.suite.rust.xshi_parity.v1",
        "short": "rust-xpar",
        "package": "xsh",
        "targets": [("test", "xshi_parity")],
        "binary_args": {"xshi_parity": ["--test-threads=4"]},
        "timeout_sec": 1800,
    },
    {
        "case_id": "xsh.suite.rust.fs_transfer.v1",
        "short": "rust-fst",
        "package": "xsh",
        "targets": [("test", "fs_transfer")],
        "binary_args": {"fs_transfer": []},
        "timeout_sec": 1800,
    },
    {
        "case_id": "xsh.suite.rust.linux_priv.v1",
        "short": "rust-lpr",
        "package": "xsh",
        "targets": [("test", "linux_priv")],
        "binary_args": {"linux_priv": []},
        "timeout_sec": 600,
    },
]

# dev/test_workflows.xsh `ssh_offline_harnesses`: the oxish-client harnesses
# that need no server and no OpenSSH binary. The others (agent, connect, exec,
# known_hosts, stream) need the Docker OpenSSH fixture or ssh-keygen and are
# not part of the upstream offline run.
OXISH_OFFLINE_HARNESSES = [
    "fifo", "hash_wipe", "policy", "protocol", "hostile", "authentication",
    "descriptors", "review_probes", "wipe", "private_key_wipe",
]
OXISH_EXCLUDED_HARNESSES = ["agent", "connect", "exec", "known_hosts", "stream"]

# dev/test_workflows.xsh `xsht_integration_exclusions` and
# `sibling_syntax_exclusions`: filters upstream skips in the xsht integration
# test binary.
XSHT_INTEGRATION_SKIPS = [
    "--skip", "syntax::formatter_is_idempotent_on_laputa_corpus",
    "--skip", "lint_format_invariance::formatting_preserves_lints_on_laputa_corpus",
    "--skip", "lint_performance::repository_lint_is_clean_within_wall_budget",
]

CRATE_CASES = [
    {
        "case_id": "xsh.suite.crate.xsh.v1",
        "short": "crate-xsh",
        "package": "xsh",
        "targets": [("lib", None)],
        "binary_args": {},
        "timeout_sec": 3600,
    },
    {
        "case_id": "xsh.suite.crate.xsh-allocator.v1",
        "short": "crate-alloc",
        "package": "xsh-allocator",
        "targets": [("lib", None), ("test", "allocator"), ("test", "first_allocation"), ("test", "fork"), ("test", "global")],
        "binary_args": {},
        "timeout_sec": 1200,
    },
    {
        "case_id": "xsh.suite.crate.xsh-archive.v1",
        "short": "crate-arch",
        "package": "xsh-archive",
        "targets": [
            ("lib", None), ("test", "create"), ("test", "extract"), ("test", "files"),
            ("test", "interop"), ("test", "interrupted"), ("test", "publication"),
            ("test", "reading"), ("test", "rooted"), ("test", "staging"),
        ],
        "binary_args": {},
        "timeout_sec": 1800,
    },
    {
        "case_id": "xsh.suite.crate.xsh-fs.v1",
        "short": "crate-fs",
        "package": "xsh-fs",
        "targets": [
            ("lib", None), ("test", "discover"), ("test", "indexed_scan"),
            ("test", "newest"), ("test", "planned"), ("test", "remove"), ("test", "stale"),
        ],
        "binary_args": {},
        "timeout_sec": 1800,
    },
    {
        "case_id": "xsh.suite.crate.xsh-fuzz.v1",
        "short": "crate-fuzz",
        "package": "xsh-fuzz",
        "targets": [("lib", None), ("test", "soundness"), ("test", "effect_oracle")],
        "binary_args": {},
        "timeout_sec": 1800,
    },
    {
        "case_id": "xsh.suite.crate.xsh-net.v1",
        "short": "crate-net",
        "package": "xsh-net",
        "targets": [("lib", None), ("test", "explicit_dns")],
        "binary_args": {},
        "timeout_sec": 1200,
    },
    {
        "case_id": "xsh.suite.crate.graviola-cpu.v1",
        "short": "crate-cpu",
        "package": "graviola-cpu",
        "targets": [("lib", None)],
        "binary_args": {},
        "timeout_sec": 600,
    },
    {
        "case_id": "xsh.suite.crate.xsh-registry.v1",
        "short": "crate-reg",
        "package": "xsh-registry",
        "targets": [("lib", None), ("test", "api_reference"), ("test", "standard_module_contracts")],
        "binary_args": {},
        "timeout_sec": 1800,
    },
    {
        "case_id": "xsh.suite.crate.oxish-client.v1",
        "short": "crate-ssh",
        "package": "oxish-client",
        "targets": [("lib", None)] + [("test", name) for name in OXISH_OFFLINE_HARNESSES],
        "binary_args": {},
        "timeout_sec": 1800,
        "excluded_harnesses": OXISH_EXCLUDED_HARNESSES,
    },
    {
        "case_id": "xsh.suite.crate.xsh-root.v1",
        "short": "crate-root",
        "package": "xsh-root",
        "targets": [("lib", None), ("test", "journal"), ("test", "mutation"), ("test", "security"), ("test", "thread_limit")],
        "binary_args": {},
        "timeout_sec": 1200,
    },
    {
        "case_id": "xsh.suite.crate.xshi.v1",
        "short": "crate-xshi",
        "package": "xshi",
        "targets": [("lib", None), ("test", "stdlib_preparation")],
        "binary_args": {},
        "timeout_sec": 1800,
    },
    {
        "case_id": "xsh.suite.crate.xsht.v1",
        "short": "crate-xsht",
        "package": "xsht",
        "targets": [("lib", None), ("bin", "xsht"), ("test", "integration"), ("test", "profile_parity")],
        "binary_args": {"integration": XSHT_INTEGRATION_SKIPS},
        "timeout_sec": 3600,
    },
]

# tests/xsh is grouped by its upstream directory layout: top-level scripts,
# spec/ and stdlib/.
SCRIPT_CASES = [
    {"case_id": "xsh.suite.scripts.top.v1",
        "short": "scripts-top", "group": "top", "glob": "tests/xsh/*.xsh", "timeout_sec": 3600},
    {"case_id": "xsh.suite.scripts.spec.v1",
        "short": "scripts-spec", "group": "spec", "glob": "tests/xsh/spec/*.xsh", "timeout_sec": 600},
    {"case_id": "xsh.suite.scripts.stdlib.v1",
        "short": "scripts-stdlib", "group": "stdlib", "glob": "tests/xsh/stdlib/*.xsh", "timeout_sec": 3600},
]

ALL_CASES = RUST_CASES + CRATE_CASES + SCRIPT_CASES


def by_id():
    return {case["case_id"]: case for case in ALL_CASES}


def cargo_selector(package, target_kind, target_name):
    sel = ["-p", package]
    if target_kind == "lib":
        sel.append("--lib")
    elif target_kind == "bin":
        sel += ["--bin", target_name]
    elif target_kind == "test":
        sel += ["--test", target_name]
    else:
        raise ValueError(target_kind)
    return sel


def test_binary_key(target_kind, target_name, package):
    if target_kind == "lib":
        return package
    return target_name
