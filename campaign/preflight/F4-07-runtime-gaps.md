# F4-07 — XSH Rust integration/socket/PTY capability gaps (opened 2026-12-27)

Filtered hosted diagnostics at main `c024d3c1` (run 52119790358 `runtime::os::` and 52119795787
`runtime::modules::net` on ubuntu-26.04-arm): the `os_*` (16 IDs) and `net_module_*` (10 IDs)
clusters that failed at `aab0e4f` now pass in the Darling guest; the integration failures at
`aab0e4f` were a cascade from the XSH macOS TLS platform-verifier hang, fixed by
`SSL_CERT_FILE=/etc/ssl/cert.pem` (004d9a2).

Remaining known integration gap:
- `integration::runtime::unix_connect_stream::unix_connect_stream_full_backlog_is_refused_at_once`
  hangs in the Darling guest (filtered run 52119793016 never finished; the test was missing from
  the 3600 s integration run at `aab0e4f`). The test listens with backlog 0 and loops blocking
  `UnixStream::connect` until connect is refused; on macOS a connect to a full AF_UNIX backlog is
  refused at once (ECONNREFUSED), on Darling's Linux socket layer the blocking connect waits.
  Capability: Darwin AF_UNIX backlog behaviour (`connect` refusing at once when the backlog is
  full). Fix in darlingserver or a compat socket interposer with a convergence row.
- `integration::libc_hygiene::no_migratable_libc_calls` failed at `aab0e4f`; needs re-check at the
  current SHA (source-scan test, expected independent of the guest).

`xsh.suite.rust.xshi_parity.v1` (368/377 failing at F4-05 head `11e6f5e`): the ptytest scenarios
over PTYs; tracked with F4-05 (PTY capability) since it is the same terminal layer as
`core_compat_extra::pty::*` (now passing at `11e6f5e`) and `xshi_cli::terminal_storm::*` (now
passing at `11e6f5e`).

`xsh.suite.scripts.stdlib.v1` at `6c7d1cc`: 1149 passed / 39 failed / 213 skipped. Clusters seen in
the log: git passthrough tests (`xcrun: error: cannot find tool 'git'` — Darling `xcrun` cannot
resolve `git`), PTY tests (env_*/cp_update prompts — F4-05), fs tests (copy_file sparse/fifo,
watch recursive, fcTL durability), and 2-minute timeouts (process_prims unix_exec, fs_prims
copy_file fifo). To be triaged in F4-07 after the next full matrix.

## F4-05 delivered (main `0208392`) — remaining `xshi_parity` IDs (Darling-side)

`xsh.suite.rust.fs_transfer.v1` (85/85), `xshi_cli.v1` (16/16) and `core_compat_extra.v1`
(40/40 + 2 oracle skips) pass in the Darling guest after the F4-05 compat work
(`runtime/compat/src/{acl,xattrfds,fsmeta,clone,exfat,locale}.c`, `termios.c`, `xsh.c`,
`pagesize.c`; dylib sha256 `a5b1d500f56e728a82092733859599ef8188d2dd7e6adf15975aa0434dc9583d`).
`xshi_parity.v1` is 350/377; the remaining 27 IDs need Darling/darlingserver or runtime-image
work (upstream proposals in `runtime/fs/darling-patch/README.md` #11–#14; no compat hack added):

- job control stop/resume (24 IDs): `builtins::{a_stopped_pipeline_continued_from_outside_waits_for_fg, all_external_stopped_pipeline_discards_the_remaining_list, bg_is_not_a_builtin, confirmed_exit_with_a_stopped_job_keeps_the_requested_status, exit_twice_with_a_stopped_job_exits, fg_drops_the_rest_of_a_stopped_and_or_list, fg_reaps_a_stopped_command_killed_from_outside, forced_exit_with_a_stopped_pipeline_leaves_no_stage_behind, pipeline_reports_a_missing_stage_while_the_job_runs, pipeline_stage_that_stops_itself_suspends_the_whole_job, pipeline_suspend_and_resume_keeps_job_owned, pipeline_suspend_and_resume_retains_every_stage, second_ctrl_z_is_refused_and_the_first_job_stays_resumable, stopped_pipeline_discards_the_remaining_list}`, `catchup::{occupied_job_slot_restores_new_job_terminal_modes_before_continuing}`, `editor::{osc133_suspended_job_and_fg_emit_completion_markers, repeated_stop_resume_preserves_command_boundaries}`, `forced_exit_terminates_a_stopped_job`, `fs::native_fs_ctrl_z_is_ignored_during_copy_and_external_job_control_still_works`, `pickers::process_picker_can_kill_a_suspended_child_and_fg_reaps_it`, `scenarios::{ctrl_d_with_a_suspended_job_warns_before_forcing, exit_with_a_suspended_job_warns, job_suspend_and_resume}` — `waitid` si_status stopped/continued swapped (19/18 vs Darwin 18/19), wait status stop signal 17 vs 18; real foreground flow never yields a stopped-job prompt (#14).
- runtime image gaps: `builtins::bg_is_not_a_builtin` (no `/usr/bin/bg`; #11), `scenarios::exit_code_wraps_modulo_256` (Darling waitid masks si_status to 8 bits, Darwin reports 300; #12), `catchup::single_command_sees_one_terminal_for_all_standard_streams` (`tty` prints `/dev/pts/0` vs Darwin `/dev/ttysNNN`; #13).
- `catchup::git_log_pages_on_a_converged_terminal`, `fs::native_fs_broken_stderr_cancels_bounded_work_and_keeps_the_prompt_usable` — pager/stderr PTY behaviours (git/less in guest).

## Matrix v4 (run 52142550728 at `6fb6914`, compat `c1053498`) open items

- `xsh.suite.rust.integration.v1` 332 passed / 9 failed / 1 missing on both runners:
  `libc_hygiene::no_migratable_libc_calls`, `runtime::pipeline_job::*` 4 IDs (job control),
  `runtime::signal_storm::signal_storm_oracle_rejects_a_descendant_that_escapes_cleanup`,
  `unix_*` 3 IDs (pid1 wake descriptor, sigterm mid-frame cleanup, signal during deadline wait);
  missing: `unix_connect_stream_full_backlog_is_refused_at_once` (hangs; rc124 case cap).
- `xsh.suite.rust.xshi_parity.v1` 368 passed / 9 failed (job control, /dev/pts naming, bg,
  git pager, waitid masking — proposals #11–#14).
- `xsh.suite.crate.xsh.v1` 3736/2 (26.04) — `an_atomic_write_reaches_a_name_whose_cut_would_split_a_character`,
  `child_close_preserves_redirection_order_and_parent_stdio` (spawns `/usr/bin/python3`, absent
  in the guest image); 24.04 showed 5 failed + 1 missing (flaky).
- `xsh.suite.crate.xsht.v1` 638/3 (26.04), 639/2 (24.04) — `integration::cli::isolated_files::*`
  (xsht supervisor `timed out stopping isolated file descendants`).
- `xsh.suite.crate.xsh-fuzz.v1` 33/4 (26.04), 34/3 (24.04) — generator signed-zero witness and
  soundness metamorphic/reference-evaluator IDs.
- `xsh.suite.scripts.top.v1` — 26.04 760 passed / 2 failed / 4505 not executed; 24.04 666 / 1 /
  4599 not executed; xsht aborts after the cancellation hang (`native test thread remains running
  after 6s of cancellation`); remaining IDs: `mixed-coverage-cli.xsh::test_mixed_scalar_cli_observations_match_forced_frames`,
  `narrowing-loop-back-edges.xsh::test_a_loop_ends_a_narrowing_that_its_body_overwrites`,
  `native-path-arguments.xsh::test_path_literals_and_compound_argv_keep_native_bytes`,
  `prepared-cache-signature-corpus.xsh::...`, `rank1-inference.xsh::...`, `small-eval-stack.xsh::test_a_script_is_prepared_under_a_small_main_stack_limit`.
- `xsh.suite.scripts.stdlib.v1` 24.04 1361 passed / 20 failed / 1 timed_out; failing clusters:
  git 9 (`xcrun: cannot find tool 'git'`), `fs_durability`, `fs_watch`, `process_command_env`,
  `unix_listen`, compression timeout, etc.
- 26.04 `rc141` (SIGPIPE) aborts of xsht in the matrix `rust-crates-xsh` / `scripts-stdlib` jobs:
  flaky — targeted retry 52153237097 at `6fb6914` (26.04) gives `xsh-net` pass_native 73/73 and
  `stdlib` 1092/20/278 not executed (rc1); load/concurrency-sensitive, diagnose separately.
- `usr.suite.hook_release.v1` 58/59: `matches_ps_for_every_readable_process` needs a per-user
  process population (see F4-qualification.md); root fix is the per-user launchd in the newer
  upstream runtime (D2/D4).
