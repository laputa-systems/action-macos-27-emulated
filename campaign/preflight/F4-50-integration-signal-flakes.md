# F4-50 — integration signal storms and the Darling signal relay (lane F4-50)

Owner request (2026-12-31, via macos27 captain): investigate and fix (or precisely
characterize) the rotating `xsh.suite.rust.integration.v1` failures on 26.04 seen
across the recent matrices, all on a runtime carrying F4-35 pending-signal thread
ownership (xnu e297c1d5 / aebe9270: process-directed `kill(pid > 0)` becomes
`tgkill` to the XNU `get_signalthread`-chosen thread):

- matrix 53096012659 (bd7cea8, default runtime-dev-aa590ee8, 26.04):
  `integration::runtime::signal_storm::signal_storm_leaves_no_orphans_and_runs_cleanup_once_in_order`;
- matrix 53072126202 (6f8bea1, default runtime-dev-3d0876c7 — the seventh pin, which
  also pins F4-35 xnu `aebe9270`, 26.04): `integration::runtime::process::sigterm_drains_process_net_job_and_parallel_workers_with_trace_parentage`
  failed and `integration::runtime::process::pipeline_job_stops_and_resumes_two_stages` missing;
- re-gate 53084759735 (161fa6d, candidate runtime-dev-aa590ee8, 26.04):
  `integration::runtime::process::sigterm_cancels_live_spawned_process_handles`;
- historically (F4-14 §2.6): the same `signal_storm` stall (`did not exit: no progress
  for 10.0 s ...`), and 26.04 `scripts.top` / `scripts.stdlib` captured-signal timeouts
  (`process-failure-ownership.xsh`, `unix_poll.xsh`; F4-49 owns the unix_poll probes).

Inputs: the three matrix shard artifacts (`suite-*.json` failure blocks), the frozen
XSH source `df05e890` (`tests/runtime/signal_storm.rs`, `tests/runtime/process.rs`,
`src/runtime/process.rs`, `src/runtime/eval.rs`), the pinned fork sources
(`darling` `aa590ee8`/`3d0876c7`, `darling-xnu` `e297c1d5`, `darlingserver`
`8a81d779`), and `qualification/xsh/repro/flake_probe.xsh` + `f4-flake-probe.yml`.

## 1. Matrix failure evidence

Artifacts downloaded from the runs (small `f4-shard-*` JSON files):

| run (main SHA, runtime) | shard | result | failure block |
|---|---|---|---|
| 53096012659 (`bd7cea8`, `aa590ee8`) | 26.04 `rust-integration` | rc 101; 357 passed / 1 failed / 2 skipped; 159.3 s | `signal storm seed 15 failed` — `HandlesAndPipeline`, first SIGTERM at 280.05 ms after the registration ack, second SIGTERM 53.591 ms later (gated: sent 2, acknowledged), exit status **3**, `ready: true`, markers **`["outer"]`** (expected `["outer-err", "outer"]`), elapsed 2.419 s, `signaled_at 1.297 s`, stderr `signal TERM escalated cleanup after TERM`. |
| 53096012659 (`bd7cea8`, `aa590ee8`) | 26.04 `scripts-stdlib` | 1426 passed / 0 failed / 231 skipped / **2 timed_out** (2 m each, status 137) | `unix_poll.xsh::test_unix_poll_ends_for_a_captured_signal_until_it_is_taken` and `test_unix_poll_fds_signal_ends_an_indefinite_wait_with_the_shutdown_status`; `test.expect` saw the embedded xsh script killed with no stdout (`cleanup` missing). Both scripts wait for a child `/bin/sh -c "sleep 0.2; kill ... $me"` signal. F4-49 owns these probes. |
| 53072126202 (`6f8bea1`, `3d0876c7`) | 26.04 `rust-integration` | rc **124** loader timeout after 3600 s; 356 passed / 1 failed / 2 skipped / **1 missing** | `sigterm_drains_process_net_job_and_parallel_workers_with_trace_parentage` failed; output shows `runtime::process::pipeline_job_stops_and_resumes_two_stages has been running for over 60 seconds` and `signal_storm ... has been running for over 60 seconds` → storm finished `ok`; `pipeline_job_stops_and_resumes_two_stages` never finished (missing at timeout). |
| 53084759735 (`161fa6d`, `aa590ee8` candidate) | 26.04 `rust-integration` | rc 101; 357 passed / 1 failed / 2 skipped; 243.5 s (binary 194.1 s) | `runtime::process::sigterm_cancels_live_spawned_process_handles` panicked at `tests/runtime/process.rs:101`: `assertion failed: !leaked.exists()` (xsh itself exited 3 with `canceled` stderr; the spawned `sh`'s background subshell wrote `leaked` 2 s later). |
| 53084759735 (`161fa6d`, `aa590ee8` candidate) | 26.04 `scripts-stdlib` / `scripts-top` | stdlib 1426 passed / 0 failed / 231 skipped / 2 timed_out | as above (`unix_poll.xsh`); plus `scripts-top` 5237 passed / 0 failed / 53 skipped / **1 timed_out**: `tests/xsh/process-failure-ownership.xsh::test_children_inherit_only_descriptors_a_script_installs_deliberately`, `TIMEOUT after 2m`, `test.expect` saw the embedded xsh script killed with status 137 and empty stdout — the same matrix presentation as unix_poll (see F4-49); not reproduced in isolation here. |

## 2. Reproduction with the flake probe

Probe additions (minimal, `qualification/xsh/repro/flake_probe.xsh`):
`lib_net_job` (`sigterm_drains_process_net_job_and_parallel_workers_with_trace_parentage`),
`lib_pipeline_resume` (`pipeline_job_stops_and_resumes_two_stages`), `lib_integration_full`
(the whole `integration` test binary under the matrix selector `--skip split:: --skip
runtime::coverage::`, skipping only `libc_hygiene::` (needs staged `cargo`) and
`signal_storm_oracle_rejects_a_descendant_that_escapes_cleanup` (needs staged `python3`)),
and `load_sample` now also samples `libtest` attempts (the whole attempt's `/proc`
threads/syscalls/masks via `host_sampler.c`). `lib_integration_term` now pins its
exact full test path.

Run **53101519039** (`lane/f4-50-signal-storm`, runtime-dev-aa590ee8 default; probes
`lib_integration_storm,lib_integration_term,lib_live_handles,lib_net_job,lib_pipeline_resume`,
`repeat=10`, both runners):

| probe | 24.04 | 26.04 |
|---|---|---|
| `lib_integration_storm` (96 seeds/attempt) | **8 passed, 2 failed** (rc 101) | 10 passed |
| `lib_integration_term` | 10 passed (8.1–8.4 s) | 10 passed (8.1–8.3 s) |
| `lib_live_handles` | 10 passed (10.6–10.8 s) | 10 passed (10.6–10.7 s) |
| `lib_net_job` | 10 passed (10.6–10.8 s) | 10 passed (10.6–10.7 s) |
| `lib_pipeline_resume` | 10 passed (8.1–8.3 s) | 10 passed (8.0–8.1 s) |

Both isolated storm failures are the **stall** kind, and the second one needs no
injected signal at all:

- attempt 0 (24.04): `seed 18 LiveStream did not exit: no progress for 10.000463625s after 10.40176825s ... last progress Progress { stdout_bytes: 0, markers: 4, processes: [3101] }; plan Plan { seed: 18, scenario: LiveStream, first: Some(Injection { signal: 2, after: 243.27ms }), second: None, ... }`
- attempt 2 (24.04): `seed 32 ClosedStdout did not exit: no progress for 10.00052325s after 10.20152775s ... last progress Progress { stdout_bytes: 4, markers: 4, processes: [5660] }; plan Plan { seed: 32, scenario: ClosedStdout, first: None, second: None, close_stdout_after: Some(132.927ms) }`

`markers: 4` counts the marker directory: `registered`, `ready`, and the two cleanup
markers (`e0-outer-err`, `e1-outer`). `processes: [<xsh pid>]` lists only the xsh
process itself — every child is gone. In both cases the script finished its cleanup
within 0.2–0.4 s and the **xsh process never exited**; the harness killed it at the
10 s stall bound. The `ClosedStdout` seed has `first: None`: no external signal is
sent to xsh at all, so the stall is caused by a signal generated inside xsh's own
process.

The matrix-only failure kinds did not reproduce in isolation in this batch:
`seed 15`'s skipped `errdefer` and `sigterm_cancels_live_spawned_process_handles`'s
`leaked` assertion passed 10/10 each on both runners; `pipeline_job` and
`sigterm_drains` passed 10/10 each.

Full-binary runs (`lib_integration_full`, run **53101527262**, `repeat=10`, the
integration binary with 7 probe-skipped IDs: the 5 `libc_hygiene::` tests and the
python3-dependent escaped-descendant test, plus the libtest-`ignored`
`grammar::write_lean_grammar_corpus`)
reproduce the matrix failure kinds once tests share the binary:

- **24.04** (all 10 attempts complete, 137–197 s each; note the probe's result
  `failed` list also names the one libtest-`ignored` ID
  `grammar::write_lean_grammar_corpus`, which is not a failure):
  - attempts 0, 8, 9: `runtime::process::sigterm_cancels_live_spawned_process_handles`
    panicked at `tests/runtime/process.rs:101`, `assertion failed: !leaked.exists()`
    (the matrix 53084759735 failure, 3/10);
  - attempt 4: `signal_storm_leaves_no_orphans_and_runs_cleanup_once_in_order`
    panicked at `tests/runtime/signal_storm.rs:494`: `seed 15 HandlesAndPipeline did
    not exit: no progress for 10.000256875s after 10.975370792s ... last progress
    Progress { stdout_bytes: 0, markers: 4, processes: [42162] }; plan Plan { seed:
    15, scenario: HandlesAndPipeline, first: Some(Injection { signal: 15, after:
    280.05ms }), second: Some(... 53.591ms), ... }` — the **same seed/scenario as
    matrix 53096012659's seed 15**, here a stall with all four markers (cleanup
    completed, only xsh alive) instead of the matrix's skipped `errdefer` outcome;
  - `lib_net_job` and `lib_pipeline_resume` targets passed in all 10 attempts.
- **26.04** (normal attempts complete in 133–202 s; the pre-`d158dc17` `failed`
  array also names the `ignored` `grammar::write_lean_grammar_corpus`):
  - attempts 0, 1, 2, 7, 9 (and 4, 6, 8):
    `runtime::process::sigterm_cancels_live_spawned_process_handles` panicked at
    `tests/runtime/process.rs:101`, `assertion failed: !leaked.exists()` — **8/10**
    (the matrix 53084759735 failure, much more frequent on 26.04 than on 24.04);
  - attempt 6: storm **seed 15 HandlesAndPipeline** — the exact matrix 53096012659
    failure: `signal storm seed 15 failed: cleanup order ["outer"] is not a prefix
    of ["outer-err", "outer"]`, `Plan { seed: 15, scenario: HandlesAndPipeline,
    first: Some(Injection { signal: 15, after: 280.05ms }), second: Some(Injection {
    signal: 15, after: 53.591ms }) }`, `Outcome { exit: exit status 3,
    ready: true, markers: ["outer"], elapsed: 1.501735625s, signaled_at:
    Some(1.102151542s), gated_signals: { acknowledged: true, sent: 2 }, stderr:
    "signal TERM escalated cleanup after TERM\n" }`;
  - attempt 8: storm **seed 63 PipelineStatus stall** — `seed 63 PipelineStatus
    did not exit: no progress for 10.000325375s after 10.200826292s ... last
    progress Progress { stdout_bytes: 0, markers: 4, processes: [75139] }; plan
    Plan { seed: 63, scenario: PipelineStatus, first: Some(Injection { signal: 15,
    after: 18.198ms }), second: None }` — the stall kind with all four markers and
    only xsh alive;
  - attempt 4: `runtime::process::pipeline_job_stops_and_resumes_two_stages has
    been running for over 60 seconds` never finished → `loader: error=timeout
    detail=guest timed out after 900.0s` (rc 124) — the matrix 53072126202
    missing-test failure reproduced (`signal_storm` finished `ok` in that attempt;
    live_handles also failed);
  - attempts 3 and 5: the selector passed (rc 0; 351 passed / 0 failed / 1
    ignored / 7 filtered out).

Sampled run **53103546803** (`lib_integration_storm`, `repeat=10`, `load_sample=true`)
passed 10/10 on each runner (72–76 s per attempt, 10 proc-sample files per runner),
so no stalled sample was captured there; it confirms the relay path in passing
storm attempts. In the 26.04 attempt-0 sample file (289 samples over 76 s) the
`xsh .../scenario.xsh` guest processes appear 242 times: 29 early samples
`threads=1 comm=mldr` at startup, then 209 samples `threads=2 comm=main` — main
tid at `SigBlk=000000007ffbfeff` (all standard signals blocked) sleeping in
`hrtimer_nanosleep` (`clock_nanosleep`, the 1 ms `routed.join` relay loop), and a
second thread in `ppoll`/`poll` (e.g. pid 2892 main tid 2892 `hrtimer_nanosleep`
syscall 115, tid 2897 `poll_schedule_timeout` syscall 73). That is the
`on_stack_of` worker + `SignalsRoutedToWorker` relay shape. The 24.04 attempt-0
sample file (290 samples) shows the same shape: 48 `threads=1` startup samples
and 197 `threads=2 comm=main` samples of the scenario `xsh` processes.

## 3. Root cause: main-thread signal relay vs Darling's shared pending signals

The stalled xsh process is stuck in **xsh's own Darwin signal relay**, waiting in
`sigwait` for a signal that no longer exists. The mechanism:

1. XSH runs the script on an evaluation worker thread when the main stack is below
   12 MiB (`src/runtime/eval.rs:11334` `main_thread_stack_holds`; `run_eval` →
   `on_stack_of` at 11344/11368). On Darling that is the worker path: a guest
   probe prints `main_np=1 stacksize=8372224` (7.98 MiB = `8 MiB − 16 KiB`)
   under `runtime-dev-aa590ee8`, the same with `-Wl,-stack_size,0x1000000`
   (`LC_MAIN stacksize 16777216`), so the F4-36 mldr stack mapping does not raise
   `pthread_get_stacksize_np` under Darling (libpthread reads the guest `apple`
   `main_stack` entry or falls back to `DFLSSIZ`, not the mapping size) and the
   `main_thread_stack_holds(12 MiB)` check is false on both runners. Main calls
   `SignalsRoutedToWorker::on_this_thread()` (`src/runtime/process.rs:655`), which
   blocks **all** signals on itself, then loops
   `while !worker.is_finished() { relay_pending_signals(); sleep(1ms) }`
   (`process.rs:677`), and joins the worker.
2. `relay_thread_pending_signals` (`process.rs:693`) calls `sigpending()` on the
   joining (main) thread, and for every signal reported pending calls a **blocking
   `sigwait()`** on that thread, then re-raises the signal to the process with
   `kill(getpid(), signal)`.
3. The relay is gated by `pending_signals_are_shared()` (`process.rs:565`). The
   kernel-observing probe returns true on a shared-pending Linux kernel and the
   relay is skipped (`relay_pending_signals_with` at process.rs:729). Before F4-35,
   Darling's process-directed `kill` fell into Linux's shared pending set and the
   probe answered **true** (XSH-740 fix `edb2fe3e1`, F4-14 §7), so the relay was
   dormant. F4-35's `sys_kill` sends `kill(pid > 0, ...)` as `tgkill` to the XNU
   `get_signalthread()` thread; the same probe now observes thread-owned delivery
   and answers **false**, re-enabling the relay on Darling.
4. Darling's `sigpending` emulation (`darling-xnu` `libsystem_kernel` `sigpending.c`,
   ledger 0009 `a363d6c6`) only restricts **non-main** threads to thread-private
   pending signals: it intersects Linux's `rt_sigpending` answer (thread pending OR
   shared pending, masked by the blocked set) with the thread's `/proc/thread-self/status`
   `SigPnd` only when `tid != pid`. On the **main thread** (`tid == pid`) it returns
   Linux's unfiltered answer, so it includes Linux **shared-pending** signals.
5. Shared-pending signals exist in every xsh process:
   - kernel-generated `SIGCHLD` for each exited child (the kernel queues it in
     the shared set while every thread blocks it, e.g. while the worker is inside
     Darling's `ksyn_block_signals` window around `sys_fork`/`sys_posix_spawn` or
     a libkqueue/psynch call; when an unblocked thread exists the default-ignore
     `SIGCHLD` is dropped/consumed and main does not see it);
   - process-wide signals kept on Linux's process-directed path by F4-35
     (`SIGKILL/SIGSTOP/SIGCONT/SIGTSTP/SIGTTIN/SIGTTOU`), and any `kill(pid <= 0)`;
   - any `kill(pid > 0)` that takes `sys_kill`'s `__NR_kill` fallback when
     `signal_thread_pending_target()` cannot inspect the target (for example a
     child signalling its parent reads `/proc/<parent>/task/<tid>/syscall` under
     the ptrace check, scan failure, unreadable status/syscall), or any handled
     signal delivered while every thread blocks it.
   The eval worker is unblocked and is concurrently returning from syscalls and
   reaping children; Linux dequeues and delivers (or ignores) the shared signal
   there, clearing the pending bit.
6. Between main's `sigpending()` reporting the bit and its `sigwait()`, the shared
   signal can be dequeued by the worker/kernel. Main's `sigwait()` then **blocks
   forever** (no timeout). The worker finishes the script, runs cleanup and returns
   from `run_eval`, but `on_stack_of`'s `routed.join(worker)` loop is inside
   `relay_pending_signals()` on main and never observes `worker.is_finished()`. The
   process stays alive with all children gone and cleanup markers written — exactly
   the failure signature above. `ClosedStdout` shows `SIGCHLD` alone is enough; no
   external signal or F4-35 `tgkill` is required for the stall.

This is the XSH-740 race class (`F4-14` §6/§7: "the worker can take the pending
signal between the two calls, so `sigwait` blocks forever") returning through the
signals that are still shared-pending on Darling after F4-35. F4-35's change is
correct (XNU attaches a process-directed signal to one thread at send time); it
removed the `kill()` shared-pending source the old probe used, which let the
kernel-observing probe report "not shared" and re-enable the relay while kernel
`SIGCHLD` (and the process-wide/fallback kills) remain shared.

### Differential reproduction in a 26.04 container (runtime-dev-aa590ee8)

A small Darwin Mach-O probe run through `runtime/loader/loader.py --mode nonroot`
in container `f450` (Ubuntu 26.04 arm64, runtime `runtime-dev-aa590ee8`, fresh
prefix) reproduces the mechanism deterministically. The probe blocks all signals
on the main thread, then has a worker thread (which it does **not** join before
the relay) fork a child and reap it while all threads block `SIGCHLD`; main polls
`sigpending()` for `SIGCHLD`, then sleeps and calls blocking `sigwait({SIGCHLD})`:

```
main saw SIGCHLD pending
main calling sigwait (saw=1)
loader: error=timeout detail=guest timed out after 8.0s   (rc 124)
```

At the hang, `/proc/<pid>/task` shows only the main thread (the worker exited),
`SigPnd` and `ShdPnd` both `0`, `SigBlk` all-blocked (`000000007ffafeff`), state
`S` — main is blocked in `rt_sigtimedwait` for the shared `SIGCHLD` that the
worker/kernel already consumed when the all-blocked window ended. The equivalent
probe built for macOS and run on the native macOS 27.3.1 host prints
`done saw=0 (no relay sigwait)` and exits 0 within 6 s (re-run 2027-01-01): XNU
never reports the `SIGCHLD` to main, so the relay never calls `sigwait` for it.
The same container/runtime running a `pthread_get_stacksize_np(pthread_self())`
probe reports `main_np=1 stacksize=8372224` for both a default-stack Mach-O and
one linked with `-Wl,-stack_size,0x1000000` (`LC_MAIN stacksize 16777216`), which
is why the guest xsh falls below the 12 MiB `main_thread_stack_holds` threshold
and uses the worker + relay path. Control probes in the same
container agree with Linux semantics: when every thread blocks `SIGCHLD` before the
child exits, main's `sigpending()` reports it for the whole blocked window
(`saw_sigchld_samples=247`/`267`; a native Linux C control on the same kernel
reports ~200), while with an unblocked worker and no all-blocked window it is 0
(Linux control also 0). F4-35's tgkill-to-the-chosen-blocked-thread signals are
thread-private `SigPnd` and stay visible to main; the shared pending set is the
part that races.

The other observed failures need separate attribution and should not be over-claimed
for this root cause:
- `unix_poll` and `process-failure-ownership` timeouts are covered by lane F4-49
  (`F4-49-unix-poll-timeouts.md`, merged on main `dee131f`): the embedded xsh child
  is parked in `spawn run sh` inside Darling's `sys_posix_spawn` EINTR-retried
  status-pipe read, not in the relay; F4-49 saw them only in the 26.04 matrix, not
  in container or hosted repeats. The relay hang would also leave an embedded xsh
  unable to exit after cleanup (status 137, empty stdout) if it occurred, so the
  same signature does not exclude it, but this lane has no evidence for it there.
- storm seed 15 (`outer` only, exit 3, `signal TERM escalated cleanup after TERM`):
  reproduced in the full integration binary on **both runners** — 24.04 attempt 4
  as the 10 s stall variant (`seed 15 HandlesAndPipeline did not exit ... markers:
  4`), and 26.04 attempt 6 with the matrix-shape verdict (`cleanup order
  ["outer"] is not a prefix of ["outer-err", "outer"]`, exit 3, markers
  `["outer"]`, `signaled_at 1.102 s`, elapsed 1.502 s, gated signals
  acknowledged, sent 2). The script's `main` returned normally without an error
  (so `errdefer` is skipped), and the recorded primary+escalation signals were only
  serviced at the top-level checkpoint after `main` returned, which sets the
  shutdown status 3. With the relay mechanism above, a `SIGTERM`/`SIGCHLD` queued
  to the main-thread relay while main was looping or missed at the checkpoint
  before the script's normal exit path completes fits this outcome; the 24.04
  stall variant with the same seed shows the same scenario can also park in the
  relay `sigwait` after cleanup. Not reproduced in isolation here (`lib_net_job`
  10/10, `lib_pipeline_resume` 10/10 both runners).
- `live_handles` `leaked`: isolated `lib_live_handles` passed 10/10 on both runners
  in run 53101519039 (0/20 isolated), but the full integration binary reproduces it
  **3/10 on 24.04** (attempts 0, 8, 9) and **8/10 on 26.04** (attempts 0, 1, 2, 4,
  6, 7, 8, 9) in run 53101527262, matching the matrix 53084759735 failure at
  `process.rs:101`. xsh exits 3 with `canceled` stderr, so SIGTERM was delivered
  and cancellation entered; the spawned `sh` ignores SIGTERM and
  `cancel_group_leader` sends SIGKILL after a 150 ms grace, while the shell's
  background `sleep 2` writes `leaked` 2 s after it starts. The mark therefore
  means the SIGKILL landed at least ~1.85 s late (worker scheduled late between
  the signal and the kill, or the group kill missed); under the 4-thread
  integration binary with storm process churn this is load-sensitive, not a
  delivery failure. Next diagnostic: repeat open the full binary with
  `load_sample=true` (or a 4-lane live_handles load probe) and timestamp the
  cancellation to separate scheduling starvation from a group-kill miss.
- `pipeline_job_stops_and_resumes_two_stages` hang (26.04 attempt 4; matrix
  53072126202 missing ID): the test's `PipelineJob::wait`
  (`src/runtime/process.rs:4528`) loops over `collect_ready_events` (NOHANG)
  and a blocking `wait_group_event()` = `wait4(-pgid, UNTRACED|CONTINUED)`
  (`process.rs:4675`) with **no timeout**. After `SIGTSTP` is sent to the job
  group the first `wait()` also sends `SIGSTOP` to the group once a stop is
  observed; if a stage's stop/continue/exit event never becomes waitable, the
  test binary blocks forever inside `wait4(-pgid, ...)` and the libtest binary
  never finishes (attempt 4: `pipeline_job_stops_and_resumes_two_stages has
  been running for over 60 seconds`, killed at the 900 s loader timeout).
  Isolated `lib_pipeline_resume` passed 10/10 on both runners. No stack sample
  of the hung process was captured (attempt 4 ran without `load_sample`);
  next diagnostic is a sampled full-binary run.

### XNU control

On the macOS 27.3.1 host (native XNU), the `sigpend_steal` probe (main blocks all
signals, a worker forks/waits a child while all block `SIGCHLD`, main polls
`sigpending()` for `SIGCHLD`, sleeps and calls blocking `sigwait({SIGCHLD})`)
prints `done saw=0 (no relay sigwait)` and exits 0 within 6 s: XNU never shows
the child's `SIGCHLD` in main's `sigpending()` (`uu_siglist` is the calling
thread's own list), so the relay never calls `sigwait` for it. Darling's
`sigpending` on main instead returns Linux's `rt_sigpending` including the shared
pending set, which is the difference F4-35's relay re-exposes.

## 4. Verification and fix proposals

Verification summary (no runtime/fork/compat change was made in this lane, so
these are baseline exact-repeat counts for the proposed fixes):

- run 53101519039 (isolated probes, repeat=10): 24.04 storm **8/10** (2 stalls),
  26.04 storm 10/10; `lib_integration_term`, `lib_live_handles`, `lib_net_job`,
  `lib_pipeline_resume` 10/10 on both runners.
- run 53101527262 (`lib_integration_full`, repeat=10): 24.04 **4/10 attempts fail**
  (live_handles `leaked` 3/10; storm seed 15 stall 1/10; `lib_net_job` and
  `lib_pipeline_resume` pass all 10); 26.04 **8/10 attempts fail** or time out
  (live_handles `leaked` 8/10; storm seed 15 cleanup-order 1/10 and seed 63 stall
  1/10; `pipeline_job_stops_and_resumes_two_stages` hang 1/10; 2/10 attempts
  clean).
- run 53103546803 (`lib_integration_storm` repeat=10 with `load_sample=true`):
  10/10 pass both runners; samples confirm the xsh worker/main-relay thread shape.
- container `f450` differential probe (run container removed): deterministic hang
  under Darling on runtime-dev-aa590ee8 (`rc 124`, `guest timed out after 8.0s`),
  native XNU control exits 0 with `saw=0`; `pthread_get_stacksize_np` probe
  prints `main_np=1 stacksize=8372224` (guest, default and 16 MiB `LC_MAIN`).

Known probe-harness caveat: the run 53101527262 results (produced before
`d158dc17`) count the libtest `ignored` test `grammar::write_lean_grammar_corpus`
in the `failed` array because the libtest path used `failed_rows()` (any
non-`passed` outcome). `d158dc17` changes the libtest path to count only
`outcome == "failed"`; the real failed IDs are listed in §2.

### Acceptance checks for either fix

- `lib_integration_storm` `repeat=30` on both runners: 0 stalls (baseline isolated:
  2/10 failed on 24.04, 0/10 on 26.04 in run 53101519039; matrix 26.04 failed 1/3).
- `lib_integration_full` `repeat=10` both runners and `lib_live_handles`,
  `lib_net_job`, `lib_pipeline_resume`, `lib_integration_term` `repeat=10`: no new
  failures.
- `lib_pending_signal` and `pending_probe` still pass; the XSH-740 load checks
  (`top_scalar_load`, `top_rotating_load`) remain 48/48 lanes pass on the promoted
  runtime.
- Full `f4-qualify` matrix on the promoted runtime: `xsh.suite.rust.integration.v1`,
  `xsh.suite.scripts.stdlib.v1` (`unix_poll`) and `xsh.suite.scripts.top.v1`
  (`process-failure-ownership`) clean on both runners.
- Fix A also needs a `darling-xnu` host fixture for `sigpending` semantics (main
  thread hides shared pending, main thread still reports its own `SigPnd`) and a
  clean full fork build before promotion.

### Proposed fix A (fork, `darling-xnu` `libsystem_kernel`): per-thread `sigpending`

`xnu_syscall/bsd/impl/signal/sigpending.c` should apply the thread-pending filter
to **every** thread, matching XNU's `sigpending()` (`uthread->uu_siglist` is the
calling thread's own pending set), not only to non-main threads:

```c
-		long tid = LINUX_SYSCALL0(__NR_gettid);
-		long pid = LINUX_SYSCALL0(__NR_getpid);
+		long tid = LINUX_SYSCALL0(__NR_gettid);
 		linux_sigset_t pending;
 
-		if (tid > 0 && pid > 0 && tid != pid && thread_pending_only(set_linux, &pending))
+		if (tid > 0 && thread_pending_only(set_linux, &pending))
 			set_linux = pending;
```

With F4-35, a process-directed `kill(pid > 0, sig)` when no thread is willing is
already delivered with `tgkill` to the XNU-chosen thread (normally main), so it is
in that thread's Linux `SigPnd` and stays visible to the filtered `sigpending()`.
Kernel `SIGCHLD` and Linux shared-pending signals no longer appear in main's
`sigpending()`, so the relay never calls a blocking `sigwait()` for a signal the
eval worker or the kernel can take; shared-pending signals are delivered directly
by Linux to whichever thread unblocks. This keeps F4-35's ownership semantics and
restores the XSH-740 fix's gap. Residual divergence, same as the existing
non-main filter: a process-wide `kill(pid <= 0)` or fallback `kill` signal stays in
Linux's shared pending set (hidden from `sigpending()` on every thread) until a
thread unblocks and Linux delivers it, whereas XNU would attach it to one thread
at send time; xsh's relay does not need to see such signals because Linux delivers
them to the first unblocking thread.

### Proposed fix B (upstream XSH, frozen pin `df05e890` unchanged): lock-free relay

`SignalsRoutedToWorker::relay_thread_pending_signals` can make the `sigwait`
non-blocking (for example `sigtimedwait` with a zero timeout, treating `EAGAIN` as
"the signal was taken concurrently; continue") or skip signals whose current
disposition is default-ignore. With a zero-timeout wait the TOCTOU cannot hang the
joining thread on any kernel, including Darling's shared-pending signals. This is
an upstream `laputa-systems/xsh` change; the frozen pin and suite are unchanged
unless the coordinator bumps it.

### Next actions (coordinator approval needed)

1. Approve a `darling-xnu` fork branch off `e297c1d5` with fix A plus a host
   fixture for `sigpending` on main/non-main threads, and a `fork-runtime-build`
   incremental dispatch for `src/libsystem_kernel/all`.
2. On the artifact, rerun `lib_integration_storm` repeat 30, `lib_integration_full`
   repeat 10, `lib_live_handles`/`lib_net_job`/`lib_pipeline_resume`/`lib_integration_term`
   repeat 10, `lib_pending_signal`/`pending_probe`, `top_scalar_load`/
   `top_rotating_load`, and F4-49's `stdlib_unix_poll` probes on both runners.
3. File the upstream XSH relay hardening (fix B) with this evidence; keep the
   frozen `df05e890` suite untouched.
4. Re-open `live_handles` `leaked` (8/10 on 26.04 full binary) and the
   `pipeline_job_stops_and_resumes_two_stages` hang with a sampled
   full-integration run (`load_sample=true`) if they remain after fix A; the
   hung `wait4(-pgid, ...)` stack will separate scheduling starvation from a
   lost stop/continue event in Darling's wait emulation.

Both fixes are outside this lane's edit authority: fork changes need the
coordinator's approval for a fork branch/incremental build, and the XSH pin is
frozen. This lane does not touch compat (`runtime/compat/src/*`, F4-48) or the
frozen corpus/cases/evaluator.

## 5. Commands and artifacts

Hosted reproductions (GitHub-hosted runners, runtime-dev-aa590ee8 default,
compat dylib `699fdeb8…`):

```sh
gh workflow run f4-flake-probe.yml -R laputa-systems/action-macos-27-emulated \
  --ref lane/f4-50-signal-storm \
  -f probes=lib_integration_storm,lib_integration_term,lib_live_handles,lib_net_job,lib_pipeline_resume \
  -f repeat=10          # run 53101519039
gh workflow run f4-flake-probe.yml -R laputa-systems/action-macos-27-emulated \
  --ref lane/f4-50-signal-storm -f probes=lib_integration_full -f repeat=10   # run 53101527262
gh workflow run f4-flake-probe.yml -R laputa-systems/action-macos-27-emulated \
  --ref lane/f4-50-signal-storm \
  -f probes=lib_integration_storm -f repeat=10 -f load_sample=true            # run 53103546803
```

Container differential probe (sentry `ctrs`, `ubuntu:26.04` arm64, container
`f450`, removed after use; runtime archives from the `runtime-dev-aa590ee8` release,
sha256 `88444e3b…` / `e7bf4ddd…`; `runtime/loader/loader.py --mode nonroot`): the
Darwin Mach-O probe source is summarized above; native control on the macOS 27.3.1
host uses the same binary compiled with `cc -lpthread`. Container commands:

```sh
docker --context ctrs run -d --name f450 --platform linux/arm64 ubuntu:26.04 sleep infinity
docker --context ctrs cp runtime/loader/loader.py f450:/work/loader/loader.py
# + runtime/compat/{bin/libdarwin27compat.dylib,binary.sha256}, probe under /work/case/bin/
docker --context ctrs exec -u ubuntu -e HOME=/work/case/.home -e TMPDIR=/work/case/.tmp \
  -w /work/case f450 python3 /work/loader/loader.py --runtime-root /opt/darling \
  --case-dir /work/case --timeout 8 --mode nonroot -- ./bin/sigpend_steal
```

Artifacts: run A `f4-flake-probe-ubuntu-{24.04,26.04}-arm-53101519039`, run B
`f4-flake-probe-ubuntu-*-53101527262`, sampled `f4-flake-probe-ubuntu-*-53103546803`;
matrix failure blocks from `f4-shard-ubuntu-26.04-arm-{rust-integration,scripts-stdlib}-{53096012659,53072126202,53084759735}-1`.
`flake_probe.xsh` changes auto-merge cleanly with `origin/lane/f4-49-unix-poll`
(checked with `git merge-tree` today).

## 6. Fix A implemented and verified (approved 2027-01-01)

Coordinator GO-AHEAD after PR #119 merged (main `a6e0a5c`).

### 6.1 Fork change

- `laputa-systems/darling-xnu` branch `fix/f4-50-sigpending`:
  `1e8ecd0271eb956d6e61243faf2f254c11414c2d` off
  `e297c1d5b3ba6e773d403749ded1bc3f5bb544f8`.
  - `darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/impl/signal/sigpending.c`:
    `sys_sigpending` drops the `tid != pid` guard and the `getpid` call, so
    `thread_pending_only` (Linux `rt_sigpending` answer intersected with the
    thread's `/proc/thread-self/status` `SigPnd`) applies to every thread,
    main included; comment updated accordingly.
  - `darling/tests/sigpending-host.c` + `darling/tests/run-sigpending-host.sh`:
    host fixture compiling the production handler against scripted Linux syscalls
    and a scripted `proc_task_read_self_status`. Pins: main hides shared-pending
    SIGCHLD (lone and with a thread-private SIGURG present), main reports its
    own `SigPnd` SIGTERM/SIGURG, intersection with Linux's answer, non-main
    filter unchanged, unreadable/gone status or missing `SigPnd`/missing tid
    keeping Linux's answer, `rt_sigpending` error conversion, `NULL` set making
    no syscall. Baseline `e297c1d5`: 4 failures (main returns the shared SIGCHLD
    bit); fixed: PASS on the macOS 27.3.1 host and in Ubuntu 26.04 with gcc
    (default flags and `-fsanitize=undefined`); shellcheck `--shell=sh
    --enable=check-extra-masked-returns` and dash clean.
- `laputa-systems/darling` branch `fix/f4-50-sigpending`:
  `c6606824b4a9e3a71f634e32f1a4edae47c3e7c2` off
  `aa590ee8bc43003623862b86b672af9fdaf064e7`; only the `src/external/xnu`
  gitlink moves to `1e8ecd02…`.
- Incremental fork build: `fork-runtime-build.yml` run **53107178521**
  (ubuntu-26.04-arm; `build_targets=src/external/xnu/darling/src/libsystem_kernel/all`;
  baseline bb `aa590ee8` / run 53072841987); artifact
  `darling-runtime-arm64-c6606824b4a9e3a71f634e32f1a4edae47c3e7c2`
  (id 18389181629, 177,603,032 B), `sha256sum -c artifacts.sha256` OK:
  - `darling-macho.tar.xz` 171,470,004 B sha256
    `c5ee16c22fcab9b9bc9f06e1d1275be4e57b9dfea80ad06ae32757b4510d445a`
  - `darling-host-arm64.tar.xz` 5,366,600 B sha256
    `a2ee1f6eab549467fcee45a1dee352a147e54f478579925cb0bc9e40ef1aa484`
  - `incremental.json`: 21 changed files — `libexec/darling/usr/lib/system/libsystem_kernel.dylib`
    plus the 20 `libexec/darling/usr/lib/darling/xtrace-mig/*.dylib` helpers the
    `.../libsystem_kernel/all` target regenerates; installed
    `libsystem_kernel.dylib` sha256 `d4657d85…` (baseline) → `0ac2a1e1…` (fixed).

### 6.2 Container verification (sentry `ctrs`, `ubuntu:26.04` arm64, container `f450`, removed after use)

Baseline `/opt/base-rt` = `runtime-dev-aa590ee8` release archives (`88444e3b…` /
`e7bf4ddd…`); fixed `/opt/fix-rt` = the artifact above; loader
`runtime/loader/loader.py --mode nonroot`, compat dylib `3c9938e3…` (main
`a6e0a5c`); one guest process at a time; separate fresh prefixes.

| probe (Darwin Mach-O via loader) | baseline `aa590ee8` | fixed `c6606824` |
|---|---|---|
| `sigpend_steal` (main blocks all, worker forks/reaps with SIGCHLD blocked, main `sigpending` then blocking `sigwait`) | **3/3 hang**: `main saw SIGCHLD pending` / `main calling sigwait (saw=1)` / `loader: error=timeout detail=guest timed out after 10.0s` (rc 124) | **3/3 rc 0** `done saw=0 (no relay sigwait)` (same as native macOS 27.3.1 host) |
| `sigpend_self` (sole thread, handler on SIGURG, all blocked, `kill(getpid(), SIGURG)`, main `sigpending`) | rc 0 `sigpend_self: main reports SIGURG=1 handled=0` | rc 0 `sigpend_self: main reports SIGURG=1 handled=0` — F4-35 thread-chosen delivery still reaches main's `sigpending()` |
| `sigpend_worker` (main blocks all, worker unblocked with handler, `kill(getpid(), SIGURG)`) | rc 0 `sigpend_worker: main_sees_SIGURG=0 worker_handled=1` | rc 0 `sigpend_worker: main_sees_SIGURG=0 worker_handled=1` — non-main/worker path unchanged |
| stack probe `pthread_get_stacksize_np(pthread_self())` | rc 0 `main_np=1 stacksize=8372224` | rc 0 `main_np=1 stacksize=8372224` |

### 6.3 Hosted verification (f4-flake-probe.yml on main, fork_runtime_run_id=53107178521, fork_runtime_sha=c6606824…, both runners)

Before counts are the baseline runs already cited (runtime-dev-aa590ee8 pinned
or candidate); after counts are the fixed artifact.

| probe (attempts) | baseline `aa590ee8` | fixed `c6606824` |
|---|---|---|
| `lib_integration_storm` (96 seeds/attempt) | run 53101519039 ×10: 24.04 **8/10** (2 relay stalls: seed 18 LiveStream, seed 32 ClosedStdout); 26.04 10/10. Control run 53111791701 **×30: 24.04 29/30** (attempt 19 seed 15 HandlesAndPipeline stall); **26.04 27/30** (attempts 2, 13, 25: seeds 77, 68, 62 ClosedStdout stalls, `first: None`) — **4/60 attempts fail**, all `did not exit: no progress for 10.0s ... markers: 4, processes: [xsh]` | run 53107962542, **×30: 30/30 on both runners** (0 failures, 68–74 s per attempt; 2,880 seeds per runner) |
| `lib_integration_full` (integration binary, 7 probe-skipped IDs) | run 53101527262, ×10: 24.04 6/10 clean, `live_handles` 3/10, storm 1/10 (seed 15 stall); 26.04 2/10 clean, `live_handles` 8/10, storm 2/10 (seed 15 cleanup-order attempt 6; seed 63 stall attempt 8), `pipeline_job` hang 1/10 (attempt 4, 900 s timeout) | run 53107964828, ×10: 24.04 **9/10** clean, `live_handles` 0/10, storm 1/10 (attempt 1: seed 15 cleanup-order + `scope_outcome`); 26.04 **4/10** clean, `live_handles` 6/10, storm 1/10 (attempt 7 seed 15 cleanup-order), `pipeline_job` hang 0/10 |
| `lib_live_handles`, `lib_net_job`, `lib_pipeline_resume`, `lib_integration_term` (10 each) | run 53101519039 ×10: 10/10 each both runners | run 53107966944 ×10: **10/10 each both runners** |
| `pending_probe` (10) | F4-35 verified 3/3 on e3a7beec | run 53107966944 ×10: **10/10 both runners** |
| `top_scalar_load`, `top_rotating_load` (XSH-740, 10 each) | not rerun in this lane | run 53107966944 ×10: **10/10 each both runners** |
| `lib_pending_signal` (10) | control run 53111159313: 24.04 10/10; 26.04 9/10 (attempt 1 failed at `process.rs:7302`, HANDLED=1 before relay) | run 53107966944: 24.04 10/10; 26.04 8/10 (attempts 4, 6 failed at `process.rs:7304`, HANDLED=2 after drain) |

The `lib_pending_signal` failure is a pre-existing 26.04 load flake of the xsh
unit test: it fails on the unmodified runtime (1/10) as well as on the fixed one
(2/10), at different assertions of the same shared-handler-count checks, and
never on 24.04 (0/40 both). Not attributable to Fix A.

The relay stall class (no-progress 10 s, `sigwait` hang) is gone: 0 in 60
isolated storm attempts (2,880 seeds each on 24.04 and 26.04) and 0 in 20
full-binary attempts, where baseline had 4/60 isolated stalls (run 53111791701,
seeds 15, 77, 68, 62) and 2 full-binary stall attempts (seeds 15, 63). The full
integration binary still shows a residual storm flake on the fixed artifact, at
the same ~1/10 attempt rate as baseline and not the stall signature:

- 24.04 attempt 1: `signal_storm_scope_outcome_is_decided_once_before_cleanup`
  `TERM before cleanup` exited 0 with markers `["outer"]`, stdout `body\n`,
  stderr empty, `signaled_at: None` (self-kill `process.kill(current_pid,
  "TERM")` recorded no signal before exit), plus seed 15 HandlesAndPipeline
  `cleanup order ["outer"] is not a prefix of ["outer-err", "outer"]`, exit 3,
  `signaled_at 1.038 s`, elapsed 1.155 s, `signal TERM escalated cleanup after
  TERM`.
- 26.04 attempt 7: seed 15 HandlesAndPipeline `cleanup order ["outer"] …`,
  exit 3, `signaled_at 1.197 s`, elapsed 1.617 s, escalation message — the
  exact matrix 53096012659 outcome (also baseline 26.04 attempt 6).

Characterization: in seed 15 both TERMs were sent while `main`'s pipeline
`run sleep 0.6 | run cat | run cat` was running, the pipeline ran to natural
completion, and both signals were only recorded after `main` returned (main
returned Ok so `errdefer` was skipped; the top-level post-main checkpoint saw
escalation and set status 3). The signals therefore reached the eval worker
roughly 0.3 s late (the pipeline wait polls cancellation every 10 ms). One
explanation consistent with the timings and with F4-35: the kill scanned the
threads while the worker was momentarily in a `ksyn_block_signals` window,
attached the signal to main (first active thread), and xsh's 1 ms relay loop on
main did not forward it before the pipeline ended (main can be starved under the
4-thread integration binary). This was not directly observed (no `/proc` sample
of a failing attempt); the scope failure is a similar shape with the self-kill
recorded only after exit. Both exist on baseline too (baseline 26.04 attempt 6
and the matrix); Fix A removes the `sigwait` hang but a relay forwarding delay
for signals the kernel attached to main is an xsh-side residual (Fix B
territory). `live_handles leaked` (3/10 → 0/10 on 24.04, 8/10 → 6/10 on 26.04)
and the `pipeline_job` `wait4(-pgid)` hang (1/10 → 0/10) likewise remain
separate load/timing classes.

### 6.4 Disposition

- **Fix A is effective for its target**: it removes the main-thread
  `sigpending()` shared-pending leak that hung xsh's relay in a blocking
  `sigwait()` — proven by the deterministic container reproducer (baseline 3/3
  hang, fixed 3/3 pass), the new host fixture (baseline fails, fixed passes),
  and the isolated storm probe (baseline 4/60 attempts fail with the stall
  signature in run 53111791701 ×30 plus 2/10 in run 53101519039; fixed **0/60**
  in run 53107962542 ×30 on both runners). F4-35 semantics preserved
  (`sigpend_self`, `sigpend_worker` match native XNU), non-main filter
  unchanged.
- **Not fixed by Fix A**: the full-binary residual storm cleanup-order/scope
  misses (xsh relay forwarding delay for signals routed to main under load; pre-
  existing on baseline) and the `live_handles leaked` / `pipeline_job` hang
  classes. These belong to the F4-14 ledger as known load/timing flakes, or a
  follow-up xsh change (Fix B) / sampled full-binary diagnosis.
- Fork heads for promotion: `darling-xnu` `fix/f4-50-sigpending`
  `1e8ecd0271eb956d6e61243faf2f254c11414c2d`, `darling` `fix/f4-50-sigpending`
  `c6606824b4a9e3a71f634e32f1a4edae47c3e7c2` (incremental artifact run 53107178521;
  a clean full build is still required at promotion).
