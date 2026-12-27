# runtime/compat — F4-07a fix evidence (dev containers)

Recorded runtime: Darling nightly `darling-20261225-4f16480bc4`, nonroot uid 1000 through
`/opt/darling-user` and `loader.py --mode nonroot`. Hosted qualification results are recorded in
`campaign/preflight/F4-07-runtime-gaps.md` and the F4 receipts; this file keeps the local probes
that established each root cause.

## 1. Tracked mmap ranges exhausted at 16384 and made every later `mmap` fail with ENOMEM

`runtime/compat/src/pagesize.c` records each public `mmap` range in a fixed table and rejected
the allocation with `ENOMEM` when `tracked_add()` found the table full. Thread stacks allocated
by the runtime are freed without returning through the interposed `munmap`, so their entries
stay forever. Probe (`f2-dev`, compat `pagesize.c` before the fix): allocate 16 KiB anonymous
mappings in a loop — the 16401st `mmap` failed with `ENOMEM` (`tracked_count` started at 17).
A pthread create/join loop of 2000 threads lowered the remaining capacity from 16384 to 14384.
The XSH `indexed_scan` test binary (`xsh.suite.crate.xsh-fs.v1`) creates about 124 threads per
scan over 200 cancellation polls (~25,000 threads), so its worker thread's Rust `sigaltstack`
`mmap` failed with `ENOMEM` and the process aborted with SIGABRT.

With the fix (`TRACK_MAX` stays 16384; `tracked_reclaim()` runs when the table cannot take a new
range; if the table is still full the mapping is returned untracked instead of failing):

- A temporary build with `TRACK_MAX = 32` ran 100 pthread create/join cycles followed by 60
  anonymous 16 KiB mappings: all 60 mappings succeeded (`allocated=60`) and `mprotect` of
  mapping 19 at a non-16-KiB offset still returned `EINVAL`, proving dead thread-stack entries
  were reclaimed while live mappings stayed tracked.
- Probe output for the reclaim/fallback build:
  `mprotect+4096 rc=-1 errno=Invalid argument`, `allocated=60`.

## 2. Darling returns the full `PROC_PIDTBSDINFO` record for other users' processes

Probe (`f2-dev`, `/tmp/f407probe/procinfo.c`): `proc_listallpids` saw 1724-1736 pids as uid
1000, including 17 owned by uid 0; `proc_pidinfo(pid, PROC_PIDTBSDINFO, ...)` returned the full
136-byte `proc_bsdinfo` for those uid-0 processes. With `runtime/compat/src/proc.c` loaded, the
same probe prints `tbsd rc=0 errno=Operation not permitted` for each uid-0 process while
`PROC_PIDT_SHORTBSDINFO` still returns its uid/ppid record. Darling-side proposal:
`runtime/process/darling-patch/0001-libproc-tbsdinfo-eperm-other-user.patch`.

## 3. Children spawned with a cleared environment lose the compat dylib and hang in getpwuid

Probe (`f2-dev`): a compat-loaded parent `execve`/`posix_spawn`s a child with an empty
environment; the child printed `child start` and did not return from `getpwuid(getuid())`
(loader timeout `guest timed out after 20.0s`). The same child with the environment inherited
from the parent completed. This is the F4-03 per-user launchd bootstrap hang reappearing in
children that drop `DYLD_INSERT_LIBRARIES`/`DYLD_FORCE_FLAT_NAMESPACE` (`env_clear: true` in
the frozen XSH tests).

Probe with `runtime/compat/src/spawn.c` loaded (`f2-dev`):
- parent `posix_spawn` of a child with an empty envp: child reports `envcount=0 dyld=absent`,
  `pw=ubuntu`, exits 0 (`spawn rc=0`, `child status=0`).
- parent `posix_spawn` of `/bin/sh -c <child>` with the inherited environment: child runs and
  reports the injected variables removed from its environment (`dyld=absent`, `pw=ubuntu`).
