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
