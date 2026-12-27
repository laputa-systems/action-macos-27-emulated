# F4 closing set and owner checkpoint (draft — awaiting owner approval)

Milestone: F4 — XSH and usr end-to-end. F3 is qualified (hosted run 52051963836 at `6f74c89`;
closing set 70/70 on both `ubuntu-26.04-arm` and `ubuntu-24.04-arm`; baseline `runtime 53/56`
(`cli 49/49`, `packaging 4/4`, `services 0/1`, `swift 0/2`), `host 14/14`, `cross 3/3`; see
`F3-qualification.md` and `F3-independent-review.md`). F4 is **not started**: `campaign/approved.tsv`
has F4 `unapproved`; this document drafts the exact F4 closing set, tickets and owner questions from
`ROADMAP.md` and `campaign/queue.tsv` (F4-01 `qualification/xsh/`, F4-02 `qualification/usr/`).
Nothing here is an invented approval.

Roadmap requirement (F4): "Freeze exact upstream suite selectors, invocation commands and fixtures
at F0, replay unchanged and record all test IDs, not just smoke. Qualify usr-hook Darwin releases and
fresh-home sync subset, distinguish real native host checks. Fix runtime defects instead of mutating
downstream tests; shared bugs upstream where possible."

Standing constraints: no Apple-proprietary path; no redistribution/license claim (Darling
license-closure review remains the release blocker); no mutation or weakening of upstream tests;
no fake success, hidden fallback, skip or probe-specific behavior in the runtime/compat layer; no
performance work until F5/F6; every new semantic fix in the compat dylib needs a convergence row in
`campaign/preflight/compat-convergence.md`; qualification failures must fail the gate.

## Reference pins (need owner confirmation)

- `workload-xsh`: `laputa-systems/xsh@cbfcff1791a41ceecc43db100081303af6355549` (already in
  `campaign/references.tsv`; the F3 `build.xsh_release.v1` fixture builds from this source).
- `fleet-tools`: `joshuarli/usr@abf3d35947ab1684b2afec56a88bfd7db380d4fc` (already in
  `campaign/references.tsv`).
- The usr tree's own `bootstrap/xsh-runtime.lock` pins the XSH **release** it downloads
  (`release-52c07face589edfd1638557c3671e714f11185bc`, aarch64-apple-darwin 23,550,208 bytes,
  sha256 `96d5cc12…`); that asset is produced by XSH's own release workflow, not from
  `cbfcff17`. F4-02 would download and run that pinned asset inside the guest (a real downstream
  use of XSH), while F4-01 exercises the suite at the `cbfcff17` pin (or at `52c07fa` if the owner
  wants one pin). **Question 4 below.**

## Proposed F4 cases (exact IDs and selectors to freeze on approval)

### F4-01 — XSH upstream Darwin suite (`qualification/xsh/`), profile `xsh`

Upstream selectors (unchanged; record test IDs, not smoke):
- `cargo dev test macos --ci` (the upstream Darwin CI entry in `Makefile` / `dev/test_workflows.xsh`
  `macos_ci`; runs the workspace Rust suites plus the XSH test runner suites; upstream records the
  list in `dev/ci-shards` / `dev/gates`). Run on the candidate: the F3-cross-built XSH release
  binary plus suite binaries, inside the Darling guest on the hosted ARM runner. Oracle receipts:
  the same selector run natively on the pinned macOS oracle host (per-test pass/fail lists and
  output hashes, frozen at the pin).

Candidate cases (one ledger row per upstream test binary, plus grouped `.xsh` script suites; the
full per-test ID manifest is recorded as case evidence and the gate requires every listed test ID
to match the oracle):
| case ID | upstream selector | notes |
|---|---|---|
| `xsh.suite.rust.integration.v1` | `cargo test --test integration --target <triple>` | 55 modules; largest Rust suite |
| `xsh.suite.rust.core_compat_boundaries.v1` | `--test core_compat_boundaries` | PTY/descriptor/child boundaries (F2 PTY compat should be exercised) |
| `xsh.suite.rust.core_compat_extra.v1` | `--test core_compat_extra` | PTY, privileges, shared offsets, applet process boundaries |
| `xsh.suite.rust.grammar.v1`, `xsh.suite.rust.diagnostics.v1`, `xsh.suite.rust.libc_hygiene.v1`, `xsh.suite.rust.libxsh_api.v1`, `xsh.suite.rust.ambient_fs_policy.v1`, `xsh.suite.rust.symbol_plateau.v1`, `xsh.suite.rust.fs_transfer.v1`, `xsh.suite.rust.xshi_cli.v1`, `xsh.suite.rust.xshi_parity.v1` (and any other pinned test binary not excluded as Linux-only, e.g. `linux_priv`) | upstream `[[test]]` targets | each a case; Linux-only suites recorded as excluded with reason if they cannot apply on Darwin |
| `xsh.suite.scripts.<group>.v1` | `cargo dev test xsh` / `xsh --test` selector over `tests/xsh/` (660 `.xsh` scripts grouped by directory as upstream shards) | per-group cases with full per-file test ID manifest; candidate binary is the cross-built release XSH, oracle is the native Mac build |

Fixed oracle policy at approval: the oracle is the native Mac run of the same selector; the
candidate is the guest run of the cross-built release XSH from the F3 toolchain; output comparison
is per test ID (pass/fail + stdout hash), not totals.

### F4-02 — usr end-to-end (`qualification/usr/`), profile `usr`

Real downstream workloads, using the pinned usr reference and its own macOS CI commands:
- `usr.suite.hook_release.v1`: `tools/usr-hook` — `cargo test --locked --release` (59 tests) and
  `cargo build --locked --release --bin usr-hook --target aarch64-apple-darwin`, `usr-hook --version`
  matches `^usr-hook [0-9]` (from `.github/scripts/usr-hook-build-macos.sh`,
  `.github/workflows/usr-hook-release.yml`). Candidate: built/run in the guest (or cross-built
  with the F3 toolchain and run in guest); oracle: native Mac run.
- `usr.suite.hook_notices.v1`: `sh bootstrap/xsh-run aarch64-apple-darwin bootstrap/xsh-runtime.lock
  tools/usr-hook/notices.xsh --check` — downloads the pinned XSH release asset inside the guest and
  runs the notices check script.
- `usr.suite.sync_fresh_home.v1`: usr CI macOS job (`ci.yml` `macos`): `sh sync` with a fresh
  `HOME`/`XDG_CONFIG_HOME`/`TMPDIR`, `SYNC_TOLERATE=tool:agent-browser,tool:ffmpeg,tool:python3,tool:zzz,kache`
  and `USR_PNPM_RELEASE_METADATA` resolved by `tools/sync/github-release.sh pnpm`; candidate in
  guest, oracle on native Mac (the CI deletes preinstalled Brewfile packages first; decide whether
  the F4 oracle/workload reproduces that on a clean runner; likely yes on the hosted ARM runner
  since the default image is minimal).
- `usr.suite.library_bootstrap.v1`: `bootstrap/xsh-library-run` / `bootstrap/xsh-run` module-lock
  checks (`bootstrap/xsh-library.lock`, `bootstrap/xsh-checker.lock`) — downloads the pinned
  `buildlib-xsh.zip` archive inside the guest and runs the checks.

### F4 gate conditions

1. No regression: baseline `runtime 53`, `host 14`, `cross 3` still pass on both hosted runners.
2. All F4 cases pass on both `ubuntu-26.04-arm` and `ubuntu-24.04-arm` with identical pass sets,
   every upstream test ID in the frozen manifests recorded as pass, no unsupported/blocked/
   untested/delegated/skipped IDs (any exclusion requires an `exclusions.tsv` row with reason and
   owner approval if outside the frozen oracle policy).
3. The upstream suites are replayed **unchanged** at the pinned references; runtime defects are
   fixed in runtime/compat or Darling (with convergence rows), never by mutating tests or oracle.
4. `make preflight` OK; negative controls extended for the F4 cases (e.g. forged per-test report,
   truncated test-ID manifest, host-run instead of guest-run, missing test ID).
5. Evaluator recompute on the exact integrated candidate SHA (`make check --suite all`,
   `make ratchet --update` after a full sweep, `make gate PHASE=F4`); artifacts under
   `campaign/preflight/f4-runs/<run-id>/`; independent fresh-context review at the F4 gate; owner
   approval in `campaign/approved.tsv`; no redistribution claim.

## F4 tickets

| unit | depends | owner scope | closing set |
|---|---|---|---|
| F4-01 | F3-02 | `qualification/xsh/` | Frozen XSH Darwin release suite: selectors, test-ID manifests, candidate in-guest run, native oracle receipts, gate cases `xsh.suite.*` |
| F4-02 | F3-02 | `qualification/usr/` | Frozen usr sync and usr-hook eligible suite: `usr.suite.*` cases, pinned XSH release asset use, fresh-home sync |

Coordinator-mediated paths (as in F2/F3): `tools/eval/**`, `campaign/**`, `runtime/loader/**`,
`launcher/**`, `runtime/compat/bin/**`, `runtime/compat/binary.sha256`, baseline.

## Owner questions (decisions needed before F4 starts)

1. **Approve the F4 closing set and start F4-01..F4-02** (or amend).
2. **Suite granularity**: (A, recommended) one ledger case per upstream Rust test binary plus
   grouped XSH `.xsh` script suites, with the complete per-test ID manifests frozen and recorded;
   (B) one aggregate case per upstream command; (C) curated subset only (not recommended: roadmap
   says record all test IDs, not smoke).
3. **usr workload scope**: (A, recommended) all four `usr.suite.*` cases above (usr-hook test+build,
   notices via pinned XSH bootstrap, fresh-home sync, library bootstrap); (B) usr-hook only;
   (C) notices/bootstrap only.
4. **XSH pin for the F4-01 suite**: (A, recommended) the existing `workload-xsh` pin `cbfcff17`
   (keeps one pin; usr's own `bootstrap/xsh-runtime.lock` release `52c07fa` is only downloaded by
   F4-02, as usr CI does); (B) move `workload-xsh` to `52c07fa` so both use the release commit;
   (C) keep both as separate references.
5. **Runtime budget for F4 qualification**: the full XSH suite + usr sync in the Darling guest is
   much larger than F3 (likely >45 min per runner). Options: (A, recommended) split F4 qualification
   into sharded matrix jobs (per suite group) with a 90-minute per-job cap and one workflow run per
   candidate SHA, still on `ubuntu-26.04-arm`/`ubuntu-24.04-arm`; (B) raise `timeout-minutes` on a
   single job; (C) run F4 suites in a separate scheduled (`nightly`/`workflow_dispatch`) qualification
   workflow while F3 gate keeps its 45-minute budget.
6. **usr pin check**: confirm `fleet-tools` stays at `abf3d359` or update to the current usr head
   when F4 starts (the usr checkout used to draft this was `3b3bf123`, so the pin may need a
   deliberate refresh with reviewer sign-off).

## Explicitly not in F4

Services/launchd/XPC and Swift/Foundation (F5); ghostty headless / fleet jobs (F5); speed/footprint
(F6); migration (F7); the compat dylib rewrite into Darling components (convergence rows only, no
rewrite scheduled here).

## Preconditions recorded at F3 close

- F3 qualified run 52051963836 at `6f74c89`; F3 closing set 70/70; baseline runtime 53/56, host
  14/14, cross 3/3.
- Open owner items: Darling license-closure review (release blocker); smaller-runner later gate
  (F6/F7); compat convergence (dns.c/tls.c rows added in F3).
