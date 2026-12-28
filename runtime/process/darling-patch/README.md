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
  commit `c5eb8fd2c8a4b0c7b5e2886a80ff8a328ab4429a`; pinned in `laputa-systems/darling` master
  `2eeb6d37c0b43f5c4353d2d5051ed1c9d7a25886` (`.gitmodules` xnu URL →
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
