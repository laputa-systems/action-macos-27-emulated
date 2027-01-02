# F4 state at host winddown (2026-12-27T15:37Z)

Latest wind-down handoff (2026-12-30, main `908247d`, fifth promotion complete, sixth in flight): `campaign/preflight/F4-winddown-2026-12-30.md`.

Main SHA at winddown: `f469dba5764d` (`docs(f4): accept F4-05 and record remaining parity blockers`).
Everything is committed and pushed: main and all lane branches (`lane/f4-05` `0208392`,
`lane/f4-06` `e4b686a`, `lane/f4-07a` `29dbe0c`, `lane/f4-07b` `d38f8e9`, `lane/f4-08` `dd2096a`).

## Scope revision applied (owner decision adc08ab1, 2026-12-27)

`usr.suite.sync_fresh_home.v1` is now profile `host-provisioning`, gate `HP` (frozen manifest/oracle
unchanged) and is reported alongside the mandatory F4 gate instead of blocking it; the mandatory F4
set keeps `usr.suite.hook_release.v1`, `usr.suite.hook_notices.v1`, `usr.suite.library_bootstrap.v1`
and every `xsh.suite.*` / `xsh.release.*` / F1–F3 case. Evaluator `gate --phase F4` prints
`host_provisioning` alongside; baseline suite denominator `usr` = 3, `host-provisioning` = 1.
F4-08 continues as the host-provisioning lane. Details: `campaign/preflight/owner-decisions.md`,
`campaign/approved.tsv`.

## Native-oracle scope splits (owner answers 2027-01-02, commit f4ee76a; ticket AMAC-70)

`campaign/cases/native-oracle-scope.tsv` lists two owner-approved test IDs:
`xsh.suite.crate.xsh.v1::xsh::modules::fs::tests::an_atomic_write_reaches_a_name_whose_cut_would_split_a_character`
(APFS 255 UTF-16 code units vs Linux/backing-FS 255 bytes; F4-47 §3) and
`usr.suite.hook_release.v1::mail::session::platform::tests::matches_ps_for_every_readable_process`
(Option B: minimal non-root session is by design). The frozen cases, manifests and oracle receipts
are unchanged and every other ID stays required (3,794 crate.xsh IDs; 58 hook_release IDs).
Evaluator/gate `valid_pass_for_result` and `suite_oracle_compare` accept a candidate failure of a
listed ID only and report `native_oracle` alongside `host_provisioning` in gate output; `make
preflight` validates the record (unknown case/test ID, duplicates, unknown fields, host-provisioning
overlap and oracle evidence digests). Expected: F4 100/100 on 26.04 once the candidate qualifies;
24.04 differs only by the F4-52 storm residual. Details: `campaign/preflight/native-oracle-split.md`.

## Accepted F4 lanes
- F4-03, F4-04, F4-05, F4-06 accepted (queue/claims state `accepted`).
- F4-01/F4-02 remain `claimed` until the aggregate F4 gate is green.

## Last full matrix run (main `2474e25c`, run 52122400665)
- baseline_sweep SUCCESS on both runners (F3 no regression).
- pass: xsh.release.{pipeline,native_hardware,parity}, usr hook_release / hook_notices / library,
  rust ambient_fs_policy / core_compat_boundaries / linux_priv / symbol_plateau, scripts.spec,
  crate.oxish-client, crate.xsh-root.
- fail: usr sync (F4-08), rust core_compat_extra / fs_transfer / xshi_cli (fixed by F4-05),
  xshi_parity (27 IDs Darling-side), crate.xsh-fs/xshi (fixed by F4-07a), crate.xsht (3 IDs),
  scripts.top (early abort), scripts.stdlib (40 IDs), rust-crates-xsh and rust-integration shards
  were still running when the host went down (90-minute cap).

## New matrix run at winddown
Run `52130676645` at `f469dba` (F4-05 integrated) was dispatched 15:31:46Z; hook_notices,
hook_release, library passed both runners before winddown; the rest was interrupted by the host
restart.

## Open lanes (pushed, verified as noted, not merged into main)
- F4-07a (`lane/f4-07a` `29dbe0c`): xsh-fs 61/61 pass_native and xshi 360/360 pass_native verified
  on run 52128365375 (at `66b30bb`); xsht 638/641 (3 `isolated_files` IDs), scripts.top 776
  passed / 8-11 failed / 4480 not executed. `29dbe0c` (env-cleared children compat re-injection,
  new `runtime/compat/src/spawn.c`) not yet validated on a hosted run.
- F4-07b (`lane/f4-07b` `d38f8e9`): new compat sources execenv.c, fileio.c, ownership.c,
  priority.c, sockets.c, vol.c for the scripts.stdlib clusters (git/xcrun, unix_listen,
  unix_process, process_prims, fs_prims, net_sockets, user); not yet validated on a hosted run.
- F4-08 (`lane/f4-08` `dd2096a`): root causes, blockers and F4-05 conflicts recorded; usr
  `sync_fresh_home.v1` still fails 6 tasks (host:mac-packages, agent-desktop, agy, claude,
  ghostty-custom, mactop) — see `F4-08-usr-sync-gaps.md` and the lane docs.

## Next steps after restart
1. Re-dispatch `f4-qualify.yml` at the integrated main (merge F4-07a/F4-07b lanes one at a time,
   resolving `runtime/compat/binary.sha256`, `build.sh` and `compat-convergence.md`).
2. Re-check the remaining xsht `isolated_files` / scripts.top / scripts.stdlib / xshi_parity 27
   / rust-integration `unix_connect_stream` backlog / usr sync tasks.
3. Write `F4-qualification.md`, accept F4-01/F4-02/F4-07/F4-08, notify the Chief of Staff.

## Matrix validation v3 (main `74f38b4`, compat `c1053498`) — findings

Full matrix at `36427f2` (run 52135305936, cancelled early after the findings below) plus targeted
diagnostics at `3f28510` (runs 52139396592, 52141511634) and `89fb2da`/`74f38b4`:

- Integrated compat benefits confirmed at `36427f2`/`322b3b2`:
  `xsh.suite.rust.core_compat_extra.v1` pass_suite 40/40 (+2 oracle skips);
  `xsh.suite.rust.fs_transfer.v1` pass_native 85/85 at `322b3b2` (the one regression at `36427f2`,
  `copy::copy_reports_logical_streamed_and_hole_bytes`, was `fileio.c` clobbering `errno` during
  its `SEEK_DATA` probe — fixed by saving/restoring `errno` in `fsync`/`write`/`lseek`);
  `xsh.suite.rust.xshi_parity.v1` 368/9-10 (was 350/27 at F4-05, 9/368 at `aab0e4f`);
  `xsh.suite.scripts.top.v1` 620 passed / 2 failed / 4645 not executed (was 364/4902);
  `xsh.suite.scripts.stdlib.v1` 1362 passed / 19 failed (was 1342/40);
  `xsh.suite.crate.{xsh-fs,xshi,oxish-client,xsh-root,xsh-allocator,xsh-archive,xsh-net,xsh-registry,graviola-cpu}`
  pass_suite on 26.04 (24.04 flaked on oxish-client and xsh-root journal SIGSEGV).
- `xsh.suite.rust.xshi_cli.v1` at `322b3b2`: the test binary crashed (rc 139, 0/16 run) because the
  `execenv.c` hdiutil routing called `compat_exfat_run_volume_tool` before `compat_exfat_resolve()`
  had populated the exFAT reals (NULL deref); fixed in `74f38b4` (helpers resolve first) and
  verified: run 52142488011 at `74f38b4` (compat `c1053498…`) is **pass_native 16/16**.
- `usr.suite.hook_release.v1` 58/59 at `36427f2`+ : `mail::session::platform::tests::matches_ps_for_every_readable_process`
  fails with "only 3 processes were comparable". Guest evidence (run 52141511634): guest user is
  `uid=1001(runner)`; `ps -axo pid=,uid=,ppid=,lstart=,comm=` lists 22 Darling processes of which
  only 3 are uid 1001 (`shellspawn` 3240, `/bin/sh` 3241, `ps`) and the rest (system `launchd`,
  `launchctl`, `securityd`, `opendir`, ...) run as uid 0. With `runtime/compat/src/proc.c` applying
  Darwin's EPERM rule for `PROC_PIDTBSDINFO` of another user's process (required by
  `xsh.suite.crate.xshi.v1::...::ancestry_passes_through_a_process_of_another_user`), `inspect()`
  returns None for the uid-0 daemons, leaving 3 comparable processes (< 6 required). Before
  `proc.c` the test passed only because Darling returned other-user full records (the behaviour the
  xshi test rejects). Resolution is Darwin-side/session-side, not a compat lie: a normal macOS user
  session has a per-user launchd and agents running as the user; Darling starts its user agents as
  uid 0 and does not run a per-user launchd behind the F4-03 `launchd.c` shim. Candidate fix:
  qualify the newer upstream runtime (20a5aba's per-user launchd fix) and retire the shim (D2/D4).
- `xsh.suite.crate.xsh.v1` 3735/3 failing (`modules::fs::tests::an_atomic_write_reaches_a_name_whose_cut_would_split_a_character`,
  `runtime::process::tests::{a_continued_child_is_told_apart_from_a_stopped_one, child_close_preserves_redirection_order_and_parent_stdio}`
  (the last spawns `/usr/bin/python3`, absent in the guest)) and `xsh.suite.crate.xsh-fuzz.v1`
  34/3 failing — Darling-side/guest-image gaps (wait status CONTINUED semantics, guest python3),
  recorded in F4-07-runtime-gaps.md.

## Status after fork artifact qualification and D2 evidence (2026-12-28T02:00Z)

Main `e8dc993ce4e7` (workflow change for the fork-runtime matrix: `70a2eccc6e3e`). F4 lanes
F4-05/F4-07a/F4-07b/F4-08 are integrated on main; last full matrix is run 52142550728 at
`6fb6914` (completed failure — known remaining gaps, recorded in `F4-qualification.md`).

Darling fork lane (plan: `darling-fork-plan.md`):
- D0 bring-up done; fork master `4b6e5818eb98` (`laputa-systems/darling`), the source-built
  runtime artifact `darling-runtime-arm64-9b3855c…` exists (run 52177942234; verified digests in
  the plan doc).
- D4 side-by-side qualification: fork runtime `9b3855c` behaves on par with the nightly runtime on
  the cases run (`core_compat_extra` 40+2, `fs_transfer` 85/85, `xshi_cli` 16/16, `xsh-net` 73/73,
  `usr` hook_notices/library_bootstrap pass; `hook_release` 58/59; `xshi_parity` 368/9;
  `integration` 332/9+1) — no regressions.
- D2 launchd shim: `lane/f4-d2-launchd-retire` (`151e0cd`) removes `runtime/compat/src/launchd.c`
  and passes on the fork runtime; the nightly runtime without it hangs `hook_release` to the 1800s
  guest timeout (run 52201490953). The shim stays on main until the pin moves (F4-10).
- F4-10 next: full F4 matrix on the fork runtime via `f4-qualify.yml` inputs
  `fork_runtime_run_id`/`fork_runtime_sha` (dispatched at `70a2ecc`), then the runtime pin decision
  (artifact hosting and the license review are owner steps).

## F4-10 pin move complete (2026-12-28T06:20Z)

Main `f5b971ee36a7` (pin move `87b5190`, launchd shim retirement `c30aa49`, parity record `f5b971e`).
- Runtime pinned to the fork release `runtime-dev-9b3855c` on `laputa-systems/darling`
  (`9b3855cdec3f61121a343eafec53af89f92c960a`); `action.yml` defaults `pinned-fork-release` +
  release asset URLs/digests/sizes; launcher writes the `source_pinned` marker; manifest
  artifacts/backend/toolchain/SDK updated with honest pending fields; `runtime/manifest` 27 tests
  and `launcher` 17 tests pass; preflight OK.
- `runtime/compat/src/launchd.c` retired (dylib `d78eaf8d…`, convergence row deleted; F4-03
  upstream check-in confirmed in the fork launchd source).
- Parity: full matrix on the rebuilt (static-libxml2) fork runtime 52228983216 at `e05cdeb` is
  206/208 runner×case identical to nightly matrix 52142550728; the 2 differences are the nightly
  26.04 `xsh-net` SIGPIPE flake (passes on the fork runtime) and one known 24.04 `oxish-client`
  flake (`connections_that_fail_or_close_release_their_descriptors`).
- End-to-end validation of the default pinned-release action path: f4-qualify matrix run
  52242996201 at `05f29c9` completed: launcher receipt shows `marker: source_pinned`,
  `runtime_source: pinned-fork-release`; `services.bootstrap.lookup.v1` now **pass_native** on
  both runners (was `incorrect` on nightly: the fork runtime's per-user launchd check-in fixes
  the bootstrap lookup); remaining per-case differences vs nightly are flake-level or the known
  `unix_connect_stream` timeout (see `darling-fork-plan.md`).
- Owner gate closed 2026-12-29T03:55Z: the owner approved the formal license sign-off
  (`backend.license.legal_review = approved`, `legal_review_decision`, `redistribution_claim: true`);
  F4-10 promotion executed on the synced candidate `029e442b` (release `runtime-dev-029e442b`,
  default runtime switched). Remaining F4 capability gaps unchanged (xsht cancellation/teardown is
  the top lever; guest cargo/python3, FIFO polling, xshi_parity 6 IDs, hook_release, sync_fresh_home).

## F4-13 xsht cancellation and process-family teardown campaign (lane F4-12)

Plan, mechanism hypothesis, reproducer and executable acceptance:
`F4-13-xsht-cancellation-campaign.md`. Reproducer: `qualification/xsh/repro/` + workflow
`f4-xsht-cancel-repro.yml`. Scope: the two `xsh.suite.crate.xsht.v1::integration::cli::isolated_files`
IDs, the `xsh.suite.scripts.top.v1` early abort after the xsht cancellation hang
(`native test thread remains running after 6s of cancellation`), and the `scripts.stdlib`
early aborts.

## F4-14 rotating flake class (lane F4-14)

Ledger, root causes, reproducer commands and deterministic dispositions:
`campaign/preflight/F4-14-flaky-class.md`; probe workflow `f4-flake-probe.yml` +
`qualification/xsh/repro/flake_probe.xsh` (both runners). Fixed this lane: the stdlib
sparse-copy timeout (compat `lseek` SEEK_HOLE/SEEK_DATA tail, PR #42) and the xsh-fuzz
soundness rotation (fork RLIMIT_DATA Darwin emulation, `darling-xnu 4c4b4cf2`, fork
`ccab82973e`); reproduced with probes: oxish descriptors and xsh unlisted-descriptor spawn
tests (Darling internal fds visible in guest `/dev/fd`), xsh-root journal SIGSEGV (24.04),
integration signal_storm stall, scripts.top scalar-routes load stall (upstream xsh pump).

## F4-17 RLIMIT_DATA rework (lane F4-17)

Owner-review rework of the fork's RLIMIT_DATA emulation (`4c4b4cf2` rejected). Ledger, native
macOS 27.3.1 oracle contract, reworked fork commits, semantics gate and verification runs:
`F4-17-rlimit-data-rework.md`. The F4-14 §2.2/§4 RLIMIT_DATA entries are corrected/superseded
there.

- Fork commits: `darling-xnu fix/f4-17-rlimit` `2d072333633ff0621a63e0ce43f4dc88f07fcbd0`
  (on `7cfcd718`; `039e0176` rework + `2d072333` maps hex parse fix); `darling
  fix/f4-17-rlimit-pin` `ee3da9be7552a1ba8467a5fdd29192de9911dac1` (on `fac93cb1ec`; pins xnu
  `2d072333`). Build run 52553676549, artifact
  `darling-runtime-arm64-ee3da9be7552a1ba8467a5fdd29192de9911dac1`.
- Verified on that artifact: `f4-semantics` run 52555408152 both runners SUCCESS — new
  `rlimit_data` differential equals the macOS 27.3.1 oracle (53/53 lines) and
  `rlimit_host_check` proves the host `RLIMIT_DATA` is unchanged by guest `setrlimit` and an
  externally lowered host limit is seen and never raised; `f4-flake-probe` 52555421535 both
  runners SUCCESS — `lib_soundness` 3/3 pass both, `rlimit_data_probe` rc 0
  (`setrlimit_data_1GiB rc=-1 errno=22`, 4 GiB reserved); `f4-fork-runtime` 52555436070 (26.04)
  SUCCESS — `xsh.suite.crate.xsh-fuzz.v1` 36 passed + 1 failed = the oracle-failing
  `signed_zero_…` ID (37/37 oracle parity, `soundness::*` 20/20), `xsh.suite.crate.xsh.v1`
  3736 passed / 2 failed (stable gaps).
- Coordinator: merge the two fork branches into fork master, update the combined candidate to
  include xnu `2d072333` (the `9ca854f33c` artifact carries the earlier `039e0176` whose
  fixed-mapping check mis-parsed `/proc/self/maps` hex addresses and DIFFs `rlimit_data` on
  `map_limit_15g_ok`/`exec_child_8g_ok`), then run the both-runner matrix.

## F4-15 guest environment gaps (lane F4-15)

Record, evidence and policy list: `F4-15-environment-gaps.md`. Fork FIFO poll fix
(`darling-xnu 7cfcd718`, ledger 0010) pinned at fork `160e90384c` (build run 52518482390);
guest tool staging (pinned Darwin cargo 1.100.1, CPython 3.15.1, git 2.56.0, pgrep wrapper)
lives in `run_suite.py` (`--stage-guest-tools` / `--guest-tools-smoke`, called from
`candidate_run.sh`; only for `xsh.suite.rust.integration.v1` and `xsh.suite.scripts.top.v1`,
nothing in the runtime).
Verified on fork `ccab82973e` (run 52534184849): integration 341 passed / 1 failed
(`libc_hygiene` and `unix_pid1_wake_descriptor…` pass); on fork `d91fda7dfd` (+ `darling-dyld`
`426d5164`, run 52535487259) `signal_storm_oracle_rejects_a_descendant_that_escapes_cleanup`
passes too (341/1, the remaining failure the signal_storm timing flake). Owner/policy items:
`scripts.top` `run.xsh` exec-format (upstream Darling execve text-without-shebang extension),
`hook_release` readable-process population (4 uid-1001 processes; image LaunchAgents are
demand-only), `sync_fresh_home` 5 failed tasks (F4-08), `scripts.top` small-eval-stack.
PR #48 merged at main `20f77ded`; acceptance matrix 52545416787 (24.04 integration 341/1 with
all three env IDs passing; scripts.top 5222/3) and v3 matrix 52562302086 are recorded in the
doc (§5).

## F4-16 descriptor isolation (lane F4-16)

Owner steering (2026-12-29): internal descriptor isolation properly — guest descriptor allocation,
lookup, duplication and inheritance must distinguish internal runtime descriptors from
application-owned ones (not just hide them from directory enumeration). Doc:
`F4-16-descriptor-isolation.md`. Fork branches (based on the combined candidate 6bbcd644 / xnu
2d072333): `darling-xnu fix/f4-16-fd-isolation-v3` (`4be89a63a292`), `darling
fix/f4-16-fd-isolation-v3` (`5714532e039d`, pins xnu `4be89a63a292`). Program descriptor space is
`0..10239` (`OPEN_MAX`); Darling's own descriptors (per-thread RPC socket, lifetime watch, vchroot
prefix, mount table, libkqueue backing descriptors) live at `10240..16383`; libsystem_kernel
translates/refuses them at every fd-taking and fd-producing syscall entry, hides them from
`/dev/fd`, `/proc/<pid>/fd` listings and `/dev/fd/<n>`/`/proc/<pid>/fd/<n>` lookups; libkqueue is
rebuilt on incremental builds and its hires kevent wait uses a ppoll ext. Probe:
`qualification/repro/fd_isolation.c` (baseline run 52542442805 fails 26 checks); freeze gate on
`xsh.suite.crate.{xsht,oxish-client,xsh}.v1`, `xsh.suite.scripts.stdlib.v1` pending the fork pin
and both-runner qualification.

Regression found and fixed (v4 candidate `a0ed8616`, build 52580872159, failed the broad gate
52584015590): the rebuilt dyld exposed an interaction with the `RLIMIT_NOFILE` clamp — libkqueue
sized its kqueue map (`kqmap`) from `getrlimit(RLIMIT_NOFILE).rlim_max`, now clamped to
`OPEN_MAX` (10240), so the internal libdispatch kqueue number (>= 10240) failed
`map_insert` and `___darling_kqueue_internal()` returned -1; libdispatch's `__dispatch_kq_create`
hit its `brk #1` and every daemon died at startup (see doc §7). Fix: `laputa-systems/darling-libkqueue`
(new fork) `fix/f4-16-kqmap-internal` `55e313da5a84` (`get_fd_limit()` 65536 under `DARLING`),
pinned by `laputa-systems/darling` `fix/f4-16-isolation-v5` `2080dd081264` (on `a0ed8616`).
Build 52619928820 on `2080dd081264`: container `/bin/sh` exit 0 (5/5, 7–10 s), 0
exception_triage_thread(6 in the debug log, `fd_isolation` probe 81 PASS / 0 FAIL. Campaign
main PR #61 (`05dc56a64`) adds the libkqueue fork URL map, the XSH submodule fetch entry point
(`tools/runtime/fetch_submodules.xsh`) and the libkqueue->libsystem_kernel relink target.
Promotion candidate remains `1d11e306`; F4-16 v5 rebases on the promoted fork master, then the
both-runner gate.

Final state: v7 promoted as runtime-dev-bfa7cf04 — `laputa-systems/darling` master `bfa7cf04eb24`
(parent `1d11e306`), pins xnu `accc18a5b5b7` (anonymous `mmap` fd read as Mach VM flags, §8) and
libkqueue `55e313da5a84`. Both-runner re-gate 52720379449 on build 52717584706 matches the
baseline except the known flake classes (`fd_isolation` 90/0 both runners, oxish-client 124/0/5,
hook_notices/libc_hygiene pass). Doc §9 records the pre-existing xsh spawn descriptor flake
(`native_xsh_net_runtime_descriptors_do_not_survive_exec`), not F4-16-attributable.


## F4-18 XSH revision advance and oracle epoch advance (lane F4-18, 2026-12-29)

Owner steering (via Chief of Staff): qualify and merge XSH PR #1815, then advance the frozen XSH
workload revision from `cbfcff17` to `df05e890` and establish a new native oracle. The oracle host was upgraded in place
(27.3/26C62 → 27.3.1/26C91); the owner approved the epoch advance `darwin27.3-26C62` →
`darwin27.3.1-26C91` (`oracle-epoch-darwin27.3-26C91.md`). Corpus re-pin, manifests, release
fixture, oracle re-record, baseline and the old-vs-new comparison are recorded in
`xsh-revision-cbfcff17-to-df05e890.md`; provenance in `campaign/provenance/repin-delta-xsh-rev.md`.
Old-epoch and old-revision receipts are preserved unedited under
`campaign/cases/oracle/archive/`; no further qualification cycles are run on `cbfcff17`.
Runtime pin, fork pins and the both-runner gate are untouched (captain's).

## F4-66 Hypervisor.framework stub for the c7b60060 XSH pin (lane hypervisor-stub, 2027-01-02)

The `c7b60060` pin's `darwin.hv` module links `-framework Hypervisor`; the
`runtime-dev-c6606824` guest shipped no `/System/Library/Frameworks/Hypervisor.framework`
and `toolchain/darwin-stubs` had no Hypervisor TBD, so #131 was reverted by #133 (main
`87fae967`). Doc: `F4-66-hypervisor-framework-stub.md`; ticket AMAC-75 (AMAC-68 notes the
revert and the re-land). Fork `laputa-systems/darling` `fix/f4-66-hypervisor-framework`
`3ce44e5ae8cd1fa37ec060e46fa4d987df779ce1` (parent fork master `c6606824`) adds a fail-closed
Hypervisor.framework: install name
`/System/Library/Frameworks/Hypervisor.framework/Versions/A/Hypervisor`, 21 `hv_*` exports
each returning `HV_UNSUPPORTED` (`0xfae9400f`), `hv_gic_*` absent (dlsym-resolved by callers).
Incremental build run 53247246516 (container-verified in sentry `f466`: framework present,
`c7b60060` release fixture runs the workload, stdout sha256 `6a39b667…`), full clean build
run 53248279557. Hosted `f4-qualify` run 53248256944 on `probe/hypervisor-stub` (`d364e4c2`
= lane branch with the `c7b60060` corpus re-applied) with the fork runtime: F4 gate **ok,
100/100 on both 26.04 and 24.04** (attempt 2 after rerunning two transient shards); the
`build.xsh_release.v1` cross-build and all `xsh.suite.*` / `xsh.release.*` cases pass on the
`c7b60060` corpus. The stub branch does not carry the F4-65 storm heads; promotion composes
`c6606824` + `98a7f41ab` (F4-65: xnu `7ae57755`, darlingserver `c03c3198`) + `3ce44e5a`.

Re-landed on main after the tenth promotion (`runtime-dev-7b8ff61d`, fork `7b8ff61dab` = `c6606824` + F4-65
storm heads `98a7f41ab` + F4-66 Hypervisor.framework stub `3ce44e5a`): the #131 revision was reverted by #133
because `runtime-dev-c6606824` shipped no guest `Hypervisor.framework`; the stub fixes that. Provenance of
the corpus remains as above (`c7b60060`, 13,414 test IDs, receipts re-recorded on sentry).

## XSH-781/XSH-782 revision advance and oracle host re-pin (lane xsh781-corpus-revision, 2027-01-02)

Owner steering (via Chief of Staff): advance the frozen XSH workload revision from `df05e890` to
`c7b6006068c183d49c1b57be0e878270c2543d17` (the first `origin/master` commit containing both the
XSH-781 fix `a600c573c` and the XSH-782 fix `9b84e4034`), regenerating the source archive
(24,142,661 B sha256 `43a97c37…`), re-freezing the 24 per-case manifests (+144 test IDs; 6 cases
changed), rebuilding the release fixture (24,557,344 B sha256 `27caad7c…`), extending the
strict-closure allowlist with `Hypervisor.txt` (21 `hv_*` symbols for the new
`-framework Hypervisor` link import) and re-recording the XSH oracle receipts. The native oracle
host `oracle` was unreachable; the owner approved re-pinning the native oracle host to `sentry`
(same macOS 27.3.1 build 26C91), recorded in `oracle-epoch-repin-sentry.md`; the epoch name
`darwin27.3.1-26C91` and identity digest are unchanged. Corpus re-pin, manifests, release fixture,
oracle re-record, baseline and the old-vs-new comparison are in
`xsh-revision-df05e890-to-c7b60060.md`; provenance in `campaign/provenance/repin-delta-xsh-781.md`.
Superseded `df05e890` receipts are preserved unedited under
`campaign/cases/oracle/archive/df05e890/`; no further qualification cycles are run on `df05e890`.
Runtime pin, fork pins and the both-runner gate are untouched (captain's).
