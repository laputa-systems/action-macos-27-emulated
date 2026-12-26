# runtime/fs

Status: F2-01 component. This directory records the 16 KiB guest page-size semantics that
`runtime/compat/src/pagesize.c` gives the Darling candidate runtime, the observation that
motivated each rule, and the dev-container evidence for the five `cli.pagesize.*` cases. It
holds no code: the policy layer lives in the compat dylib built by `runtime/compat/build.sh`
and staged by `runtime/loader/loader.py`. The authoritative contract for these rules is the
oracle receipts in `campaign/cases/oracle/cli.pagesize.*.json` replayed through the loader
for the cases in `campaign/cases/runtime.tsv`; this file is rationale and record, not
authority.

## Guest page semantics

The oracle epoch `darwin27.3-26C62` is arm64 Darwin with 16 KiB pages; the Linux host is
4 KiB. `pagesize.c` interposes `mmap`, `mprotect` and `munmap` in the flat namespace and
implements the Darwin rules on top of the host calls:

| rule | oracle case |
|---|---|
| `len` rounds up to a whole 16 KiB guest page; `offset` and `MAP_FIXED` addresses must be 16 KiB aligned or `mmap` fails `EINVAL` | `cli.pagesize.mmap_alignment.v1` |
| a non-`MAP_FIXED` hint is rounded down to a 16 KiB boundary and honored only if that boundary is free, so a 4 KiB misaligned hint is never returned unchanged | `cli.pagesize.mmap_alignment.v1` |
| `mprotect` address must be 16 KiB aligned (`EINVAL`) and `len` rounds up to 16 KiB | `cli.pagesize.mprotect_boundaries.v1` |
| `munmap` address must be 16 KiB aligned (`EINVAL`) and `len` rounds up to 16 KiB, so `munmap(addr, 1)` removes the whole guest page | `cli.pagesize.munmap_rounding.v1` |
| a file mapping zero-fills the tail of the last 16 KiB guest page that holds file data; a whole guest page beyond EOF still faults | `cli.pagesize.file_mmap_tail.v1` |
| a protection violation faults with `SIGBUS` (Darwin arm64), not `SIGSEGV`/`SEGV_ACCERR`; an unmapped access stays `SIGSEGV` | `cli.pagesize.mprotect_boundaries.v1` |
| `getpagesize`, `sysconf(_SC_PAGESIZE)` and `sysctl hw.pagesize` report 16384 | `cli.pagesize.query.v1` (implemented in `identity.c`) |

## Tracked ranges only

The 16 KiB rules apply to mappings created through the compat `mmap`. `mprotect` and
`munmap` look the address up in a sorted range table and pass anything else straight to the
real libc call. The reason is concrete: Darling's own startup calls `mprotect` on its
pre-existing 4 KiB-aligned mappings, and enforcing 16 KiB alignment/rounding on those broke
every guest process (all five cases and `bin/hello` exited 138, Darwin `SIGBUS`). Ranges are
merged on `mmap`, split and removed on `munmap`. Ranges released by a `MAP_FIXED` replacement
are not tracked separately, so the table is an over-approximation that only errs toward
keeping the 16 KiB rules.

Known limits: the zero-fill tail of a file mapping is overlaid with anonymous pages, so
writes through a writable `MAP_SHARED` file mapping into that tail do not extend the file.
No case in the current corpus exercises that path.

## Fork safety

The probe forks to observe faults, so the range table has to survive `fork`. This runtime
runs `pthread_atfork` prepare and parent handlers but never the child handler (diagnosed in
`runtime/fs/dev-evidence.md`), so a child forked while the table lock was held spun forever
in `tracked_lock()`. `tracked_fork_prepare` records the owner pid and flips a fork epoch to odd;
`tracked_fork_parent` flips it back; `tracked_lock` treats an odd epoch plus a different
`getpid()` as an inherited lock and adopts it. The child handler still releases the lock on
runtimes that do call it.

## Verification notes

`mmap`/`mprotect`/`munmap` interposition through the flat namespace was verified to reach
the guest: the probe's own calls hit `pagesize.c`, and the failure modes above reproduce the
guest-visible divergence. Darling's `libsystem_kernel.dylib` exports both `_mmap` (the
public wrapper) and `___mmap` (the raw syscall stub); interposing the public symbol is what
the guest calls, so no lower-level interposition was needed.
