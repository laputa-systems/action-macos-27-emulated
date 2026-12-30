# F4-19 xsh spawn-descriptor race (lane F4-19)

Owner steering (via Chief of Staff, 2026-12-30T13:11Z): go after the remaining F4
aggregate-gate gaps, starting with the flake sources that pollute the default matrix: the
pre-existing xsh spawn-descriptor race documented in `F4-16-descriptor-isolation.md` §9
(`integration::runtime::modules::native_xsh_net_runtime_descriptors_do_not_survive_exec`
→ `tests/xsh/stdlib/net.xsh::test_net_runtime_descriptors_do_not_survive_exec`). Hosts must
be used (no quiet windows).

## 1. Root cause — darling-xnu `libsystem_kernel` POSIX_SPAWN_CLOEXEC_DEFAULT sweep

The race is a single bug in the `darling-xnu` fork's spawn emulation, not in the compat
library or in xsh:

`darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/impl/process/posix_spawn.c`
(`sys_posix_spawn`, base `accc18a5b5b74d6b793d80959d9568b13a17950e`), the
`POSIX_SPAWN_CLOEXEC_DEFAULT` sweep, matched each descriptor against the file actions as:

```c
int maybe_fd = act->psfaa_filedes;
switch (act->psfaa_type) {
    case PSFA_DUP2:
    case PSFA_FILEPORT_DUP2:
        maybe_fd = act->psfaa_dup2args.psfad_newfiledes;
        // fall through
    case PSFA_OPEN:
    case PSFA_INHERIT:
        if (fd == maybe_fd) maybe_fd = -1;
        break;
    default:
        break;
}
if (maybe_fd == -1) { fd = -1; break; }   /* skip FD_CLOEXEC for this fd */
```

`psfaa_filedes` is the first union member of `_psfa_action_t` (`bsd/sys/spawn_internal.h`).
It is only defined for action types that carry a descriptor; `PSFA_CHDIR` carries a path.
Darwin libc's `posix_spawn_file_actions_addchdir` (`libsyscall/wrappers/spawn/posix_spawn.c`)
sets only `psfaa_type` and the path and leaves the `psfaa_filedes` union slot with
uninitialized heap memory (the file-actions structure is `malloc`ed and not zeroed). When
that stale word is `-1`, it equals the loop's `maybe_fd == -1` sentinel and the sweep skips
setting `FD_CLOEXEC` on **every** descriptor.

xsh adds a chdir action to every spawn (`Command::current_dir` in `src/runtime/spawn.rs`,
`posix_spawn_file_actions_addchdir_np`). Its ~2 KB file-actions allocation is reused across
spawns and churned by the xsh runtime (`net.start` and the test interpreter allocate/free
between the two helper spawns), so its stale `psfaa_filedes` is occasionally `-1`. Whenever
the sweep is disabled that way, any transient non-CLOEXEC descriptor open in the parent at
fork survives exec into the spawned program (the child's own compat constructor only closes
the descriptor numbers named by the env/actions; it does not know about a stray one):

- an AF_UNIX `SOCK_DGRAM` socket at a low number — the darlingserver per-thread RPC socket
  that another parent thread creates with `__mldr_create_rpc_socket` (`socket()` at the
  lowest free fd before `socket_bitmap_place` moves it into the internal range), the v7
  failure dump's `8 cloexec=0 ... socktype=2 family=1`;
- a pipe at a low number — a transient non-CLOEXEC pipe open in the parent at fork that no
  action names: `__dserver_rpc_hooks_push_reply`'s `sys_pipe` (created without CLOEXEC while a
  thread waits for the server's byte) or another concurrent spawn's compat
  `DARLING_COMPAT_SYNC_FD` write end (`runtime/compat/src/execenv.c`); the failed spawn's own
  sync pipe is named by its INHERIT action and closed by the target's compat constructor.
  The baseline failure dump shows `4 cloexec=0 ... pipe:[...]` / `6 pipe`.

Both signatures from F4-16 §9 are therefore the same bug: the sweep occasionally fails to
close the child's inherited descriptors, and which transient descriptor happens to be open
then decides whether the child prints a socket or a pipe. The probability is load-dependent
because the stale heap word and the transient fd windows both depend on other threads'
timing; it is not attributable to the F4-16 descriptor split (transient descriptors are at
low numbers, not in the internal range).

The same function also compared `act->psfaa_filedes` with the spawn status pipe number
before the actions ran:

```c
if (act->psfaa_filedes == pipe[1] || ((act->psfaa_type == PSFA_DUP2 || act->psfaa_type == PSFA_FILEPORT_DUP2) && act->psfaa_dup2args.psfad_newfiledes == pipe[1]))
```

`psfaa_filedes` is undefined for `PSFA_CHDIR` and is a fileport (not a descriptor) for
`PSFA_FILEPORT_DUP2`. A stale `-1` never equals a valid `pipe[1]`, but a stale small value
could remap the status pipe; a fileport value could too. Fixed in the same change.

## 2. Deterministic reproducer

`qualification/repro/spawn_cloexec_chdir.c` (this lane; documented in
`qualification/repro/README.md`): the parent holds an unlisted non-CLOEXEC fd 9, an fd 8
named by an INHERIT action, adds `addchdir "/"` and spawns itself with
`POSIX_SPAWN_CLOEXEC_DEFAULT` twice — once with the chdir action's stale `psfaa_filedes`
untouched, once with it set to `-1` (the value stale heap memory held in the field). The
child reports its cwd, fd 8 and fd 9.

Pinned runtime (`bfa7cf04`, container `f419`, `runtime/loader/loader.py --mode nonroot`):

```
control: actions=7 chdir-action=4 stale-filedes=0 forced=-2
control: spawn rc=0 exit=0 out=child cwd=/ fd8=open,fd9=closed,cloexec9=-1
PASS: control: CHDIR action (untouched) still closes unlisted fd 9 and keeps fd 8 and cwd
stale-minus-one: actions=7 chdir-action=4 stale-filedes=0 forced=-1
stale-minus-one: spawn rc=0 exit=1 out=child cwd=/ fd8=open,fd9=open,cloexec9=0
FAIL: stale-minus-one: CHDIR action with stale filedes -1 still closes unlisted fd 9 and keeps fd 8 and cwd
failures=1
```

On the fixed runtime both rounds pass (`failures=0`). The reproducer is registered for
`f4-repro.yml` (`repro=spawn_cloexec_chdir`).

## 3. Fix

Fork commit:

- `laputa-systems/darling-xnu` branch `fix/f4-19-spawn-cloexec`
  `ac2f55c4ced24e7a73819d01ab1fff5fc7a3d724` (parent `accc18a5b5b74d6b793d80959d9568b13a17950e`):
  `fix(posix_spawn): never read psfaa_filedes for CHDIR actions`.
  - The CLOEXEC sweep compares a descriptor only for the action types that define one:
    `PSFA_DUP2`/`PSFA_FILEPORT_DUP2` (`psfad_newfiledes`) and `PSFA_OPEN`/`PSFA_INHERIT`
    (`psfaa_filedes`); `PSFA_CHDIR` and the other types never read the union. A local
    `bool matched` replaces the `maybe_fd == -1` sentinel.
  - The spawn status pipe remap precedes the actions only when an action type that
    references a descriptor names `pipe[1]` (`DUP2` source/target, `FILEPORT_DUP2` target,
    `OPEN`/`CLOSE`/`INHERIT`/`FCHDIR` target).
- `laputa-systems/darling` branch `fix/f4-19-spawn-cloexec`
  `a09399c003c276e4cef3319720072fe39f7d7622` (parent
  `bfa7cf04eb24b46e9a603fe009f35db06f95da0b`): pins `src/external/xnu` to `ac2f55c4`;
  no other change.

No compat change is needed: the compat sync pipe is only a victim descriptor (the sweep
must close it in every spawn's child; its own INHERIT/c-constructor protocol is unchanged
and works once the sweep is correct). No xsh change is needed or proposed (pinned corpus
untouched).

## 4. Build and verification

Build: campaign `fork-runtime-build.yml` run
[52761372920](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/52761372920)
(`fork_sha=a09399c003c276e4cef3319720072fe39f7d7622`, `baseline_sha=bfa7cf04eb24b46e9a603fe009f35db06f95da0b`,
`baseline_run_id=52736997937`, `build_targets='src/external/xnu/darling/src/libsystem_kernel/all
src/external/dyld/all'`) → success; artifact
`darling-runtime-arm64-a09399c003c276e4cef3319720072fe39f7d7622`:

- `darling-macho.tar.xz` 171,399,652 B sha256 `eaa2e0f715778bb3bbe5c32a1626a5121b5cb5f55b36d91c0a44bd1a066de04a`
- `darling-host-arm64.tar.xz` 5,345,848 B sha256 `132e4cde4696c94284ed9601fad82bca2a8a5a047f30b4a41f699f122369658d`
- incremental overlay (23 files, `incremental.json`): `libsystem_kernel.dylib`, `dyld`,
  `libdyld.dylib` and the 20 `xtrace-mig` dylibs. Installed `libsystem_kernel.dylib` sha256
  `eeb8a408c5db0ef9783c6b876cf11d86f43a0a0cfd39574a1ab8fe82ac3396cc` (baseline
  `3966baa656b1874652d8384768017ee70d35d61ff2ca154627db494980ad0443`).

Verification in the private container `f419` (`ctrs`, ubuntu:24.04; pinned xsh verification
products built from the frozen source archive). Run at the lane's base (`6135aac`) with the
campaign compat `libdarwin27compat.dylib` sha256
`66efc5934725a8f61fcc3b6a610b86113acdd704c74bcc6a64fcf96da2f9372d`; after rebasing onto
`main` `9db3787` (PR #77 compat changes, `238326fc…`) the deterministic reproducer was
rechecked (pinned `failures=1`, fixed artifact `failures=0`), `fd_isolation` on the fixed
artifact stayed 90 PASS / 0 FAIL, and the 6-way fixed-artifact stress was 60/60 pass (0
failed). Table (compat `66efc593`):

| check | pinned runtime `bfa7cf04` (`/opt/v7`) | fixed artifact `a09399c0` (`/opt/darling`) |
|---|---|---|
| `spawn_cloexec_chdir` (deterministic reproducer) | control PASS; stale `-1` round FAIL: `child cwd=/ fd8=open,fd9=open,cloexec9=0`, `failures=1` | control PASS; stale `-1` round PASS: `child cwd=/ fd8=open,fd9=closed,cloexec9=-1`, `failures=0` |
| `fd_isolation` probe | 90 PASS / 0 FAIL, rc 0 | 90 PASS / 0 FAIL, rc 0 |
| loader `/bin/sh -c 'echo fixed-sh-ok'` | — | rc 0, `fixed-sh-ok` (11 s incl. prefix setup) |
| 6-way stress, `integration runtime::modules::native_xsh_net_runtime_descriptors_do_not_survive_exec --exact`, 6 × 20 = 120 runs | 1/120 failed (W5 I6: first helper `right: "4 pipe rdev=0 path=/Volumes/SystemRootpipe:[43872752]"`, the F4-16 §9 signature) | 0/120 failed (every worker pass=20, fail=0) |
| `integration native_xsh_net` (all 14 net integration tests) | — | 14 passed / 0 failed (includes `native_xsh_net_runtime_descriptors_do_not_survive_exec`) |

Earlier F4-16 §9 container stress on the same test (6-way): v7 1/60, 1/36, 2/96, 1/84,
0/72; baseline 1/72, 1/36. The deterministic reproducer turns the race into a guaranteed
failure on the pinned runtime and a guaranteed pass on the fixed artifact; the stress run
(120 runs) confirms the original xsh path no longer leaks under load, and `fd_isolation`
(90 PASS) confirms the descriptor-isolation contract the fix sits next to still holds.

Both-runner deterministic reproducer (`f4-repro.yml -f repro=spawn_cloexec_chdir` at branch
commit `a6e8abe`, both `ubuntu-24.04-arm` and `ubuntu-26.04-arm`):

- pinned default runtime (run
  [52763449017](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/52763449017)):
  control PASS; stale `-1` round `child cwd=/ fd8=open,fd9=open,cloexec9=0`, `failures=1`,
  loader rc 1 on both runners;
- fixed artifact `a09399c0` built by run 52761372920 (run
  [52763439616](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/52763439616)):
  both rounds PASS (`child cwd=/ fd8=open,fd9=closed,cloexec9=-1`), `failures=0`, loader rc 0
  on both runners.

## 5. Gate inputs for the captain

- Fork branches ready: `laputa-systems/darling-xnu` `fix/f4-19-spawn-cloexec` =
  `ac2f55c4ced24e7a73819d01ab1fff5fc7a3d724`; `laputa-systems/darling` `fix/f4-19-spawn-cloexec`
  =
  `a09399c003c276e4cef3319720072fe39f7d7622`.
- Incremental artifact: build run `52761372920`, artifact
  `darling-runtime-arm64-a09399c003c276e4cef3319720072fe39f7d7622` (incremental candidate for
  iteration; a promotion to a 5th runtime-dev still needs a clean full build on the approved
  fork heads).
- Suggested both-runner dispatch:
  `gh workflow run f4-qualify.yml -R laputa-systems/action-macos-27-emulated --ref main -f
  fork_runtime_run_id=52761372920 -f
  fork_runtime_sha=a09399c003c276e4cef3319720072fe39f7d7622` (both runners, key shards
  `rust-integration`, `rust-crates-xsh`, `scripts-stdlib`), optionally preceded by the
  deterministic both-runner check `gh workflow run f4-repro.yml -R
  laputa-systems/action-macos-27-emulated --ref lane/f4-19-xsh-spawn-race -f
  repro=spawn_cloexec_chdir -f fork_runtime_run_id=52761372920 -f
  fork_runtime_sha=a09399c003c276e4cef3319720072fe39f7d7622` and the same without the two
  `fork_runtime_*` inputs (pinned runtime, expected failure) for the before/after pair.
- Campaign branch `lane/f4-19-xsh-spawn-race` / PR #78: this document and
  `qualification/repro/spawn_cloexec_chdir.c` (with its README row and the F4-16 §9 pointer).
  Campaign pin changes (promotion) are the captain's decision and are not in this branch.
- Both-runner deterministic reproducer evidence is already in hand: pinned runtime run
  `52763449017` (fails on both runners) vs fixed artifact run `52763439616` (passes on both
  runners); the remaining both-runner check is the frozen `f4-qualify.yml` matrix on
  `fork_runtime_run_id=52761372920` / `fork_runtime_sha=a09399c003c276e4cef3319720072fe39f7d7622`.

## 6. Re-gate 52764164991 attribution: compat `tracked_lock` fork-child deadlock (fixed in compat)

The first both-runner gate on the a09399c0 runtime + 238326fc compat (run 52764164991, main
`0a03b9d`) failed with a new hang in `xsh.suite.crate.xsh.v1` on 26.04 (2004 passed, 1781
missing, four `xsh::runtime::eval::…::verify_effects::tests::*`/`generic_bare_run_tails…`
tests "running for over 60 seconds", loader timeout 3600 s) and, in the same run,
`xsh.suite.scripts.top.v1` on **both** arches (four tests `TIMEOUT after 2m`
"test did not produce a result during bounded cancellation", then pending tests
`not_executed`: 24.04 2155/3106, 26.04 1132/4142). `xsh.suite.crate.xsht.v1` on 26.04 failed
`integration::cli::isolated_files::ordinary_selections_report_the_same_with_and_without_isolation`
(inner test process died SIGSEGV on `tests/ordinary.xsh::a_pass`).

**Not** cause by this lane's `ac2f55c4` xnu fix and **not** by the F4-20 compat change: the
hang reproduces on the unmodified default-matrix stack (`runtime-dev-bfa7cf04` release +
pre-F4-20 compat `66efc593`), and `runtime/compat/src/pagesize.c` is identical between
`66efc593` and `238326fc` (`git diff 6135aac 0a03b9d -- runtime/compat/src/pagesize.c` is
empty). The lock protocol came from `c0db24a` ("harden the page-table lock", F2-01) on top of
`b3f755d`.

### 6.1 Root cause

`runtime/compat/src/pagesize.c` `tracked_lock()` guards the 16 KiB guest-page range table. It
is a token lock (`pthread_self()<<1|1`) held across fork by the `pthread_atfork` prepare
handler, with a `tracked_fork_epoch` counter and a fork-child adoption branch that only runs
when `(epoch & 1) != 0` **and** `getpid() != tracked_fork_owner_pid`; a waiting thread that
finds the lock held with an odd epoch and its own pid clears the epoch
(`__atomic_store_n(&tracked_fork_epoch, epoch + 1)`) after `TRACK_LOCK_STALE_SPINS` (4,000,000
`yield`s, a few ms) and tries to steal the lock word.

Two effects break a fork child:
- a sibling thread spinning during the fork (the window between the prepare handler and the
  actual fork snapshot includes `kqueue_prefork`/`psynch_preproc_prefork`, `fork_sync_lock`,
  `pipe2`, internal-fd moves and `native_fork`) clears the epoch marker, so the child inherits
  `tracked_lock_word` held and `tracked_fork_epoch` **even** (a skipped parent handler on an
  earlier fork leaves the epoch odd and the next prepare's `+1` also turns it even);
- the child's surviving thread has a different `pthread_self` token than the parent's holder
  (and the runtime does not run the child handler on every fork path), so the token-based
  own-lock test and `tracked_fork_child`'s `tracked_unlock()` can never match or release the
  inherited lock.

The child then spins forever in `tracked_lock()` on its first compat `mprotect`/`mmap`/
`munmap` after fork: with an even epoch it falls into the plain spin loop and no thread in
the child can change the lock word. In the xsh crate libtest process, a spawn thread's
`posix_spawn` child hangs before `execve`; the parent thread blocks in `sys_posix_spawn`'s
status-pipe read holding xsh's process-wide `CHILD_STATUS_AUTHORITY` mutex, so the other
three libtest worker threads block in spawn too (the four "runtime::eval::…" tests running
for over 60 s). In `scripts.top`, xsht's worker threads hit the same deadlock inside their
own process: the four in-flight tests time out after 2 min, xsht abandons the remaining
tests (`not_executed`). Same mechanism on both arches; the default matrix happened not to hit
the race.

### 6.2 Evidence

26.04 container, xsh libtest binary built from the frozen source (`xsh.suite.crate.xsh.v1`'s
`lib:xsh` test binary), `--test-threads 4`, 4-6 parallel loader loops per configuration:

| configuration | result |
|---|---|
| (a) `a09399c0` runtime + `238326fc` compat | hang on run 1 (4 tests >60 s, loader rc 124) |
| (b) `a09399c0` runtime + `66efc593` compat | 4 clean runs, hang on run 5 (4 tests >60 s) |
| (c) `bfa7` release + `238326fc` compat | 3 clean runs, hang on run 4 (3 tests >60 s) |
| (d) `bfa7` release + `66efc593` compat | hang on run 1 (`d11`); 3 hangs in the 14-run series (d13/d31/d61, 3-4 tests >60 s); paired 6×6 series: **3 hangs / 30 runs** (d32, d46, d64, each 4 tests >60 s, loader rc 124) |

So every configuration hangs (probability varies with scheduling/load); the baseline stack
used by the default matrix hangs too. GDB sample on (d) (`f419g`, ptrace-capable container)
of a hung run (`d31`, stack file `stack3.d31.txt` in the container):
- the fork child of the xsh libtest process (`ppid` = libtest pid, one thread, state R,
  23-36 s user CPU) sits at `libdarwin27compat.dylib` file offset `0xa15c` = `_mprotect+0xb8`,
  inside `tracked_lock()`'s spin loop;
- registers: `tracked_lock_word` (`0x300024d58`) = `0x8d02008001` (token of the parent's
  forking thread), child's own token `0x8bac008001` (`pthread_self()<<1|1`),
  `tracked_fork_epoch` (`0x300024d54`) = **2 (even)**, spin counter saturated at
  `0x3d0900` (4,000,000);
- the parent process's 6 threads sit in `_linux_syscall`/`_linux_syscall_cancelable`
  (waiting; the spawner holds `CHILD_STATUS_AUTHORITY` while blocked in the posix_spawn
  status-pipe read).

### 6.3 Fix (compat)

**Superseded by F4-22**: the owner rejected the two-second lock-stealing fallback added here
(`b6b5394`, merged at main `22a79da`); `runtime/compat/src/pagesize.c` now uses the
ownership-safe fork protocol in `campaign/preflight/F4-22-pagesize-lock-protocol.md` (no
waiter ever steals a held lock). The F4-19 analysis below records the original root cause
and the intermediate fix.

`runtime/compat/src/pagesize.c`, rebuilt `runtime/compat/bin/libdarwin27compat.dylib` by
`sh runtime/compat/build.sh`: sha256
`522cffab37d8d0f214431ff70def4ee759e302d769989a7e18644cb82fa58ac5` (was `238326fc`; only
`pagesize.c` changed):
- track `tracked_process_pid`; at the top of `tracked_lock()` if `getpid()` differs, the
  first thread in a forked child atomically takes over the pid and takes the inherited lock
  word over with its own token (`tracked_lock_word = token`), holding the lock. The child is single-threaded at
  fork and its table is a consistent COW snapshot; recovery no longer depends on the fork
  epoch or on `pthread_self` being preserved.
- `tracked_fork_child()` resets `tracked_process_pid` and the lock word instead of calling
  `tracked_unlock()` with its own token (which cannot match an inherited holder token).
- waiting threads never clear the fork epoch and keep waiting while another thread holds
  the lock across its fork (prepare takes it before the fork prefork work and the snapshot
  releases in parent/child, so stealing there could let the child copy a table mid-update).
  Only after two seconds of waiting (a bounded spin plus `CLOCK_MONOTONIC` elapsed time) does
  a thread steal the lock word, which covers a fork path that skips its parent handler and
  leaves the lock held with no owner to release it. The prepare/parent handlers still
  take/release the lock around the fork snapshot.

### 6.4 Verification after the fix

- deterministic probes on the gate runtime `a09399c0` + fixed compat `522cffab`:
  `spawn_cloexec_chdir` `PASS=2 FAIL=0` (`failures=0`); `fd_isolation` `90 PASS / 0 FAIL`
  (rc 0).
- gate runtime `a09399c0` + `522cffab`, 2 parallel libtest loops × 3 runs (`--test-threads 4`,
  26.04 container): 6 runs, 0 deadlocks (61-88 s each; 49-51 failed = the container's
  missing-tool tests, present in a clean baseline run too).
- baseline `bfa7` release + `522cffab`, 2 parallel loops × 4 runs (26.04, host load 7-24):
  8 runs, 0 deadlocks, 0 tests >60 s (50-110 s each; 2-4 failed = the container's usual
  missing-tool tests), against the paired pre-fix series on the same stack (6 parallel
  loops × 6 runs: **3 hangs / 30 runs**, each four `verify_effects`/`spawn` tests >60 s
  until loader timeout).
- Intermediate builds of the same fix (pid adoption without a time bound on the steal) ran
  44 baseline + 8 gate-runtime runs with 0 deadlocks.
- Under deliberate oversubscription (6 loops at once, host load 45-62) the 240 s loader
  timeout cuts runs of both compat variants at ~2500-2950 of 3795 tests with 4 tests
  >60 s; those are CPU-starvation timeouts (a run at the same load finished in 232 s),
  not the deadlock. One run in that oversubscribed batch exited 139 (SIGSEGV) after 85
  tests; not reproduced in 8 moderate-load runs, and the gate's
  `xsh.suite.crate.xsht.v1` `isolated_files` SIGSEGV on 26.04 is the F4-14-listed flake ID
  closed in F4-13. Neither is attributed to the lock fix; the 139 run predates the
  evidence-preserving harness, so no core/dserver log was kept. Follow up if it recurs.

### 6.5 Re-gate inputs after this fix

- No new runtime artifact is needed: the fix is in the campaign-shipped compat dylib.
  Merge this compat change to `main`, then dispatch:
  `gh workflow run f4-qualify.yml -R laputa-systems/action-macos-27-emulated --ref main -f
  fork_runtime_run_id=52761372920 -f
  fork_runtime_sha=a09399c003c276e4cef3319720072fe39f7d7622` (both runners). The runtime
  artifact stays `darling-runtime-arm64-a09399c003c276e4cef3319720072fe39f7d7622`; a
  promotion to a 5th runtime-dev still needs the clean full build + gate.

### 6.6 Reproduction commands

In an arm64 26.04 container (`docker --context ctrs run -d --name f419 ubuntu:26.04`,
python3 + xz-utils; `f419g` additionally `--cap-add=SYS_PTRACE --security-opt
seccomp=unconfined` + gdb) with the runtime extracted to `/opt/bfa7` (release
`runtime-dev-bfa7cf04` archives, `sha256sum -c` verified) or `/opt/fix` (artifact
`darling-runtime-arm64-a09399c0…` from run `52761372920`), the pinned source at
`/tmp/f4-01/xsh-src` and the xsh lib test executable built with the `verification` profile:

```
sh qualification/xsh/scripts/build_host.sh /tmp/f4-01/xsh-src /tmp/f4-01/build /tmp/f4-01/toolchain/zigcc
# in the container, --test-threads 4, 4-6 parallel loops:
python3 /tmp/rt/loader/loader.py --runtime-root /opt/bfa7 --case-dir $root --timeout 240 \
  --mode nonroot --compat-lib /tmp/compat/bin/libdarwin27compat.dylib \
  --env XSH_CODEGEN=llvm --env XSH_DEV_LINKER=system --env SSL_CERT_FILE=/etc/ssl/cert.pem \
  -- ./bin/f401_shim /Volumes/SystemRoot$root/bin/xsh --test-threads 4
```

(`xsh` there is `target/aarch64-apple-darwin/verification/build/xsh/<hash>/out/xsh-<hash>`,
the `lib:xsh` test binary; `root` is a copy of the warmed prefix template. A stuck run
prints `test <name> has been running for over 60 seconds` and ends with the loader timeout.)

`f4-qualify.yml` run `52764164991` on main `0a03b9d` with the a09399c0 artifact is the gate that
exposed the hang: 26.04 `xsh.suite.crate.xsh.v1` 2004 passed / 1781 missing / rc 124;
`xsh.suite.scripts.top.v1` 24.04 2155 passed 3106 not_executed, 26.04 1132 passed 4142
not_executed.
