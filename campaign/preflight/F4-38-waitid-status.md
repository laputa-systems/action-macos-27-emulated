# F4-38 — waitid `si_status` masks the exit status to 8 bits (lane F4-38)

Role: fix Darling's `waitid`/`wait4` exit-status reporting so `waitid(2)` `si_status` keeps the
unmasked exit code like XNU. Target failure:
`xsh.suite.rust.xshi_parity.v1::xshi_parity::scenarios::exit_code_wraps_modulo_256` on both
runners — expected `Code(300)`, actual `Code(44)` (F4-20 triage row "`waitid` `si_status` masks
to 8 bits (`300` → `44`) | Darling wait-status fidelity"). Root cause is in the fork's
`libsystem_kernel` exit/waitid emulation and darlingserver; fixed on fork branches, verified in a
26.04 container.

Status: fixed and verified in an arm64 26.04 container on the incremental artifact; re-gate
inputs are in §5.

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
- `waitid`: for `CLD_EXITED`, `si_status = WEXITSTATUS(p->p_xstat) & 0x00FFFFFF` (with
  `WEXITSTATUS` unmasked in the kernel build, i.e. `_W_INT(p_xstat) >> 8`), plus the vendored
  source's `p_xhighbits << 24` top-byte OR. **On the macOS 27.3 host oracle the value is the low
  24 bits of the status passed to `exit(2)`** (`(uint32_t)status & 0x00FFFFFF`): `exit(300)`
  reports `si_status = 300`, `exit(0x12345)` → `74565`, `exit(0x12345678)` → `3430008`
  (`0x345678`), `exit(-1)` → `16777215` (`0xffffff`) — the top byte was not included for any
  value, whether `_exit(2)` or a raw `syscall(1, status)` (`bsd/kern/kern_exit.c` in the tree
  still carries the `p_xhighbits` OR; the running 27.3 kernel behaves as low-24-bits masking).
  Either way `si_status` is **not masked to 8 bits** — `exit(300)` reports `300`, not `44`.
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
`8a81d779f164d0c577eeadf609bdb08d25e07231` (parent `f407c5b4`, the pin in `af248d07`):

- `scripts/generate-rpc-wrappers.py`: two appended RPCs (call numbers stay stable):
  `set_exit_status(exit_status)` (the exiting process reports its full status) and
  `get_exit_status(pid) -> (known, status)` (a waiter reads it).
- `src/process.cpp` + `internal-include/darlingserver/process.hpp`: an NSID-keyed status map
  (`noteExitStatus`/`exitStatus`/`forgetExitStatus`), like the existing tracee-status map; the
  `Process` constructor clears any stale entry for a reused NSID.
- `src/call.cpp`: `SetExitStatus`/`GetExitStatus` call handlers.
- `tests/host/process_fork_architecture_test.cpp`: the test cuts the real `Process` constructor
  out of `src/process.cpp` and compiles it against stand-in members; it gains a no-op
  `forgetExitStatus` stand-in for the constructor's stale-status clear.

`laputa-systems/darling-xnu` `fix/f4-38-waitid-si-status` =
`50b47be2ba68201a5482864ab8801de5f6bb008b` (parent `c03b1cb1`, the pin in `af248d07`):

- `unistd/exit.c`: `sys_exit` sends `dserver_rpc_set_exit_status(status)` before `exit_group` when
  `(uint32_t)status & ~0xffu` (the synchronous RPC lands before the child becomes waitable, so no
  race).
- `process/waitid.c`: for a `CLD_EXITED` child, `get_exit_status(linux_si_pid)` replaces
  `linux_si_status` with `status & 0x00FFFFFF` when known, for both a `WNOWAIT` peek and the
  consuming wait.

`laputa-systems/darling` `fix/f4-38-waitid-si-status` =
`c4d2165b8d38602e06ce539beca932198fc6b085` (parent `af248d07`): pins `src/external/xnu` to
`50b47be2` and `src/external/darlingserver` to `8a81d779`; no other change.

## 3. Build

Incremental `fork-runtime-build.yml` run **53037817820** (`fork_sha=c4d2165b…`,
`baseline_sha=af248d07…`, `baseline_run_id=52849102149`,
`build_targets='src/external/darlingserver/all src/external/xnu/darling/src/libsystem_kernel/all src/external/dyld/all'`).
The first attempt (run 53030929525, pinning darlingserver `14db60e0`) failed the incremental
build because the `process_fork_architecture_test` host test compiles the real `Process`
constructor against stand-in members that did not declare `forgetExitStatus`; the test stand-in
was added and the darlingserver commit amended.

## 4. Verification

Artifact `darling-runtime-arm64-c4d2165b8d38602e06ce539beca932198fc6b085` (incremental over
`af248d07`, 24 files replaced: `bin/darlingserver`, `libexec/darling/usr/lib/dyld`,
`libexec/darling/usr/lib/system/libdyld.dylib` and `libsystem_kernel.dylib`, and the 20
`xtrace-mig` libraries; `darling-macho.tar.xz` sha256
`745dd1ffb245b248b7160eac83b9e755db12061c21ccd73940c6de2dcb551843`,
`darling-host-arm64.tar.xz` sha256
`3370aa091b7b60aa6259ef6f9ed15e8213706dea77165df1a602fa46abb67d42`).

Container `f438b` (fresh 26.04 arm64, user `runner`, nonroot mode; fresh prefixes per runtime;
`/opt/base-rt` = `af248d07` release, `/opt/fixed` = the artifact above; compat
`runtime/compat/bin/libdarwin27compat.dylib` sha256 `e38c15a2…`):

| check | baseline `af248d07` | fixed `c4d2165b` |
|---|---|---|
| `waitid_status` probe (`qualification/repro/waitid_status.c`; native macOS 27.3 oracle `78 cases, 0 failures`) | `78 cases, 15 failures`: `exit(256)`/`exit(300)`/`exit(0x12345)`/`exit(0x12345678)`/`exit(-1)` `waitid` `si_status` `0`/`44`/`69`/`120`/`255` instead of `256`/`300`/`74565`/`3430008`/`16777215` (first peek, second peek, consuming wait) | **`78 cases, 0 failures`**, byte-identical to the native oracle output |
| `sigstop_wait_status` semantics probe (`qualification/semantics/`) | matches native oracle (`stop 0x117f`, `continue 0x137f`, `signaled 0xf`, `exit 0x700`, `CLD_STOPPED` 17, `CLD_CONTINUED` 19) | byte-identical to the native oracle output |
| `fd_isolation` reproducer | 90 PASS / 0 FAIL | 90 PASS / 0 FAIL |
| `spawn_cloexec_chdir` reproducer | 2 PASS / 0 FAIL | 2 PASS / 0 FAIL |
| `xshi_parity::scenarios::exit_code_wraps_modulo_256` (pinned `df05e890` verification binary, `--exact`, `--test-threads=1`, staged at the baked `/Users/josh/...` path inside the guest prefix) | (not run in this lane; gate observed `Code(44)`) | **1 passed; 0 failed** (0.50 s) |
| full `xshi_parity` binary (`--test-threads=1`, 377 IDs) | (not run) | **373 passed; 4 failed** (331.05 s); `scenarios::exit_code_wraps_modulo_256 ... ok`; the 4 failures are the other known F4-20 gaps (`builtins::bg_is_not_a_builtin`, `catchup::git_log_pages_on_a_converged_terminal`, `catchup::single_command_sees_one_terminal_for_all_standard_streams`, `fs::native_fs_broken_stderr_cancels_bounded_work_and_keeps_the_prompt_usable`) |

## 5. Re-gate inputs for the captain

- Fork branches: `laputa-systems/darling-xnu` `fix/f4-38-waitid-si-status` =
  `50b47be2ba68201a5482864ab8801de5f6bb008b` (parent `c03b1cb1`); `laputa-systems/darlingserver`
  `fix/f4-38-waitid-si-status` = `8a81d779f164d0c577eeadf609bdb08d25e07231` (parent `f407c5b4`);
  `laputa-systems/darling` `fix/f4-38-waitid-si-status` =
  `c4d2165b8d38602e06ce539beca932198fc6b085` (parent `af248d07`, pins both).
- Incremental artifact: build run `53037817820`, artifact
  `darling-runtime-arm64-c4d2165b8d38602e06ce539beca932198fc6b085` (baseline `af248d07`/run
  `52849102149`, targets `src/external/darlingserver/all
  src/external/xnu/darling/src/libsystem_kernel/all src/external/dyld/all`; the campaign build
  workflow is at main `72b1c44830f2`). A runtime-dev promotion still needs a clean full build on
  the merged fork heads.
- Suggested both-runner re-gate:
  `gh workflow run f4-qualify.yml -R laputa-systems/action-macos-27-emulated --ref main -f
  fork_runtime_run_id=53037817820 -f
  fork_runtime_sha=c4d2165b8d38602e06ce539beca932198fc6b085` (both runners; the affected shard
  is `rust-xshi-parity`, expected `xshi_parity` 373 passed / 4 failed with
  `exit_code_wraps_modulo_256` passing; deterministic reproducers `fd_isolation` and
  `spawn_cloexec_chdir` pass on the artifact in `f438b`, and a fresh `f4-repro.yml -f
  repro=waitid_status` on the artifact would also pin it in CI).
- No `campaign/cases` fixture, manifest, oracle, `tools/eval` or compat dylib change is needed;
  the runtime artifact is the only product delta. The container `f438b` was removed after
  verification.

## 6. Reproducer source

`qualification/repro/waitid_status.c` (built with `zig cc -target aarch64-macos.27.0` for the
guest, `clang` for the native oracle). Native oracle on macOS 27.3:
`.work/tmp/waitid_status.oracle.txt` (disposable; regenerate with `clang -O1 -Wall
qualification/repro/waitid_status.c`); guest run through `runtime/loader/loader.py --mode
nonroot --case-dir <case> --timeout 180 -- ./bin/waitid_status` with the compat dylib. The full
`xshi_parity` binary was built from the frozen source archive with
`cargo test --no-run --profile verification -p xsh --test xshi_parity` on the macOS host and
staged (source `core/`, `xsht-config.ini`, `tests/fixtures/interactive-parity`, `xsh`, and a
writable `target/tmp`) inside the guest prefix at the baked `/Users/josh/...` path.

The `waitid_status` probe checks `exit(0,7,255,256,300,0x12345,0x12345678,-1)`: `waitid`
`CLD_EXITED` `si_status` on a `WNOWAIT` peek, a second `WNOWAIT|WNOHANG` peek and the consuming
`waitid`, plus `wait4`/`waitpid` raw status, `WIFEXITED`, `WEXITSTATUS`; `CLD_KILLED`/`SIGTERM`
with `wait4`; `CLD_STOPPED`/`SIGSTOP` (`0x117f`), `WUNTRACED`; `CLD_CONTINUED`/`SIGCONT`
(`0x137f`), `WCONTINUED`. `qualification/repro/README.md` documents the probe. No frozen
fixture, manifest, oracle or evaluator file changed.
