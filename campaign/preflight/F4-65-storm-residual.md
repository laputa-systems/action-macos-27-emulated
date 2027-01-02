# F4-65 — storm residual: signal-handler RPC latency and the xsh ordering (lane F4-65)

Owner request (ticket AMAC-65, P1): work the signal-storm residual from
[F4-52 §5](F4-52-integration-timing-residuals.md) — the remaining F4 matrix
flip (`signal_storm_leaves_no_orphans_and_runs_cleanup_once_in_order`
seed 15, `signal_storm_scope_outcome_is_decided_once_before_cleanup`, and
the `os_hook`/`handled_signal` hook-cleanup rotations) — as two parts:

- **A. xsh ordering (upstream)**: `wait_children` checked `remaining == 0`
  before `check_cancellation`.
- **B. Darling signal-handler RPC latency**: a guest thread's ordinary
  signal delivery took three blocking darlingserver RPCs
  (`interrupt_enter`, `sigprocess`, `interrupt_exit`) on a saturated
  server, so under load the handler recorded SIGTERM hundreds of
  milliseconds late (F4-52 §5: the worker blocked in
  `__skb_wait_for_more_packets` on its RPC socket for ≥264 ms).

Base accepted main `5a546ea`; branch `lane/storm-residual-fix`.

## 1. Part A — upstream xsh XSH-782 (already fixed upstream)

The ordering defect is upstream ticket **XSH-782**, fixed in
`laputa-systems/xsh` by commit `9b84e403427bc8863eda254e06049bdc9a3ceeec`
(`fix(process): check cancellation after the last stage finishes`,
PR [#1933](https://github.com/laputa-systems/xsh/pull/1933), merged
2027-01-01 11:09Z; ticket closed in `c00e0ee09`). Upstream `wait_children`
now checks the timeout only while stages remain
(`if remaining > 0 && timeout_elapsed(deadline)`) and calls
`check_cancellation(group, children, &mut cancellation, policy)` before
`if remaining == 0 { break; }`, with regression test
`wait_children_observes_a_cancellation_recorded_as_the_last_stage_finishes`.
The frozen corpus pin `df05e890c` predates it; the XSH captain confirmed the
fix is in `release-252324ac8`, `release-6295f37e0`,
`release-07c42cdadc5a6ecb4aacf157fa3355d5ab8137fb` and later, and not in M3
`9dd90cb10` (nor `release-5e35891a1`, Linux-only assets).

This lane sent the finding with the exact lines (`src/runtime/process.rs`
lines 4876–4878 before 4882 at `df05e890c`) and the proposed patch to the
XSH captain (thread `b559b4e3-…`), who confirmed XSH-782 already covers it;
no xsh PR was opened from here and the frozen corpus pin is unchanged. The
corpus-revision lane is picking a pin that contains XSH-782.

## 2. Root cause of the Darling-side residual

### 2.1 Evidence from the F4-52 baseline samples (`lib_integration_full`, run 53131826942, 24.04, attempt 2)

The seed-15 failure (`signal storm seed 15 failed: cleanup order ["outer"]
is not a prefix of ["outer-err", "outer"]`, exit status 3, markers
`["outer"]`, `elapsed 1.809247959s`, `signaled_at 1.267331875s`):

- xsh pid 25733 (main thread 25733 in the 1 ms relay loop
  `hrtimer_nanosleep`; eval worker 25736); the script's handles: `sleep 0.6`
  25737, `sh -c "sleep 0.6 & wait"` 25738 with its `sleep 0.6` 25742, and
  the pipeline `run sleep 0.6 | run cat | run cat` 25739|25740|25741.
- `t=745263` (sample 481): pipeline children alive; worker 25736 in
  `poll_schedule_timeout` (xsh's 10 ms `await_child_exit` poll); the
  darlingserver main thread (tid 19183, the single-threaded work queue) in
  `ep_poll`.
- `t=745533` (sample 482): 25737 is a zombie; the pipeline's
  `sleep`/`cat` children are gone; the worker 25736 is in
  `__skb_wait_for_more_packets syscall=212 fd 0x3ffd` — a blocking
  `recvmsg` on its darlingserver RPC socket — the darlingserver main thread
  is `R`; eleven other guest threads are also in `__skb_wait_for_more_packets`.
- `t=745798` (sample 483): worker running, 25738 zombie; `t=746065`
  (sample 484): xsh a zombie. The injection (`signaled_at 1.267 s`) falls
  at `t≈745470–745720`, while the worker was in the RPC wait window.

Darlingserver's main thread in that attempt: `R` in 228 of 547 samples,
`S` in 318, continuous `R` streaks up to 24 samples (6.1 s); passing
attempts 0 and 6 show the same shape (329/751 and 231/509 `R`, max streaks
14 and 18). Every ordinary signal paid `interrupt_enter` → `sigprocess` →
`interrupt_exit` on that single-threaded queue, so the handler's recording
of SIGTERM could trail the send by the server queue latency; the 0.6 s
pipeline finished in the meantime, and xsh's pre-XSH-782 ordering dropped
the cancellation.

### 2.2 Why the handler needed the server (and when it does not)

`sigexc_handler` (`darling-xnu`
`darling/src/libsystem_kernel/emulation/src/linux_premigration/signal/sigexc.c`)
unconditionally took the server path: `sigexc_interrupt_enter`
(`dtape_thread_sigexc_enter` + `dserver_rpc_interrupt_enter`), then
`dserver_rpc_sigprocess` (`Thread::processSignal`: exception delivery for
traps/`EXC_SOFT_SIGNAL`, classic-ptrace stops), then
`dserver_rpc_interrupt_exit`.

For an **ordinary signal** (not a fault, not SIGCONT) in a process that no
debugger or tracer receives, none of that server state is needed: XNU
delivers such a signal in-kernel (disposition, mask, default action,
kqueue notification), which is what the handler's code below the RPCs
already implements. The one case that still needs the server is a signal
that **ends a call the signal may interrupt** (the `ALLOW_INTERRUPTIONS`
calls: `semaphore_wait*`, `mach_msg*`, `psynch_*`, `fork_wait_for_child`,
`mach_eventlink_*`, `wait_system_config`): it ends that call with `EINTR`,
and only the server can tell the call so.

## 3. Fix — Darling fork branches (`fix/f4-65-signal-handler-rpc`)

### `laputa-systems/darling-xnu` `7ae57755a06a7a24a6168a3895f0265072f9689d`

Parent `1e8ecd0271eb956d6e61243faf2f254c11414c2d` (the `runtime-dev-c6606824`
xnu pin); commits `b8e26955`, `7ae57755`:

- `emulation/include/linux_premigration/resources/dserver-rpc-state.h` (new):
  `unsigned char __dserver_signals_reported` (the flag darlingserver keeps
  in this process, 1 until the server answers) and the interruptible-call
  marks `__dserver_rpc_interruptible_enter/-leave` and
  `__dserver_rpc_in_interruptible_call`, defined in
  `emulation/src/linux_premigration/resources/dserver-rpc-defs.c`.
- `sigexc.c`: `sigexc_local_delivery(linux_signum, info)` is true when the
  flag is 0 (no debugger or tracer receives the process's signals), the
  signal is not a fault (`is_thread_fault`) and not SIGCONT, the thread has
  a server connection (not a non-Darwin thread, which the server path
  requeues), and the thread is not inside an interruptible call. The
  handler then takes the local branch: `sigexc_count_unseen` when no app
  handler runs, `sigexc_kqueue_notify`, and the application's handler or
  the default action through the factored `sigexc_deliver` (identical
  disposition/mask/default-effect logic, including the
  SIGSTOP/SIGTSTP/SIGTTIN/SIGTTOU default-stop emulation with
  `continued_since(before, ask_tracer=false)` and the SIGTSTP handler
  reinstall), `restart_if_in_restartable_range`, guard restore — with no
  `interrupt_enter`, no `sigprocess`, no `get_tracer` round trip and no
  `interrupt_exit`. The server path uses the same `sigexc_deliver` code
  unchanged (`ask_tracer=true` keeps the `dserver_rpc_get_tracer` check).
- `sigaction.c` `handler_linux_to_bsd_wrapper` (SIGCHLD/SIGTTOU/SIGTTIN):
  skips `sigexc_interrupt_enter(false)` / `dserver_rpc_interrupt_exit()`
  when `sigexc_local_delivery` holds.
- `bsdthread_register.c` `set_thread_handles` (main thread at register,
  every new thread, a fork child): calls
  `dserver_rpc_set_signal_reporting_flag(&__dserver_signals_reported)`; a
  failed call (older server, exiting process) leaves the flag at 1.

### `laputa-systems/darlingserver` `c03c319847deb15f0af75f4afec7fb02ce519c11`

Parent `8a81d779f164d0c577eeadf609bdb08d25e07231` (the
`runtime-dev-c6606824` darlingserver pin); commits `de0633a2`, `8eb4e9bd`,
`b4b1170b`, `c03c3198`:

- `scripts/generate-rpc-wrappers.py`: appends the
  `set_signal_reporting_flag` call (call number 172, after
  `get_exit_status`; existing call numbers unchanged) and emits at the top
  of every generated `ALLOW_INTERRUPTIONS` wrapper a
  `__attribute__((cleanup(__dserver_rpc_interruptible_leave)))` slot that
  marks the thread inside such a call for its duration (the same functions
  the client's `sigexc_local_delivery` tests).
- `src/call.cpp`: `Call::SetSignalReportingFlag::processCall()` (the
  calling process's `setSignalReportingFlagAddress`), and a publish after
  `PtraceSigexc` changes the sigexc-enabled state.
- `src/process.cpp` / `internal-include/darlingserver/process.hpp`:
  `signalsReportedLocked()`, `setSignalReportingFlagAddress(address)`,
  `publishSignalReporting()` — writes `signalsReported()` (1 for
  `dtape_task_sigexc_enabled` or classic-traced with a live tracer, else 0)
  as a byte into the process at the registered address, serialized by
  `_signalReportingLock` under the shared process lock held across the
  write, cached (`_signalReportingPublished`) so only a change writes
  again, and reset at exec (`notifyCheckin`; the new image's byte starts
  as 1 and its libpthread registers the new address). Called after
  `setTracerProcess`, `clearTracerProcess`, `setClassicTraced`,
  `resumeClassicStop(detach)` and `PtraceSigexc`.
- `tools/dserverdbg-rpc-defs.h`, `tests/host/rpc_hooks.h`: no-op
  `__dserver_rpc_interruptible_enter/-leave` for the other targets that
  compile the generated `rpc.c`.

### `laputa-systems/darling` `98a7f41abea17805fa12c98cdf2454e4b728b7ec`

Parent `c6606824b4a9e3a71f634e32f1a4edae47c3e7c2` (the
`runtime-dev-c6606824` default runtime): pins `src/external/xnu` to
`7ae57755…`, `src/external/darlingserver` to `c03c3198…`, and adds the
no-op marks to mldr's `src/startup/mldr/resources/dserver-rpc-defs.h`.

Compatibility is one-sided and safe: an old client never calls
`set_signal_reporting_flag`, the flag stays 1 and every signal takes the
server path; a new client talking to an old server gets `ENOSYS` for the
call and leaves the flag at 1. The generated `rpc.c` was compiled with gcc
against all three hook headers (mldr's, dserverdbg's, the host tests'), and
`darlingserver` `src/process.cpp` and `src/call.cpp` were syntax-checked
with g++ (Ubuntu 24.04, the build prerequisites); the xnu C sources rely on
the CI build (their SDK headers are generated).

## 4. Build

Incremental fork artifact, `fork-runtime-build.yml` run
[53237158621](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/53237158621)
(ubuntu-26.04-arm): success.

- `fork_sha=98a7f41abea17805fa12c98cdf2454e4b728b7ec`,
  `baseline_sha=c6606824b4a9e3a71f634e32f1a4edae47c3e7c2`,
  `baseline_run_id=53107178521`,
  `build_targets='src/external/xnu/darling/src/libsystem_kernel/all
  src/external/dyld/all src/external/libkqueue/all
  src/external/darlingserver/all src/startup/mldr/all'`.
- Artifact `darling-runtime-arm64-98a7f41abea17805fa12c98cdf2454e4b728b7ec`:
  - `darling-macho.tar.xz` 171,442,592 B sha256
    `adc1cc5747e1df94713982ac40913fd44b28d4e5c78122928abdc3c27fd9d442`
  - `darling-host-arm64.tar.xz` 5,377,548 B sha256
    `e5f94c363158dda00067395506e71483f2b40d81701a1ad9f9e7f285293df54e`
  - 26 changed files (`incremental.json`): `mldr`, `dyld`,
    `libdyld.dylib`, `libsystem_kernel.dylib`, 20 `xtrace-mig` dylibs,
    `bin/darlingserver`, `bin/mldr`.
  - extracted binaries: `libsystem_kernel.dylib` sha256
    `a9711a721e3585ebc0df2067b6a5886f38a5c2e1073b25e812f8f2b74b13bafd`,
    `darlingserver` sha256
    `02aa0222abef6da7cb913a401dd386a062c3d97a85cbef5a07afc3d2b99f43a7`,
    `mldr` sha256
    `dd38a6257e1e637038d0da660e52379f905fc68ea82f5da63da5efa682569cb2`,
    `dyld` sha256
    `f9735e1398a10d2ddcc6610dffb546846486e99164bd779405494e7f9acc1eeb`.
  - symbols: dylib has `_sigexc_local_delivery` and `_sigexc_deliver`,
    `___dserver_signals_reported`, `___dserver_rpc_interruptible_enter/-leave`,
    `_dserver_rpc_explicit_set_signal_reporting_flag`; darlingserver has
    `Call::SetSignalReportingFlag::processCall`,
    `Process::setSignalReportingFlagAddress`, `Process::publishSignalReporting`.

## 5. Verification

All probe runs use the shared `f4-flake-probe.yml` workflow on the two
hosted runners (`ubuntu-24.04-arm`, `ubuntu-26.04-arm`); compat
`5f79ca4d…` (current main) throughout; the fork artifact is installed with
`fork_runtime_run_id=53237158621`,
`fork_runtime_sha=98a7f41abea17805fa12c98cdf2454e4b728b7ec`.

### 5.1 Deterministic flag probe (`signal_reporting_probe`, new cprobe)

`qualification/xsh/repro/signal_reporting_probe.c` resolves the
`__dserver_signals_reported` byte from the mapped `libsystem_kernel.dylib`
symbol table (like `sigdiag.c` resolves `sig_handlers[]`), prints it before
and inside a self-sent SIGTERM handler, and prints `PASS local delivery`
when it is 0 (rc 0); an absent symbol is rc 7 (a pre-F4-65 runtime).

Run [53244082795](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/53244082795)
(fork artifact) and [53244085134](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/53244085134)
(default runtime), both `probes=signal_reporting_probe repeat=2` at branch
`lane/storm-residual-fix` (`e7a17ed1`), artifacts
`f4-flake-probe-ubuntu-{24.04,26.04}-arm-<run>`:

| runtime | runner | attempts | rc | stdout |
|---|---|---|---|---|
| fork `98a7f41…` (run 53244082795) | 24.04 | 2/2 | 0 | `symbol present flag=0`, `handler ran=15 saw_flag=0`, `PASS local delivery` |
| fork `98a7f41…` | 26.04 | 2/2 | 0 | same |
| default `c6606824` (run 53244085134) | 24.04 | 2/2 | 7 | `symbol absent from libsystem_kernel.dylib (resolve=1): pre-F4-65 runtime` |
| default `c6606824` | 26.04 | 2/2 | 7 | same |

The flag is 0 (local delivery) in the fork runtime and the symbol does not
exist in the default runtime, deterministically on both runners.

### 5.2 `lib_integration_full` repeat=10, `load_sample=true` (run 53239037308)

Run [53239037308](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/53239037308)
(`probes=lib_integration_full repeat=10 load_sample=true`, fork artifact),
artifacts `f4-flake-probe-ubuntu-{24.04,26.04}-arm-53239037308`. Compared
against the two before runs on the same default runtime `c6606824` and
compat: run 53131826942 (`compat 3c9938e3`, sampled) and run 53135089815
(`compat 5f79ca4d`, the current main compat). Per-attempt results
(`results.json` of each artifact):

| run | runner | clean | storm seed 15 | scope_outcome | handled_signal | pipeline_job_reports_exit | other |
|---|---|---|---|---|---|---|---|
| 53131826942 before (compat 3c9938e3) | 24.04 | 6/10 | 2/10 (a2,a6) | — | — | — | `live_handles` 2/10 (a1,a3) |
| 53131826942 before | 26.04 | 3/10 | 2/10 (a4,a8) | — | — | — | `live_handles` 5/10 (a0,a1,a7,a8,a9), `unix_pid1_event` 1/10 (a5) |
| 53135089815 before (compat 5f79ca4d) | 24.04 | 5/10 | 4/10 (a0,a3,a6,a9) | 1/10 (a5, INT) | — | — | — |
| 53135089815 before | 26.04 | 6/10 | 2/10 (a7,a9) | 1/10 (a8, INT) | 1/10 (a2) | — | — |
| **53239037308 after (F4-65 fork)** | 24.04 | **8/10** | **2/10 (a2,a7)** | **0/10** | **0/10** | 1/10 (a7) | — |
| **53239037308 after (F4-65 fork)** | 26.04 | **8/10** | **2/10 (a2,a3)** | **0/10** | **0/10** | 0/10 | — |

Storm-family failures over the 20 full-binary attempts: 13/20 before
(compat 5f79ca4d) → 4/20 after; `scope_outcome` INT/TERM and
`handled_signal` (self-sent signals, no harness gate delay)
3/20 → 0/20. `live_handles`/`sigterm_drains`: 0/20 in both before and
after (the compat fix). Clean attempts 11/20 → 16/20. All four after-run
seed-15 failures are the same shape (`markers ["outer"]`, exit status 3,
`signal TERM escalated cleanup after TERM`).

### 5.3 The four remaining seed-15 failures are the frozen harness's late gate send

With the fork runtime the handler no longer pays the RPCs, yet 2/10 per
runner still fail. The `load_sample=true` `/proc` samples show why, and that
the handler latency is no longer what decides them. For every seed-15
failure (before and after), comparing the harness's `signaled_at` with the
sample timeline (`t` in ms, `delta = 250 ms` sampling interval):

| attempt | `signaled_at` | injection t (xsh first sample − ≤250 ms + `signaled_at`) | pipeline children (live) by sample | state of the worker in the window |
|---|---|---|---|---|
| before 24.04 a2 | 1.267 s | 745472–745722 | 5 @745263 → 1 @745533 → 0 @745798 | `__skb_wait` @745533 (RPC wait) |
| before 26.04 a8 | 1.187 s | 2115360–2115610 | 5 @2114965 → 1 @2115243 → 0 @2115507 | `__skb_wait` @2115243 and @2115507 |
| after 24.04 a2 | 1.399 s | 682002–682252 | 5 @681654 → 0 @681918 | R @681918, `__skb_wait` @682179 |
| after 24.04 a7 | 1.277 s | 1606100–1606350 | 5 @1605884 → 0 @1606152 | R @1606152, R @1606423 |
| after 26.04 a2 | 1.160 s | 696233–696483 | 5 @696141 → 0 @696401 | R @696401, R @696666 |
| after 26.04 a3 | 1.129 s | 831392–831642 | 5 @831045 → 1 @831305 → 0 @831569 | R @831569, R @831837 |

The gated injection is scheduled `280.05 ms` after the harness's loop first
observes the `registered` marker (`execute_with_signal_gate` in
`tests/runtime/signal_storm.rs`). The marker is written within the first
100–250 ms of xsh (all children are already running by the first sample
after startup), yet the injection goes out at `signaled_at 1.13–1.40 s`:
the harness's polling loop is stalled ~0.85–1.0 s before it notices the
marker. The loop calls `progress()` every 100 ms, and on macOS/Darling
`live_tagged_processes` is `tests/runtime/mac_processes.rs`:
`proc_listallpids` plus **two `proc_pidinfo` calls per live process**
(`PROC_PIDTBSDINFO`, `PROC_PIDVNODEPATHINFO`) — on Darling every one of
them is a darlingserver RPC, ~2 × (number of processes) sequential RPCs
through the single-threaded server per `progress()` call, competing with
the four libtest threads and the sampler. The injection therefore lands at
or after the `sleep 0.6` pipeline's natural completion (children gone
0–440 ms before the send in the after failures); once the script's main has
returned `Ok` and its `defer` wrote `outer`, no runtime signal-handler
change can make the `errdefer` run — xsh's post-main checkpoint reports the
escalation (`exit status 3`), exactly the observed outcome. In the before
run the same late send combined with the RPC-bound handler (worker in
`__skb_wait` at the window in 24.04 a2 and 26.04 a8) and with the pre-XSH-782
`wait_children` ordering.

So of the two mechanisms, the handler RPC latency is removed (flag 0, no
handler RPCs; the self-signal storm tests 0/20), and what remains in the
frozen corpus is harness-side gating: the injection origin should not
depend on a loop whose sampling call costs O(processes) RPCs (e.g. derive
it from the marker file's mtime, or check the due injections before the
sampling `progress()`, or count only processes whose path matches without
per-PID `proc_pidinfo`). That belongs upstream with XSH-782 in the corpus
revision; it is not a runtime defect. The XSH captain filed it as
**XSH-790 (P3)**, PR
[#1964](https://github.com/laputa-systems/xsh/pull/1964) (docs-only ticket
`work/tickets/XSH-790.json`, `d5c5220`): *signal_storm gated injection
starts after the loop observes `registered`, so a slow progress() sample
sends the signal after the script already finished* — it records this
finding (`tests/runtime/signal_storm.rs:501` sets `injection_origin` on
first observation of `registered.exists()`; `progress()` at 377 calls
`live_tagged_processes`), recommends the mtime origin / check-before-sample
/ cheaper enumeration fixes, and has done_when "a slow progress() sample
can't delay the first gated injection, and seed 15 passes 10/10 under
load"; no lane yet.

### 5.4 One new non-storm observation

`runtime::process::pipeline_job_reports_exit_while_another_stage_stays_stopped`
failed once in 10 on 24.04 attempt 7 (`expected exited pipeline job stage,
got Stopped { signal: 18 }`, `tests/runtime/process.rs:1336`), in the same
attempt as a seed-15 storm failure (heavy load). The test never failed in
the 30 attempts of the two before runs or the 26.04 after run. It is the
stop/continue family documented in
[F4-determinism-and-license-plan](F4-determinism-and-license-plan.md)
(`got Stopped { signal: 17 }`, fixed by the real-kernel `kill(SIGSTOP)`
change); signal 18 is the Darwin SIGTSTP of the test's own group stop
re-reported after `job.resume()`. The local default-stop path for SIGTSTP
is the same `sigexc_deliver` code the server path ran (the only difference
is that the `get_tracer` RPC is skipped for an untraced process), so it is
recorded as a load/stop-continue race observation, not attributed to the
F4-65 change; rerun if it recurs.

### 5.5 Sibling probes (run 53239039456)

Run [53239039456](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/53239039456)
(`probes=lib_integration_storm,lib_live_handles repeat=10`, fork
artifact), artifacts
`f4-flake-probe-ubuntu-{24.04,26.04}-arm-53239039456`:

| probe | 24.04 | 26.04 |
|---|---|---|
| `lib_integration_storm` (96 seeds/attempt) | **10/10** (69–70 s) | **10/10** (49–51 s) |
| `lib_live_handles` | **10/10** (10.7–10.8 s) | **10/10** (9.6–9.7 s) |

No regression against F4-52's post-compat run 53135092020 (10/10 both
runners for both probes).

## 6. Commands

Fork commits pushed (no PRs, no merges):

```sh
# branches fix/f4-65-signal-handler-rpc in each fork:
#   laputa-systems/darling-xnu      7ae57755a06a7a24a6168a3895f0265072f9689d
#   laputa-systems/darlingserver    c03c319847deb15f0af75f4afec7fb02ce519c11
#   laputa-systems/darling          98a7f41abea17805fa12c98cdf2454e4b728b7ec
```

Build (GitHub-hosted, incremental candidate):

```sh
gh workflow run fork-runtime-build.yml -R laputa-systems/action-macos-27-emulated \
  --ref main -f fork_sha=98a7f41abea17805fa12c98cdf2454e4b728b7ec \
  -f baseline_sha=c6606824b4a9e3a71f634e32f1a4edae47c3e7c2 \
  -f baseline_run_id=53107178521 \
  -f build_targets='src/external/xnu/darling/src/libsystem_kernel/all src/external/dyld/all src/external/libkqueue/all src/external/darlingserver/all src/startup/mldr/all'
gh run download 53237158621 -R laputa-systems/action-macos-27-emulated \
  -n darling-runtime-arm64-98a7f41abea17805fa12c98cdf2454e4b728b7ec
```

Fork-artifact probes:

```sh
gh workflow run f4-flake-probe.yml -R laputa-systems/action-macos-27-emulated \
  --ref main -f probes=lib_integration_full -f repeat=10 -f load_sample=true \
  -f fork_runtime_run_id=53237158621 -f fork_runtime_sha=98a7f41abea17805fa12c98cdf2454e4b728b7ec
# run 53239037308, artifacts f4-flake-probe-ubuntu-{24.04,26.04}-arm-53239037308
gh workflow run f4-flake-probe.yml -R laputa-systems/action-macos-27-emulated \
  --ref main -f probes=lib_integration_storm,lib_live_handles -f repeat=10 \
  -f fork_runtime_run_id=53237158621 -f fork_runtime_sha=98a7f41abea17805fa12c98cdf2454e4b728b7ec
# run 53239039456
gh workflow run f4-flake-probe.yml -R laputa-systems/action-macos-27-emulated \
  --ref lane/storm-residual-fix -f probes=signal_reporting_probe -f repeat=2 \
  -f fork_runtime_run_id=53237158621 -f fork_runtime_sha=98a7f41abea17805fa12c98cdf2454e4b728b7ec
# run 53244082795 (fork artifact) and 53244085134 (default runtime, no fork inputs)
```

The before runs were F4-52's: baseline
`gh workflow run f4-flake-probe.yml --ref lane/f4-52-signal-timing -f probes=lib_integration_full -f repeat=10 -f load_sample=true`
(run 53131826942) and its post-compat `lib_integration_full` repeat=10 run
53135089815 (artifacts parsed locally for the per-attempt tables above).

## 7. Disposition

- **Fixed (Darling side, fork branches above)**: ordinary guest signals
  are delivered by `sigexc_handler` without the three darlingserver RPCs
  while the process's signals are reported to no debugger or tracer and
  the thread is not inside an interruptible call; darlingserver publishes
  that answer into the process's `libsystem_kernel.dylib` flag
  (`set_signal_reporting_flag`, new call 172) and the generated
  `ALLOW_INTERRUPTIONS` wrappers mark themselves for the handler.
  Deterministic check: `signal_reporting_probe` (flag 0, `PASS local
  delivery` on the fork artifact; symbol absent on the default runtime).
  Effect on `lib_integration_full` repeat=10 (`load_sample=true`, run
  53239037308): storm-family failures 13/20 → 4/20, the self-signal storm
  tests (`scope_outcome` INT/TERM, `handled_signal`) 3/20 → 0/20, clean
  full-binary attempts 11/20 → 16/20 (24.04 5→8, 26.04 6→8); siblings
  `lib_integration_storm` and `lib_live_handles` 10/10 both runners.
- **Residual (frozen xsh test harness, upstream, XSH-790)**: the four
  remaining seed-15 failures per 20 attempts are the gated injection being
  sent at or after the script's natural completion because
  `execute_with_signal_gate`'s polling loop stalls ~0.85–1.0 s in its
  per-100 ms `progress()` call (`live_tagged_processes` →
  `proc_listallpids` + 2 `proc_pidinfo` RPCs per live process on Darling).
  Filed upstream as XSH-790 (PR [#1964](https://github.com/laputa-systems/xsh/pull/1964),
  docs-only). Together with XSH-782 (`wait_children` reorder, already
  upstream in `release-07c42cdad…`) this belongs to the corpus revision: a
  pin that contains XSH-782 and a harness whose gate does not wait on an
  O(processes) RPC sampling call (or checks the due injections before
  sampling) closes seed 15; no Darling change can affect a signal sent
  after the outcome.
- **Observation**: one `pipeline_job_reports_exit_while_another_stage_stays_stopped`
  failure (1/10, 24.04, same loaded attempt as a storm failure), the known
  stop/continue family, not attributed to this change.
- No change to the frozen corpus pin, oracle/baseline digests, accepted
  case IDs, `campaign/queue.tsv`, or the pinned compat dylib. The fork
  branches are not merged into fork masters; the captain handles
  promotion. Closure needs: the fork heads (`darling-xnu` `7ae57755`,
  `darlingserver` `c03c3198`, `darling` `98a7f41`) promoted as a runtime
  and the corpus revision to carry XSH-782 and the harness gate timing
  fix; the frozen pin stays `df05e890c` in this lane.
