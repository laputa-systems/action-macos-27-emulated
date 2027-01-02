# F4 qualification record (matrix run 52142550728 at `6fb6914`, 2026-12-27T19:05Z)

Candidate: main `6fb691423367` (compat dylib `sha256 c1053498…`; final doc at `db1e674`+), page-size scope
`partial-tracked-mappings-v1`). Matrix run **52142550728** (`f4-qualify.yml`, 15 shards ×
`ubuntu-26.04-arm` and `ubuntu-24.04-arm`, baseline sweeps, aggregate gate). Suite manifests and
oracle receipts unchanged (frozen).

## Gate result

- Mandatory F4 gate: **fail** — see the failing case list below (Darling capability gaps remain).
- Host-provisioning status (reported alongside, gate `HP`, owner decision `adc08ab1`):
  `usr.suite.sync_fresh_home.v1` `incorrect` on both runners (6 tasks fail; F4-08).
- F1–F3 baseline regression sweeps: `success` on both runners (no accepted case regressed).

Note (2027-01-02, owner answers in `campaign/preflight/owner-decisions.md` commit `f4ee76a`;
`campaign/preflight/native-oracle-split.md`): the two remaining non-policy F4 gaps
`xsh.suite.crate.xsh.v1::xsh::modules::fs::tests::an_atomic_write_reaches_a_name_whose_cut_would_split_a_character`
(APFS 255 UTF-16 code units vs Linux 255 bytes) and
`usr.suite.hook_release.v1::mail::session::platform::tests::matches_ps_for_every_readable_process`
(Option B) are recorded in `campaign/cases/native-oracle-scope.tsv` as native-oracle coverage. The
frozen cases, manifests and oracle receipts are unchanged; `make gate PHASE=F4` reports them in
`native_oracle` alongside `host_provisioning`, does not fail on listed IDs, and every other ID
stays required (expected F4 100/100 on 26.04 once the candidate qualifies; 24.04 differs only by
the F4-52 storm residual).

## Per-case results (candidate 6fb6914, compat c1053498)

| case | 26.04 | 24.04 | notes |
|---|---|---|---|
| xsh.release.pipeline.v1 | pass_suite | pass_suite | release pipeline/strict closure |
| xsh.release.native_hardware.v1 | pass_suite | pass_suite | exact Linux artifact executed on Apple hardware |
| xsh.release.parity.v1 | pass_suite | pass_suite | |
| xsh.suite.rust.ambient_fs_policy.v1 | pass_suite (2) | pass_suite (2) | |
| xsh.suite.rust.core_compat_boundaries.v1 | pass_suite (14) | pass_suite (14) | |
| xsh.suite.rust.core_compat_extra.v1 | pass_suite (40+2 skip) | pass_suite (40+2 skip) | F4-05 PTY/fs compat |
| xsh.suite.rust.fs_transfer.v1 | pass_suite (85) | pass_suite (85) | F4-05 + fileio errno fix |
| xsh.suite.rust.xshi_cli.v1 | pass_suite (16) | pass_suite (16) | F4-05 + exfat resolve fix |
| xsh.suite.rust.linux_priv.v1 | pass_suite (0) | pass_suite (0) | exclusion, 0 IDs |
| xsh.suite.rust.symbol_plateau.v1 | pass_suite (1) | pass_suite (1) | |
| xsh.suite.rust.xshi_parity.v1 | incorrect (368 passed / 9 failed) | incorrect (368 / 9) | Darling-side IDs (below) |
| xsh.suite.rust.integration.v1 | incorrect (332 passed / 9 failed / 1 missing; rc124 case cap) | incorrect (332 / 9 / 1) | 9 IDs + hanging `unix_connect_stream_full_backlog_is_refused_at_once` |
| xsh.suite.crate.oxish-client.v1 | pass_suite (124+5) | pass_suite (124+5) | |
| xsh.suite.crate.xsh-fs.v1 | pass_suite (61) | pass_suite (61) | F4-07a alt-stack reclaim |
| xsh.suite.crate.xsh-root.v1 | pass_suite (31) | pass_suite (31) | |
| xsh.suite.crate.xshi.v1 | pass_suite (360) | pass_suite (360) | F4-07a proc.c EPERM |
| xsh.suite.crate.xsh-allocator.v1 | pass_suite (46) | pass_suite (46) | |
| xsh.suite.crate.xsh-archive.v1 | pass_suite (107) | pass_suite (107) | |
| xsh.suite.crate.xsh-fuzz.v1 | incorrect (33 / 4 failed; retry 34/3) | incorrect (34 / 3 failed) | generator/soundness IDs |
| xsh.suite.crate.xsh-net.v1 | incorrect (40 passed, 33 missing; rc141 SIGPIPE abort) | pass_suite (73) | 26.04 abort flaky: targeted retry 52153237097 at 6fb6914 gives pass_native 73/73 |
| xsh.suite.crate.xsh-registry.v1 | pass_suite (29) | pass_suite (29) | |
| xsh.suite.crate.graviola-cpu.v1 | pass_suite (2) | pass_suite (2) | |
| xsh.suite.crate.xsh.v1 | incorrect (3736 / 2 failed) | incorrect (3732 / 5 failed / 1 missing) | guest-image/semantics IDs; 24.04 extra flaky |
| xsh.suite.crate.xsht.v1 | incorrect (638 / 3 failed) | incorrect (639 / 2 failed) | `isolated_files` ×2 (+1 on 26.04) |
| xsh.suite.scripts.spec.v1 | pass_suite (79) | pass_suite (79) | |
| xsh.suite.scripts.stdlib.v1 | incorrect (645 passed, 10 failed, 824 missing; rc141 SIGPIPE abort) | incorrect (1361 passed / 20 failed / 1 timed_out) | 26.04 matrix run aborted (flaky: targeted retry 52153237097 gives 1092 passed / 20 failed / 278 not executed, rc1); 24.04 full |
| xsh.suite.scripts.top.v1 | incorrect (760 passed / 2 failed / 4505 not executed) | incorrect (666 passed / 1 failed / 4599 not executed) | xsht early abort after cancellation hang |
| usr.suite.hook_release.v1 | incorrect (58/59) | incorrect (58/59) | `matches_ps_for_every_readable_process` — population (below); now native-oracle coverage |
| usr.suite.hook_notices.v1 | pass_suite | pass_suite | |
| usr.suite.library_bootstrap.v1 | pass_suite | pass_suite | |
| usr.suite.sync_fresh_home.v1 (host-provisioning) | incorrect | incorrect | 6 tasks; F4-08 |

## Known failing IDs and root causes

### xsh.suite.rust.xshi_parity.v1 (9 IDs, Darling-side)
`builtins::{bg_is_not_a_builtin, pipeline_reports_a_missing_stage_while_the_job_runs,
pipeline_stage_that_stops_itself_suspends_the_whole_job, pipeline_suspend_and_resume_keeps_job_owned,
pipeline_suspend_and_resume_retains_every_stage}`, `catchup::{git_log_pages_on_a_converged_terminal,
single_command_sees_one_terminal_for_all_standard_streams}`, `fs::native_fs_broken_stderr_cancels_bounded_work_and_keeps_the_prompt_usable`,
`scenarios::exit_code_wraps_modulo_256` — job-control stop/resume + wait status (`waitid`
si_status masking, continuation), `/dev/pts` vs `/dev/ttysNNN`, no `/usr/bin/bg`, git pager; proposal
`runtime/fs/darling-patch/README.md` #11–#14. (Down from 27 at F4-05, 368 at `aab0e4f`.)

### xsh.suite.crate.xsh.v1 (2 IDs) / xsht (2–3 IDs) / xsh-fuzz (3–4 IDs) / scripts.top / stdlib
- `xsh::modules::fs::tests::an_atomic_write_reaches_a_name_whose_cut_would_split_a_character` — Darling fs.
- `xsh::runtime::process::tests::child_close_preserves_redirection_order_and_parent_stdio` — the test
  spawns `/usr/bin/python3`, absent from the guest image.
- `integration::cli::isolated_files::*` — xsht supervisor process-family cleanup
  (`timed out stopping isolated file descendants`; needs `proc_listpids`/session details).
- `xsh-fuzz` generator/soundness tests (Darling-side semantics; identified at `36427f2`+).
- `scripts.top` early abort after the xsht cancellation hang (`native test thread remains running
  after 6s of cancellation`); `scripts.stdlib` git tests (`xcrun: cannot find tool 'git'`), pty/process/
  fs ids as recorded in F4-07-runtime-gaps.md.
- `xsh-net`/`scripts.stdlib` 26.04 rc141 (SIGPIPE) aborts in the matrix run: not stable — a targeted
  retry at `6fb6914` (run 52153237097, 26.04, only these three cases) gives `xsh-net` pass_native
  73/73 and `stdlib` 1092 passed / 20 failed / 278 not executed (rc 1, no SIGPIPE abort).
  Load-/concurrency-sensitive xsht SIGPIPE death (128+13) when many cases share a job under heavy
  runner load; to be diagnosed (re-run `stdlib` alone and with cancellation tracing).

### usr.suite.hook_release.v1 — Darling process population with Darwin-faithful proc_pidinfo
`mail::session::platform::tests::matches_ps_for_every_readable_process` needs ≥6 processes whose
full `proc_bsdinfo` record is readable. Guest evidence (run 52141511634): guest user is
`uid=1001(runner)`, `ps` lists 22 Darling processes of which only 3 are uid 1001 (`shellspawn`,
`/bin/sh`, `ps`) — the system `launchd` and its agents run as uid 0. With `src/proc.c` applying
Darwin's EPERM rule for other-user `PROC_PIDTBSDINFO` (required by
`xsh.suite.crate.xshi.v1::...::ancestry_passes_through_a_process_of_another_user`, and verified
360/360), only 3 records are comparable. Before `proc.c` the usr test passed only because Darling
returned other-user full records (which the xshi test rejects). Resolution: run the per-user
session as the user (upstream 20a5aba launchd fix in the newer/fork runtime, retiring the
`launchd.c` shim) — D2/D4 work, not a compat change.

### xsh.suite.rust.integration.v1 (9 failed + 1 missing, both runners)
`libc_hygiene::no_migratable_libc_calls`; `runtime::pipeline_job::*` 4 IDs
(`pipeline_job_reports_exit_while_another_stage_stays_stopped`,
`pipeline_job_stop_of_one_stage_stops_its_running_peer`,
`pipeline_job_stops_and_resumes_three_stages`, `pipeline_job_stops_and_resumes_two_stages` —
job-control); `runtime::signal_storm::signal_storm_oracle_rejects_a_descendant_that_escapes_cleanup`;
`runtime::unix_*` 3 IDs (`unix_pid1_wake_descriptor_preserves_bytes_and_validates_readiness`,
`sigterm_mid_frame_runs_cleanup_and_closes_the_socket`,
`unix_stream_signal_during_deadline_wait_closes_peer`); missing:
`runtime::unix_connect_stream::unix_connect_stream_full_backlog_is_refused_at_once` (hangs; case
hits its 3600 s rc124 cap). Down from 146 failed / 1 missing at `aab0e4f` (the earlier
`os_*`, `poll_fds_*`, `prepared_cache_*`, `net_module_*` clusters now pass). Darling-side.

## Follow-up lanes
- F4-07 (runtime gaps; F4-07a/07b merged), F4-08 (host-provisioning), F4-09/10/11 (fork compliance,
  newer-upstream qualification, upstream patch series) — see `darling-fork-plan.md`.
