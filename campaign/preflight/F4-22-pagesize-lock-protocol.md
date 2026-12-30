# F4-22 compat 16 KiB page-table lock protocol (lane F4-22)

Owner decision: the lock-stealing fallback added by PR #79 (`b6b5394`, merged at main
`22a79da`) is rejected. Verbatim objection recorded by the Chief of Staff:

> REJECT the two-second lock-stealing fallback in the page-size fix (PR #79 / b6b5394,
> runtime/compat/src/pagesize.c). Recovering an inherited lock using process identity is
> reasonable; stealing a lock from a potentially live thread after 2 s is not — a descheduled
> thread could resume while another thread modifies the mapping table, violating mutual
> exclusion. Elapsed time alone cannot establish that a lock owner is dead. Require an
> ownership-safe fork protocol: e.g. a fork-epoch/token handshake where the forking thread
> records which locks it holds and the child resets exactly those inherited-held locks
> (pid-based adoption only for those), or a pthread_atfork prepare/parent/child protocol that
> serializes lock takers across fork (waiters must not steal; they re-check epoch and block
> on the — child-reset — lock), so no live thread can lose its lock.

This lane replaces `runtime/compat/src/pagesize.c`'s `tracked_lock()` with a protocol in
which no waiter can ever take a lock from a live thread.

## 1. Fork paths in the pinned runtime

Source (fork `a09399c0`; submodule pins: darling-xnu `ac2f55c4`, Libc `66a177a1`,
libpthread `e45aaebb`, Libsystem `5e38c796`):

| path | entry | user `pthread_atfork` handlers | Libsystem internal handlers |
|---|---|---|---|
| `fork()` | Libc `sys/fork.c` `_do_fork(false)` | **prepare, parent, child all run** (`_libSystem_atfork_*_v2(0)` → `_pthread_atfork_*_handlers`) | run |
| `vfork()` | Libc `sys/fork.c` `_do_fork(true)`, `LIBSYSTEM_ATFORK_HANDLERS_ONLY_FLAG` | **all skipped** (prepare, parent, child) | run |
| `posix_spawn`/`posix_spawnp` | `libsystem_kernel` `sys_posix_spawn` calls `sys_fork()` internally | **all skipped**: `libSystem_posix_spawn_{prepare,parent,child}` deliberately omits the `pthread_atfork` handler lists | run (`libSystem_posix_spawn_*`) |
| raw `__fork()`/`__vfork()` | libsyscall stub → `sys_fork()` → `native_fork()` | **all skipped** | skipped |

`_do_fork` calls the parent handler for `__fork()` errors as well as success; there is no
path that runs the user prepare handler and skips the user parent handler. The child side
of a skipped-handler fork (`vfork`, `posix_spawn`, raw `__fork`) can nevertheless inherit
the table lock word held by a **different** parent thread, because those paths fork inside
`libsystem_kernel` without taking our prepare lock.

Empirical probe (`probe_atfork.c` + an injected `probe_atfork_dylib.c` staged by the loader
as `.compat/libdarwin27compat.dylib`, guest run on the `a09399c0` runtime in a 26.04
container, 2026-12-30):

```
ATFORK-DYLIB init pid=1897 self=0x1000149940
ATFORK-EXE before-fork pid=1897 self=0x1000149940
ATFORK-EXE prepare pid=1897 self=0x1000149940
ATFORK-DYLIB prepare pid=1897 self=0x1000149940
ATFORK-DYLIB parent pid=1897 self=0x1000149940
ATFORK-EXE parent pid=1897 self=0x1000149940
ATFORK-EXE fork-parent-returned pid=1897 self=0x1000149940
ATFORK-DYLIB child pid=1909 self=0x1000149940
ATFORK-EXE child pid=1909 self=0x1000149940
ATFORK-EXE fork-child-returned pid=1909 self=0x1000149940
ATFORK-EXE before-vfork pid=1897 self=0x1000149940
ATFORK-EXE vfork-parent-returned pid=1897 self=0x1000149940
ATFORK-EXE vfork-child-returned pid=1910 self=0x1000149940
ATFORK-EXE before-rawfork pid=1897 self=0x1000149940
ATFORK-EXE rawfork-child-returned pid=1911 self=0x1000149940
ATFORK-EXE rawfork-parent-returned pid=1897 self=0x1000149940
ATFORK-EXE before-spawn pid=1897 self=0x1000149940
ATFORK-EXE spawn-returned pid=1897 self=0x1000149940
ATFORK-DYLIB init pid=1912 self=0x1000149940
ATFORK-EXE spawn-wait-ok pid=1897 self=0x1000149940
ATFORK-EXE before-spawn-actions pid=1897 self=0x1000149940
ATFORK-EXE spawn-returned pid=1897 self=0x1000149940
ATFORK-DYLIB init pid=1943 self=0x1000149940
ATFORK-EXE spawn-wait-ok pid=1897 self=0x1000149940
ATFORK-EXE done pid=1897 self=0x1000149940
```

`fork()` ran both the executable's and the injected dylib's prepare, parent and child
handlers. `vfork()`, raw `__fork()` and `posix_spawn` (with and without file actions) ran
none of the user handlers; the spawned children loaded the injected dylib afresh and logged
only `init`. Note also that the forking thread's `pthread_self` value is the same in the
fork child (only a lock held by a *sibling* thread has a different token in the child).

## 2. Ownership-safe protocol

State (all in `runtime/compat/src/pagesize.c`):

- `tracked_lock_word`: 0 when free, else the owner's token `((uintptr_t)pthread_self() << 1) | 1`.
- `tracked_fork_record`: 0, or the token of the thread that acquired the lock in its fork
  prepare handler. Only that thread writes it: prepare stores it, the parent handler (or
  the owner's own later unlock) clears it, and the child handler resets its copy.
- `tracked_process_pid`: 0 (fresh process), `-1` (a fork child is adopting), or the pid of
  the process that last wrote the lock and table state. Identity is read through cached
  `getpid()` for the common path, and through `syscall(SYS_getpid)` (Darwin 20) when a
  pid must be certain. Source: `libsyscall/custom/__getpid.S` returns the
  `libsystem_kernel` `__current_pid` cache; the `libsyscall/custom/__fork.S` asm stub
  clears it in a fork child, but `libsystem_kernel`'s internal `posix_spawn` fork
  (`sys_posix_spawn` → `sys_fork`) does not, so a `posix_spawn` child before `exec` can
  still read its parent's pid from `getpid()`. `syscall(20)` reaches `sys_getpid`
  through Darling's BSD syscall table and has no cache (probed: `getpid()` and
  `syscall(20)` agree in the parent and in `fork()`, `vfork()` and raw `__fork()`
  children).
- Token `T` ownership: `tracked_lock_word == T` means the calling thread owns the lock
  (re-entrant acquire is a no-op); unlock is a CAS `T -> 0` by its owner only.

Transitions:

1. **Fresh process first use**: `tracked_process_pid == 0` → CAS `0 -> getpid()`, no
   inherited state to recover, then normal acquire.
2. **Normal acquire**: after the process identity check, if `tracked_lock_word == T` return;
   otherwise CAS `0 -> T`, else spin (`yield`, and `sched_yield()` after 1024 spins —
   Darling's `sched_yield` is a raw Linux syscall, no allocation or locks). **Waiting
   threads only read the lock word.** They never write the lock word, the fork record or
   the process id, and no elapsed-time condition is consulted anywhere; the only writer
   other than the owner is the single-threaded fork-child adoption in step 7.
3. **Normal release** (`tracked_unlock`, owner only): CAS `T -> 0`; if this thread's fork
   record is also `T`, clear it (self-healing for a hypothetical fork path that ran prepare
   and skipped its parent handler).
4. **Fork prepare** (`fork()`): `tracked_lock()` (blocks until any concurrent table update
   completes, so the snapshot below is consistent), then the owner stores
   `tracked_fork_record = T`. Only this thread writes its record.
5. **Fork parent**: the same owner thread clears its fork record and releases the lock via
   `tracked_unlock()`; waiting siblings then contend normally.
6. **Fork child handler** (runs only where prepare ran, i.e. Libc `fork()`): the child is
   single-threaded and the parent's threads do not exist here. It resets
   `tracked_fork_record = 0`, `tracked_lock_word = 0`, and `tracked_process_pid` to the
   kernel pid (`syscall(20)`). The snapshot is consistent because prepare held the lock.
7. **Fork child adoption without handlers** (`vfork`, `posix_spawn`, raw `__fork`):
   - In the `vfork`/raw-`__fork` children the libsyscall `__fork` asm stub has cleared
     `__current_pid`, so `getpid() != tracked_process_pid` identifies the child. In a
     `posix_spawn` child the cache is not cleared: if the lock word is held, the kernel
     pid is read with `syscall(20)` and differs from the recorded parent pid, which
     identifies the child; if the lock is free the fast CAS succeeds and the child's
     single pre-`exec` thread needs no adoption (no writer was active at the snapshot;
     `posix_spawn`'s child creates no threads before `exec`).
   - The identifying thread claims adoption with CAS `old_pid -> -1`, then:
   - takes the inherited lock word with its own token (`tracked_lock_word = T`), holding
     the lock;
   - clears the inherited `tracked_fork_record`;
   - if the inherited lock word was nonzero and the inherited fork record was zero, the
     snapshot may have caught another parent thread inside a table update, so it repairs
     the copied table under the lock (`tracked_sanitize`: drop torn/unaligned/empty
     entries, heapsort by `lo`, merge overlaps);
   - publishes `tracked_process_pid = <child pid>` with release ordering and returns
     holding the lock. Threads the child may have created before its first tracked call
     wait on the adopting state and then contend normally.
   The child is single-threaded at fork; taking over the inherited lock is therefore safe
   by construction. This is the only place a pid-based takeover occurs.
8. **Skipped parent handler (self-healing, no stealing)**: if a fork path ever ran prepare
   and skipped the parent handler, the forking thread would still own the lock (word `T`,
   record `T`); its next tracked call's acquire sees `word == T` and continues, and its
   unlock releases both the lock and the record. Waiters block until that owner release;
   they cannot steal. Source and the probe show no such path exists in Darling's
   `fork()`/`vfork()`/`posix_spawn`/`__fork`.

Fast path: cached `getpid()`, one atomic load of `tracked_process_pid`, and one CAS on the
lock word; when the pid matches and the lock is free, no syscall is added. A raw
`syscall(20)` is issued only if the cached pid differs from the recorded one or the lock
word is already held (to rule out a stale-cache `posix_spawn` child inheriting a held
lock); `sched_yield` appears only after 1024 failed spins.

## 3. Verification

### 3.1 Environment and commands

Container `f424` (`ctrs`, `ubuntu:26.04`, arm64), runtime artifact
`darling-runtime-arm64-a09399c003c276e4cef3319720072fe39f7d7622` from build run
`52761372920` extracted at `/opt/fix` (the F4-19 fixed runtime; `darling-macho.tar.xz`
sha256 `eaa2e0f715778bb3bbe5c32a1626a5121b5cb5f55b36d91c0a44bd1a066de04a`,
`darling-host-arm64.tar.xz` sha256
`132e4cde4696c94284ed9601fad82bca2a8a5a047f30b4a41f699f122369658d`), loader
`runtime/loader/loader.py --mode nonroot`, user `ubuntu` (uid 1000). All guest probes run
through the loader with the reworked compat dylib staged as `.compat` unless noted:

```sh
python3 /tmp/f4-01/rt/loader/loader.py --runtime-root /opt/fix --case-dir $case \
  --timeout 180 --mode nonroot --compat-lib /tmp/f4-01/compat/bin/libdarwin27compat.dylib \
  --env XSH_CODEGEN=llvm --env XSH_DEV_LINKER=system --env SSL_CERT_FILE=/etc/ssl/cert.pem \
  -- ./bin/<probe> [args]
```

The atfork probe used a probe dylib as `--compat-lib` so it was loaded through
`DYLD_INSERT_LIBRARIES` exactly like the compat dylib; the stress and reproducer runs used
the shipped and instrumented compat dylibs.

### 3.2 Atfork probe

`probe_atfork.c` plus the injected `probe_atfork_dylib.c` (staged as the loader's compat
library so it is loaded by `DYLD_INSERT_LIBRARIES`): the `fork()` path logs prepare,
parent and child from both the executable and the injected dylib; `vfork()`, raw
`__fork()` and `posix_spawn` (with and without file actions) log none of the user
handlers (only the spawned child's fresh `init`). Full log in §1.

### 3.3 Table lock stress

`rawpid_probe` first checks that `getpid()` and `syscall(20)` agree in the parent and in
`fork()`, `vfork()` and raw `__fork()` children on the `a09399c0` runtime (the
`posix_spawn` child's pre-`exec` stale-cache case is exercised by the stress below):

```
parent-after-getpid pid=366 syscall20=366
fork-child pid=399 syscall20=399
vfork-child pid=403 syscall20=403
rawfork-child pid=404 syscall20=404
rawpid-probe-done
```

`lock_stress.c`: 4 writer threads do `mmap`/`mprotect`/`munmap` on tracked 16 KiB ranges
around a 1024-entry tracked table, plus a monitor thread that repeatedly verifies 16 KiB
page semantics on a canary mapping and (instrumented build only) samples the table
invariant and lock depth; a fork thread rotates plain `fork()`, `vfork()`, raw `__fork()`
and `posix_spawn` with file actions, and every forked child checks inherited and fresh
mapping semantics. Two compat builds are run:

- shipped `runtime/compat/bin/libdarwin27compat.dylib` (10 s):

```
RESULT instrumented=0 ops=1858 forks(plain=31 vfork=31 raw=31 spawn=31) child_checks=124 \
  child_soft_canary=0 child_hard_fail=0 parent_canary_fail=0 max_depth=0 depth_now=0 \
  bad_post=0 inv_transient=0 inv_bad=0 monitor_rounds=409512
STRESS-OK
```

- an instrumented copy of the same `pagesize.c` (scratch build `707e7339…`, adds only
  counters: lock depth/max depth, post-update table invariant check, concurrent invariant
  scan with a generation counter; the shipped dylib has no probe symbols), 10 s:

```
RESULT instrumented=1 ops=1972 forks(plain=60 vfork=60 raw=59 spawn=59) child_checks=238 \
  child_soft_canary=0 child_hard_fail=0 parent_canary_fail=0 max_depth=1 depth_now=0 \
  bad_post=0 inv_transient=220 inv_bad=0 monitor_rounds=145943
STRESS-OK
```

`max_depth=1` over 1972 writer-op batches (~126k `mmap`/`mprotect`/`munmap` iterations) and
238 fork-child checks: no two threads ever held the table lock at once, every update left
the table invariant intact (`bad_post=0`), and the monitor never observed a broken table
with the lock free (`inv_bad=0`; 220 transient mid-update observations all occurred while
the lock word was held). The 238 fork children (plain `fork()`, `vfork()`, raw `__fork()`,
`posix_spawn` with file actions) all passed inherited and fresh 16 KiB mapping checks,
including snapshots taken while a writer held the table lock.

### 3.4 Deterministic F4-19 reproducers

On `a09399c0` + the reworked compat dylib:

- `spawn_cloexec_chdir`: `control: spawn rc=0 exit=0 out=child cwd=/ fd8=open,fd9=closed,cloexec9=-1`,
  `stale-minus-one: spawn rc=0 exit=0 out=child cwd=/ fd8=open,fd9=closed,cloexec9=-1`,
  both `PASS`, `failures=0`.
- `fd_isolation`: `90 PASS / 0 FAIL`, `failures=0`, loader rc 0.

### 3.5 XSH libtest stress

The frozen XSH `verification`-profile `lib:xsh` test binary was built from the frozen source
archive (`campaign/cases/fixtures/buildxsh/xsh-src.tar.gz`, pin `df05e890`) on the macOS
oracle host (Rust `nightly-2026-11-09`, target `aarch64-apple-darwin`, Clang linker) and
run in the container through the guest shim (`f401_shim`) at
`/Volumes/SystemRoot/tmp/f4-01/xsh-src` imported at `/private/tmp/f4-01/xsh-src` on both
sides:

```sh
# 6 workers in parallel, 8 sequential loader runs each:
./bin/f401_shim /Volumes/SystemRoot$case/bin/xsh --test-threads 4 \
  runtime::eval::indexed::full::verify_effects::tests:: \
  runtime::eval::lower::generic_bodies_tests::
```

The selection is 383 libtest tests: the 112 `verify_effects` tests named by F4-19 plus the
271 `generic_bodies_tests` (they execute `run`/`spawn` programs such as `/bin/echo` and
`/bin/sh`, so each run drives hundreds of `posix_spawn` forks while the other three libtest
threads allocate/map). The host-built test binary sha256 is
`5b29be00a8b19c35de1dad9b84c845717af97d3b19c1dd2ab36ae2fdc84eb3ae`.

Result: 6 workers × 8 runs = **48/48 runs rc 0**, each `383 passed; 0 failed; 0 ignored`
(18,384 test executions), 0 tests reported `has been running for over 60 seconds`, 0 loader
timeouts. Wall time per run 86 s for the first run of each worker (prefix create plus six
concurrent darlingserver boots) and 9-25 s afterwards; the libtest binary itself finished in
2.69-16.63 s per run.

## 4. Next gate inputs

- Compat dylib: `runtime/compat/bin/libdarwin27compat.dylib` sha256
  `e38c15a21021712e7c6992349d6097168486e278a41cfe817add19e277c04d51` (only
  `runtime/compat/src/pagesize.c` changed from main `22a79da` / `522cffab…`).
- No runtime fork change and no new runtime artifact are needed: the protocol is in the
  campaign-shipped compat dylib; the runtime artifact stays
  `darling-runtime-arm64-a09399c003c276e4cef3319720072fe39f7d7622` from build run
  `52761372920`.
- After merging this compat change to `main`, dispatch the both-runner gate:
  `gh workflow run f4-qualify.yml -R laputa-systems/action-macos-27-emulated --ref main -f
  fork_runtime_run_id=52761372920 -f
  fork_runtime_sha=a09399c003c276e4cef3319720072fe39f7d7622` (key shards
  `rust-integration`, `rust-crates-xsh`, `scripts-stdlib`); optionally re-run
  `f4-repro.yml -f repro=spawn_cloexec_chdir,fd_isolation` on the same artifact for the
  deterministic pair.
- A promotion to a 5th runtime-dev still needs a clean full build on the approved fork
  heads and the gate.
