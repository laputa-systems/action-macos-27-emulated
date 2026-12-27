# F4 closing set — XSH and usr end-to-end (OWNER-APPROVED 2026-12-27)

Milestone: F4 — XSH and usr end-to-end. F3 is qualified (hosted run 52057069605 at `ec5a3ee`;
closing set 70/70 on both `ubuntu-26.04-arm` and `ubuntu-24.04-arm`; baseline `runtime 53/56`
(`cli 49/49`, `packaging 4/4`, `services 0/1`, `swift 0/2`), `host 14/14`, `cross 3/3`; see
`F3-qualification.md` and `F3-independent-review.md`).

**Owner approval (verbatim in `owner-decisions.md` §"F4 checkpoint form — owner answers", Chief of
Staff request `1de46ab6-e29a-4cfe-8329-269685e0d358`):**
1. "Approve the F4 closing set and start F4-01..F4-02".
2. "(A) One ledger case per upstream Rust test binary plus grouped XSH .xsh script suites, with
   complete per-test ID manifests frozen and recorded".
3. "(A) All four usr.suite.* cases (usr-hook test+build, notices via pinned XSH bootstrap,
   fresh-home sync, library bootstrap)".
4. "(A) Keep the workload-xsh pin cbfcff17 (usr's own bootstrap/xsh-runtime.lock release 52c07fa is
   only downloaded by F4-02, as usr CI does)".
5. "(A) Split F4 qualification into sharded matrix jobs (per suite group) with a 90-minute per-job
   cap and one workflow run per candidate SHA, on both ARM runners".
6. "Update the usr pin to the current usr head when F4 starts (with reviewer sign-off)".

**Principal review steering (request `12bfbd40`, relayed in request `f0cc5fca`, 2026-12-27):**
1. **Fix the underlying non-root Darling launchd/Mach bootstrap failure as a dedicated correctness
   lane** (F4-03): Directory Services lookup, time conversion, notification registration, Foundation
   init and Mach bootstrap lookup all hang for the same reason; fixing that subsystem can retire
   existing interposers and prevent dozens more. Diagnose the hang → fix in Darling/compat → retire
   the workarounds it obviates (convergence rows).
2. **Qualify the actual XSH release pipeline** (F4-04), not just `cargo build --release`: exact
   production release commands, artifact set, optimization configuration and packaging semantics;
   **strict symbol closure** (the Zig wrapper's blanket `-Wl,-undefined,dynamic_lookup` must not
   become the production linking policy); **execute the exact Linux-produced release artifacts on
   genuine Apple hardware** (the native Mac oracle) before declaring release readiness.

Reference pins (verified 2026-12-27): `workload-xsh` `laputa-systems/xsh@cbfcff1791a41ceecc43db100081303af6355549`
(unchanged); `fleet-tools` refreshed `abf3d359…` → `99ad59773c5ddd86c25909697e6512c576168c53`
(usr main head 2026-12-27T04:19:16Z, GitHub API verified=true, ahead_by=86, 128 files; LICENSE /
LICENSING.md blobs unchanged) — `campaign/provenance/repin-delta-f4.md`/`.tsv`; reviewer sign-off
recorded. Oracle epoch stays `darwin27.3-26C62`.

Standing constraints: suites replayed unchanged (no test or oracle mutation, no skip/weakening);
no fake success or hidden fallback; every new compat interposer gets a convergence row in
`compat-convergence.md`; no redistribution or license-closure claim (Darling license-closure review
remains the release blocker); F5/F6 not started; qualification failures must fail the gate.

## Exact case IDs (frozen case ledgers; per-test ID manifests referenced by digest)

### F4-01 — XSH upstream Darwin suite, profile `xsh` (unit F4-01, scope `qualification/xsh/`)

Source: pinned archive of `laputa-systems/xsh@cbfcff17` (same 23,344,760-byte archive with sha256
`48f54813…` already used by F3 `build.xsh_release.v1`). Candidate binary: the XSH built from that
source for `aarch64-apple-darwin` on the Linux runner with the F3 toolchain; suite binaries built
the same way; executed inside the Darling guest on `ubuntu-26.04-arm` and `ubuntu-24.04-arm`.
Oracle: the same selectors run on the pinned macOS oracle host (per-test-ID pass/fail + stdout hash
manifests recorded under `campaign/cases/oracle/xsh-manifests/`).

Rust test binaries (one ledger case each; the `[[test]]` targets of `Cargo.toml` at the pin):
| case ID | upstream target |
|---|---|
| `xsh.suite.rust.integration.v1` | `cargo test --test integration` (includes `tests/integration.rs` modules: core, diagnostics, grammar, libxsh_api, runtime, sema, sema_bundle_view, stdlib_port, test_binary, libc_hygiene, …) |
| `xsh.suite.rust.ambient_fs_policy.v1` | `--test ambient_fs_policy` |
| `xsh.suite.rust.symbol_plateau.v1` | `--test symbol_plateau` |
| `xsh.suite.rust.core_compat_boundaries.v1` | `--test core_compat_boundaries` |
| `xsh.suite.rust.core_compat_extra.v1` | `--test core_compat_extra` |
| `xsh.suite.rust.xshi_cli.v1` | `-p xshi --test cli` |
| `xsh.suite.rust.xshi_parity.v1` | `-p xshi --test parity` |
| `xsh.suite.rust.fs_transfer.v1` | `--test fs_transfer` |
| `xsh.suite.rust.linux_priv.v1` | `--test linux_priv` (recorded as excluded on Darwin only if the upstream oracle run skips it, with the oracle evidence) |

Workspace crate unit-test binaries (one ledger case each; enumerated and frozen by F4-01 from
`cargo metadata --locked` at the pin; members seen at the pin: `xsh-allocator`, `xsh-archive`,
`xsh-fs`, `xsh-fuzz`, `xsh-net`, `graviola-cpu`, `xsh-registry`, `oxish-client`, `xsh-root`,
`xshi`, `xsht`, plus the `xsh` lib/bin unit tests):
`xsh.suite.crate.<member>.v1` (e.g. `xsh.suite.crate.xsh-fs.v1`), with the complete member list and
each crate's test-ID list frozen in the manifest.

Grouped `.xsh` script suites (one ledger case per upstream group; `tests/xsh/` has 503 `.xsh`
scripts at the pin, in the top-level group and subdirectories frozen by F4-01):
`xsh.suite.scripts.<group>.v1` (e.g. `xsh.suite.scripts.top.v1`, `xsh.suite.scripts.stdlib.v1`, …;
exact group list and every `.xsh` test ID recorded in the manifest). Runner: the pinned XSH's own
test runner (`cargo dev test xsh` / the `xsh --test` selector used upstream), unchanged.

Each case's result carries the complete per-test-ID map from the manifest (`passed` / `failed` /
`skipped` with reason) — the gate compares IDs, not totals. A missing, extra or mismatched ID
fails the case.

**Parity semantics (coordinator integration, 2026-12-27):** the gate compares each frozen test
ID's outcome against the native Mac oracle receipt ID-by-ID, and run exit codes against the
oracle's. A test that fails on the native Mac oracle is recorded as `failed` in the receipt and
the candidate must reproduce the same `failed` outcome for that ID; passing an ID the oracle
failed, failing an ID the oracle passed, a skipped-state difference, or a missing/extra ID fails
the case. At the pin exactly one upstream unit test fails on the native Mac:
`xsh-fuzz::generator::tests::signed_zero_equality_witnesses_are_filled_into_generated_assertions`
— the pinned source printer parenthesizes nested equality (`assert (0.0 == -0.0) == true`) while
the test expects `assert 0.0 == -0.0 == true`; it is a pure in-process Rust string test, upstream
fixed it after `cbfcff17` (`29d59d074 feat(check)!: accept parentheses that do not change the
parse`), and the pin is not mutated.

### F4-02 — usr end-to-end, profile `usr` (unit F4-02, scope `qualification/usr/`)

Source: pinned `joshuarli/usr@99ad5977…` tree (archive hash recorded in the ledger). Candidate: the
same usr CI commands executed inside the Darling guest; oracle: the same commands on the native Mac
oracle.
| case ID | upstream command (unchanged) |
|---|---|
| `usr.suite.hook_release.v1` | `tools/usr-hook`: `cargo test --locked --release --target-dir target` (59 `#[test]`s at 99ad5977) and `cargo build --locked --release --bin usr-hook --target-dir target --target aarch64-apple-darwin`, then `usr-hook --version` matches `^usr-hook [0-9]` (`.github/scripts/usr-hook-build-macos.sh`, toolchain channel 1.100.1) |
| `usr.suite.hook_notices.v1` | `sh bootstrap/xsh-run aarch64-apple-darwin bootstrap/xsh-runtime.lock tools/usr-hook/notices.xsh --check` — downloads the pinned XSH release `52c07fa…` asset in the guest and runs the notices check |
| `usr.suite.sync_fresh_home.v1` | usr `ci.yml` macOS job: `sh tools/sync/github-release.sh pnpm --github-output …` then `HOME=…/.work/ci-home XDG_CONFIG_HOME=… TMPDIR=… SYNC_TOLERATE="tool:agent-browser,tool:ffmpeg,tool:python3,tool:zzz,kache" sh sync` with a fresh home; the preinstalled-Brewfile removal step is part of the runner setup |
| `usr.suite.library_bootstrap.v1` | `bootstrap/xsh-library-run` module-lock checks (`bootstrap/xsh-library.lock`: pinned `buildlib-xsh.zip` archive sha256 `7f43a4db…`, per-module hashes; `bootstrap/xsh-checker.lock`) |

### F4-03 — Non-root Darling launchd/Mach bootstrap lane (principal steering 1; scope `runtime/mach-bootstrap/`, `runtime/compat/src/launchd.c`)

Dedicated correctness lane for the recurring hang: in the non-root Darling guest,
`bootstrap_look_up2` / `vproc_mig_look_up2` / `notify_register_check` / `coproc`/`mach_msg` round
trips never return (Directory Services `getpwuid` in `xsh.c`, `gmt_init` → `notify_register_check`
in `tls.c`, Foundation init, per-user launchd lookup). Deliverables:
- reproduction + root-cause record (`runtime/mach-bootstrap/README.md`, `dev-evidence.md`) with the
  exact hang stack (dserver/mldr side included) and why it blocks only non-root guests;
- a fix: preferred is a Darling-side patch or runtime configuration (recorded under
  `runtime/mach-bootstrap/darling-patch/`, with the upstream issue/PR text if any) so
  `bootstrap_look_up2`/notify return (or fail fast) instead of hanging; a compat-side interposer is
  acceptable only as a recorded transitional shim with a convergence row and removal condition;
- retirement of every interposer this fix obviates: re-validate `cli.xsh.*` workloads, DNS,
  HTTPS, passwd lookups and `cli.*` regression cases with the obviated hooks disabled, and update
  the convergence table (`compat-convergence.md`) — e.g. the `getpwuid*` hooks in `src/xsh.c` and
  the `gmtime*`/`localtime*` hooks in `src/tls.c` if the underlying notify/bootstrap path is fixed;
- **gate for this lane**: the reproduction no longer hangs without the retired interposers, and
  no accepted F2/F3 case regresses. This lane is not a substitute for F4-01/F4-02 cases; it can
  retire code and must not weaken any test.

### F4-04 — XSH release-pipeline qualification (principal steering 2; scope `qualification/release/`, `toolchain/relink`)

Qualify the **actual XSH release pipeline** at the pin, not just `cargo build --release`:
- exact production release commands (`dev/release.xsh` / `cargo dev release` / `Makefile dist`
  targets as defined upstream at `cbfcff17`; record which profile — `dist-native`/`dist` — and the
  exact `RUSTFLAGS`/`CARGO_PROFILE_RELEASE_*`/linker settings, optimization configuration, artifact
  set, packaging (notices, archives, checksums/receipts) semantics);
- **strict symbol closure**: no blanket `-Wl,-undefined,dynamic_lookup` in the production link.
  Replace the release link with strict undefined-symbol handling: either `-Wl,-undefined,error`
  with an explicit TBD allow-list of genuinely dynamic symbols (Darwin frameworks/libSystem), or
  a two-pass link that resolves every non-system symbol from the built archives; the wrapper's
  bring-up flag stays only for non-release exploratory builds. Any missing symbol must fail the
  build, not be silently accepted;
- **run the exact Linux-produced release artifacts on genuine Apple hardware**: the artifact
  produced by the Linux release pipeline is copied to the native Mac oracle host and executed
  there (same release artifacts byte-for-byte, not rebuilt natively), with receipts;
- cases: `xsh.release.pipeline.v1` (Linux-host release build + artifact set + strict symbol
  closure report), `xsh.release.native_hardware.v1` (exact artifact executed on the native Mac
  oracle), `xsh.release.parity.v1` (release artifact runs the F4 workload/smoke set in the guest
  and on native hardware with identical outputs). Oracle receipts recorded on the Mac oracle.

## F4 tickets

| unit | depends | owner scope | closing set |
|---|---|---|---|
| F4-01 | F3-02 | `qualification/xsh/` | Frozen XSH Darwin suite: `xsh.suite.*` cases, per-test-ID manifests, oracle receipts, sharded runner |
| F4-02 | F3-02 | `qualification/usr/` | Frozen usr suite: `usr.suite.*` cases (all four), pinned XSH release asset use, fresh-home sync |
| F4-03 | F3-03 | `runtime/mach-bootstrap/`, `runtime/compat/src/launchd.c` | Non-root launchd/Mach bootstrap diagnosis, fix/patch, retired interposers + convergence rows |
| F4-04 | F3-02 | `qualification/release/`, `toolchain/relink` | Exact XSH release pipeline, strict symbol closure, exact Linux artifact on native Mac oracle |

Coordinator-mediated paths (unchanged): `tools/eval/**`, `campaign/**`, `runtime/loader/**`,
`launcher/**`, `runtime/compat/bin/**`, `runtime/compat/binary.sha256`, baseline, `.github/**`.

## Sharded qualification matrix plan (owner answer 5)

- New workflow `.github/workflows/f4-qualify.yml` (separate from `f1-qualify.yml`): one workflow run
  per candidate SHA (`workflow_dispatch` with `phase=F4`, `profile=cli`, `diag=true`), both
  `ubuntu-26.04-arm` and `ubuntu-24.04-arm`, matrix of suite groups (shards):
  `rust-integration`, `rust-crates` (crate unit tests), `rust-compat` (compat boundary suites),
  `scripts-<k>` (grouped `.xsh` script suites partitioned by the frozen manifest, e.g. 4–8 shards
  by file count), `usr-<case>` (the four usr cases; sync split if needed).
- **`timeout-minutes: 90` per job** (hard cap), `fail-fast: false`, each shard uploads
  `f4-<runner>-<shard>.json` (case results with per-test-ID maps + manifest digest) and the
  launcher receipt; a final aggregation job (or coordinator recompute) merges shards and runs
  `python3 tools/eval/run.py gate --phase F4` over the merged per-runner results; a failed shard
  fails the gate (no `continue-on-error` masking).
- Same F3 toolchain setup (`toolchain/setup_cross.sh`); XSH/usr source archives staged from the
  pinned references with hash checks; guest runs through the launcher as in F3.

## F4 gate conditions

1. No regression: baseline `runtime 53`, `host 14`, `cross 3` still pass on both runners.
2. Every F4 case passes on both runners with identical pass sets; every upstream test ID in the
   frozen manifests matches the native Mac oracle (IDs, not totals); no unsupported/blocked/
   untested/delegated/skipped IDs (any exclusion needs an `exclusions.tsv` row with upstream
   evidence and owner approval if outside the frozen oracle policy).
3. Suites replayed unchanged at the pinned references; runtime defects fixed in runtime/compat or
   Darling (with convergence rows), never by mutating tests or oracle.
4. F4-03 bootstrap lane: reproduction no longer hangs; obviated interposers retired or explicitly
   kept with reasons; no regression on accepted cases.
5. F4-04 release pipeline: exact release commands/artifact set recorded; strict symbol closure
   (no blanket `-undefined dynamic_lookup`); exact Linux-produced artifacts executed on the native
   Mac oracle with receipts.
6. `make preflight` OK; negative controls extended for F4 cases (forged per-test report, missing
   or extra test ID, host-run instead of guest-run, truncated manifest).
7. Evaluator recompute on the exact integrated candidate SHA (`make ratchet --update` after a full
   sweep, `make gate PHASE=F4`); artifacts under `campaign/preflight/f4-runs/<run-id>/`;
   independent fresh-context review at the F4 gate; owner approval in `campaign/approved.tsv`; no
   redistribution claim.

## Explicitly not in F4

Services/launchd XPC feature breadth and Swift/Foundation (F5); ghostty headless / fleet jobs (F5);
speed/footprint (F6); migration (F7); a full compat dylib rewrite (only the interposers retired by
F4-03, with convergence rows).

## Preconditions recorded at F4 start

- F3 qualified run 52057069605 at `ec5a3ee`; F3 closing set 70/70; baseline runtime 53/56, host
  14/14, cross 3/3. F4-01..F4-04 claimed. Open owner items: Darling license-closure review (release
  blocker); smaller-runner later gate (F6/F7); compat page-size scope stays partial
  (`partial-tracked-mappings-v1`).
