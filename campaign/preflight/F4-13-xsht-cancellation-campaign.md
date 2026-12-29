# F4-13 — xsht cancellation and process-family teardown campaign (lane F4-12)

Status: delivered (lane F4-12 finished; both-runner gate matrix run 52490510034 recorded at the
end). Acceptance commands below are the executable gate.

## Targets (frozen IDs)

- `xsh.suite.crate.xsht.v1` — both runners currently 639/641 (`638/641` on 26.04):
  - `integration::cli::isolated_files::each_ended_test_fails_by_name_and_the_rest_still_report`
  - `integration::cli::isolated_files::ordinary_selections_report_the_same_with_and_without_isolation`
- `xsh.suite.scripts.top.v1` — early abort on both runners (26.04 712 passed / 1 failed /
  4553 not_executed / 1 timed_out / 4 cancelled; 24.04 527 / 4738 not executed) with stderr
  `xsht: native test thread remains running after 6s of cancellation; process shutdown is
  required`; the triggering test is
  `tests/xsh/lint-typed-advice.xsh::test_list_any_union_advice_covers_closed_writes`
  (`TIMEOUT 2m6s`), after which xsht halts the run and the remaining tests are never admitted.
- `xsh.suite.scripts.stdlib.v1` — 24.04 aborts early (646 passed / 9 failed / 824 missing) for
  the same cancellation-abort mechanism; must run to completion once the abort is gone.

## Mechanism hypothesis (to be confirmed by the reproducer evidence)

1. **isolated_files / process-family teardown.** On macOS xsht's file supervisor leads its own
   session and `stop_descendants()` lists `proc_listpids(PROC_ALL_PIDS)` filtered by
   `getsid(pid) == session`, SIGKILLs every member and requires the listing to drain within
   `GRACE` (2 s). On XNU an orphan whose parent is gone is reaped by the kernel, so a SIGKILLed
   descendant disappears at once. Under Darling (nonroot mode, launchd is
   `PR_SET_CHILD_SUBREAPER`) the orphan is reparented to launchd and stays a zombie until
   launchd reaps it; Darling's launchd only calls `jobmgr_reap_orphans()` after one of its own
   jobs is reaped or every 5 s (`orphan_reap_timer`). `proc_listpids` keeps listing the zombie and
   `getsid()` still answers its session, so `stop_descendants()` times out after 2 s →
   `timed out stopping isolated file descendants` → the file supervisor exits 126 → the rest of
   that file's tests are `not_executed`.
2. **scripts.top / scripts.stdlib cancellation abort.** A script test times out (the lint test
   spawns ~18 guest `xsht` children; under Darling its total run exceeds the 120 s per-test
   limit). The native test thread must then unwind within `TIMED_OUT_TEST_GRACE` 5 s (+1 s
   forced). The stall is in the evaluator's wait for a spawned child / its output (to be
   pinned by the reproducer's process/thread/syscall capture); when it does not unwind, xsht
   records `native test thread remains running after 6s of cancellation; process shutdown is
   required`, halts the run and marks every remaining test `not_executed`.

## Findings (evidence)

1. `iso_orphan` (run 52452420366, pinned runtime `runtime-dev-029e442b`): the frozen
   `each_ended_test_fails_by_name_and_the_rest_still_report` fixture fails exactly as in the matrix:
   outcomes `a_pass` passed, `b_abort` failed, `c_killed..h_pass` not_executed, `peer` passed;
   stderr `xsht: timed out stopping isolated file descendants` /
   `the file supervisor could not verify process-family cleanup (exit status: 126)`. The host
   sampler shows the two killed descendants as zombies with `ppid=<launchd>` (the nonroot
   subreaper) and `sid=<file supervisor session>` still listed across samples; xsht's
   `stop_descendants()` (2 s grace) times out. `probe_session` measures the same window.
   Fix 0007 (`laputa-systems/darling` `2e9f2310a9e0`): the launchd orphan reap timer runs every
   100 ms instead of 5 s (a `SIGCHLD` EVFILT_SIGNAL watch, `3e13f292e93b`, was tried and did not
   reap: sigexc does not handle SIGCHLD and libkqueue's signalfd filter only sees a signal
   blocked in every thread).
2. `ordinary_selections` (f4-xsh-debug run 52455215375, pinned runtime): the only difference
   between the ordinary and the isolated run is the traceback's `executable:` line:
   `/Volumes/SystemRoot/tmp/f4-01/xsh-src/.../xsht` (isolated `__test-file-worker`, whose
   `argv[0]` is `std::env::current_exe()`) vs `/tmp/f4-01/xsh-src/.../xsht` (ordinary). The host
   macOS 27.3 oracle shows `_NSGetExecutablePath` returns the path as invoked (relative paths
   against the canonical cwd, symlinks not resolved). Darling's execve passed mldr the
   vchroot-expanded path instead. Fix 0008 (`laputa-systems/darling` `891fe8683a5c` pinning
   `darling-xnu` `9aba0106b4a0`): execve passes the original path in `__mldr_execpath`; mldr uses
   it for the apple vector `executable_path=`.
3. `scripts.top` / `scripts.stdlib` cancellation abort: the timed-out test differs per run
   (`lint-typed-advice.xsh::test_list_any_union_advice_covers_closed_writes` in matrix run
   52422279555, `lint-remove-default-boundaries.xsh::test_redundant_remove_default_keeps_strict_dynamic_and_other_remove_contracts`
   on the fork runtime run 52454243492) — in both cases a `lint-*.xsh` test that spawns many
   `xsht` subprocesses through `run.capture` stays running past the 120 s per-test timeout, and
   the native test thread does not unwind within xsht's 5 s + 1 s cancellation grace
   (`test did not produce a result during bounded cancellation`). Other workers keep
   completing tests normally while it is stuck, so the stall is local to that thread/child.
   Reproducer: `spawn_storm` (`spawn_probe.c`: 8 concurrent threads x 30 rounds of `posix_spawn`
   of the verification `xsht` binary; every spawn must return within 2 s) and `top_storm`
   (parallel `lint-*.xsh` files under a short timeout; no cancellation abort). On the pinned
   runtime an unloaded `top_timeout` with a 1 s budget settles in 0.2 s (run 52455163077), so the
   matrix stall needs the concurrent-spawn conditions (or a sporadic fork/checkin hang) being
   probed here.

## Reproducer

`qualification/xsh/repro/` (see its `README.md` for every assertion):
- `run_repro.xsh` — XSH driver (scenarios `probe`, `iso_orphan`, `iso_ordinary`,
  `top_timeout`) running through `runtime/loader/loader.py` without the full corpus,
  launched by the workflow through the pinned XSH runtime bootstrap `tools/xsh-run` +
  `tools/xsh-runtime.lock` (`laputa-systems/xsh` release `cbfcff17`, the campaign pin).
- `host_sampler.c` — host-side sampler recording the guest process tree, per-thread
  states/wchan/syscall, signal masks, descriptors and `/proc/<pid>/status` per sample.
- `probe_session.c` — guest C probe of `proc_listpids(PROC_ALL_PIDS)` + `getsid` session
  membership, zombie visibility after SIGKILL of an orphan, thread info via
  `PROC_PIDLISTTHREADS`/`PROC_PIDTHREADINFO`.
- `repro_shim.c` — guest launcher (chdir to the fixture root / xsh-src).
- Workflow `.github/workflows/f4-xsht-cancel-repro.yml` (ubuntu-26.04-arm; optional
  fork-runtime artifact inputs).

## Executable acceptance

1. `python3 qualification/xsh/repro/run_repro.py --scenarios probe,iso_orphan,iso_ordinary,top_timeout ...`
   exits 0 on both runners (rubric: per-scenario PASS in `diagnostics/summary.json`).
2. Frozen case runs on both runners with the fork runtime:
   - `xsh.suite.crate.xsht.v1`: the two failing IDs pass (641 passed / 0 failed).
   - `xsh.suite.scripts.top.v1`: all 5,271 non-skipped IDs get a terminal outcome
     (`not_executed 0`), no stderr `native test thread remains running after 6s of cancellation`.
   - `xsh.suite.scripts.stdlib.v1` on 24.04 completes (no early abort / missing IDs).

## Status (2026-12-29, lane F4-12)

Fork fixes on `laputa-systems/darling` master (`d2607f7e8f5add8877f8c3fb6a15b51a85dc250b`,
incremental build run 52464449620, artifact `darling-runtime-arm64-d2607f7e8f...`):

- `2e9f2310a9` `fix(launchd): reap adopted orphans every 100 ms` (ledger 0007): fixes both
  `isolated_files` IDs. Verified on 26.04 in f4-fork-runtime run 52461898969:
  `xsh.suite.crate.xsht.v1` = 641 passed / 0 failed / 3 skipped (the two IDs pass).
- `891fe8683a` + `9aba0106` (ledger 0008): apple-vector `executable_path` = caller's path;
  fixes `ordinary_selections_report_the_same_with_and_without_isolation`.
- `d2607f7e8f` + `a363d6c6` (ledger 0009): `sigpending` reports only the calling thread's
  pending signals off the main thread, matching XNU's `ut->uu_siglist`; fixes the
  xsh signal-relay `rt_sigtimedwait` stall that caused
  `native test thread remains running after 6s of cancellation`. Reproducer scenario
  `corpus` (503 `tests/xsh/*.xsh` files, default 120 s timeout, sampler) went from aborting at
  856 passed to running ~2,800 tests (run 52465975589).

Reproducer (`qualification/xsh/repro/run_repro.xsh`, workflow
`f4-xsht-cancel-repro.yml`; gdb spin watcher installed by `install-gdb`):
- `probe`, `iso_orphan`, `iso_ordinary` pass on the fixed runtime (run 52465975589).
- `corpus`, `stdlib` fail on both runtimes still, for two remaining sporadic races:
  1. a pre-exec `posix_spawn` fork child stays in state R (userspace) for the whole run and
     holds its worker in the exec-pipe read; the other workers block on a spawn lock, three
     tests time out at 120 s and the run aborts at the cancellation grace. Run 52465975589
     sampler: `xsht-test-2231` worker in `anon_pipe_read` fd 11, child pid 29923 with
     inherited argv, `ppid=5294`, single thread, state R, 259 consecutive samples.
  2. xsht dies by SIGPIPE (status 141) mid-run: run 52469222270 aborted at test index 3485
     (`tests/xsh/process-duplex.xsh::test_duplex_early_exit_keeps_errors_separate_from_eof`
     writes stdin to a child that closed it); the same `duplex` scenario passed 13/13 in run
     52471046620, and a C probe (`sigprobe`, `signal(SIGPIPE, SIG_IGN)` + self-kill) passes,
     so xsht's Darwin SIGPIPE disposition is lost or bypassed intermittently.
- The spin watcher (`spin_watch()` in `run_repro.xsh`) runs gdb against a persistent
  single-threaded `xsht-test-*` child to capture the stalled backtrace.

Root cause of the SIGPIPE (status 141) deaths, found with `sigdiag` (run 52479811684) and
the `gdbwatch` scenario: the campaign compat library (`runtime/compat/src/execenv.c`,
`compat_spawn_common`) saved the caller's disposition for every signal named in
`POSIX_SPAWN_SETSIGDEF` that was not already `SIG_DFL`, set it to `SIG_DFL` in the calling
process around the real `posix_spawn` call, and restored it after the call returned. The
runtime already resets those signals in the spawned child (`sys_posix_spawn`'s fork child
loop), so the parent-side window was unnecessary. Evidence: `sigdiag latewrite`/`defpipe`
print the caller's raw `sig_handlers[SIGPIPE]` memory slot flipping 1 (SIG_IGN) -> 0
(SIG_DFL) and back for ~3-4 ms on every spawn that lists SIGPIPE in SETSIGDEF;
`gdbwatch`'s hardware watchpoint on `sig_handlers[13]` stops in `sys_sigaction`'s store
with the caller chain `__platform_sigaction -> libsystem_platform -> libdarwin27compat.dylib
(+0x5888)`; the `cow` mode proves the fork child's write to the slot is not visible in the
parent, so the write is the parent's own. Any other guest thread writing to a broken pipe
during that window is killed by SIGPIPE (xsht `write_stdin` after a child exits, piped
shells). Fix: PR #31 (commit `dc503e6`) removes the parent-side save/restore and its spawn
lock from `compat_spawn_common`; the `ignored` mask still drops SETSIGDEF signals so the
compat env replay does not re-ignore them; `runtime/compat/bin/libdarwin27compat.dylib` and
`binary.sha256` are rebuilt (`e8c7b8d8...`). `sigdiag spawncheck` verifies child
dispositions: plain (compat replay) -> PIPE=ignore HUP=ignore; SETSIGDEF{SIGPIPE} ->
PIPE=default HUP=ignore; SETSIGDEF{SIGHUP} -> PIPE=ignore HUP=default.

Verified on 26.04 with the fixed compat library (`main` after PR #31/#33, fork runtime
artifact build run 52464449620, `fork_sha d2607f7e8f...`):

- `f4-xsht-cancel-repro` run 52481564888 (`sigdiag,sigspawn,duplex`): all three pass;
  `sigdiag` latewrite/defpipe/nowrite/cow/directwatch/spawncheck/gdbwatch pass (gdbwatch
  sees only the initial `handler=1` store, no `1 -> 0` flip), `sigspawn` 7/7 modes,
  `duplex` 13/13 tests.
- `f4-fork-runtime` run 52480683005:
  - `xsh.suite.crate.xsht.v1`: 641 passed / 0 failed / 3 skipped (both `isolated_files`
    IDs pass).
  - `xsh.suite.scripts.top.v1`: **5217 passed / 8 failed / 53 skipped of 5278 IDs,
    not_executed 0, missing 0, timed_out 0, cancelled 0**, exit 1, 1283 s — the full
    frozen suite ran to completion (previously aborted at 815 passed with exit 141 SIGPIPE).
    The 8 failures are the pre-existing guest-environment gaps also seen in the `corpus`
    repro run: 3x `pgrep` missing (`process-failure-ownership`), `git` version missing
    (`checker-modules`), `garbage` script not an exec-format error (`run.xsh`), 2 timeouts
    (`scalar-routes-live-contexts`, `stage-deadlines`), `small-eval-stack`.
  - `xsh.suite.scripts.stdlib.v1`: in that job (run after the 21-minute top case) 3 FIFO
    tests in `stdlib/process.xsh` hit the 2-minute limit and the run stopped scheduling
    (`not_executed 278`, `cancelled 2`, exit 1). Rerun alone in run 52488002071:
    1363 passed / 19 failed / 213 skipped of 1596 IDs (`timed_out 1`
    `fs_prims::test_copy_file_sparse_always_turns_zero_blocks_into_holes`, missing 0,
    not_executed 0, cancelled 0), exit 1. The stderr `native test thread remains running
    after 6s of cancellation` line comes from that pre-existing sparse-copy timeout test
    and is also present in the run before the compat fix (52465978596); the repro `stdlib`
    run 52488006874 likewise completed all 1596 outcomes (1363 passed / 19 failed /
    1 timed_out).

Next: the both-runner gate (24.04 `xsht`/`top`/`stdlib`) needs `f4-qualify` dispatched by
the captain with `fork_runtime_run_id=52464449620` and
`fork_runtime_sha=d2607f7e8f5add8877f8c3fb6a15b51a85dc250b` on `main` (the fixed compat
library is part of the campaign checkout). The pre-exec posix_spawn child spin seen in run
52465975589 did not recur in corpus runs 52473434636 and 52473417975 (both completed
`run_finished`, 5217/5219 passed of 5278 outcomes); keep the gdb spin watcher armed.


## Both-runner gate matrix (f4-qualify run 52490510034, main `acb500c`, fork runtime `d2607f7e8f`, build 52464449620)

Dispatched 09:23:39Z; 28 jobs; both runs completed 10:05Z. Baseline regression sweeps: success
both runners. Aggregate gates: fail (expected — remaining gaps below). 104 cases per runner:
26.04 = 3 pass_cross, 54 pass_native, 14 pass_host, 23 pass_suite, 10 incorrect (matrix
52422279555: 22 / 11); 24.04 = 22 pass_suite / 11 incorrect (one flake: `oxish-client`).

Exact-ID outcome vs matrix 52422279555 (before the fork/compat fixes):

| suite | runner | 52422279555 (029e442b) | 52490510034 (d2607f7e8f + compat fix) |
|---|---|---|---|
| `xsh.suite.crate.xsht.v1` | both | incorrect 639/2 | **pass_suite 641/0/3** (both `isolated_files` IDs pass) |
| `xsh.suite.scripts.top.v1` | 26.04 | 712 passed / 4553 not_executed | **5219 passed / 6 failed / 53 skipped / 0 not_executed / 0 timed_out / 0 cancelled** |
| `xsh.suite.scripts.top.v1` | 24.04 | 527 passed / 4738 not_executed | **5219 / 6 / 53 / 0 not_executed / 0 timed_out / 0 cancelled** |
| `xsh.suite.scripts.stdlib.v1` | 26.04 | 1363/19/1 timed_out | 1363/19/1 timed_out (unchanged; sparse-copy timeout pre-existing) |
| `xsh.suite.scripts.stdlib.v1` | 24.04 | 646/9/824 missing (abort) | 1143/19/219 not_executed/1 timed_out/4 cancelled — runs further but still aborts (same sparse-copy cancellation stderr) |
| `xsh.suite.rust.integration.v1` | 26.04 | 338/4 | 339/3 (three env gaps only) |
| `xsh.suite.rust.integration.v1` | 24.04 | 338/3/1 missing | 338/4 (`signal_storm_leaves_no_orphans…` flake) |
| `xsh.suite.rust.xshi_parity.v1` | both | 371/6 | 372/5 |
| `xsh.suite.crate.xsh.v1` | 24.04 | 3734/4 | 3736/2 |
| `xsh.suite.crate.oxish-client.v1` | 24.04 | pass_suite 124 | incorrect 123/1 `descriptors::connections_that_fail_or_close_release_their_descriptors` (26.04 pass; rerun below) |

`scripts.top` remaining 6 failed IDs (identical both runners, pre-existing guest-environment
gaps, same as the lane's f4-fork-runtime run 52480683005): `checker-modules::test_imported_process_body_facts_reach_compact_lowering`
(git), `process-failure-ownership::{test_early_consumer_exit_leaves_no_children_or_descriptors,
test_partial_input_and_output_leave_no_children_or_descriptors,
test_repeated_failed_spawns_leave_no_children_or_descriptors}` (pgrep missing),
`run.xsh::test_run_targets_that_cannot_execute_fail_with_distinct_kinds` (exec-format),
`small-eval-stack::test_a_script_is_prepared_under_a_small_main_stack_limit` (timeout).
`scripts.top`'s error summary also lists 11 total differing outcomes (6 failed + 5 oracle-passed
IDs that were skipped here).

Cleared by the F4-13 work: both `isolated_files` IDs (0007 launchd orphan reap, 0008
executable_path), the `scripts.top` early abort on both runners (0009 sigpending + compat SIG_DFL
spawn race fix PR #31), 24.04 `crate.xsh` 2 IDs, 1 `xshi_parity` ID, 1 integration ID.

### oxish-client rerun on 24.04 (shard job rerun, attempt 2)

`rust-crates-rest` shard job rerun (attempt 2, `162410188437`): `xsh.suite.crate.oxish-client.v1`
**pass_suite 124 / 0** — the attempt-1 `descriptors::connections_that_fail_or_close_release_their_descriptors`
failure was a flake (it passes on 26.04 and in all earlier matrices). The rerun's same job flaked
on the long-known `xsh.suite.crate.xsh-root.v1` journal SIGSEGV class (`run journal exit_code=139`,
3 `journal::an_interrupted_replacement_*` missing, same flake recorded in `F4-state.md` matrix
validation v3 for 24.04). Net 24.04 `rust-crates-rest` shard: `oxish-client` pass, `xsh-root`
journal flake (not a candidate regression).
