# xsht cancellation and process-family teardown reproducer (F4-13, lane F4-12)

Standalone deterministic reproducers for the two xsht cancellation failures recorded in
`campaign/preflight/F4-13-xsht-cancellation-campaign.md`. They run without the full XSH corpus
through `runtime/loader/loader.py` in the Darling guest and record the host-side process tree
(guest processes are Linux processes), per-thread states, open descriptors, signal masks and
current syscall/wchan of every guest process while each scenario runs.

## Files

| file | role |
|---|---|
| `run_repro.xsh` | XSH driver (subcommands `install-runtime`, `setup`, `build`, `run`); orchestration runs on the pinned XSH runtime (`tools/xsh-run`, `tools/xsh-runtime.lock`) |
| `probe_session.c` | guest C probe: `proc_listpids(PROC_ALL_PIDS)` + `getsid` session membership (xsht's `session_members`), orphan/SIGKILL zombie visibility, `PROC_PIDLISTTHREADS`/`PROC_PIDTHREADINFO` thread states |
| `repro_shim.c` | guest launcher shim (chdir to the fixture root or `/tmp/f4-01/xsh-src`) |
| `host_sampler.c` | host sampler written to `diagnostics/<scenario>/proc-samples.txt`: every process per sample, plus threads (state/wchan/syscall), signal masks, descriptors and syscall of the runtime and staged guest processes |

Workflow: `.github/workflows/f4-xsht-cancel-repro.yml` (ubuntu-26.04-arm; optional
fork-runtime artifact inputs `fork_runtime_run_id`/`fork_runtime_sha`; `scenarios`;
`top_timeout`; `timeout`).

## Scenarios and exact assertions

- `probe` — runs `probe_session` in the guest. Asserts every round's SIGKILLed orphan leaves
  the session listing within xsht's `GRACE` (2000 ms); prints the observed latency per round.
  On the unfixed runtime the orphan stays a zombie until launchd's 5 s orphan timer fires.
- `iso_orphan` — the frozen `integration::cli::isolated_files::
  each_ended_test_fails_by_name_and_the_rest_still_report` fixture run as the test runs it
  (`xsht test tests/ --events-jsonl <root>/events.jsonl --isolate-files`, child `TMPDIR` set to
  the fixture's `tmp/`). Asserts the nine `case_finished` outcomes equal the frozen oracle
  (`a_pass` passed, `b_abort`/`c_killed`/`d_told_to_stop`/`g_failure` failed, `e_timeout`
  timed_out, `f_skip` skipped, `h_pass` passed, `peer` passed), loader rc 1, no
  `timed out stopping isolated file descendants` / file-supervisor cleanup token,
  `orphan.pid` was written and the fixture `tmp/` is empty.
- `iso_ordinary` — the frozen `integration::cli::isolated_files::
  ordinary_selections_report_the_same_with_and_without_isolation` fixture with the child
  `TMPDIR` at the fixture's `tmp/`. Asserts for all nine selections that the isolated run's
  (rc, duration-stripped stdout, stderr) equals the ordinary run's, the rc equals the expected
  status and `tmp/` is empty after each; `--keep-temp e_pass --isolate-files` exits 0 and
  leaves exactly one directory.
- `top_timeout` — `tests/xsh/lint-typed-advice.xsh::
  test_list_any_union_advice_covers_closed_writes` (the `scripts.top` timeout) with
  `--jobs 1 --timeout <top_timeout>s` and one guard test from
  `tests/xsh/lint-unused-export.xsh` after it. Asserts the timed-out test settles as
  `timed_out`, stderr has no `native test thread remains running after` cancellation abort,
  and the guard test still runs and passes.
- `spawn_storm` — `spawn_probe.c` (8 concurrent threads × 6 rounds of `posix_spawn` of the
  verification `xsht` binary): asserts every spawn returns and none takes longer than 2000 ms
  (`spawn_probe done: ... slow=0 ...`). Exposes the parent-side waits in Darling's
  `posix_spawn`: the unbounded per-fork sync-pipe read for the child's darlingserver check-in
  and the up-to-10 s `wait_for_exec_checkin` poll, neither of which observes an XSH
  cancellation request.
- `top_storm` — several real `tests/xsh/lint-*.xsh` files under the default parallel job
  width with `--timeout <top_timeout>s`: exercises timeouts and cancellations while other
  workers spawn `xsht`. Asserts the run finishes with no `native test thread remains running
  after` abort and at least one settled outcome.

## Running

Locally (needs the pinned XSH runtime; `xsh` or `sh tools/xsh-run ...` wrapper):

```sh
sh tools/xsh-run aarch64-unknown-linux-musl tools/xsh-runtime.lock \
  qualification/xsh/repro/run_repro.xsh run \
  --scenarios probe,iso_orphan,iso_ordinary,top_timeout \
  --runtime-root /opt/darling --out-dir .work/tmp/xsht-repro
```

On a workflow run: `gh workflow run f4-xsht-cancel-repro.yml --repo
laputa-systems/action-macos-27-emulated --ref main -f scenarios=all`
(default runs all four scenarios; pass `fork_runtime_run_id`/`fork_runtime_sha` to run on a
fork runtime artifact). Diagnostics land in `.work/tmp/xsht-repro/diagnostics/`:
`summary.json`, per-step `<label>.{stdout,stderr,cmd}` and `proc-samples.txt`.
