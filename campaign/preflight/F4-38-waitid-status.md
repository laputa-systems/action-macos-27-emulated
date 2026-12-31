# F4-38 — waitid `si_status` masks the exit status to 8 bits (lane F4-38)

Role: fix Darling's `waitid`/`wait4` exit-status reporting so `waitid(2)` `si_status` keeps the
unmasked exit code like XNU. Target failure:
`xsh.suite.rust.xshi_parity.v1::xshi_parity::scenarios::exit_code_wraps_modulo_256` on both
runners — expected `Code(300)`, actual `Code(44)` (F4-20 triage row "`waitid` `si_status` masks
to 8 bits (`300` → `44`) | Darling wait-status fidelity"). Root cause is in the fork's
`libsystem_kernel` exit/waitid emulation and darlingserver; fixed on fork branches, verified in a
26.04 container.

Status: fix implemented on fork branches; build and verification pending (HOLD from the captain
while other lanes build). Sections 5–6 are filled after the artifact builds.

## 1. Evidence and semantics

Frozen ID: `xsh.suite.rust.xshi_parity.v1::xshi_parity::scenarios::exit_code_wraps_modulo_256`
(`crates/xshi/tests/parity/scenarios.rs`: `sh.text("exit 300")`, golden
`tests/fixtures/interactive-parity/macos/exit_code_wraps_modulo_256.txt` = `== effect exit_300` /
`|Code(300)`). `ptytest` reads the status from
`waitid(P_PID, pid, &si, WEXITED | WNOHANG | WNOWAIT)` and maps `CLD_EXITED` to `ExitStatus::Code(si.si_status)`
(`~/repos/laputa-systems/ptytest/src/unix.rs` `observe_exit`).

XNU (`laputa-systems/darling-xnu` `bsd/kern/kern_exit.c`, `bsd/sys/wait.h`):

- `exit(proc_t, exit_args)`: `p->p_xhighbits = (rval & 0xFF000000) >> 24; exit1(p, W_EXITCODE((uint32_t)rval, 0))`.
  `p_xstat` keeps the 16-bit word `(rval << 8)`, `p_xhighbits` the top byte of the 32-bit status.
- `waitid`: for `CLD_EXITED`, `si_status = WEXITSTATUS(p->p_xstat) & 0x00FFFFFF`,
  then `|= (p_xhighbits << 24) & 0xFF000000`. So `si_status` is **the low 24 bits of the status
  passed to `exit(2)`** — `exit(300)` reports `si_status = 300`, `exit(-1)` reports `0x00ffffff`
  (verified on the macOS 27.3 host oracle below), not the masked 8-bit value.
- `wait4`/`waitpid`: `status = 0xffff & p->p_xstat` — the 16-bit `W_EXITCODE(status, 0)` word,
  so `WEXITSTATUS(exit(300))` is `44`; `WIFSIGNALED` statuses are the signal number (and `0x80`
  for a core), stops are `W_STOPCODE(sig)` = `0x7f | sig << 8`, continued is `W_STOPCODE(SIGCONT)`.
- `waitid` for `CLD_KILLED`/`CLD_DUMPED`: `si_status = WTERMSIG(p_xstat)`; `CLD_STOPPED`:
  `si_status = p_xstat` (the stop signal); `CLD_CONTINUED`: `si_status = p_xstat` (already
  translated to Darwin numbering by the existing `caa1317a` fix).

Darling's emulation (`darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/impl/process/`):

- `unistd/exit.c` `sys_exit(status)` calls `LINUX_SYSCALL1(__NR_exit_group, status)`; Linux
  `exit_group(2)` keeps only `status & 0xff`, so the high bits are gone before any waiter sees
  them.
- `process/waitid.c` `siginfo_linux_to_bsd` copies Linux `si_status` (already masked to 8 bits)
  for `CLD_EXITED`; `caa1317a` translates the signal numbers for the other codes.
- `process/wait4.c` converts the Linux 16-bit status via `exit_status_linux_to_bsd`, which
  already matches XNU's `0xffff & W_EXITCODE(status, 0)` and the stop/continue encodings.

Darling guest probe (`qualification/repro/waitid_status.c`, run on runtime `af248d07`, container
`f438`, 26.04 arm64): native macOS 27.3 `78 cases, 0 failures`; Darling baseline
`78 cases, 15 failures` — `exit(256)`/`exit(300)`/`exit(0x12345)`/`exit(0x12345678)`/`exit(-1)`
report `waitid si_status` `0`/`44`/`69`/`120`/`255` instead of `256`/`300`/`74565`/`3430008`/`16777215`;
`wait4` raw/`WEXITSTATUS` and the killed/stopped/continued rows match the oracle. The existing
`sigstop_wait_status` semantics probe matches the native oracle on `af248d07` (stop `0x117f`,
continue `0x137f`, killed `0xf`, exit `0x700`).

## 2. Fix (fork branches)

`laputa-systems/darlingserver` `fix/f4-38-waitid-si-status` =
`14db60e0438f77747e8a6792fc34417619edb7ec` (parent `f407c5b4`, the pin in `af248d07`):

- `scripts/generate-rpc-wrappers.py`: two appended RPCs (call numbers stay stable):
  `set_exit_status(exit_status)` (the exiting process reports its full status) and
  `get_exit_status(pid) -> (known, status)` (a waiter reads it).
- `src/process.cpp` + `internal-include/darlingserver/process.hpp`: an NSID-keyed status map
  (`noteExitStatus`/`exitStatus`/`forgetExitStatus`), like the existing tracee-status map; the
  `Process` constructor clears any stale entry for a reused NSID.
- `src/call.cpp`: `SetExitStatus`/`GetExitStatus` call handlers.

`laputa-systems/darling-xnu` `fix/f4-38-waitid-si-status` =
`50b47be2ba68201a5482864ab8801de5f6bb008b` (parent `c03b1cb1`, the pin in `af248d07`):

- `unistd/exit.c`: `sys_exit` sends `dserver_rpc_set_exit_status(status)` before `exit_group` when
  `(uint32_t)status & ~0xffu` (the synchronous RPC lands before the child becomes waitable, so no
  race).
- `process/waitid.c`: for a `CLD_EXITED` child, `get_exit_status(linux_si_pid)` replaces
  `linux_si_status` with `status & 0x00FFFFFF` when known, for both a `WNOWAIT` peek and the
  consuming wait.

`laputa-systems/darling` `fix/f4-38-waitid-si-status` =
`6bfd3ef79faf5a5841e3220c5606b1db67347699` (parent `af248d07`): pins `src/external/xnu` to
`50b47be2` and `src/external/darlingserver` to `14db60e0`; no other change.

## 3. Build and verification

Pending — the incremental `fork-runtime-build.yml` run and the container verification are on hold
until the captain gives GO for the shared sentry VM.
