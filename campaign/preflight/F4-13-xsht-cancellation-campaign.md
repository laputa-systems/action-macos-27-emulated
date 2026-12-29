# F4-13 — xsht cancellation and process-family teardown campaign (lane F4-12)

Status: open (lane F4-12). Reproducer and fork fix in progress; acceptance commands below
are the executable gate.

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
