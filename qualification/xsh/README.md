# qualification/xsh — XSH upstream Darwin suite (F4-01)

Status: F4-01 deliverables, re-pinned 2027-01-02 (XSH-781/XSH-782 revision advance) to
`laputa-systems/xsh@c7b6006068c183d49c1b57be0e878270c2543d17` (the first `origin/master`
commit containing both the XSH-781 fix `a600c573c` and the XSH-782 fix `9b84e4034`; see
`campaign/preflight/xsh-revision-df05e890-to-c7b60060.md`).
Freezes the XSH upstream Darwin suite at that revision as 24 ledger cases
(`xsh.suite.rust.*`, `xsh.suite.crate.*`, `xsh.suite.scripts.*`), with complete
per-test-ID manifests, the case table, the manifest collector, the host/guest
suite runner and the oracle/candidate wrapper scripts. It is rationale and
record; the coordinator owns `campaign/cases/*.tsv`, oracle receipts, baseline
and evaluator integration. Dev-container evidence is in `dev-evidence.md`; the
existing prebuilt-XSH bring-up notes for the `cli.xsh.*` cases remain in
`dev-evidence.md` below the F4-01 section.

## Source and candidate

- Source archive: `campaign/cases/fixtures/buildxsh/xsh-src.tar.gz`
  (24,142,661 bytes, sha256 `43a97c37c7e0c49b2642a789bdf7c8f6d4c87e14df5ad869688a38279cc40fca`,
  `git archive --format=tar c7b6006068c183d49c1b57be0e878270c2543d17 | gzip -n`), extracted
  unchanged at `c7b600606`. No source or test is edited. The previous freezes `df05e890`
  (23,730,669 B sha256 `8786d24b…`) and `cbfcff17` (23,344,760 B sha256 `48f54813…`) are
  preserved in the oracle archives under `campaign/cases/oracle/archive/df05e890/` and
  `campaign/cases/oracle/archive/cbfcff17/`.
- Toolchain: the source's `rust-toolchain.toml` channel `nightly-2026-11-09`,
  target `aarch64-apple-darwin`, Cargo profile `verification` (upstream's test
  profile: inherits `release`, `opt-level = 2`, `lto = false`, `codegen-units = 64`).
- Candidate build: Linux arm64 host, `toolchain/zigcc` as linker/CC
  (`qualification/xsh/scripts/build_host.sh`), the same recipe as F3's
  `toolchain/xsh-cross-build.sh` but for the profile and test binaries.
- Environment for every run (upstream `dev/codegen.xsh` `test_environment()`):
  `XSH_CODEGEN=llvm`, `XSH_DEV_LINKER=system`.

## Upstream selectors at the pin

`dev/test_workflows.xsh` defines the Darwin test contract. `macos_ci` runs
`full(ctx, profile)`: `rust_plan` (process/library Rust units) followed by
`native(ctx, profile, [])`, which runs the `.xsh` corpus with
`xsht test [FILTER...]` (the `xsht` product binary; `--list-json`, `--exact-id`,
`--exact-ids-file`, `--events-jsonl` are its selection/event options).

Rust test targets (`xsh_test_targets` on Darwin: `integration`,
`ambient_fs_policy`, `symbol_plateau`, `core_compat_boundaries`,
`core_compat_extra`; `xshi_cli`, `xshi_parity`, `linux_priv` and `fs_transfer`
are separate `-p xsh --test` units in `rust_plan`; `fs_transfer` is added to
`xsh_test_targets` only on Linux, and `linux_priv` runs only in the privileged
Linux plan). `-p xsh --test` units get `--skip split:: --skip runtime::coverage::`
on the test binary; `xshi_parity` gets `--test-threads=4`; the `xsht`
integration binary gets the upstream `sibling_syntax_exclusions` and
`xsht_integration_exclusions` skips. Library crates run `--lib` plus the
harnesses under `crates/<member>/tests/` listed in `library_crates` and
`ssh_offline_harnesses`.

`.xsh` script suites: `xsht test --list-json <files>` lists the test IDs
(`<path>::<test_name>`); the runner executes them with `xsht test
--events-jsonl FILE <files>` (one terminal outcome per selected ID: `passed`,
`failed`, `skipped`, `timed_out`, `cancelled`, `not_executed`).

## Cases

One ledger case per upstream Rust test binary target (`xsh.suite.rust.*`), per
workspace crate (`xsh.suite.crate.*`) and per `tests/xsh` directory group
(`xsh.suite.scripts.*`). The exact table is `scripts/cases.py`; the frozen
manifests are `manifests/<case_id>.json` with `manifests/index.tsv`:

| case id | upstream unit | IDs |
|---|---|---|
| `xsh.suite.rust.integration.v1` | `cargo test -p xsh --test integration -- --skip split:: --skip runtime::coverage::` | 366 |
| `xsh.suite.rust.ambient_fs_policy.v1` | `--test ambient_fs_policy` (+ skips) | 2 |
| `xsh.suite.rust.symbol_plateau.v1` | `--test symbol_plateau` (+ skips) | 1 |
| `xsh.suite.rust.core_compat_boundaries.v1` | `--test core_compat_boundaries` (+ skips) | 14 |
| `xsh.suite.rust.core_compat_extra.v1` | `--test core_compat_extra` (+ skips) | 44 (2 skipped by `split::`) |
| `xsh.suite.rust.xshi_cli.v1` | `--test xshi_cli` | 17 |
| `xsh.suite.rust.xshi_parity.v1` | `--test xshi_parity -- --test-threads=4` | 377 |
| `xsh.suite.rust.fs_transfer.v1` | `--test fs_transfer` | 85 |
| `xsh.suite.rust.linux_priv.v1` | `--test linux_priv` (`#![cfg(target_os = "linux")]`; empty on Darwin) | 0 |
| `xsh.suite.crate.xsh.v1` | `-p xsh --lib` | 3858 |
| `xsh.suite.crate.xsh-allocator.v1` | `-p xsh-allocator --lib --tests` (allocator, first_allocation, fork, global) | 46 |
| `xsh.suite.crate.xsh-archive.v1` | `-p xsh-archive --lib --tests` (9 harnesses) | 118 |
| `xsh.suite.crate.xsh-fs.v1` | `-p xsh-fs --lib --tests` (6) | 61 |
| `xsh.suite.crate.xsh-fuzz.v1` | `-p xsh-fuzz --lib --tests` (soundness, effect_oracle) | 37 |
| `xsh.suite.crate.xsh-net.v1` | `-p xsh-net --lib --tests` (explicit_dns) | 78 |
| `xsh.suite.crate.graviola-cpu.v1` | `-p graviola-cpu --lib` | 2 |
| `xsh.suite.crate.xsh-registry.v1` | `-p xsh-registry --lib --tests` (api_reference, standard_module_contracts) | 29 |
| `xsh.suite.crate.oxish-client.v1` | `-p oxish-client --lib` + the 10 `ssh_offline_harnesses` tests | 129 |
| `xsh.suite.crate.xsh-root.v1` | `-p xsh-root --lib --tests` (journal, mutation, security, thread_limit) | 31 |
| `xsh.suite.crate.xshi.v1` | `-p xshi --lib --tests` (stdlib_preparation) | 360 |
| `xsh.suite.crate.xsht.v1` | `-p xsht --lib --test integration` (+ upstream skips) | 663 |
| `xsh.suite.scripts.top.v1` | `xsht test tests/xsh/*.xsh` (507 files) | 5309 |
| `xsh.suite.scripts.spec.v1` | `xsht test tests/xsh/spec/*.xsh` (5 files) | 79 |
| `xsh.suite.scripts.stdlib.v1` | `xsht test tests/xsh/stdlib/*.xsh` (157 files) | 1708 |

Deliberate exclusions, recorded in the manifests (`excluded`) or notes:

- `oxish-client` harnesses `agent`, `connect`, `exec`, `known_hosts`, `stream`
  need the Docker OpenSSH fixture or `ssh-keygen`; upstream's offline run uses
  `ssh_offline_harnesses` only. They are not in the case's ID map.
- `xsht` bin unit tests (`--bin xsht`) and `tests/profile_parity.rs` are not
  separate cases: `profile_parity` requires a `target/release/xsh` baseline
  (`cargo build --release -p xsh --bin xsh`), which is the F4-04 release lane,
  not the `verification` profile, and the `xsht` bin tests are not part of
  upstream's `rust_plan` (`test-xsht-unit` is `--lib` only).
- `xsh.suite.rust.linux_priv.v1` is frozen with an empty Darwin ID map (its
  test file is `#![cfg(target_os = "linux")]`); the case passes only if the
  manifest is empty, so it can never be counted as a Darwin pass. The F4
  closing set allows recording it as excluded on Darwin only with oracle
  evidence; the native oracle manifest is the evidence (0 IDs).
- The vendored crates under `crates/oxish-client/vendor/` (`laputa-graviola`,
  `oxish-graviola`, `oxish-proto`) are in `cargo metadata` but are not
  workspace members of upstream's `library_crates` list and are not separate
  cases.
- `xsh.suite.rust.ambient_fs_policy.v1`, `symbol_plateau`, `xshi_cli` and
  `fs_transfer` IDs are every name `--list` prints on the native build.

## Manifest layout

`manifests/<case_id>.json`:
`schema` (`action-macos-27.xsh-suite-manifest.v1`), `case_id`, `group`
(`rust` | `crate` | `scripts`), `source` (repo, commit, archive, archive sha256),
`toolchain`, `target`, `profile`, `upstream` (selector/command, `binary_args`,
script `files_glob` and `file_list_sha256` for script groups), `binaries`
(binary keys and target kinds), `test_ids` (sorted), `test_id_count`,
`test_ids_sha256` = sha256 of `"\n".join(test_ids) + "\n"`, `timeout_sec`, and
`excluded` where a harness is excluded. `manifests/index.tsv` lists
`case_id`, `manifest`, `sha256` (file digest), `test_id_count`,
`test_ids_sha256`.

Test ID forms: Rust/crate `<binary-key>::<libtest name>` where binary-key is the
crate name for `--lib`, the bin name for `--bin`, and the target name for
`--test`; script IDs are the upstream `xsht` IDs `tests/xsh/...xsh::test_name`.

## Result schema (`run_suite.py`)

`schema`: `action-macos-27.xsh-suite-result.v1`; fields: `case_id`, `group`,
`target` (`oracle` | `candidate`), `execution` (`host` | `guest`), `manifest`,
`manifest_sha256`, `test_ids_sha256`, `manifest_test_id_count`, `status`
(`pass_native` only for an all-passed guest run; `oracle_recorded` for host;
`incorrect` otherwise), `all_selected_passed`, `counts` (passed/failed/skipped/
timed_out/cancelled/not_executed/missing/extra), `per_test` (map ID →
outcome), `skipped_reasons`, `failed_ids`, `missing_ids`, `extra_ids`, `runs`
(per binary: `executable_sha256`, `argv`, `exit_code`, `timed_out`,
`duration_ms`, `stdout_sha256`, `stderr_sha256`, byte counts, failure tails),
`environment`, `duration_ms`, `error`, `delegated: false`. A missing or extra
ID against the manifest fails the case.

## Running

Host (native macOS oracle):

```sh
sh qualification/xsh/scripts/oracle_run.sh <case_id> <outdir>
```

It verifies the archive hash, extracts and builds the pinned source at
`/private/tmp/xsh-oracle/src` (short canonical checkout path; in-tree
`target/`), and runs `run_suite.py --mode host --only <case_id>`. See
`dev-evidence.md` for why the checkout path and `TMPDIR` matter.

Linux runner (candidate):

```sh
sh qualification/xsh/scripts/candidate_run.sh <case_id> <outdir>
```

It verifies the archive hash, extracts to `/tmp/f4-01/xsh-src`, runs
`build_host.sh` (cached `target/` and `artifacts.jsonl`), then
`run_suite.py --mode guest` through `runtime/loader/loader.py` with
`--runtime-root "${MACOS27_RUNTIME_ROOT:-/opt/darling}"`. The runner stages the
source tree and product binaries into the guest prefix's `private/tmp` (the
guest's `/tmp`), because Cargo bakes `/tmp/f4-01/xsh-src` into the test
executables (`CARGO_MANIFEST_DIR`, `CARGO_BIN_EXE_*`), and the guest reaches
the case directory as `/Volumes/SystemRoot/...`.

`run_suite.py` options: `--mode host|guest --source DIR --artifacts JSONL
--xsht PATH [--xsh PATH] --manifests DIR --out DIR [--only IDS] [--tmpdir DIR]
[--products-dir DIR] [--case-dir-root DIR] [--loader PATH] [--runtime-root DIR]
[--guest-source-root DIR]`.

## Known limits

- Guest execution in the dev container (`f2-dev`, shared and CPU-starved) did
  not complete the cross-build of the verification-profile products and test
  binaries; see `dev-evidence.md` for what was run and what stayed blocked.
- `xshi_parity` needs a kernel PTY and is sensitive to a loaded host; it also
  requires the built `xshi` symlink's ancestor chain to reach the checkout's
  `core/` directory, which only holds when the native build uses the checkout's
  own `target/` directory.
- `tests/xsh/stdlib/fs.xsh::test_fs_tree_metadata_install_and_locking` reads
  `fs.gitroot()` and `docs/SPEC.md` from a cwd ancestor; the runner provides an
  ancestor checkout marker and `docs/SPEC.md` at the case root, as upstream's
  cwd is inside the checkout.
- `xsh.suite.crate.xsh.v1` and the rust suites build `xsh` test binaries that
  stamp `env!("CARGO_MANIFEST_DIR")`; the build path must be the run path.
- The in-tree scratch `<checkout>/.work/tmp` must have a group the oracle user belongs to:
  macOS strips S_ISGID on chmod of a directory whose group is not in the user's groups, and an
  upstream `xsht` test creates an `S_ISGID` directory under the checkout's `.work/tmp`.
  `oracle_run.sh` sets the group of `<checkout>/.work/tmp` to the user's primary group and
  sets `g+s` before running; see `dev-evidence.md` ("F4-18 procedure finding").

## Prebuilt XSH workloads on the Darling candidate (F2-07, retained)

The F2-07 record below kept the five `cli.xsh.*` prebuilt-release cases and the
two Darling divergences `runtime/compat/src/xsh.c` interposes. It is retained
unchanged as the bring-up record for the prebuilt release; the F4-01 suite
above runs the pinned XSH built from source and does not depend on it.


Status: F2-07 component. This directory records how the pinned prebuilt Darwin XSH release
(`bin/xsh_prebuilt`, MIT, `laputa-systems/xsh@cbfcff1791a41ceecc43db100081303af6355549`)
runs under the Darling candidate runtime for the five `cli.xsh.*` cases, the two Darling
divergences that blocked it, and the compatibility interposers in
`runtime/compat/src/xsh.c` that address them. It is rationale and record, not authority:
the contract is the oracle receipts in `campaign/cases/oracle/cli.xsh.*.json` replayed
through `runtime/loader/loader.py`. Evidence for the dev container runs is in
`dev-evidence.md`.

## Blockers observed in non-root Darling (nightly 20261225-4f16480bc4)

Neither blocker is specific to XSH; both are visible with small C probes that link
CoreFoundation or spawn a child process.

### 1. Mach bootstrap lookups from a non-root guest process never return

XSH links CoreFoundation and Security, so its startup runs CoreFoundation's user lookup:
`CFString...` → `getpwuid_r` → `libsystem_info` Directory Services module →
`notify_register_check` → `libsystem_notify` init → `bootstrap_look_up2("com.apple.system.notification_center")`.

In non-root mode the guest runs as uid 1000. Darling's system launchd answers the first
`look_up2` from an anonymous non-root caller with `VPROC_ERR_TRY_PER_USER`; liblaunch then
obtains the per-user launchd port (spawning `/sbin/launchd` for `com.apple.launchd.peruser.1000`)
and repeats the lookup against it. The per-user launchd forwards the request to the system
launchd with `vproc_mig_look_up2_forward`, and the reply never reaches the caller's reply
port: every later `bootstrap_look_up2` (and `notify_register_check`) in the guest blocks
forever in `mach_msg`. The guest process (`mldr`) is found sleeping in `recvmsg` with no
progress; `darlingserver` reports the thread stuck in `mach_msg_overwrite`.

`runtime/compat/src/xsh.c` therefore answers `getpwuid_r`, `getpwuid`, `getpwnam_r` and
`getpwnam` from the guest's flat passwd file (`/etc/passwd`), which is the behavior Darwin's
libinfo files module provides when Directory Services cannot be reached. The oracle output
of all five cases is independent of the account database; the lookup only has to succeed.

### 2. `/dev/fd` is a symlink in Darling, not a directory

XSH records the inherited descriptors of the calling process before spawning, the way
Darwin's `posix_spawn` implementations do, by opening `/dev/fd` with
`O_RDONLY|O_DIRECTORY|O_CLOEXEC|O_NOFOLLOW` and reading the descriptor entries. On Darwin
`/dev/fd` is a directory, so that open succeeds. Darling maps the guest `/dev` to the Linux
host `/dev`, where `/dev/fd` is a symlink to `/proc/self/fd`; opening it with `O_NOFOLLOW`
fails with `ENOTDIR`, and XSH reports `spawn: Not a directory (os error 20)` for
`process.run`, `run.capture` and `spawn run`. The open succeeds once `O_NOFOLLOW` is
dropped.

`runtime/compat/src/xsh.c` interposes `open` and `openat` and clears `O_NOFOLLOW` for the
path `/dev/fd` (and `/dev/fd/`) only; all other opens pass through unchanged.

## Limits kept visible

- In Darling `/dev/fd` resolves to the `mldr` process's `/proc/self/fd`, so it also lists
  `mldr`'s own internal host descriptors (dserver sockets and pipes) that are not
  close-on-exec. XSH's scan treats them as inherited descriptors and duplicates them into
  spawned children at the same numbers. Children ran correctly in all five cases; Darwin
  would list only the guest's own descriptors. Filtering directory reads was not needed
  for the cases and is not implemented.
- Flat-file passwd entries are the only account source; Directory Services records beyond
  `/etc/passwd` are not returned because the Directory Services path itself is the
  hanging lookup above.
- Verified in the dev container's non-root mode only. Rootless (user-namespace) and
  privileged root modes were not exercised; Darling's privileged root mode cannot run in
  an unprivileged Docker container.
