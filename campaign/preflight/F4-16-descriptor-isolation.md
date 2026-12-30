# F4-16 descriptor isolation (lane F4-16)

Owner steering (2026-12-29, via Chief of Staff): fix internal descriptor isolation properly.
Darling exposes its own RPC sockets, lifetime watches and vchroot descriptors through guest
`/dev/fd`; merely hiding them from directory enumeration is insufficient — guest descriptor
allocation, lookup, duplication and inheritance must consistently distinguish internal runtime
descriptors from application-owned descriptors.

Related: `F4-14-flaky-class.md` §2.3 (oxish-client
`descriptors::connections_that_fail_or_close_release_their_descriptors`, 10/15 & 7/15 `left: 11
right: 10`) and §2.4 (xsh `macos_logged_process_group_spawn_closes_unlisted_descriptors`,
`macos_process_group_spawn_closes_unlisted_descriptors`,
`macos_with_tty_spawn_closes_unlisted_descriptors`); `darling-fork-plan.md`.

## 1. Root cause

Darling shares the process's Linux descriptor table between the application and its runtime:
darlingserver's per-thread RPC socket, the `.darlingserver.alive` lifetime watch, the vchroot
prefix descriptors and the mount table are ordinary host descriptors of the guest process, and
the guest sees that table as-is:

| internal descriptor | opened by | baseline number |
|---|---|---|
| vchroot prefix descriptors (3) | `vchroot_userspace.c` `vch_prefix_fd_get` | 1000–1001–1002 (`VCH_HIGH_FD 1000`) |
| process lifetime watch (`.darlingserver.alive` pipe) | mldr | 16382 (`SOCKET_BITMAP_MAX_LIMIT` counting down) |
| per-thread darlingserver RPC socket | mldr `__mldr_create_rpc_socket` / `socket_bitmap` | 16383 downward |
| mount table descriptor, libkqueue backing descriptors (eventfds, timerfds, signalfds, inotify, epoll, kqchan sockets) | libsystem_kernel / libkqueue | lowest free (1000+) |

They are real host descriptors in the guest's table, so `/dev/fd` and `/proc/self/fd` (the host
`/proc/self/fd`) list them, and the guest can address them by number: `fcntl(F_GETFD)`, `dup`,
`fstat`, `close`, `stat("/dev/fd/N")` and `spawn` file actions all succeed on them (probe
evidence in §5: baseline run 52542442805 lists `0,1,2,1000,1001,1002,16382,16383`; guesses
1000, 1001, 1002, 16382 and 16383 are live; `F_DUPFD(min>=10240)` hands out internal numbers;
`/dev/null`-style checks). That is the rotating-flake mechanism of F4-14 §2.3/§2.4: a Thread's
RPC socket appears and disappears from `/dev/fd` between two counts (oxish-client `left: 11
right: 10`), and a test's "lowest free" socket lands on or next to an internal descriptor in a
densely populated table (xsh `spawn_closes_unlisted_descriptors` exits 7).

Darwin's contract is the opposite: a program owns the numbers `0 .. OPEN_MAX-1` (OPEN_MAX =
10240, `getdtablesize()`), its descriptors are dense from 0, its soft `RLIMIT_NOFILE` (and
`F_DUPFD`/`F_DUPFD_CLOEXEC` invalid above it, `dup2` EBADF above it) governs only its own
descriptors, and kernel-internal state (including kqueue internal descriptors) never appears
in `/dev/fd` or is reachable/closeable/duplicable by number. Oracle on macOS 27
(`.work/tmp/f4-16/oracle/oracle2.c`, and the probe run natively): soft limit 10240;
`F_DUPFD(10239)=10239`, `F_DUPFD(10240)=-1 EINVAL`; `dup2(sock,10240)=-1 EBADF`,
`dup2(sock,10239)=10239`; after lowering RLIMIT_NOFILE, `dup` returns `EMFILE`, existing
descriptors stay usable, `dup2(sock,5)` EBADF.

## 2. Design — split the descriptor namespace at OPEN_MAX

The fix splits the single host descriptor table into two disjoint number ranges and enforces the
split at the syscall boundary, not by filtering one listing:

- **Program range**: `0 .. DARLING_INTERNAL_FD_BASE-1` = `0 .. 10239` (`DARWIN_OPEN_MAX` =
  `DARLING_OPEN_MAX` = 10240). Everything a program allocates, duplicates or inherits lives here.
- **Internal range**: `10240 .. 16383` (`DARLING_INTERNAL_FD_BASE` .. the Linux soft limit mldr
  raises, 16384). Everything Darling opens for itself lives here.

`elfcalls.h` (mldr and libsystem_kernel share it through the SDK) defines `DARLING_OPEN_MAX` and
`DARLING_INTERNAL_FD_BASE`; `internal_fd.h` static-asserts it equals `DARWIN_OPEN_MAX`
(`getrlimit.h`).

### 2.1 Fork `darling-xnu` — `libsystem_kernel`

`darling/src/libsystem_kernel/emulation/include/common/internal_fd.h` +
`src/common/internal_fd.c` hold the single set of helpers; every fd-taking or fd-producing
syscall entry goes through them (84 files, no per-syscall ad-hoc filters):

- `darling_fd_lookup(fd)`: a descriptor argument received from the program. Returns `fd` when
  `(unsigned) fd < 10240`, else `-EBADF`. Called at the entry of every fd-taking syscall
  (`close`, `read`, `write`, `readv`/`writev`, `pread`/`pwrite`, `lseek`, `dup`, `dup2`,
  `fcntl`, `fstat`/`fstat64`/`fstatfs`, `ftruncate`, `fsync`/`fdatasync`, `flock`, `fchdir`,
  `fchmod`, `fchown`, `fchflags`, `futimes`, `fgetxattr`/`fsetxattr`/`flistxattr`/`fremovexattr`,
  `ioctl`, `mmap`, `mprotect` via dfd, `poll`/`pselect` fds, `socket`/`bind`/`connect`/`listen`/
  `accept`/`getpeername`/`getsockname`/`getsockopt`/`setsockopt`/`shutdown`/`recvfrom`/`sendto`/
  `sendmsg`/`recvmsg`/`msg_x`/`sendfile`, `kevent`/`kevent64`/`kevent_qos`/`kevent_id`/`kqueue`,
  `proc_pidfdinfo`/`proc_pidfdpath`/`proc_pidlistfds`/`proc_rlimit_control`, `fsgetpath`,
  `getdirentries`/`getdirentries64`, `getattrlist`/`getattrlistbulk`/`getattrlistat`, `aio_*`,
  `audit`, `shm_open`/`shm_unlink`, `fileport_makefd`, `openat_dprotected_np` auth fd).
  `sys_pselect_common` rejects `nfds < 0` or `nfds > 1024` with `EINVAL` (Darwin `FD_SETSIZE`;
  verified natively on macOS 27 and expected by the fork's `tests/select-unix2003.c`), so a
  descriptor set cannot name an internal number; `poll` entries naming an internal number are
  taken out of the kernel's list and reported `POLLNVAL` (`poll` counts them as ready and leaves
  negative entries — the caller's ignored slots, `fd = -1` — untouched, revents 0 and not
  counted, as verified on the macOS 27 oracle; an initial `(unsigned int)` test also matched
  negatives and was fixed in xnu `955646e0`).
  Path-based syscalls (`stat`/`open`/`openat`/`unlinkat`/`renameat`/...) pass their `dfd` through
  the new check in `vchroot_expand_ex` (`dfd != AT_FDCWD && (dfd < 0 || dfd >= 10240)` → EBADF)
  and `vchroot_fdpath` (`args->fd` internal → EBADF).
- **Created descriptors**: `nofile_limit_exceeded(fd)` returns true for internal-range numbers
  too, and `nofile_limit_check_new(fd)` closes an internal-range result and returns `-EMFILE`
  (open/openat, pipe, socket, socketpair, accept, dup, F_DUPFD/F_DUPFD_CLOEXEC, fileport_makefd,
  kqueue, shm_open, route/bpf/kernel-control/internal sockets). A program therefore never
  receives an internal number from allocation or duplication; at its limit it gets Darwin's
  `EMFILE`/`EINVAL`/`EBADF`.
- **libkqueue's hires kevent wait** (`linux_kevent_wait_hires`, sub-millisecond timeout):
  libkqueue waits on its epoll descriptor with `pselect(epfd + 1, &fds)` built from a Darwin
  `fd_set` (1024 bits), which cannot hold an internal number — `FD_SET(10240)` writes past the
  set and `pselect` rejects `nfds > 1024`. The fork adds a `ppoll` ext symbol in
  `libsystem_kernel` (`ext/ppoll.c`: Linux `ppoll` on a `pollfd` array, internal service
  descriptors allowed, other internal numbers `POLLNVAL`), and the `darling` superproject
  compiles libkqueue with `HAVE_DECL_PPOLL=1` plus a force-included declaration
  (`src/libkqueue_ppoll.h`, `src/CMakeLists.txt`), so the hires wait polls the epoll descriptor
  with a nanosecond timeout instead of an `fd_set`. (`poll()` itself keeps rejecting every
  internal number for programs; `DARLING_SELECT_FD_SETSIZE` = 1024 is Darwin's `FD_SETSIZE`.)
- **kevent idents**: libkqueue duplicates a watched descriptor (the ident of an `EVFILT_READ`/
  `EVFILT_WRITE`/`EVFILT_VNODE` knote) through `_dup_4libkqueue()` with a raw host `dup`; that
  shim refuses an internal-range ident with `EBADF`, so a program cannot register a knote on a
  guessed internal descriptor. The kqueue argument itself goes through
  `darling_fd_service_lookup()` (the program's kqueue or libkqueue's own internal one only).
- **`fcntl`** on an internal number is `EBADF` except the two calls libkqueue (Darwin code inside
  the process) makes on its own backing descriptors: `F_SETFD FD_CLOEXEC` and `F_SETFL
  O_NONBLOCK`, honoured only for registered service descriptors.
- **Service descriptors** (`darling_service_fd_register/forget/is_service`,
  `darling_fd_service_lookup`): libkqueue creates eventfds, timerfds, signalfds, inotify and
  epoll descriptors and kqchan sockets through the `ext/*` shims and the `for-libkqueue.c` RPC
  helpers; each is moved into the internal range with `darling_internal_fd()` (non-inline now:
  `F_DUPFD_CLOEXEC 10240` + close low, carrying the service bit to the new number) and registered
  as a service descriptor. `read`/`write`/`recv`/`send` and the two `fcntl` calls above accept a
  registered service descriptor as-is; nothing else about it is visible or reachable by number.
  The bit is cleared by `close_internal()` and `close()`.
- **Enumeration**: `darling_fd_entry_hidden(dirfd, name)` hides numeric entries >= 10240 only
  when `darling_fd_dir_lists_descriptors(dirfd)` says `dirfd` is an fd listing directory
  (resolved via `readlink /proc/self/fd/<dirfd>`: `/proc/<id>/fd`, `.../task/<id>/fd`, `/dev/fd`).
  Applied in `getdirentries`/`getdirentries64` (a batch containing only hidden entries is not
  the end of the directory), `getattrlistbulk` and `getattrlist_generic`; `proc_pidlistfds` skips
  internal pids/fds; `proc_pidfdinfo`/`proc_pidfdpath` return EBADF for an internal number.
- **Path lookups of internal numbers**: `vch_hides_internal_fd()` in `vchroot_userspace.c`
  rejects after resolution any `/dev/fd/<n>`, `/proc/<id>/fd/<n>` or `/proc/<id>/fdinfo/<n>` with
  `n >= 10240` with `ENOENT`, on both the fast path and the component walk, before the procfs
  magic link is followed — so `stat`/`open`/`readlink`/`fstatat` of a guessed internal number
  fail as on Darwin (ENOENT), while enumerating `/dev/fd` still works.
- **Inheritance / spawn**: mldr opens the RPC socket, lifetime watch and prefix descriptors with
  close-on-exec (already the case; `socket_bitmap` now starts at 10240); `darling_internal_fd`
  uses `F_DUPFD_CLOEXEC`; `posix_spawn` skips internal numbers in its `CLOEXEC_DEFAULT` sweep, rejects
  `PSFA_CLOSE` of an internal number with EBADF, and `PSFA_DUP2`/`PSFA_INHERIT` go through
  `sys_dup2`/`sys_fcntl` (EBADF for internal numbers). `cmsg.c` rejects `SCM_RIGHTS` carrying an
  internal-range number (EBADF) so a program cannot send one to another process.
  `execve` keeps the lifetime pipe and passes `__mldr_nofile` as before.
- **mldr / `darling` superproject**: `socket_bitmap` stops at `OPEN_MAX` (10240) and never falls
  back to a low number when its range is full (`socket_bitmap.h`/`.c`); the lifetime watch
  fails (no low-number fallback); `__mldr_hide_fd` closes instead of leaving a descriptor low;
  the vchroot prefix moves from `VCH_HIGH_FD 1000` to `DARLING_INTERNAL_FD_BASE` (10240).
  `tests/mldr/socket_bitmap.c` extends the host test (base at OPEN_MAX, no low fallback).

`/dev/fd` remains the host `/proc/self/fd`; the guest sees the program range only, dense from 0.
Internal descriptors at 10240+ still exist in the host table but are not the program's: lookup,
duplication, closing, inheritance, enumeration and path access all refuse them.

### 2.2 Limits of the mechanism / explicit non-goals

- `darling`'s own descriptors above 10240 occupy real host fd numbers; a program that genuinely
  holds 10240 descriptors and then allocates more gets `EMFILE` (Linux allocates at 10240+ and
  `nofile_limit_check_new` closes it) — matching Darwin, where the soft limit is 10240.
- A program can still call `setrlimit(RLIMIT_NOFILE)` up to `OPEN_MAX` (10240) — Darwin caps the
  soft limit at `OPEN_MAX` for normal processes; the internal range starts at that cap.
- `select`'s never-connected-TCP watch (`select_watches` in `select.c`) keeps a transient
  eventfd at a low number while such a `select` is blocked; it is closed when the `select`
  returns. Moving it into the internal range needs the watch code's fd_set buffers widened past
  1024 bits; recorded as a follow-up.
- Received `SCM_RIGHTS` descriptors are still allocated by the kernel at the lowest free host
  number; if the host ever allocated one in 10240..16383 (only possible when the program holds
  all 10240 numbers), the program would receive a number `darling_fd_lookup` refuses. Recorded
  as a follow-up (the receive path would have to truncate the message like Darwin).

## 3. Fork branches

Final pair, based on the combined candidate (`fix/f4-18-combined-v3` 6bbcd644: F4-17
RLIMIT_DATA rework with the maps hex-parse fix, F4-15 dyld pin 426d5164):

- `laputa-systems/darling-xnu` branch `fix/f4-16-fd-isolation-v3`:
  `4be89a63a2925e8f6d796edbe89f0352e28c6608` — based on `2d072333` (86 files, +1016/-143).
- `laputa-systems/darling` branch `fix/f4-16-fd-isolation-v3`:
  `5714532e039de1593dd2e448ab59e0ef8472dcb5` — based on `6bbcd644`; pins `src/external/xnu`
  to `4be89a63a292`; mldr changes + host test (`tests/mldr/socket_bitmap.c`, host run
  `socket_bitmap: OK`); `src/CMakeLists.txt` + `src/libkqueue_ppoll.h` for libkqueue's `ppoll`
  (below).
- Superseded copies (kept): `fix/f4-16-fd-isolation-v2` xnu `0ede4a12` / darling `a6c2130d` on
  039e0176 / 9ca854f33c; and the original `fix/f4-16-fd-isolation` xnu `64bdbe7c` / darling
  `b03fdc3ff` on `4c4b4cf2` / `ccab82973`.
- Not merged to master — the coordinator/captain merges and pins.

### 3.1 Incremental builds must rebuild everything that compiles the emulation

`libsystem_kernel`'s emulation sources/headers are compiled into three places besides
`libsystem_kernel.dylib` itself:

- the SDK's `darling/emulation/...` headers are symlinks into
  `src/external/xnu/darling/src/libsystem_kernel/emulation/include/`, and Darling's libkqueue
  includes them (`src/darling/kq_fd.h` -> `common/internal_fd.h`, `darling_internal_fd()`);
  libkqueue is linked into `system_kernel` through `$<TARGET_OBJECTS:kqueue>`;
- dyld (`system_loader`, `src/external/dyld`) **statically links** `system_kernel_static64`,
  built from the `emulation_dyld` objects of the same sources (and `libkqueue` is in
  `libsystem_kernel.dylib` only; dyld gets `emulation_dyld` + `libsyscall`), so dyld carries
  its own copy of the fd translation, vchroot, mount table, select and mmap code.

The incremental fork-runtime workflow overlays only the installed files of the targets it
rebuilds (it also configures a fresh build directory, so the build follows the fork's current
CMake: a newly added source or a `target_compile_definitions` change in the superproject is
picked up before the build). A build that rebuilds `libsystem_kernel` but neither libkqueue nor
dyld keeps the old copies:

- stale libkqueue objects kept the previously inlined `darling_internal_fd()` with base 1000
  (v1 artifact 52544176315: visible fd 1000, guest hangs in threading/spawn);
- stale dyld kept the baseline vchroot (`VCH_HIGH_FD 1000`), mount table, internal-fd and
  select code (v3 artifact 52562765537: `startup-fd 1000 -> <prefix>`, the vchroot prefix
  descriptor opened by dyld's static copy, plus guest exit hangs; diagnostic run 52566991709).

Fix: rebuild `src/external/libkqueue/all` and `src/external/dyld/all` with libsystem_kernel:
`build_targets='src/startup/mldr/all src/external/xnu/darling/src/libsystem_kernel/all
src/external/libkqueue/all src/external/dyld/all'`. `tools/runtime/incremental_targets.py` now
adds both automatically for changes under
`src/external/xnu/darling/src/libsystem_kernel/` (and ignores `tests/` paths, which are not
part of the installed runtime).

## 4. Tests

- `qualification/repro/fd_isolation.c` (new, workflow `f4-repro.yml`, both runners): counts
  `/dev/fd` and `/proc/self/fd` at startup and requires a dense listing from 0 with no internal
  number; guesses internal numbers (1000–1002, 1023, 1024, 4096, 9999, 10239, 10240, 10241,
  10242, 12288, 16382–16384, 20000, 32767) and checks `fcntl(F_GETFD)`, `dup`, `fstat`,
  `stat("/dev/fd/n")`, `open("/dev/fd/n")`, `readlink("/dev/fd/n")`, `stat("/proc/self/fd/n")`
  and (in a forked child) `close`; `poll` of ignored entries (`fd = -1`: count 0, revents 0)
  and of guessed internal numbers (`POLLNVAL`, count 1); `F_DUPFD`/`F_DUPFD_CLOEXEC` with low
  minima and at/above OPEN_MAX (EINVAL); `F_DUPFD` fill to 128 dense; `POSIX_SPAWN_CLOEXEC_DEFAULT` child lists only
  program descriptors, `/bin/sh` does not see `/dev/fd/<raw>` in the xsh high-raw pattern, and
  internal-range spawn file actions fail EBADF; a close loop over 3..`getdtablesize()` leaves a
  pthread and a spawn working; a pthread round does not change the `/dev/fd` count.
- Existing xsh probes (workflow `f4-flake-probe.yml`): `lib_descriptors` (oxish-client
  `descriptors::connections_that_fail_or_close_release_their_descriptors`) and `lib_unlisted`
  (xsh `spawn_closes_unlisted_descriptors`), repeat 30 both runners, on the new fork runtime.
- Frozen qualification cases (`f4-qualify.yml`, both runners, captain dispatch): `xsh.suite.crate.xsht.v1`,
  `xsh.suite.crate.oxish-client.v1`, `xsh.suite.crate.xsh.v1`, `xsh.suite.scripts.stdlib.v1`.

## 5. Evidence

Baseline (pinned runtime, pre-fix): run
[52542442805](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/52542442805)
(`f4-repro.yml -f repro=fd_isolation -f timeout=120` on `feat/f4-16-fd-isolation`, both runners):
26 failures — startup `/dev/fd` = `0,1,2,1000,1001,1002,16382,16383`; `/proc/self/fd` the same;
guesses 1000, 1001, 1002, 16382, 16383 live (`F_GETFD=1`, `dup=3`, `fstat=0`, `/dev/fd/n` opens
and readlinks); close-guess 1000/1001/16382/16383 not EBADF; `F_DUPFD(min>=10240)=min` instead
of EINVAL; spawned child `/dev/fd` lists the internal descriptors; after allocation `/dev/fd`
not dense. Earlier probe evidence: `lib_descriptors` 10/15 (24.04) and 6/15 (26.04) fail;
`fd_helper_probe` child `/dev/fd` = `0,1,2,1000,1001,1002,16382,16383` (F4-14 §2.3/§2.4, run
52519342465).

Fork build (incremental over `ccab82973`, run 52532457213): run
[52544176315](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/52544176315)
(`build_targets=src/startup/mldr/all src/external/xnu/darling/src/libsystem_kernel/all`) → success,
artifact `darling-runtime-arm64-b03fdc3ff1e270161b8ef30810fe7308d12dbfd7` (darling
`b03fdc3ff`, xnu `64bdbe7c`). First post-fix probe (run
[52545533994](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/52545533994),
both runners): 69/60 PASS, 5 FAIL per arch, all one fd: startup `/dev/fd=0,1,2,1000`.
Fixed as measured: `/dev/fd` and `/proc/self/fd` hide 1001,1002,16382,16383; guesses 1001,1002,
16382,16383 and all numbers >= 10240 fail `fcntl`/`dup`/`fstat`/`/dev/fd`/`/proc` lookups;
close-guess EBADF for 1001,1002,16382,16383,10240+; `F_DUPFD`/`F_DUPFD_CLOEXEC` at or above 10240
return EINVAL; `F_DUPFD` fill dense in the program range; spawn file actions with 10240 return
EBADF; the xsh high-raw pattern passes; close-loop passes; `/dev/fd` count stays steady across
threads. The remaining fd 1000 and the guest exit hang are the stale-libkqueue incremental
artifact defect of §3.1. Diagnostic run on 26.04 (52545540414, artifact b03fdc3ff):
`lib_descriptors` 30/30 pass; `lib_unlisted` 30/30 time out at `running 3 tests` (same
stale-libkqueue hang).

Fork build of the final v3 pair (incremental over the combined candidate 6bbcd644, run
52556349166): run
[52562765537](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/52562765537)
(fork `5714532e039d`, xnu `4be89a63a292`) with `build_targets='src/startup/mldr/all
src/external/xnu/darling/src/libsystem_kernel/all src/external/libkqueue/all'` → success, but the
probe (run 52565722550, both runners) still showed `fd 1000` at startup and the exit hang, and
the diagnostic probe (run 52566991709, printing each startup descriptor's target) showed
`startup-fd 1000 -> /tmp/f4-repro/.home/.darling` — the vchroot prefix descriptor of **dyld's**
copy of the emulation. Root cause (§3.1): dyld (`system_loader`) statically links
`system_kernel_static64`, built from the `emulation_dyld` objects of libsystem_kernel; the
incremental overlay did not rebuild dyld, so the process's dyld kept the baseline (base-1000)
vchroot/mount-table/internal-fd code. `tools/runtime/incremental_targets.py` now maps
libsystem_kernel changes to `src/external/dyld/all` as well.

Fork build with `src/external/dyld/all` added: run
[52567661753](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/52567661753)
(fork `5714532e039d`, xnu `4be89a63a292`, baseline 52556349166/6bbcd644, targets
`src/startup/mldr/all src/external/xnu/darling/src/libsystem_kernel/all src/external/libkqueue/all
src/external/dyld/all`) → success, artifact `darling-runtime-arm64-5714532e039d…`. Probe on
that artifact (run
[52570341976](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/52570341976),
both runners, timeout 120): **descriptor namespace clean** — `listing startup /dev/fd=0,1,2`
(and `/proc/self/fd=0,1,2`), dense, no internal descriptor; every guess (1000–1002, 1023, 1024,
4096, 9999, 10239, 10240–10242, 12288, 16382–16384, 20000, 32767) fails `fcntl(F_GETFD)`/`dup`/
`fstat`/`stat`/`open`/`readlink`/`/proc/self/fd` and `close` EBADF; `F_DUPFD`/`F_DUPFD_CLOEXEC`
at or above 10240 EINVAL, low minima in the program range, 128-fill dense; `/dev/fd` dense after
allocation probes; the spawned child's `/dev/fd` is `0,1,2` dense; spawn rounds 0/1 pass
(24.04 round 0). The probe then times out inside the remaining spawn round(s) (24.04 round 1,
26.04 round 2) — the candidate's FIFO poll regression (`7cfcd718` `poll_fifo_fixup`, the
oxish-client hostile-test failure found in matrix 52562302086; not introduced by this lane's
change and present on the same base without it). After-fix repeat xsh flake probes (run
52570356119: `lib_descriptors`, `lib_unlisted` ×30 both runners) and the both-runner frozen gate
(captain dispatch, `fork_runtime_run_id=52567661753`): **held** until F4-15's narrowed
`poll_fifo_fixup` lands on top of xnu `4be89a63a292`; this lane's darling pin branch
(`fix/f4-16-fd-isolation-v3`) will be re-pinned to that xnu commit and the probe + flake probes
+ gate rerun on its artifact. PENDING_AFTER.

## 6. Status

In progress (lane F4-16).

## 7. Regression investigation: rebuilt dyld and the non-root bootstrap lookups

The v4 candidate `a0ed861620b03be7c9f48ad67cca342182def33b` (xnu
`955646e081a404ec276899991bc3b6ce3efb7dbd` = `4be89a63a292` + F4-15's narrowed FIFO
`poll_fifo_fixup` `977c034bec9b` + the poll negative-slot fix; build run
[52580872159](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/52580872159),
baseline 52579037499/`a61117845bf5`) failed the both-runner acceptance gate 52584015590 broadly:
many suites timed out or hung on both arches (`xshi.v1`, `xsht.v1`, `scripts.spec`,
`scripts.stdlib`, `usr.library_bootstrap`, `rust-integration`), while suites that do not need
early daemons still passed (`oxish-client` 124/0, `xsh-fs`, `xsh-root`). The regression is not in
the descriptor-number logic: the fd probe on v4 shows the descriptor namespace clean (startup
`/dev/fd=0,1,2` dense, every guess/F_DUPFD/close/poll check passes); the fail is in the
**non-root launchd bootstrap path**, and it bites the spawned `/bin/sh` rounds.

### 7.1 Bisect: dyld/libdyld rebuild

Build 52562765537 (`5714532e`, targets `mldr`, `libsystem_kernel`, `libkqueue`) replaced 23
files in the baseline artifact (`mldr`, 20 xtrace-mig dylibs, `libsystem_kernel.dylib`,
`bin/mldr`); build 52567661753 (same fork SHA, targets plus `src/external/dyld/all`) replaced 25:
the same plus `usr/lib/dyld` and `usr/lib/system/libdyld.dylib`. `mldr` is byte-identical in every
artifact (`64e316d45d51…`). The fd probe passed every `/bin/sh` spawn round on the 52562765537
artifact (run 52565722550, both runners, 10/10) and timed out in every spawn round on the
52567661753 artifact (run 52570341976) and on v4 (run 52583756591). The dyld static emulation
copy (`system_kernel_static64`, built from the `emulation_dyld` objects of libsystem_kernel)
carries the fd-isolation code since `4be89a63a292`; rebuilding dyld with it is what flips the
runner outcome.

### 7.2 Local repro and dserver debug trace

In an arm64 Linux container with the v4 artifact and the probe compiled by host clang (run through
`runtime/loader/loader.py --mode nonroot`), v4 reproduces the runner failure: startup
`/dev/fd=0,1,2` dense, every namespace check passes, then every spawn round's `/bin/sh` stays
alive with fds 0,1,2 and never exits. The stuck child is in `recvmsg` on its darlingserver RPC
socket (fd 16383) with a pending `mach_msg_overwrite`: option `SEND|RCV|TRAILER_AUDIT`, send
188, rcv 108, `msgh_id` 404 (`vproc_mig_look_up2`), body `com.apple.system…` — bash's
`libsystem_notify` startup lookup of `com.apple.system.notification_center`.

With `DSERVER_LOG_LEVEL=debug` (a container-local copy of the loader) the darlingserver log shows
the chain (times in one run, ds-s3):

- .8336 eventmonitor (`7099`) sends its lookup to the notification_center service port (waitq
  `0xaaab02e18718`, in demand portset `0x40002`) — this dispatches the job. .8380 the job process
  (`7121`, notifyd) is created; the system launchd `7092` calls `job_ignore` → `machservice_ignore`
  → `mach_port_move_member(port, MACH_PORT_NULL)` at .8395 (unlink waitq from the demand set).
- .8949 notifyd checks in on the system launchd's job-manager port; the reply hands it the
  service port's receive right, with eventmonitor's lookup still queued on it. notifyd receives
  the check-in reply, calls `mach_sq_attach` (.8969) and `mach_port_construct` (.8971), starts a
  second thread (`7130`, .8966), and **dies at .8978 with EXC_BREAKPOINT** (dtape
  `exception_triage_thread(6, [1, 0])` → SIGTRAP on the new thread: a BRK instruction executed
  right after thread start). Ten such traps occur in the run (daemons `7100`, `7101`, `7111`,
  `7115`, `7121` and their respawns; the same count appears with the old-dyld artifact).
- Because notifyd died while holding the service port's receive right (or before answering), its
  queued request from eventmonitor — and every other daemon's/launchd's notify lookup — is
  destroyed or unanswered; the senders block in `mach_msg` waiting for a reply forever. The
  per-user launchd `7133` completes its own check-in at .9535 (the first lookup to `puc` from
  bash is queued on `puc`, which is exactly how the kernel hands queued lookups to the per-user
  launchd once it checks in) and then blocks at .9538 in its own first `mach_msg` sync call to
  the notification_center port (dest receiver still `7092`), i.e. on the dead notifyd. bash
  (`7129`) blocks in `vproc_mig_look_up2` to `puc`, and the spawn hangs.

### 7.3 Race, not an fd-number error

The trap is timing-sensitive: the same container hangs with the old-dyld artifact `5714532e`
(0/5 spawn rounds, same `exception_triage_thread(6, [1, 0])` crashes) although it passed 10/10 on
the runners; the rebuilt-dyld artifact hangs 1–2 of 5 spawn rounds per container run; and the
container is much slower than the runners. The daemon crash was not observed on the v3c runner
artifacts. Rebuilding dyld (it carries the static emulation copy) changes the process-start
timing enough that the runners lose this startup race every time. The descriptor-isolation code
itself is not implicated by any probe check; the launchd portset-unlink/prepost ordering was
examined too and is not the mechanism: messages queued on `puc` are meant to stay on the port
until check-in moves the receive right (and check-in succeeds).

### 7.4 What is needed

Root-cause and fix the daemon startup trap (a freshly created pthread in daemons such as notifyd
executes a BRK — abort/assert/stack-check class — within ~1 ms of start in the slow environment;
in the fork's libsystem_pthread/libdispatch/libsystem_kernel scheduled path), then rebuild dyld
with the fixed emulation and rerun the probe and both-runner gate. Keep the descriptor isolation
commits (`4be89a63a292` in xnu, `5714532e` in darling) separate from that fix so the promotion
can be reviewed per commit.

### 7.5 Root cause: libkqueue's kqueue map sized by the guest's RLIMIT_NOFILE

The trap is in libdispatch, not in libpthread: a diagnostic fork build (`darling-xnu` branch
`diag/f4-16-trap-pc`, `cd6f92d5fe94`, pin `8df163fa1dbe`; build 52614287060) printed the guest
trap `pc` from `sigexc_handler` for every SIGTRAP. All ten crashes in a run print the same
registers: `pc=0x122C0400B0B0 lr=0x122C0400B024 x0=0xFFFFFFFF`, which the process map
(`libdispatch.dylib` base `0x122C04000000`) resolves to `__dispatch_kq_create+0xac`, the
`brk #1` taken when `___darling_kqueue_internal()` returns -1:

```
b020: bl   0x2ff0c  ; ___darling_kqueue_internal
b024: cmn  w0, #0x1
b028: b.eq 0xb08c   ; -> brk #1 (x0 == -1)
```

`___darling_kqueue_internal()` is libkqueue's `kqueue_create(1)`:

- `linux_kqueue_init()` allocates the epoll descriptor and, for an internal kqueue, moves the
  exposed number into Darling's internal range (`kq_internal_fd(number)` >= 10240, see §2);
  `kqueue_create()` then calls `map_insert(kqmap, number)` with that number;
- `kqmap` is `map_new(get_fd_limit())` in `libkqueue_init()`, and `get_fd_limit()` was
  `getrlimit(RLIMIT_NOFILE).rlim_max` (capped at 65536). Before this lane, the guest saw the
  host's `rlim_max` (1048576 -> map of 65536 entries). `nofile_limit.c` now reports Darwin's
  contract — never above `OPEN_MAX` (10240) — so `get_fd_limit()` returns 10240 and
  `map_insert(kqmap, 10240)` fails (`idx >= m->len`), `kqueue_create` closes the kqueue and
  returns -1, and libdispatch aborts;
- every daemon that creates a libdispatch manager kqueue dies at startup; launchd retries
  them every 10 s (the ten-process crash bursts in `ds-s3.log`), and processes waiting on
  those daemons (notifyd lookups, bash's `vproc_mig_look_up2`, per-user launchd) block in
  `mach_msg` until the loader timeout. With the old dyld the crash still happened in the slow
  container (0/5 spawn rounds) but rarely enough on the runners; relinking dyld changed the
  startup timing so that the runners hit it every time.

This is an interaction of the fd isolation `RLIMIT_NOFILE` contract with libkqueue's internal
kqueue setup, not a descriptor-number bug in the probe's checks; it is a latent defect of the
v3 fork too (any guest that lowers its hard `RLIMIT_NOFILE` below the internal range triggers
it).

### 7.6 Fix

- `laputa-systems/darling-libkqueue` (new fork of `darlinghq/darling-libkqueue`), branch
  `fix/f4-16-kqmap-internal` = `55e313da5a84428897cd151fac605f22188c0b42`: `get_fd_limit()`
  returns 65536 under `#ifdef DARLING`, because Darling's internal descriptors — and the
  internal kqueue of libdispatch — live above the guest's `OPEN_MAX`.
- `laputa-systems/darling` branch `fix/f4-16-isolation-v5` = `2080dd0812643e190dbba7b8107687e87003b1ed`
  (on `a0ed861620b0`): pins `src/external/libkqueue` to `55e313da5a84` and points the
  `.gitmodules` `src/external/libkqueue` url at `https://github.com/laputa-systems/darling-libkqueue.git`.
- Campaign main PR #61 (merged `05dc56a64`): `fork-runtime-build.yml` keeps the
  `laputa-systems/darling-libkqueue.git` URL out of the darlinghq rewrite, fetches submodules
  through the XSH entry point `tools/runtime/fetch_submodules.xsh` (fleet-policy requires new
  CI logic in the XSH entry point), and `tools/runtime/incremental_targets.py` ignores
  `.gitmodules` and relinks `libsystem_kernel` when the libkqueue submodule changes (libkqueue
  objects are linked into `libsystem_kernel.dylib`).

### 7.7 Fix verification (build 52619928820, artifact `darling-runtime-arm64-2080dd0812643e19`)

- Incremental targets `src/external/libkqueue/all` + `src/external/xnu/darling/src/libsystem_kernel/all`
  (the new libkqueue submodule rule in `incremental_targets.py`); 21 files replaced vs the a0ed8616
  baseline, `libsystem_kernel.dylib` rebuilt with the 65536-entry `kqmap`. The workflow's
  `Fetch all submodules` step now runs through the XSH entry point
  (`tools/xsh-run ... tools/runtime/fetch_submodules.xsh`) and succeeded on the runner.
- Container (`ctrs`, arm64 Ubuntu 24.04, same environment as the v4 repro):
  - `runtime/loader/loader.py --mode nonroot -- ./bin/sh -c 'echo fix2-hi'`: exit 0, output
    `fix2-hi`, 10 s (was `loader: error=timeout` on v4). Five repeats: all `rc=0`, 7–9 s.
  - debug dserver log: `calling exception_triage_thread(6, ...)` count 0 (was 10 per boot);
    `calling exception_triage_thread` count 0.
  - `qualification/repro/fd_isolation` (host clang build of the current probe): **81 PASS, 0
    FAIL**, `failures=0`, `rc=0` — startup `/dev/fd=0,1,2` dense, all guessed internal numbers
    EBADF on F_GETFD/dup/fstat/stat/open/readlink/procstat/close, `F_DUPFD`/`F_DUPFD_CLOEXEC`
    limits, `/dev/fd` dense after probes, 5/5 spawn rounds pass, spawn file-actions, high-raw
    `/dev/fd/1000` absent, threads `/dev/fd` count stable, close-loop thread+spawn work.
- Branch `fix/f4-16-isolation-v5` (`2080dd081264`) is the F4-16 candidate on top of `a0ed8616`;
  after the promotion of `1d11e306` it is to be rebased on the promoted fork master and sent to
  the both-runner frozen gate (captain dispatch). The kqmap fix (`55e313da5a84` in
  `laputa-systems/darling-libkqueue`, pinned by `2080dd081264`) is separate from the fd-isolation
  commits (`4be89a63a292` xnu / `3967e5c` darling) so it can be cherry-picked.

### 7.8 Rebased candidate `fix/f4-16-fd-isolation-v6` and build 52623885422

After `1d11e30663db` became the promotion candidate, the F4-16 set was rebased on it:
`laputa-systems/darling` branch `fix/f4-16-fd-isolation-v6` =
`676924676345216710477cc7ad9b64ac900a9356`, commits (parent `1d11e30663db`):
`9a5bbb156` keep mldr's descriptors above the program's OPEN_MAX, `fcea0dee5` pin the narrowed
FIFO poll readiness fix, `0e09a75e7` pin the pollfd negative-entry fix, `676924676` pin the
kqmap internal range fix. Pins: xnu `955646e081a404ec276899991bc3b6ce3efb7dbd` (identical to
`8cbf1be3`'s named-FIFO `poll_fifo_fixup` plus fd isolation and the negative-pollfd fix),
libkqueue `55e313da5a84428897cd151fac605f22188c0b42`.

Build [52623885422](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/52623885422)
(`fork_sha` `676924676345`, incremental on `1d11e30663db` artifact from run 52601113614,
explicit targets `src/startup/mldr/all src/external/xnu/darling/src/libsystem_kernel/all
src/external/libkqueue/all src/external/dyld/all`; 25 files replaced: `mldr` ×2, `dyld`,
`libdyld.dylib`, `libsystem_kernel.dylib`, 20 xtrace-mig dylibs). The first attempt (52622838114)
failed target derivation on `src/CMakeLists.txt` and `src/libkqueue_ppoll.h`; campaign PR #64
(`ff7e1eaca`) maps them to `libkqueue/all` and `libsystem_kernel/all`.

Container verification of the 52623885422 artifact: `/bin/sh -c 'echo v6-N'` exit 0 3/3 (7–9 s);
`fd_isolation` probe 81 PASS / 0 FAIL, `rc=0`. Sent to the both-runner frozen gate (captain
dispatch) on this artifact.

### 7.9 Rebuild on the promoted fork master and gate request

Fork master was promoted to `1d11e30663db9759d31e03bb5a6778a13a9ba4df` (clean build run
52678413615, released runtime-dev-1d11e306). `fix/f4-16-fd-isolation-v6`
(`676924676345216710477cc7ad9b64ac900a9356`) has `1d11e306` as its parent, so the rebased set
needed no change. Rebuilt incrementally from the clean `1d11e306` artifact
([52691996622](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/52691996622),
`fork_sha` `676924676345`, baseline run 52678413615, targets `mldr`,
`libsystem_kernel`, `libkqueue`, `dyld`; 25 files replaced: `mldr` ×2, `dyld`,
`libdyld.dylib`, `libsystem_kernel.dylib`, 20 xtrace-mig dylibs).

Container verification of the 52691996622 artifact (`/opt/v6b`): `/bin/sh -c 'echo v6b-N'`
exit 0 3/3 (8–14 s); `fd_isolation` probe **81 PASS / 0 FAIL**, `rc=0`; a `DSERVER_LOG_LEVEL=debug`
run of `/bin/sh -c 'echo dbg6b'` exits 0 with **0** `calling exception_triage_thread(6` and 0
`calling exception_triage_thread` in the dserver log (v4 had 10 per boot).

Both-runner gate requested from the captain on this artifact: `f4-qualify` both runners with
`fork_runtime_run_id=52691996622`, `fork_runtime_sha=676924676345216710477cc7ad9b64ac900a9356`
(full frozen matrix) plus `f4-repro` fd_isolation on both runners. Acceptance for the lane:
`oxish-client` `descriptors::connections_that_fail_or_close_release_their_descriptors` and the
three xsh `macos_*_spawn_closes_unlisted_descriptors` IDs deterministic, guest fd namespace dense
without internal descriptors, and no regression in the baseline sweeps.

## 8. Gate regression: anonymous mmap fd argument treated as a descriptor

The first both-runner gate on v6 (`676924676345`, build 52691996622): `oxish-client` is
deterministic pass (124/0, the descriptors flake is gone), the three xsh
`macos_*_spawn_closes_unlisted_descriptors` IDs pass, the `fd_isolation` probe is 81 PASS /
0 FAIL, but `xsh.suite.rust.integration.v1` fails
`integration::libc_hygiene::no_migratable_libc_calls` and `usr.suite.hook_notices.v1` fails on
both runners: guest `rustc -vV` dies with SIGSEGV.

### 8.1 Root cause

A guest `rustc -vV` reproduces the crash in the container (rc=139; baseline 1d11e306 rc=0). A
traced run under v6 (`strace -f` of the loader) showed that the allocation libdyld makes for
librustc_driver's TLV block fails:

```
mmap(0x526000000, 81920, PROT_NONE, MAP_PRIVATE|MAP_ANONYMOUS|MAP_NORESERVE|MAP_FIXED_NOREPLACE, -1, 0) = 0x526000000
munmap(0x526010000, 16384) = 0
munmap(0x526000000, 65536) = 0     ; where the baseline has mmap(..., 65536, PROT_READ|PROT_WRITE, MAP_PRIVATE|MAP_FIXED|MAP_ANONYMOUS|MAP_NORESERVE, 1694498816, 0)
```

On the baseline the next call is a **read-write mmap of the same 64 KiB region with an fd
argument of 1694498816 = 0x65000000** — libsystem_malloc's VM tag passed in the fd argument of
an anonymous mapping. The fd isolation check added to `sys_mmap` in `4be89a63a292` ran before
any `MAP_ANON` handling:

```c
	if (darling_fd_is_internal(fd))
		return (void*)(long)-EBADF;
```

`0x65000000 >= 10240` so every `MAP_ANON` mapping that carries a VM tag (libsystem_malloc's
mvm/xzm allocations; `MAP_ANON` ignores the descriptor on Darwin, XNU reads the argument as
`VM_FLAGS_*`) was rejected with EBADF. `malloc` returned NULL, `_tlv_allocate_and_initialize_for_key`
called `_memcpy(NULL, ...)` and the process took SIGSEGV (diag fault PC in
`libsystem_platform.__platform_memmove`, caller `libdyld._tlv_allocate_and_initialize_for_key+0x188`).
`cargo -V` (no large TLV block) still worked. Bisect by swapping single files of a baseline
runtime for v6's: only `libsystem_kernel.dylib` reproduces the crash (v6's `dyld` or `mldr` on
the baseline does not).

XNU's `mmap` (`bsd/kern/kern_mman.c`) accepts `fd == -1` for `MAP_ANON`, else requires
`fd & ~(VM_FLAGS_ALIAS_MASK | VM_FLAGS_SUPERPAGE_MASK | VM_FLAGS_PURGABLE | VM_FLAGS_4GB_CHUNK) == 0`
and returns EINVAL otherwise (observed natively on macOS 27: `fd = 0x65000000` and `-1` map
successfully, `fd = 16383` is EINVAL, a file-backed mapping of an internal number is EBADF).

### 8.2 Fix

`darling-xnu` branch `fix/f4-16-fd-isolation-v5` = `accc18a5b5b74d6b793d80959d9568b13a17950e`
(on `955646e0`, F4-16 set + poll): `sys_mmap` now applies XNU's `MAP_ANON` rule to the fd
argument (reads it as Mach VM flags, EINVAL outside them) and checks
`darling_fd_is_internal(fd)` only for file-backed mappings. `darling` branch
`fix/f4-16-isolation-v7` = `bfa7cf04eb24b46e9a603fe009f35db06f95da0b` (parent `676924676345`)
pins it. The probe `qualification/repro/fd_isolation.c` gained a `mmap` section (anonymous
mapping with VM tag fd and -1 succeeds, non-VM-flag fd EINVAL, file mmap of guessed internal
numbers EBADF, program fd maps; verified natively on macOS 27).

## 9. Known non-F4-16 flake: xsh spawn leaves a transient descriptor in the child

`integration::runtime::modules::native_xsh_net_runtime_descriptors_do_not_survive_exec`
(`tests/xsh/stdlib/net.xsh::test_net_runtime_descriptors_do_not_survive_exec`) failed once on
26.04 in the v7 re-gate (run 52720379449). It is not attributable to F4-16: the same failure
reproduces on the clean `1d11e306` baseline and is a pre-existing, load-dependent spawn
descriptor race in xsh's spawn path under Darling. Not fixed here.

Evidence (container, v7 artifact `/opt/v7` vs baseline `/opt/v1d`, `xsht`/`xsh-test-helper`
built from the pinned xsh-src, local HTTP fixture; `qualification/repro/` not involved):
sequential runs pass (v7 15/15; direct `xsht test --exact` 1/1); under 6-way parallel stress
v7 fails ~1.5% (1/60, 1/36, 2/96, 1/84, 0/72) and the baseline fails too (1/72; earlier 1/36).

- v7 failure dump: after `net.start` the second `show-fds` helper has one extra descriptor
  `8 cloexec=0 mode=0140777 socktype=2 family=1 path=/Volumes/SystemRootsocket:[...]` — an
  AF_UNIX `SOCK_DGRAM` socket with `FD_CLOEXEC` clear at a low number: the per-thread
  darlingserver RPC socket that a fork child (`sys_fork` -> `__dserver_per_thread_socket_refresh`)
  creates at a low number before mldr moves it into the internal range. It is not an F4-16
  internal descriptor (those are at `>= 10240`, never appear in the helper's `3..1023`
  `F_GETFD` scan).
- baseline failure dump: the first helper saw `4 cloexec=0 mode=010600 path=...pipe:[...]` —
  the compat library's `DARLING_COMPAT_SYNC_FD` sync pipe without `FD_CLOEXEC` — and the second
  did not; the same `second == first` assertion fails. This is the signature the 26.04 gate
  printed (`left: ""`, `right: "4 pipe rdev=0 path=/Volumes/SystemRootpipe:[...]\n"`).

Mechanism: xsh spawns with `POSIX_SPAWN_CLOEXEC_DEFAULT`, the compat `posix_spawn` wrapper adds
an `INHERIT` action for its sync pipe, and Darling's fork child creates its fresh RPC socket;
under load one of those transient low descriptors reaches the child without close-on-exec. The
test compares two consecutive `show-fds` snapshots and fails only when the race lands between
them. It is unrelated to the descriptor-isolation split (which only hides numbers `>= 10240`).

Root cause (F4-19): the `POSIX_SPAWN_CLOEXEC_DEFAULT` sweep in `libsystem_kernel`'s
`sys_posix_spawn` read `psfaa_filedes` for every file action; for the `PSFA_CHDIR` action xsh
adds to every spawn that slot is uninitialized memory in Darwin libc's `addchdir`, and a stale
`-1` matched the sweep's skip sentinel, leaving every inherited descriptor open across exec.
Fixed in `darling-xnu` `ac2f55c4` / `darling` `a09399c0`; see
`campaign/preflight/F4-19-xsh-spawn-race.md`.
