# F4-49 — `scripts.stdlib` unix_poll signal-wait timeouts (lane F4-49)

Status: investigated; no product, fork or compat change and no timeout change. The two
`xsh.suite.scripts.stdlib.v1` `timed_out` IDs from default matrix 53096012659 (26.04 only)
did not reproduce in a `ctrs` Ubuntu 26.04 container (isolated, 4-lane concurrent, 4-CPU
pinned, pinned+loaded full 1659-ID stdlib runs) nor on the hosted 26.04/24.04 runners
(`f4-flake-probe.yml` `stdlib_unix_poll` / `stdlib_unix_poll_load`). Under the same loaded
full-suite runs a different set of F4-14 timing-bounded `process.xsh` IDs fails. The matrix
signature (both children killed by SIGKILL at xsht's 2-minute per-test timeout with empty
stdout, and no `cleanup` for the shutdown-status test) is consistent with the script being
parked in its `spawn run sh -c "sleep 0.2; kill -TERM $1"` signaller launch rather than in
the indefinite `unix.poll_fds` wait: the fork's `sys_posix_spawn` parent blocks in an
unbounded, EINTR-retried read of the forked child's status pipe, so a stalled signaller
launch neither returns nor lets the signal handlers unwind. Disposition: recorded as an
F4-14 load-sensitive member; follow-up root-cause capture and fork proposal below.

Accepted base: `1c2d12518fe816a74320f044b5cf87d3d252c469` (main). Default runtime
`runtime-dev-aa590ee8` (`backend_sha aa590ee8…`, xnu `e297c1d5`), compat
`699fdeb80bbd3d16873e8ebe2bf0351828006b3790ab843486027a0a4af61d78`.

## 1. What matrix 53096012659 recorded

Default matrix [run 53096012659](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/53096012659)
at `bd7cea8` (2027-01-01, runtime `runtime-dev-aa590ee8`, compat `699fdeb8`). Shard artifacts
`18384564062` (`f4-shard-ubuntu-26.04-arm-scripts-stdlib-53096012659-1`) and `18385045700`
(24.04):

| runner | counts | duration |
|---|---|---|
| ubuntu-24.04-arm | passed 1428 / failed 0 / timed_out 0 / skipped 231 | 111,811 ms |
| ubuntu-26.04-arm | passed 1426 / failed 0 / **timed_out 2** / skipped 231 | 189,552 ms (`error`: `timed_out tests present (2)`) |

The 26.04 `stdout_tail` failure blocks (both IDs `TIMEOUT after 2m`, i.e. xsht's default
per-test `--timeout 120s` — `DEFAULT_TEST_TIMEOUT` in `crates/xsht/src/app.rs`, documented
in `commands.rs` — not the suite's 3600 s case timeout and not the test's own signal wait):

```
tests/xsh/stdlib/unix_poll.xsh::test_unix_poll_fds_signal_ends_an_indefinite_wait_with_the_shutdown_status ... TIMEOUT 2m1s

---- tests/xsh/stdlib/unix_poll.xsh::test_unix_poll_ends_for_a_captured_signal_until_it_is_taken ----
TIMEOUT after 2m
AssertionError.Failed: test.expect: the script did not behave as expected
  expected status 0
status: 137
stdout:

stderr:

---- tests/xsh/stdlib/unix_poll.xsh::test_unix_poll_fds_signal_ends_an_indefinite_wait_with_the_shutdown_status ----
TIMEOUT after 2m
AssertionError.Failed: test.expect: the script did not behave as expected
  expected status 3
  stdout does not contain "cleanup"
status: 137
stdout:

stderr:
```

Reading the block: the `xsh` child (`test.expect` runs the fixture as a child `xsh`
process) ran for the full 2 minutes, xsht cancelled the test thread and its child process
group, and the child died by **SIGKILL** (`status: 137` = 128 + 9) with **no stdout** (and
for the shutdown-status test no `cleanup` from its `defer`). xsht's timeout path
(`crates/xsht/src/xsht/test.rs` `wait_native_test`): breaks `TestInterruption::Timeout`
after the per-test limit, calls `cancellation.cancel()`,
`stop_child_groups_owned_by(id)` sends **SIGTERM** to the registered child process group
and waits `CHILD_GROUP_GRACE` (1 s, polled every 10 ms) while any member lives, then sends
**SIGKILL**; `rx.recv_timeout(TIMED_OUT_TEST_GRACE = 5 s)` collects the test thread's
outcome and keeps its detail. So the child did not exit within 1 s of xsht's SIGTERM, and
the test thread then reported `test.expect`'s assertion failure with `status: 137`.

Runner facts (`facts.json` of both shards): both report `Cpus_allowed_list 0-3` (4 vCPU)
and 16 GB RAM; 24.04 is kernel `7.0.0-1020-azure` (Ubuntu 24.04.5), 26.04 is
`7.0.0-1024-azure` (Ubuntu 26.04.1), node `runnervm8av96`. The 26.04 shard took 1.7× the
24.04 shard's wall time for the same corpus.

## 2. The two frozen tests (xsh `df05e890`), and what makes them special

`tests/xsh/stdlib/unix_poll.xsh` has 8 tests. The two failing IDs are the only two that
start a guest signaller (`spawn run sh -c "sleep 0.2; kill -TERM …"`) and then wait for
that signal:

- `test_unix_poll_fds_signal_ends_an_indefinite_wait_with_the_shutdown_status`:

  ```
  defer { print "cleanup" }
  let me = process.current_pid()?
  let signaller = spawn run sh -c "sleep 0.2; kill -TERM \"$1\"" sh $me ?
  let seen = unix.poll_fds([], null)?
  print "unreachable ${seen.len()}"
  ```
  expects script status 3 and stdout `cleanup`. `poll_fds([], null)` never times out by
  itself; only the SIGTERM (shutdown status 3) ends it, after which the scope's defer
  prints `cleanup`.

- `test_unix_poll_ends_for_a_captured_signal_until_it_is_taken`:

  ```
  unix.signal_setup(["HUP", "TERM"])?
  … fifo reader/writer …
  let signaller = spawn run sh -c "sleep 0.2; kill -TERM \"$1\"; sleep 0.2; kill -HUP \"$1\"" sh ${process.current_pid()?} ?
  assert unix.poll_fds([entry], 20s)? == []
  assert unix.poll_fds([entry], null)? == []
  … write "x", poll_fds(20s) == [entry], read "x", take_signals() == ["TERM"] …
  assert unix.poll_fd(reader, ["readable"], timeout_ms: -1)? == []
  assert unix.take_signals()? == ["HUP"]
  assert time.monotonic()? - started < 10000000000
  ```
  `poll_fds([entry], null)` and `poll_fd(..., -1)` are indefinite; only the captured
  TERM/HUP end them. (F4-39 §5.2 saw this test fail under shared-VM load earlier with the
  `< 10s` assertion left at 39.79 s — i.e. every other assertion held and the whole
  sequence had taken ~39.8 s instead of ~0.5 s.)

The other six `unix_poll.xsh` tests spawn nothing and use only finite waits.

## 3. Code review of the paths involved

xsh source at the frozen pin `df05e890`; fork sources at `laputa-systems/darling-xnu`
`e297c1d5` (the xnu pinned by `runtime-dev-aa590ee8`).

### 3.1 xsh child thread model (verified in the container)

`run_eval` uses `on_stack_of(12 MiB)` on Darwin (`src/runtime/eval.rs`): a worker thread
runs the script and the main thread blocks every signal
(`SignalsRoutedToWorker::on_this_thread`) and relays pending thread-owned signals
(`sigpending()` → `sigwait()` → `kill(getpid(), …)`) in a 1 ms loop. Observed on a sleeping
guest `xsh script.xsh` child in container `f449` (pid 52301, `/proc/<pid>/task`):
main `SigBlk 000000007ffbfeff` (all blockable signals) in `hrtimer_nanosleep` (the relay
loop) and worker `SigBlk 0` (unblocked) also sleeping; both `SigCgt 0000000f7ffafeff`
(`handle_cancellation_signal` installed by `install_cancellation_signal_handlers` at xsh
startup). With F4-35's delivery, a process-directed `kill(pid>0, SIGTERM)` from another
process goes to the first willing thread — the unblocked worker — or falls back to Linux
`__NR_kill` when the scan cannot decide.

### 3.2 Shutdown status (test 2) and captured signals (test 1)

- Shutdown: `handle_cancellation_signal` → `record_signal()` sets `PRIMARY_SIGNAL` and
  rings the wake pipe. Handlers are installed with `sa_flags = 0`, so a blocking `poll()`
  in `unix.poll_fds` returns `EINTR` even without the wake byte; `poll_fds_until` then
  calls `service_pending_signal`, which returns the shutdown error (status 3), unwinds the
  scope and runs the `defer`.
- Capture: `unix.signal_setup` installs `capture()` (sets the `PENDING` bit and rings the
  wake pipe) and unblocks the signals on the worker. `poll::step` re-checks
  `captured_signal_pending()` *after* `signal_wake_reader()` has opened the wake pipe, so
  the only lost-wake window is between the `service_pending_signal` snapshot and pipe
  creation on the process's very first poll; even then a capture TERM interrupts `poll`
  with `EINTR`, and any later wait sees the pending bit. The wake pipe is an accelerator,
  not the only exit.
- F4-35 target selection (`kill.c`, `signal_thread.c`): `pid > 0`, blockable ordinary
  signals use `tgkill` to the first willing thread (lowest tid that does not block the
  signal in `SigBlk`) or keep Linux's process kill when the scan is inconclusive
  (`other_sigwait`, partial view, `/proc` unavailable). No branch leaves the signal pending
  on the all-blocked main thread.

So a child parked in the script's indefinite wait would exit 3 within milliseconds of
xsht's SIGTERM and print `cleanup`; the observed status 137 with empty stdout is **not**
what a `poll_fds`-wait state produces.

### 3.3 `spawn run sh` — the unbounded parent wait (fork `sys_posix_spawn`)

Both tests start with `spawn run sh -c "sleep 0.2; kill -TERM $1"`; xsh's spawn writer on
Darwin (`src/runtime/spawn.rs`) calls Darwin libc `posix_spawn` → Darling
`sys_posix_spawn` (`darling/src/libsystem_kernel/…/process/posix_spawn.c` at `e297c1d5`).
After `sys_fork`, the parent (`else` branch, lines 743–800):

```
close_internal(pipe[1]);
for (;;) {
    do { bytes = sys_read_nocancel(pipe[0], &record, sizeof(record)); } while (bytes == -EINTR);
    if (bytes != sizeof(record)) break;
    …
}
…
if (ret == 0 && have_version) wait_for_exec_checkin(my_pid, forked_version);  /* up to 10 s */
```

The pipe is created `O_CLOEXEC`; the child writes one 8-byte `spawn_record_version` before
`sys_execve_with_spawn_options` and the write end is closed by the kernel only when the
exec takes effect (or an error record is written). The read is **blocking and retried on
EINTR**, so while the forked child is stalled before/inside the exec (`sys_fork` page
tables, `dserver_rpc_*` spawn/exec RPCs, the spawn file actions, mldr loading the guest
`/bin/sh` = Darwin bash), the parent xsh has no timeout on this wait and cannot be
unwound by a signal: its `SIGTERM`/`SIGINT` handler runs, `PRIMARY_SIGNAL` is recorded, and
the `read()` returns `EINTR` and is immediately retried. `wait_for_exec_checkin` is bounded
at 10 s, the status-pipe read is not. (The direct probe in §4.2 shows the launch is fast at
the load this container reaches — max 31–44 ms — so this is a candidate only for the
heavier 26.04 runner contention, not a demonstrated stall.)

That state explains the matrix record without any signal/poll defect:
- the child xsh is parked in `spawn run sh` (before `unix.poll_fds`), so neither the
  guest `sh`'s kill nor xsht's timeout SIGTERM can make it reach status 3 / `cleanup`;
- xsht's SIGTERM is followed by SIGKILL after 1 s → `status: 137`, empty stdout, for
  both tests (both call the same spawn first);
- the 26.04 shard was 1.7× slower overall, i.e. under the contention in which a fork/exec
  or darlingserver RPC stall is plausible;
- F4-39's 39.8 s `< 10s` failure fits a signaller launch that returned late rather than a
  lost signal (with every other assertion holding).

F4-14 §6's XSH-740 note recorded the same lead earlier ("the parent was waiting in direct
posix_spawn's 8-byte handshake pipe that the spawned `sh` inherited — a Darling-side lead
to check (posix_spawn handshake descriptor inheritance)"); F4-19 fixed the CLOEXEC sweep
that let a *previous* spawn's pipe leak into a later child. The residual unbounded wait
itself was not changed.

## 4. Reproduction attempts in container `f449`

Container `f449` (sentry `ctrs`, `ubuntu:26.04` arm64, kernel `7.3.7`, user `ubuntu` uid
1000, 17 vCPU visible, 38,512 MB RAM, no cgroup cpu/memory limit), one container at a time.
Runtime `runtime-dev-aa590ee8` release archives verified against
`runtime/manifest/manifest.json`: `darling-macho.tar.xz` sha256 `88444e3b6a59…`,
`darling-host-arm64.tar.xz` sha256 `e7bf4ddadcd9…`, extracted to `/opt/rt/opt/darling`
(setuid bits stripped), loader `runtime/loader/loader.py --mode nonroot`, compat
`699fdeb80bbd…` (default). Frozen XSH `df05e890` source
(`campaign/cases/fixtures/buildxsh/xsh-src.tar.gz` sha256 `8786d24b…`) cross-built on the
macOS host with `nightly-2026-11-09` + `toolchain/zigcc`: `xsh` sha256
`29903a78480bc486e623d8e12a8bb661c2c113663689e6fbee038b4b0483943f` (54,596,752 B),
`xsht` sha256 `4b3c88bb79f70a7be3b39bc5af07a40788a56036ebe3236fd641e1937a925f94`
(62,412,112 B); guest `f401_shim` from `qualification/xsh/scripts/guest_shim.c`; guest git
and guest `cc` (over pinned Linux zig 0.17.1) staged exactly as `run_suite.py` does; every
run through `qualification/xsh/scripts/run_suite.py --mode guest --only xsh.suite.scripts.stdlib.v1`.

| run | selector / load | result |
|---|---|---|
| isolated | `--exact-id …test_unix_poll_ends_for_a_captured_signal_until_it_is_taken` | 1 passed / 0 failed / 0 timed_out, 7.8 s |
| isolated | `--exact-id …test_unix_poll_fds_signal_ends_an_indefinite_wait_with_the_shutdown_status` | 1 passed / 0 failed / 0 timed_out, 9.4 s |
| 4 concurrent lanes × 6 iterations | both IDs per lane (xsht default `jobs` = 2 for two selected tests), 48 test outcomes | **48 passed**, 0 failed, 0 timed_out (lane wall 17.9–49.6 s) |
| full stdlib case, unpinned (`xsht` jobs = 17) | 152 files, 1659 IDs | 1428 passed / 0 failed / 0 timed_out / 231 skipped, 46.8 s |
| full stdlib, pinned to 4 CPUs (`sched_setaffinity`; `xsht` jobs = 4, as on the runner) ×2 | 1659 IDs | it0 1428/0/0 90.1 s; it1 1427/**1**/0 74.2 s — failed `tests/xsh/stdlib/process.xsh::test_process_handle_cancel_stops_the_child` (`assertion failed: ! marker.exists()?`) |
| full stdlib, pinned 4 CPUs + 4 CPU burners on the same CPUs ×2 | 1659 IDs | it0 1427/**1**/0 110.4 s — `process.xsh::test_process_spawn_timeout_and_return_transfer` (`spawn timeout did not expire`); it1 1426/**2**/0 117.5 s — same + `process.xsh::test_fifo_redirect_waits_end_on_signals_and_run_the_hook` (unhooked `launch.xsh` got extra stderr `err: canceled: process work was canceled by signal 2`) |
| 8 concurrent lanes × 4 iterations, pinned 4 CPUs + 4 burners | both IDs per lane; 32 lane-runs, 64 test outcomes | **64 passed**, 0 failed, 0 timed_out (lane wall 36.9–55.7 s) |
No unix_poll ID failed in any of the five full-case runs; the container's load failures are
all timing-bounded `process.xsh` spawn/cancel tests (the F4-14 class).

### 4.1 Diagnostic guest scripts (same steps, timestamps)

`diag_script.xsh` runs the captured-signal sequence with `time.monotonic()` prints:
`signal_setup(["TERM","HUP"])`, `spawn run sh -c "sleep 0.2; kill -TERM $1; sleep 0.2; kill -HUP $1"`,
`poll_fds([], null)` → `take_signals()` → `poll_fds([], null)` → `take_signals()`, each
through the loader:

- quiet: wall 7.5 s; `spawn_returned` 5 ms; TERM captured at 256 ms; HUP at 491 ms.
- 16 runs, 4 lanes pinned to CPUs 0–3 with 4 burners on 0–3: all rc 0; `spawn_returned`
  6–63 ms; TERM 283–473 ms; HUP 512–808 ms; wall 10.5–13.9 s (no stall, no hang).

### 4.2 Spawn latency probe (`posix_spawn` of the guest `/bin/sh`)

A guest C probe (`spawn_latency`, built with `toolchain/zigcc`) runs the fork's
`sys_posix_spawn` directly from the guest and times `posix_spawn` and spawn+`waitpid` for
the guest `/bin/sh` (Darwin bash): mode `fast` = `sh -c "exit 0"`, mode `signaller` =
`sh -c "sleep 0.2; kill -TERM $1" sh 999999` (the tests' signaller shape). Result: quiet,
20 `fast` spawns, max `posix_spawn` **32.1 ms** (max spawn+wait 372.8 ms); pinned to CPUs
0–3 with 4 burners, 60 `fast` spawns, max `posix_spawn` **43.7 ms** (max spawn+wait
1,063.7 ms, none over 100 ms / 1,000 ms, 0 failures); pinned to CPUs 0–3 with 4 burners,
20 `signaller` spawns, max `posix_spawn` **31.0 ms** (max spawn+wait 1,031.4 ms, none over
100 ms, 0 failures; bash's `kill: (999999) - No such process` on stderr as expected). So
the signaller launch itself is fast at the load levels this container reaches; a >120 s
stall in it would need the 26.04 runner's contention, which this container did not reach
(5 full-case runs, 0 unix_poll failures).

### 4.3 Thread model sample

A `time.sleep(15s)` guest `xsh script.xsh` child sampled from the host `/proc`: 2 threads —
pid 52301 `comm=main` `SigBlk 000000007ffbfeff` (`hrtimer_nanosleep`, the relay loop) and
tid 52344 `SigBlk 0` (`hrtimer_nanosleep`, the evaluator); both `SigCgt 0000000f7ffafeff`;
`SigPnd 0` on both.

## 5. Hosted reproduction attempts

### 5.1 `f4-flake-probe.yml` (branch `lane/f4-49-unix-poll` at `ccf41a9`, new probes)

Added two minimal probe specs to `qualification/xsh/repro/flake_probe.xsh`:

- `stdlib_unix_poll`: `xsht_spec`, the two IDs, repeat 5, loader timeout 700 s, per-test
  `120s` (same as the matrix);
- `stdlib_unix_poll_load`: `load_spec`, the two IDs, repeat 3, 4 parallel lanes, per-test
  `120s`.

Run [53102692538](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/53102692538)
(both runners; artifacts `18387570271` 24.04, `18387580771` 26.04):

| probe | ubuntu-24.04-arm | ubuntu-26.04-arm |
|---|---|---|
| `stdlib_unix_poll` (5 attempts × 2 IDs) | 10/10 passed, 9.37–10.27 s per attempt | 10/10 passed, 9.22–9.87 s |
| `stdlib_unix_poll_load` (3 attempts × 4 lanes × 2 IDs) | 24/24 passed, 21.4–23.1 s per attempt | 24/24 passed, 20.8–24.6 s |

### 5.2 Full stdlib case on ubuntu-26.04-arm (`f4-xsh-debug.yml`)

Dispatched `f4-xsh-debug.yml` at main with `cases=xsh.suite.scripts.stdlib.v1`, no extra
args (the exact matrix shard workload on the failing runner):
[run 53103238917](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/53103238917),
job `xsh cases (ubuntu-26.04-arm)` success, diagnostics artifact
`f4-xsh-diag-ubuntu-26.04-arm-53103238917` (`18387687457`):

```
case_id xsh.suite.scripts.stdlib.v1  status pass_native  counts passed 1428 / failed 0 / timed_out 0 / skipped 231
run scripts rc 0 timed_out False duration_ms 97816.2
```

i.e. the full 1659-ID stdlib case passes on ubuntu-26.04-arm with the same counts as the
24.04 shard, in 97.8 s (the failing matrix shard took 189.6 s with the two timeouts). The
matrix timeouts are therefore transient on that run, not a deterministic 26.04 behaviour.

## 6. Disposition and recommendation

- **No fix in compat, fork, or harness here.** No signal-delivery or poll-wakeup defect was
  demonstrated; the code paths are sound by inspection and by every isolated/loaded/hosted
  run above. Per lane instructions no timeout was changed.
- **Recorded known (F4-14 load/timing class).** The two IDs are load-sensitive stdlib
  signal-wait tests alongside the earlier F4-39 §5.2 observations (`unix_poll.xsh`
  captured-signal `<10s`, `unix_accept_after_the_client_left`, `unix_process.xsh` 30 s
  block, `unix_exec_inherits_unsearchable_working_directory` 5 s budget) and the
  `process.xsh` timing flakes that the pinned/loaded container runs do reproduce.
  Recommendation to the coordinator: keep these two IDs in the F4-14 ledger as
  load-sensitive; do not treat them as a product regression unless a fresh matrix repeats
  them.
- **Follow-up unit if the owner wants the class root-caused at the source:** capture a
  stuck child during a matrix stdlib shard (or the loaded 4-CPU container) with
  `qualification/xsh/repro/host_sampler.c`: if the hung `xsh script.xsh` child shows its
  evaluator worker inside `read` on the `sys_posix_spawn` status pipe (`pipe:[…]` fd pair
  with the worker in `anon_pipe_read`/`pipe_read`, no `sh` child yet or an `mldr` child
  not yet checked in), that confirms the unbounded parent-side wait in
  `darling-xnu .../process/posix_spawn.c`. Proposed fork change (needs the coordinator's
  go-ahead and a serialized fork build): make the parent's status-record read bounded and
  interruptible — `poll()` the read end with the same up-to-10 s budget as
  `wait_for_exec_checkin`, check for a pending recorded cancellation signal
  (`record_signal`/`PRIMARY_SIGNAL`) between polls, and return `-EINTR`/error instead of
  blocking indefinitely; or find why the child init RPC stalls under contention. That
  change is a fork-runtime build, not eligible for this lane without approval.
- **What is NOT the cause** (checked and ruled out by source + experiment): lost wake-ups
  on xsh's signal wake pipe (the wake pipe is an accelerator; handlers are `sa_flags = 0`
  so `poll` returns `EINTR`; the captured path re-checks `PENDING` after opening the pipe);
  F4-35 `tgkill` thread selection (the unblocked evaluator is chosen, and the `other_sigwait`
  and partial-view branches fall back to Linux process delivery); xsht's per-test timeout
  bookkeeping (120 s default verified in `commands.rs`); the compat dylib (no compat
  change in the 24.04→26.04 difference; both shards used `699fdeb8…`).

## 7. Files changed

- `qualification/xsh/repro/flake_probe.xsh`: added `stdlib_unix_poll` and
  `stdlib_unix_poll_load` probes (shared file; F4-48/F4-50/F4-51 may also edit it — these
  two entries are additive and were exercised by run 53102692538).
- `campaign/preflight/F4-49-unix-poll-timeouts.md`: this record.

No fork, compat, corpus, manifest, oracle, fixture, evaluator, pin, workflow, `ROADMAP.md`
or `qualification/xsh/scripts/*` change.

## 8. Commands

```sh
# container (ctrs, ubuntu:26.04 arm64): runtime + compat + frozen xsh products + guest shim
docker --context ctrs run -d --name f449 --platform linux/arm64 ubuntu:26.04 sleep infinity
#  (runtime-dev-aa590ee8 archives and xsh df05e890 products staged as described in §4)

# isolated exact IDs and the full case through run_suite.py --mode guest
XSH_SUITE_EXTRA_ARGS="--exact-id tests/xsh/stdlib/unix_poll.xsh::test_unix_poll_ends_for_a_captured_signal_until_it_is_taken" \
  python3 qualification/xsh/scripts/run_suite.py --mode guest --source /tmp/f4-01/xsh-src … --only xsh.suite.scripts.stdlib.v1
#   (full selector: no XSH_SUITE_EXTRA_ARGS; pinned: sched_setaffinity {0,1,2,3})

# hosted probes (both runners)
gh workflow run f4-flake-probe.yml --repo laputa-systems/action-macos-27-emulated \
  --ref lane/f4-49-unix-poll -f probes=stdlib_unix_poll,stdlib_unix_poll_load
# hosted full stdlib case on 26.04
gh workflow run f4-xsh-debug.yml --repo laputa-systems/action-macos-27-emulated \
  --ref main -f cases=xsh.suite.scripts.stdlib.v1
```
