# Darling proc_info patch — other-user `PROC_PIDTBSDINFO` returns EPERM

Base: `darlinghq/darling` commit `4f16480bc4fa79c2dc51d000c416348980712863` (recorded runtime
`darling-20261225-4f16480bc4`), submodule `src/external/xnu` at
`535b95f68690422e25c4634672b190839ed9aa84` (`darlinghq/darling-xnu`).

## File

- `0001-libproc-tbsdinfo-eperm-other-user.patch` — two hunks in
  `darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/impl/misc/proc_info.c`:
  1. include `xnu_syscall/bsd/impl/unistd/geteuid.h`.
  2. `_proc_pidinfo_tbsdinfo()`: after `_proc_pidinfo_shortbsdinfo()` reads the target's short
     record, return `-EPERM` when the caller is not root and the target's `pbsi_uid` differs from
     `sys_geteuid()`.

## Why

Darwin lets an unprivileged caller list every process (`proc_listallpids`) and read another
user's `PROC_PIDT_SHORTBSDINFO` record, but `proc_pidinfo(PROC_PIDTBSDINFO)` on that process
fails with `EPERM` ("macOS keeps the full record from other users"). Darling's
`_proc_pidinfo_tbsdinfo()` delegates to `_proc_pidinfo_shortbsdinfo()` (which reads
`/proc/<pid>/stat` and the target's uid with no ownership check), so the full record succeeds for
every process visible in the guest's `/proc`.

That broke the frozen XSH test
`xsh.suite.crate.xshi.v1::xshi::xshi::interactive::pk::macos::tests::ancestry_passes_through_a_process_of_another_user`,
which selects a process whose `proc_pidinfo(PROC_PIDTBSDINFO)` returns `EPERM` and then checks
that `ancestry()` still gets its parent through `PROC_PIDT_SHORTBSDINFO`.

On the recorded runtime the ownership check is supplied by the transitional compat interposer
`runtime/compat/src/proc.c`; the patch moves the same rule into the runtime component and
removes the interposer once the image carries it.

## Build evidence

Not built in the dev container: the recorded runtime image is fixed and the Darling build tree
is not present. The rule is evidenced in `../README.md` with a guest probe against the recorded
runtime and the compat interposer.

## Upstream issue text (proposed; not filed — Joshua's consent is required for posts outside
joshuarli/laputa-systems repositories)

Title: libproc: PROC_PIDTBSDINFO returns another user's full record instead of EPERM

Darling's `_proc_pidinfo_tbsdinfo()` (`darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/impl/misc/proc_info.c`,
submodule `src/external/xnu` at `535b95f68690`) builds the full `proc_bsdinfo` from
`_proc_pidinfo_shortbsdinfo()` without checking whether the target process is owned by another
user. On macOS `proc_pidinfo(pid, PROC_PIDTBSDINFO, ...)` for a process of another user fails with
`EPERM` while `PROC_PIDT_SHORTBSDINFO` and `proc_listallpids` still succeed; tests such as XSH's
`pk` ancestry fixture depend on that split. Patch attached.

---

## 0002 (F4 determinism) — AF_UNIX stream connect on a full backlog returns ECONNREFUSED

- **Where**: `darlinghq/darling-xnu` submodule (`src/external/xnu`),
  `darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/impl/network/connect.c`
  (`sys_connect_common`).
- **Fork branch**: `laputa-systems/darling-xnu` `fix/af-unix-full-backlog-econnrefused`,
  commit `6ae0ec74efc6ea0df7a5ac248d6644304ee86e69` (first `c5eb8fd2`; amended to compare the
  Linux syscall return against `-LINUX_EAGAIN`, not the BSD `EAGAIN` — the first build returned
  Darwin `EAGAIN` 35 instead of `ECONNREFUSED` 61); pinned in `laputa-systems/darling` master
  `b97fbc81de38c0bfc09fc298f02d6b4f50ca0b55` (`.gitmodules` xnu URL →
  `https://github.com/laputa-systems/darling-xnu.git`).
- **Symptom**: `xsh.suite.rust.integration.v1::integration::runtime::unix_connect_stream::unix_connect_stream_full_backlog_is_refused_at_once`
  hangs past the 60 s warning and the suite hits its rc 124 cap on every matrix run. Deterministic
  reproducer `qualification/repro/unix_backlog.c` (campaign repo, run 52309684463): `connect#1: OK
  (0 ms)` then `connect BLOCKED for >3s` on both runners; macOS returns `ECONNREFUSED` at once.
- **Change**: for AF_UNIX `SOCK_STREAM` sockets, when the fd is blocking, issue the connect with
  `O_NONBLOCK` temporarily and restore the flags; map Linux `EAGAIN` (full listener backlog) to
  `ECONNREFUSED` (Darwin value 61). Other families/types and `EINPROGRESS` paths are unchanged.
- **Removal condition**: drop the fork pin when `darlinghq/darling-xnu` carries the same fix.
- **Draft upstream PR** (darlinghq/darling-xnu): net/unix: refuse a stream connect to a full
  backlog like Darwin — Darwin returns `ECONNREFUSED` at once when an `AF_UNIX` `SOCK_STREAM`
  listener's backlog is full; Linux sleeps in `connect()` until the listener accepts. Issue
  blocking `AF_UNIX`/`SOCK_STREAM` connects non-blocking (restoring the file flags) and report
  Linux's `EAGAIN` as `ECONNREFUSED`. Reproducer: listener `listen(fd, 0)`, one queued connect,
  second connect → Darwin `ECONNREFUSED` in <1 ms; before, blocks >3 s.


---

## 0003 (F4 determinism) — drop an emulated stop when a SIGCONT is pending

- **Where**: `darlinghq/darling-xnu` `darling/src/libsystem_kernel/emulation/src/linux_premigration/signal/sigexc.c`
  (SIGTSTP/SIGSTOP default-effect branch).
- **Fork branch**: `laputa-systems/darling-xnu` `fix/sigstop-continued-restop`,
  commit `dca607b50432714e079b485688d8968bde772c41` (parent backlog fix `6ae0ec74`).
- **Symptom**: `xsh.suite.rust.integration.v1::integration::runtime::process::pipeline_job_stops_and_resumes_{two,three}_stages`
  and `pipeline_job_stop_of_one_stage_stops_its_running_peer` fail with
  `expected exited pipeline job stage, got Stopped { signal: 17 }` after the job is resumed;
  `pipeline_job_reports_exit_while_another_stage_stays_stopped` fails with
  `pipeline job stage did not become ready: …/done-fast`. Deterministic reproducer run
  52316296631 (`qualification/repro/unix_job_control.c`): after SIGTSTP→wait stop, sigstop group,
  SIGCONT: `continued, STOPPED sig=17 (again), continued, exited`.
- **Cause**: `signum_bsd_to_linux()` maps Darwin SIGSTOP to LINUX_SIGSTKFLT (16) so sigexc runs;
  Linux does not treat STKFLT as a kernel stop signal, so SIGCONT does not discard a queued stop;
  the STKFLT (16) is delivered before SIGCONT (18) and sigexc then self-sends LINUX_SIGSTOP.
- **Change**: in the SIGTSTP/SIGSTOP default-effect branch query `rt_sigpending`; if
  `LINUX_SIGCONT` is pending, skip the emulated stop (as the kernel would discard it).
- **Removal condition**: drop the fork pin when `darlinghq/darling-xnu` carries the fix (LTP
  syntax fix only; prose draft: "sigexc: drop the emulated SIGTSTP/SIGSTOP when SIGCONT is
  pending").

---

## 0004 (F4 determinism) — report the thread run state in `PROC_PIDTHREADINFO`

- **Where**: `darlinghq/darling-xnu` `darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/impl/misc/proc_info.c`
  (`_proc_pidinfo_pidthreadinfo`).
- **Fork branch**: `laputa-systems/darling-xnu` `fix/sigstop-continued-restop`,
  commit `34c719090538f5b96a9da481e1ed7bc2f7859cc5` (parent SIGCONT fix `dca607b5`).
- **Symptom**: `xsh.suite.rust.integration.v1::integration::runtime::unix_connect_stream::line_protocol::sigterm_mid_frame_runs_cleanup_and_closes_the_socket`
  and `integration::runtime::unix_connect_stream::unix_stream_signal_during_deadline_wait_closes_peer`
  fail; diagnostic run 52316548791 shows both failing (plus the backlog case, fixed in 0002). The
  tests wait for the child to be `blocked_in_poll` (xsh `tests/runtime/common.rs`): `proc_pidinfo
  (PROC_PIDLISTTHREADS)` then `PROC_PIDTHREADINFO` per thread, requiring
  `pth_run_state == TH_STATE_WAITING`. Darling returned a zeroed `proc_threadinfo`
  (`// TODO: Other proc_threadinfo fields`), so `blocked_in_poll` never became true.
- **Change**: read `/proc/<pid>/task/<tid>/stat`, map the state letter to `pth_run_state`
  (`R`→`TH_STATE_RUNNING`, `S`→`TH_STATE_WAITING`, `D`→`TH_STATE_UNINTERRUPTIBLE`,
  `T`/`t`→`TH_STATE_STOPPED`, `Z`/`X`→`TH_STATE_HALTED`; default waiting).
- **Builds**: `laputa-systems/darling` master `375003d7dbb25c01b42e3d42d53cd85a32afd834`
  (xnu gitlink `34c71909`; also `93a15f9e98` fixes the Kache restore key so later builds reuse
  the newest store). Rebuild dispatched: run 52335930348.
- **Removal condition**: drop the fork pin when `darlinghq/darling-xnu` carries the fix.

---

## 0005 (F4 determinism) — `kill(SIGSTOP)` sends a real kernel stop; STKFLT only for ptrace attach

- **Where**: `darlinghq/darling-xnu` `darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/impl/signal/kill.c`
  (`sys_kill`, new `sys_kill_sigexc_stop`), `include/xnu_syscall/bsd/impl/signal/kill.h`,
  `src/xnu_syscall/bsd/impl/misc/ptrace.c` (PT_ATTACHEXC / PT_ATTACH).
- **Fork branch**: `laputa-systems/darling-xnu` `fix/sigstop-continued-restop`,
  commit `191d38e0d775f995d90b7b23e388724676a819e3`; fork master `2a4197b143f954b6fd4d8850b3bcc82b7d0301b5`.
- **Symptom**: `xsh.suite.rust.integration.v1::integration::runtime::process::pipeline_job_reports_exit_while_another_stage_stays_stopped`
  still fails on the fork runtime with `expected exited pipeline job stage, got Stopped { signal: 17 }`
  after `job.resume()` (run 52346272243). `signum_bsd_to_linux` maps BSD SIGSTOP to LINUX_SIGSTKFLT
  (16) for sigexc; a regular `kill(-pgid, SIGSTOP)` therefore queues STKFLT, which Linux does not
  discard on SIGCONT (not a kernel stop signal); it is delivered before SIGCONT and sigexc's
  default branch self-kills LINUX_SIGSTOP, re-stopping the resumed stage. The earlier
  `rt_sigpending` check (0003) misses it because a default-disposition SIGCONT is consumed by the
  kernel immediately and is never pending.
- **Change**: `sys_kill` maps SIGSTOP to `LINUX_SIGSTOP` (real kernel stop; SIGCONT discards it
  as on Darwin). The ptrace attach paths call the new `sys_kill_sigexc_stop(pid)` (sends
  LINUX_SIGSTKFLT) so the tracer still gets its sigexc stop through darlingserver.
- **Removal condition**: drop when `darlinghq/darling-xnu` carries the change.

---

## 0006 (F4 semantics differential) — SIGCONT handler, SIGTSTP stop signal, waitid si_status, proc_info status

- **Where/fork**: `laputa-systems/darling-xnu` `9c5265ba36a24f76c23871108d74b549f8248b23`
  (branch `fix/sigstop-continued-restop`); fork master `31e1434f9f2e796442c2ac920bbaf5c689608557`.
- **Found by** `qualification/semantics` run 52357577633 against the macOS 27.3 oracle on fork
  `2a4197b1` (differential gate for the SIGSTOP change).
- **Changes**: `sigexc.c` — SIGCONT is no longer passed over (an installed application SIGCONT
  handler runs; `runs_app_handler` treats it as a delivered signal); a default-disposition
  SIGTSTP/SIGSTOP stop resets the disposition to SIG_DFL and re-raises its own signal so the
  kernel stop reports SIGTSTP (Darwin `0x127f`; was always SIGSTOP `0x117f`). `waitid.c` —
  `si_status` signal numbers translated Linux→Darwin for CLD_STOPPED/CONTINUED/KILLED/DUMPED/
  TRAPPED (SIGSTOP 19→17, SIGCONT 18→19). `proc_info.c` — `pbi_status` SRUN while running or
  sleeping, SSTOP only when stopped; `pth_run_state` TH_STATE_WAITING for a SIGSTOPped thread.
- **Recorded divergence** (not fixed): Darwin reports a continuation event for a SIGCONT sent
  while a SIGSTOP is still pending (stop applied synchronously in the sender's context); Linux
  discards the pending stop without a continuation event.
- **Removal condition**: drop when `darlinghq/darling-xnu` carries the changes.

---

## Sync 2026-12-28 — upstream `darling-xnu` + `darlingserver`

Fork superproject master `59ea5af5b7510caaef448338f19f0505707d6c45`:
`src/external/xnu` → `caa1317a88a82707743e8820c88ec2116901255a` (branch `sync/upstream-20261228`
= upstream `d8aa7d96` + kept patches); `src/external/darlingserver` → `c7f8f0171a70`
(upstream main). Superseded and **dropped** from the fork: real-kernel `kill(SIGSTOP)` and
`sys_kill_sigexc_stop` (upstream `54793fc` + classic-ptrace), SIGCONT-pending stop drop, SIGCONT
handler delivery (`ce89aa37`), SIGTSTP stop signal (`a1cbca6f`), `PROC_PIDTHREADINFO` run state
(upstream via darlingserver). **Still carried** (not upstream): 0002 AF_UNIX full backlog →
ECONNREFUSED; waitid `si_status` Linux→Darwin signal numbers; `pbi_status` SRUN while running
or sleeping (0004's `pth_run_state` part dropped). See
`campaign/preflight/F4-incremental-rebuild-and-debugger-semantics-plan.md` for the ledger.

---

## 0007 (F4-13) — launchd reaps its adopted orphans promptly (100 ms timer)

- **Where**: `laputa-systems/darling` superproject `src/launchd/src/core.c`
  (`jobmgr_new`: `kevent_mod((uintptr_t)&orphan_reap_timer, EVFILT_TIMER, EV_ADD, NOTE_USECONDS, 100000, jmr)`).
- **Fork commits**: `laputa-systems/darling` master
  `3e13f292e93b729b052654e07b3e1cff4a340931` (first attempt: a `SIGCHLD` `EVFILT_SIGNAL` watch
  — dropped, see below), `2e9f2310a9e097975b47a5de37c1ba2c9b1d811e` (the 100 ms timer used from
  `891fe8683a` on).
- **Symptom**: `xsh.suite.crate.xsht.v1::integration::cli::isolated_files::
  each_ended_test_fails_by_name_and_the_rest_still_report` (and on 26.04
  `...::only_a_files_own_process_prepares_it`) fail: xsht's isolated-file supervisor lists session
  members the way macOS does (`proc_listpids(PROC_ALL_PIDS)` + `getsid(pid) == session`), SIGKILLs
  them and requires the listing to drain within `GRACE` (2 s). On XNU an orphan whose parent is
  gone is reaped by the kernel, while under Darling's nonroot mode launchd is the child subreaper
  (`PR_SET_CHILD_SUBREAPER`), so a killed descendant is reparented to launchd and stays a zombie
  until launchd's `orphan_reap_timer` fires (upstream commit `2d42cce7e6`, every 5 s) or one of
  launchd's own jobs is reaped. `proc_listpids` lists zombies (as on XNU) and `getsid` still answers
  the supervisor's session, so `stop_descendants()` times out with
  `timed out stopping isolated file descendants`, the file supervisor exits 126 (host observed
  `ppid=<launchd> state=Z sid=<supervisor session>` in the repro sampler) and the rest of the
  file's tests are reported `not_executed`.
- **Change**: shorten the orphan reap timer from 5 s to 100 ms (`NOTE_USECONDS`, 100000): the
  `waitid(P_ALL, WNOHANG|WNOWAIT)` scan does nothing when no child is waitable, and a killed
  orphan leaves the process listing in at most one tick, well inside the 2 s grace. A `SIGCHLD`
  `EVFILT_SIGNAL` watch (`3e13f292`) did not reap: sigexc leaves SIGCHLD to the kernel
  (`sigexc_handles_signal` excludes it, so the eventfd watcher never counts it) and libkqueue's
  signalfd path only sees SIGCHLD when every thread has it blocked; that attempt was reverted.
- **Reproducer**: `qualification/xsh/repro/` scenario `probe` (`probe_session.c`: an orphan
  SIGKILLed in the guest session must leave `proc_listpids(PROC_ALL_PIDS)` + `getsid` within
  2000 ms) and `iso_orphan` (the frozen fixture; the nine `case_finished` outcomes must match the
  oracle). Workflow `f4-xsht-cancel-repro.yml`.
- **Removal condition**: drop when `darlinghq/darling` reaps adopted orphans through a real
  child-exit notification (or XNU-equivalent) instead of the timer.

---

## 0008 (F4-13) — the apple vector's `executable_path` is the caller's path, not the expanded one

- **Where**: `laputa-systems/darling-xnu` `darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/impl/process/execve.c`
  (passes `__mldr_execpath` with the path execve received, absolute as given or resolved against
  the unexpanded cwd for relative paths) and `laputa-systems/darling` `src/startup/mldr/`
  (`loader.h` `load_results.exec_path`, `mldr.c` reads and strips `__mldr_execpath`, `stack.c`
  uses it for the `executable_path=` apple vector entry).
- **Fork commits**: `laputa-systems/darling-xnu` branch `fix/exec-path-apple-vector`
  `9aba0106b4a02efb3fe6172154eef4cba239155c`; pinned in `laputa-systems/darling` master
  `891fe8683a5cc8bc84b18b5455b65ac4a3b0ab24`.
- **Symptom**: `xsh.suite.crate.xsht.v1::integration::cli::isolated_files::
  ordinary_selections_report_the_same_with_and_without_isolation` fails on both runners: the
  isolated run's `d_timeout` traceback prints `executable: /Volumes/SystemRoot/tmp/f4-01/.../xsht`
  while the ordinary run prints `executable: /tmp/f4-01/.../xsht` (debug run 52455215375). xsht's
  `__test-file-worker` prints `argv[0]`, which the supervisor sets to `std::env::current_exe()`
  (`_NSGetExecutablePath`); on macOS that returns the path as invoked (no symlink resolution, see
  the `_NSGetExecutablePath` oracle on the host), so both runs agree on Darwin.
- **Cause**: Darling's `execve.c` passes mldr only the vchroot-expanded path; mldr puts that
  (root-adjusted host path, e.g. `/Volumes/SystemRoot/...`) into the apple vector, and dyld's
  `sExecPath` becomes the expanded path.
- **Change**: execve records the original path in `__mldr_execpath`; mldr uses it verbatim for the
  apple vector `executable_path=` (stripping the variable before the program runs).
- **Reproducer**: `iso_ordinary` in `qualification/xsh/repro/` (the frozen fixture; both runs must
  report byte-identical output).
- **Removal condition**: drop when `darlinghq/darling-xnu` / `darling` carry the same fix.


---

## 0009 (F4-13) — `sigpending` reports only the calling thread's pending signals off the main thread

- **Where**: `laputa-systems/darling-xnu`
  `darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/impl/signal/sigpending.c`.
- **Fork commits**: `laputa-systems/darling-xnu` branch `fix/sigpending-thread-pending`
  `a363d6c6ebfa784cbfcfb5fdfa9af28a76c2e8a8`; pinned in `laputa-systems/darling` master
  `d2607f7e8f5add8877f8c3fb6a15b51a85dc250b`.
- **Symptom**: `xsh.suite.scripts.top.v1` (and `stdlib` on 26.04) aborts with
  `xsht: native test thread remains running after 6s of cancellation; process shutdown is
  required` after one test `TIMEOUT 2m6s`. Reproducer scenario `corpus` (all 503
  `tests/xsh/*.xsh` files, xsht's default 120 s timeout) fails with the same stderr on both the
  pinned runtime and the fork runtime; the sampler finds the timed-out test's harness thread
  (`xsht-test-<index>`) sleeping in `rt_sigtimedwait` (syscall 137, timeout NULL) for the rest of
  the run (150+ s).
- **Cause**: xsh's macOS signal relay (`SignalsRoutedToWorker::join` ->
  `relay_pending_signals` in `src/runtime/process.rs`) blocks every signal on the test harness
  thread, polls `sigpending()` every 1 ms and calls `sigwait({s})` and `kill(getpid(), s)` for
  each reported pending signal. XNU's `sigpending` returns the calling thread's own pending set
  (`ut->uu_siglist`), and a process-directed signal blocked by every thread is assigned to the
  main thread (`get_signalthread` -> `get_signalact`), so a signal reported to this thread stays
  available for its `sigwait`. Darling's `rt_sigpending` returns `(thread pending | shared
  pending) & blocked`: during the window between a child's exit (SIGCHLD added to Linux's shared
  pending) and another unblocked thread dequeuing it, the harness thread's `sigpending` sees
  SIGCHLD, and by the time `rt_sigtimedwait(SIGCHLD)` runs another thread has taken it.
  `rt_sigtimedwait` then temporarily unblocks SIGCHLD and waits: Linux prefers the thread group
  leader (`complete_signal` tries the main thread first) for every later process-directed
  SIGCHLD, so the harness thread is never woken, and because it blocks all signals cancellation
  cannot interrupt it either. The outcome never reaches xsht, whose test thread outlives the 6 s
  cancellation grace.
- **Change**: `sys_sigpending` keeps Linux's answer on the main thread, and on any other thread
  intersects it with `SigPnd` from `/proc/self/task/<tid>/status` (the signals pending on that
  thread itself); if the status file cannot be read the Linux answer is kept.
- **Reproducer**: `qualification/xsh/repro/` scenario `corpus` (every `tests/xsh/*.xsh` file with
  the default 120 s timeout while sampling); passes when xsht emits a `run_finished` event with
  no `native test thread remains running` line.
- **Removal condition**: drop when `darlinghq/darling-xnu` returns XNU's per-thread pending set
  from `sigpending`.

---

## 0010 (F4-15) — `poll()` reports a named FIFO's readiness from its shared buffer like Darwin

- **Where**: `laputa-systems/darling-xnu` `darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/impl/select/poll.c`
  (`sys_poll_common`, `fd_is_named_fifo`, `fifo_buffered`, `fifo_has_room`, `poll_fifo_fixup`).
- **Fork branches**: `laputa-systems/darling-xnu` `fix/fifo-poll-hangup` (first version,
  `7cfcd718b02ed6b3687ae4f547c5071d078adca4`, pinned in fork master `160e90384c` and then
  `ccab82973e`/`9ca854f33c` — superseded) and `fix/fifo-poll-hangup-v2`
  `977c034bec9b6db2a1496165a7315d0ac1efaf57` (on `4be89a63`, the F4-16 internal-fd pin),
  pinned in `laputa-systems/darling` branch `fix/fifo-poll-hangup-v2`
  `a61117845bf501dd9bd9ad5b3b98e5621def7049` (parent `5714532e`, F4-16 v3b) — and the
  promotion candidate `fix/fifo-poll-hangup-v3`
  `8cbf1be3b039807a0deb3b9eda2984d8d3c056a0` (same `poll.c` on `2d072333`, the healthy
  combined-v3 base), pinned in `laputa-systems/darling` branch `fix/fifo-poll-hangup-v3`
  `1d11e30663db9759d31e03bb5a6778a13a9ba4df` (parent `6bbcd644`), built as discriminator
  build run 52615621831 (baseline `52556349166`; overlay `libsystem_kernel.dylib` only, dyld
  untouched).
- **Symptom**: `xsh.suite.rust.integration.v1::integration::runtime::unix::
  unix_pid1_wake_descriptor_preserves_bytes_and_validates_readiness` fails with
  `unix-wait-pid1-event: wake descriptor is closed or has a terminal condition`
  (`tests/runtime/unix.rs:127`: a FIFO reader whose last writer closed must report timeout on
  macOS). Linux reports `POLLHUP` on the reader and `POLLERR` on a writer whose last reader
  closed; Darwin's poll reports neither for a named FIFO, verified on the macOS 27.3 host with
  `poll()`/`select()` probes.
- **Darwin oracle** (`qualification/repro/fifo_poll.c`, 21 checks, all pass on macOS 27.3
  arm64): a named FIFO's poll result is purely its shared buffer's state, identical on either
  end: `POLLIN` while data is buffered, `POLLOUT` while the buffer has room, never `POLLHUP` or
  `POLLERR`. A reader whose last writer closed reports `POLLIN`=0 (`POLLOUT`=0x4 when asked);
  a writer whose last reader closed reports `POLLOUT`=0x4 while empty and 0x0 while full
  (`POLLIN`=0x1 while data is buffered); a full write end with its reader open reports
  `POLLOUT`=0x0, `POLLIN`=0x1. Anonymous pipes keep `POLLHUP` (0x11 on the closed reader).
- **Change (v2, final)**: clear `POLLHUP`/`POLLERR` on named FIFOs (`S_IFIFO` whose `fstatfs`
  is not Linux's `PIPEFS_MAGIC`); keep the kernel's bits for the descriptor's own direction
  (read end `POLLIN`, write end `POLLOUT` only while Linux reports room, O_RDWR both); add
  the other direction only where the oracle has it: a read end is `POLLOUT` while the shared
  buffer has room (`FIONREAD` < `F_GETPIPE_SZ`), a write end is `POLLIN`/`POLLRDNORM` while
  data is buffered (`FIONREAD` > 0). The ready count is recomputed after the fixup.
- **Regression of the first version**: v1 also forced `POLLOUT` on every named FIFO whenever
  `POLLOUT` was requested, including a full write end. On the v2/v3 fork runtimes this made
  oxish-client's hostile output-file tests write into a full FIFO (`WouldBlock`,
  `Broken pipe`) — `xsh.suite.crate.oxish-client.v1::hostile::{an_output_file_that_stops_draining_does_not_defeat_the_command_deadline,data_past_the_two_mib_window_is_refused_and_a_held_window_is_not_returned,server_requests_are_answered_while_an_output_file_is_not_draining}`
  3 failures on both arches in matrix 52562302086 (was pass_suite on the default runtime).
- **Reproducer**: `qualification/repro/fifo_poll.c` (workflow `f4-repro.yml`, reproducer `fifo_poll`):
  passes on the macOS host and on the v2 runtime; on the default runtime before any fix the
  FIFO reader checks give `0x10` (POLLHUP) and the read-end `POLLOUT` gives `0x0`.
- **Removal condition**: drop when `darlinghq/darling-xnu` reports named FIFO poll bits from
  the shared buffer as Darwin does.
