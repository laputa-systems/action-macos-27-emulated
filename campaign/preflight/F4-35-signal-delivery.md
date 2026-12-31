# F4-35 — pending-signal thread ownership (lane F4-35)

Role: close the F4 pending-signal delivery gap. `xsh.suite.crate.xsh.v1`
failed `runtime::process::tests::pending_signal_relay_skips_shared_signals_and_re_raises_thread_private_ones`
on both runners in matrix 52894104119 (3775 passed / 3 failed / 17 skipped),
and `pending_probe` returned 7 on both runners (F4-14 §8,
`lib_pending_signal`, `pending_probe.c`). Root cause: Darling's `sys_kill`
leaves a process-directed signal that every thread blocks in Linux's shared
pending set, where the first thread to unblock takes it; XNU attaches it to
one thread at send time. Fix on `laputa-systems/darling-xnu`
`fix/f4-35-thread-pending-delivery`, pinned in `laputa-systems/darling`
`fix/f4-35-thread-pending-delivery`, verified in a 26.04 arm64 container.

## 1. Expected behaviour (pinned XSH `df05e890c`, `pending_probe.c`)

`src/runtime/process.rs` `probe_pending_signals_shared()` (lines 571–650)
installs a SIGURG handler that records the handler thread's
`pthread_self()`, blocks SIGURG on the calling thread, spawns a scoped
thread that inherits the blocked set, sends `kill(getpid(), SIGURG)`, and
then lets the spawned thread unblock SIGURG. It returns true only if the
handler ran on the spawned thread. The test at line 7254 asserts
`!pending_signals_are_shared()` ("XNU pending signals belong to one thread"),
then checks the relay: with `shared = true` it must leave a thread-pending
signal alone; with `shared = false` it consumes the pending signal with
`sigwait()` on the joining thread and re-raises it to the process, where the
unblocked receiver must run the handler within 1 s.

`qualification/xsh/repro/pending_probe.c` observes the same two delivery
paths in a stand-alone program: `pthread_kill(pthread_self(), SIGURG)` is the
control and `kill(getpid(), SIGURG)` is the failing case. In `observe()` the
sender blocks SIGURG, creates a worker that inherits the blocked set, calls
`sigpending()` and expects SIGURG pending, lets the worker unblock (which
must not receive it), then unblocks on the sender; the handler must run only
after the sender unblocks. It returns 7 if `kill` delivered the handler to
the worker or early.

## 2. XNU semantics

Apple OSS XNU `bsd/kern/kern_sig.c` `get_signalthread()`
([f6217f89 lines 1818–1861](https://github.com/apple-oss-distributions/xnu/blob/f6217f891ac0bb64f3d375211650a4c1ff8ca1ea/bsd/kern/kern_sig.c#L1818-L1861));
same function in the fork at `c03b1cb1` lines 2095–2143:

- A process-directed `kill()` goes through `psignal_internal()->get_signalthread()`.
  The first pass walks `p->p_uthlist` and picks the first thread whose
  `uu_sigmask` does not block the signal or whose `uu_sigwait` contains it
  (`(uu_sigmask & mask) == 0 || (uu_sigwait & mask)`); workqueue threads are
  skipped on the first pass and only used if no ordinary thread is willing.
- If no thread is willing, `get_signalact(p->task, thr, 1)` (osfmk/kern/bsd_kern.c
  lines 197–240) returns the first active thread in `task->threads` whose
  abort mask is not `TH_SFLAG_ABORT`. Threads are appended at creation
  (`queue_enter(&parent_task->threads, new_thread, ...)`, osfmk/kern/thread.c
  line 1338), so this is the process main thread in normal cases.
- `psignal_internal()` (lines 2217+) stores the signal in that thread's
  `uu_siglist` (`uth->uu_siglist |= mask`). When the chosen thread blocks it,
  `action == KERN_SIG_HOLD` leaves it pending on that thread (`sigpending()`
  reports the caller's `uu_siglist`); another thread that unblocks the signal
  later does not take it. When the chosen thread unblocks it, it runs the
  handler on that thread.
- `sigwait()` (`__sigwait_nocancel`, kern_sig.c lines 1367–1450) changes the
  waiting thread's `uu_sigmask` to `~(siglist | sigcantmask)` and sets
  `uu_sigwait = siglist`, making only its wait set willing to `get_signalthread()`.
- In `pending_probe.c` the sender (main) and the worker both block SIGURG;
  neither is willing, so XNU picks `get_signalact()`'s first active thread —
  the main thread — and the signal stays there until main unblocks. The xsh
  probe sees the spawned thread not receive it, so `pending_signals_are_shared()`
  is false.

## 3. Root cause in Darling

`darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/impl/signal/kill.c`
`sys_kill()` translates a BSD `kill()` into a Linux process-directed
`__NR_kill`. Linux's `complete_signal()`/`dequeue_signal()` keeps a signal
that every thread blocks in `shared_pending`; whichever thread unblocks it
first receives it. In the xsh probe the spawned worker unblocks SIGURG, takes
the shared pending signal, and the probe answers "shared" (the test panic at
`src/runtime/process.rs:7254`); in `pending_probe` the handler runs while main
is still blocked, returning 7. `sigpending.c`'s filter (xnu `a363d6c6`/
ledger 0009) only changes what `sigpending()` reports on non-main threads; it
does not control which thread receives the signal. `pthread_kill()` (control)
is already thread-directed through darlingserver.

## 4. Change (`laputa-systems/darling-xnu`)

- New `xnu_syscall/bsd/helper/signal/proc_task_text.{c,h}`: the single text
  adapter per procfs file (`status`, `syscall`), turning the kernel text into
  typed records (`struct proc_task_status` with `enum proc_task_state`,
  `sig_pnd`, `sig_blk`, `NSpid` ids; `struct proc_task_syscall` with
  `enum proc_task_syscall_kind`), plus the task-directory tid-name parser.
  Fields are recognized only as exact line-start keys, masks/numbers are
  int-bounded (overflow or trailing junk rejects the parse), and the caller
  keeps Linux's process delivery on any parse failure. Shared with
  `sigpending.c` (the ledger-0009 SigPnd filter now uses the same parser,
  fixing the same unanchored-key weakness).
- New `xnu_syscall/bsd/helper/signal/proc_task.h`: `proc_task_read_self_status`
  reads `/proc/thread-self/status` (magic link, pid-namespace independent).
- `signal_thread.{c,h}`:
  - `signal_thread_sigwait_enter/leave` record a thread blocked in `sigwait()`
    with its `linux_sigset_t` wait set (lock-free 64-slot table; an overflow
    keeps Linux process delivery for the rest of the process's life rather
    than mistaking an unrecorded waiter for a blocking thread). A sigwaiting
    thread also shows its waited signals unblocked in Linux `SigBlk` while
    inside `rt_sigtimedwait`, so both checks agree it is willing.
  - `signal_thread_pending_target(pid, linux_signum)` returns the thread that
    owns a process-directed `kill(pid, signum)` exactly as XNU
    `get_signalthread()` chooses it: the first willing thread (does not block
    the signal in `SigBlk`, or — for the caller's own process — is recorded in
    `sigwait()` for it), and otherwise `get_signalact()`'s first active thread
    (lowest tid). It opens the task directory (`/proc/self/task` for self,
    `/proc/<pid>/task` through the `/proc` directory handle otherwise), opens
    every task file relative to the held task-directory fd, validates dirent
    records (size, alignment, NUL terminator), translates `/proc` tids through
    `NSpid` into the caller's pid namespace (identity-checked against the
    requested pid for another process), and returns 0 (keeping Linux's
    process kill) when the threads cannot be inspected, when a non-blocking
    thread of another process sleeps in `__NR_rt_sigtimedwait` with a block
    (its wait set is not visible), or when the sigwait table overflowed.
  - `signal_thread_postfork_child` resets sigwait records in the fork child.
- `kill.c`: for `pid > 0`, `signum != 0` and blockable ordinary signals,
  sends the signal with `__NR_tgkill(pid, target, linux_signum)` to that
  chosen thread, so it stays thread-owned as on XNU; falls back to
  `__NR_kill` if inspection or `tgkill` fails. Process-wide signals
  (SIGKILL, SIGSTOP/SIGSTKFLT, SIGCONT, SIGTSTP/TTIN/TTOU) and the five
  signals darlingserver routes by siginfo code (SIGSEGV, SIGBUS, SIGILL,
  SIGFPE, SIGTRAP: darlingserver's `dtape_thread_process_signal()` recognizes
  a process-sent signal only for `code == SI_USER (0)`, while `tgkill`
  carries `SI_TKILL (-6)`) keep Linux's process-directed `__NR_kill`. SIGSYS
  and every other signal take the same dtape path for both codes, and
  Darling's siginfo conversion reports `si_code 0` to handlers.
- `sigwait.c`: wraps `pthread_syscall_restart(__NR_rt_sigtimedwait)` with
  `signal_thread_sigwait_enter/leave`.
- `fork.c`: resets sigwait records in the fork child.
- `sigpending.c`: uses `proc_task_read_self_status()` and the shared status
  parser for the non-main `SigPnd` filter.
- `emulation/CMakeLists.txt`: adds the two helper sources.
- `darling/tests/proc-task-status.c` + `run-proc-task-status-host.sh`: host
  fixture tests pinning the status/syscall text formats, line-start field
  keys (forged `Name:`, escaped newline name, malformed later field),
  `enum proc_task_state` variants, NSpid nesting/absent/overflow, malformed
  masks and int-overflowing numbers, the syscall first token, and the tid
  name parser (zero, non-digit, overflow, unterminated record). A mutation
  without the line-start anchor fails the fixture. The fixture passes with
  default flags and UBSan, and the runner is `shellcheck --shell=sh
  --enable=check-extra-masked-returns` clean under dash.

Design history (standards-gate review rounds after each push plus one
behavioural rework, final review clean on `21e8c25c`): the first commit (`d8fec711`) kept Linux's process-directed `kill`
whenever some thread was willing and used `tgkill` only when every thread
blocked the signal. On the incremental artifact built for fork head
`d47525f8` (run 53034646037), `pending_probe` returned 0 and
`lib_pending_signal` passed 10/10, but `lib_integration_storm` failed once at
seed 21 (`PipelineStatus`, SIGTERM at 147 ms, markers `registered`, `ready`,
`outer-err`, `outer`, one child process still alive, no exit for 10 s; the
baseline runtime passed 3/3). The residual race: when the `/proc` scan saw a
willing thread, the signal was sent with Linux `kill`; if that thread blocked
the signal before the kernel processed it, the signal stayed in Linux's
shared pending set, where another thread could take it. xsh's Darwin relay
(now active because the pending-signal probe reports thread ownership) can
then observe the shared-pending signal from the main thread with `sigpending`
and block in `sigwait` when the worker takes it first — the XSH-740 race
class again. The final design therefore makes every eligible `pid > 0`
`kill()` thread-directed with `tgkill` to the XNU-chosen thread, so `kill()`
never creates a shared-pending signal.

## 5. Reproduction on the unfixed pinned runtime

Container `f435` (`ctrs`, ubuntu:26.04.1 arm64, kernel 7.3.7, glibc 2.43,
user `ubuntu` uid 1000), runtime `runtime-dev-af248d07` extracted from the
release assets (`darling-macho.tar.xz` sha256
`e9c00b69b340758a846a5f24afdb775ad5d95ce657e2b5120e3d44f1d0f4d497`,
`darling-host-arm64.tar.xz` sha256
`fa1dbdeddc679a6512a67b695f085105a84dd6a554cae08922668ed38439ab42`), and the
pinned XSH `df05e890c` verification products built in the container by
`flake_probe.xsh build` (zig 0.17.1, rustc 1.100.1, nightly-2026-11-09).

```
$ sh tools/xsh-run aarch64-unknown-linux-musl tools/xsh-runtime.lock \
    qualification/xsh/repro/flake_probe.xsh run --probes pending_probe \
    --repeat 1 --out-dir .work/tmp/f435/repro-before --runtime-root /opt/darling
pending_probe attempt=0 rc=7 duration_ms=11442
  stdout: pthread_kill delivered while main blocked=0
          kill delivered while main blocked=1
```

`lib_pending_signal --repeat 10` on the same runtime: 6 passed / 4 failed
(attempts 1, 2, 3, 7 failed, rc 101), every failure at
`src/runtime/process.rs:7254:9: XNU pending signals belong to one thread`,
matching F4-14 §8's 26.04 result (6 passed, 4 failed).

Baseline deterministic reproducers on the same pinned runtime in f435 (built
with zig 0.17.1 `-target aarch64-macos.27.0`, run through
`runtime/loader/loader.py --mode nonroot`): `fd_isolation` 90 PASS / 0 FAIL,
`failures=0`, loader rc 0; `spawn_cloexec_chdir` control and stale-minus-one
PASS, `failures=0`, loader rc 0.

## 6. Verification on the fixed incremental artifact

Artifact `darling-runtime-arm64-e3a7beec159ae74225dfa102b596ed63f2ab2dc8`
(run 53038392981; `darling-macho.tar.xz` sha256
`b968d230ab30f44b08fd9382fd5d35d9f84ec2c4239f0d5b771eea08d5545097`,
`darling-host-arm64.tar.xz` sha256
`b0fc057cbb850e4d4895bd24560517f58b638f331c45dcf3b253143b24adbee9`,
`incremental.json`: fork `e3a7beec`, xnu `21e8c25c`, 21 files replaced,
`libsystem_kernel.dylib` 1,983,040 B) extracted at `/opt/fix6` in the same
container `f435`; same pinned XSH verification products. One guest process at
a time.

| check (f435, runtime `/opt/fix6`) | result |
|---|---|
| `flake_probe.xsh --probes pending_probe --repeat 3` | 3/3 rc 0; each prints `pthread_kill delivered while main blocked=0` and `kill delivered while main blocked=0` (baseline: rc 7) |
| `flake_probe.xsh --probes lib_pending_signal --repeat 10` | 10/10 passed, rc 0, ~6.3 s each (baseline: 6 passed / 4 failed) |
| `flake_probe.xsh --probes lib_integration_storm --repeat 3` | 3/3 passed, rc 0, 48.1 s / 50.9 s / 57.7 s (baseline 3/3 passed in 125.1 / 115.1 / 126.3 s; intermediate artifact `d47525f8` failed 1/1 at seed 21, see §4) |
| `flake_probe.xsh --probes lib_live_handles --repeat 1` | passed, rc 0, 2.66 s |
| `flake_probe.xsh --probes lib_integration_term --repeat 1` | passed, rc 0, 0.15 s |
| full `crate.xsh` lib binary (`--test-threads=4`, loader) | `test result: FAILED. 3776 passed; 2 failed; 17 ignored; 0 measured; 0 filtered out; finished in 26.47s`; failures only the two known `modules::fs::tests::an_atomic_write_reaches_a_name_whose_cut_would_split_a_character` and `runtime::process::tests::child_close_preserves_redirection_order_and_parent_stdio`; `pending_signal_relay_skips_shared_signals_and_re_raises_thread_private_ones` passed |
| `qualification/repro/fd_isolation.c` | 90 PASS / 0 FAIL, `failures=0`, loader rc 0 |
| `qualification/repro/spawn_cloexec_chdir.c` | control and stale-minus-one PASS (`child cwd=/ fd8=open,fd9=closed,cloexec9=-1`), `failures=0`, loader rc 0 |
| host fixture `darling/tests/run-proc-task-status-host.sh` (darling-xnu) | passes (default flags and UBSan); shellcheck clean under dash |
| container Linux harness for `signal_thread_pending_target()` (scratch, real `/proc`) | self unblocked/all-blocked/worker-unblocked/sigwait/after-leave, cross-process all-blocked/sigwait/unblocked all choose the expected tid |

The full `crate.xsh` result matches the expected post-fix set: the pending
signal ID passes, leaving only the two known unrelated failures recorded by
the F4 gate. `signal_storm` passes repeatedly on the final artifact; the
intermediate `d47525f8` artifact's single seed-21 stall was not reproduced in
1/1 rerun (`lib_integration_storm` rc 0, 129.8 s) nor in the 3/3 baseline rerun
before the thread-owned delivery rework, and the final design removes the
shared-pending window that the stall's process state (cleanup complete, one
child left, no exit) pointed to (see §4). The XSH-740 load checks
(`top_scalar_load`, `top_rotating_load`) were not rerun here; they depend on
`pending_signals_are_shared()` answering false and the relay path, which the
full `crate.xsh` run exercises (`pending_signal_relay…` passed) and which the
re-gate below should confirm under load.

## 7. Fork SHAs, build and artifact

- `laputa-systems/darling-xnu` `fix/f4-35-thread-pending-delivery`:
  `21e8c25c0c4063f842f344097bd2ba2b83815975` (off `c03b1cb1`; commits
  `d8fec711` first fix, `34151f4e`, `fd33bd7c` and `c5a7bf1b` standards-gate
  review rounds, `8610963e` gcc `-Wcomment` fixture fix, `f23b8b8a`
  thread-owned delivery rework, `21e8c25c` partial-enumeration fallback).
- `laputa-systems/darling` `fix/f4-35-thread-pending-delivery`:
  `e3a7beec159ae74225dfa102b596ed63f2ab2dc8` (off `af248d07`, pins xnu
  `21e8c25c`).
- Incremental artifact build: campaign `fork-runtime-build.yml` run
  53038392981, artifact
  `darling-runtime-arm64-e3a7beec159ae74225dfa102b596ed63f2ab2dc8`
  (baseline `af248d07`, build 52849102149; target
  `src/external/xnu/darling/src/libsystem_kernel/all`).

## 8. Re-gate inputs and residual scope

- Iteration artifact only: promotion needs a clean full build on merged fork
  heads, then a both-runner `f4-qualify.yml` dispatch with
  `fork_runtime_run_id=<run>` and
  `fork_runtime_sha=e3a7beec159ae74225dfa102b596ed63f2ab2dc8`; the affected
  cases are `xsh.suite.crate.xsh.v1` (pending relay) and the
  `xsh.suite.rust.integration.v1` signal tests (`signal_storm`,
  `sigterm_after_stream_output_*`, `sigterm_cancels_live_spawned_process_handles`).
- Re-run `fd_isolation` and `spawn_cloexec_chdir` on the promoted runtime.
- Residual scope in this change:
  - Process-group and broadcast kills (`pid <= 0`) keep Linux's process-group
    delivery; only `pid > 0` targets select XNU's thread.
  - Signals SIGSEGV, SIGBUS, SIGILL, SIGFPE, SIGTRAP keep Linux's process kill
    when every thread blocks them (see §4; darlingserver's exception routing).
  - XNU's `sys_sigwait` scans every thread's `uu_siglist` and can consume a
    pending signal owned by another thread; Darling's `rt_sigtimedwait` only
    consumes the calling thread's private pending plus Linux shared pending,
    so a signal attached to another thread is not stolen by a later `sigwait()`
    on a different thread. While a sigwaiting thread is already waiting,
    `signal_thread_sigwait_enter` keeps Linux's process delivery (which wakes
    the waiter), so the existing `ignored-signal-calls` / `pthread-cancel`
    sigwait paths are unchanged.
  - Other-process sigwait detection reads `/proc/<pid>/task/<tid>/syscall`;
    when it is unreadable or the process cannot be inspected, the unchanged
    Linux process kill is used.
