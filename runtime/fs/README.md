# runtime/fs

Status: F2-01 component. This directory records the 16 KiB guest page-size semantics that
`runtime/compat/src/pagesize.c` gives the Darling candidate runtime, the observation that
motivated each rule, the fault-delivery contract, and the dev-container evidence for the
five `cli.pagesize.*` cases. The policy layer lives in the compat dylib built by
`runtime/compat/build.sh` and staged by `runtime/loader/loader.py`. The authoritative
contract for these rules is the oracle receipts in `campaign/cases/oracle/cli.pagesize.*.json`
replayed through the loader for the cases in `campaign/cases/runtime.tsv`; this file is
rationale and record, not authority. `sigbus_probe.c` and `lock_stress_probe.c` are
development probes compiled on the macOS host and run through the loader in the dev
container (`dev-evidence.md`).

## Guest page semantics

The oracle epoch `darwin27.3.1-26C91` (previously `darwin27.3-26C62`, same 16 KiB page size) is arm64 Darwin with 16 KiB pages; the Linux host is
4 KiB. `pagesize.c` interposes `mmap`, `mprotect` and `munmap` in the flat namespace and
implements the Darwin rules on top of the host calls:

| rule | oracle case |
|---|---|
| `len` rounds up to a whole 16 KiB guest page; `offset` and `MAP_FIXED` addresses must be 16 KiB aligned or `mmap` fails `EINVAL` | `cli.pagesize.mmap_alignment.v1` |
| a non-`MAP_FIXED` hint is rounded down to a 16 KiB boundary and honored only if that boundary is free, so a 4 KiB misaligned hint is never returned unchanged | `cli.pagesize.mmap_alignment.v1` |
| `mprotect` address must be 16 KiB aligned (`EINVAL`) and `len` rounds up to 16 KiB | `cli.pagesize.mprotect_boundaries.v1` |
| `munmap` address must be 16 KiB aligned (`EINVAL`) and `len` rounds up to 16 KiB, so `munmap(addr, 1)` removes the whole guest page | `cli.pagesize.munmap_rounding.v1` |
| a file mapping zero-fills the tail of the last 16 KiB guest page that holds file data; a whole guest page beyond EOF still faults | `cli.pagesize.file_mmap_tail.v1` |
| a protection violation faults with `SIGBUS`, an unmapped access with `SIGSEGV`, with the Darwin `si_code` values below | `cli.pagesize.mprotect_boundaries.v1`, `sigbus_probe.c` |
| `getpagesize`, `sysconf(_SC_PAGESIZE)` and `sysctl hw.pagesize` report 16384 | `cli.pagesize.query.v1` (implemented in `identity.c`) |

## Fault delivery contract

Measured on the `darwin27.3-26C62` macOS 27.3 arm64 host with `sigbus_probe.c`:

| fault | Darwin signal | Darwin `si_code` | Linux host signal/code |
|---|---|---|---|
| write to a `PROT_READ` or `PROT_NONE` page, read of `PROT_NONE` | `SIGBUS` (10) | 1 | `SIGSEGV` / `SEGV_ACCERR` (2) |
| read or write past EOF in the partial 16 KiB guest page of a file mapping | `SIGBUS` (10) | 1 | `SIGSEGV` / `BUS_ADRERR` (2) or `SEGV_ACCERR` |
| read or write of an unmapped address | `SIGSEGV` (11) | 2 | `SIGSEGV` / `SEGV_MAPERR` (1) |

`si_addr` is the faulting address in all cases. Default disposition terminates with the
translated signal (`SIGBUS`=10, `SIGSEGV`=11). With `SIG_IGN`, Darwin retries the faulting
access indefinitely, so the shim returns from its handler instead of terminating.

`pagesize.c` interposes `sigaction` and `signal` to record the guest's requested `SIGSEGV`
and `SIGBUS` dispositions and to keep the translation handlers installed in front of them
(forwarding `SA_RESTART`/`SA_ONSTACK`/`SA_NODEFER` and the guest mask). On a fault it
synthesizes a `siginfo_t` with the Darwin `si_signo`/`si_code`/`si_addr` above and invokes
the guest handler (`SA_SIGINFO` sa_sigaction or simple handler, honoring `SA_RESETHAND`); if
the guest disposition is `SIG_DFL`, it restores the real default disposition and raises the
translated signal; if `SIG_IGN`, it returns. Querying (`act == NULL`) returns the recorded
guest disposition, and `signal()` round-trips the previous handler.

## Tracked ranges only

Every guest call through the interposed public `mmap` is recorded in a sorted range table
and gets the 16 KiB rules on `mprotect`/`munmap`. An address outside the table was mapped
before this layer loaded or through another interface (Darling's own startup and internal
allocations), and its `mprotect`/`munmap` calls pass straight to the real libc call. The
reason is concrete: Darling's own startup calls `mprotect` on its pre-existing 4 KiB-aligned
mappings, and enforcing 16 KiB alignment/rounding on those broke every guest process (all
five cases and `bin/hello` exited 138, Darwin `SIGBUS`). Ranges are merged on `mmap`, split
and removed on `munmap`. A `MAP_FIXED` call replaces the mapping but the old tracked range is
not shrunk, so the table is an over-approximation that only errs toward keeping the 16 KiB
rules for a region that was later replaced.

Table capacity is `TRACK_MAX` (16384 disjoint ranges). When a new `mmap` would overflow the
table, the mapping is released and `mmap` fails closed with `MAP_FAILED`/`ENOMEM`; the table
is left unchanged. If a `munmap` split would overflow the table, the `munmap` still releases
the host range and the table keeps the superset range (over-approximation, same as
`MAP_FIXED` above). No corruption path: every table mutation happens under the table lock
and is capacity-checked before `memmove`.

Known limits: the zero-fill tail of a file mapping is overlaid with anonymous pages, so
writes through a writable `MAP_SHARED` file mapping into that tail do not extend the file.
No case in the current corpus exercises that path.

## Fork safety and lock recovery

The range table must survive `fork`. This runtime does not run the `pthread_atfork` child
handler on every fork path (diagnosed in `dev-evidence.md`), and Darling's fork child can
have a different `pthread_self` than the parent's holder, so an inherited lock cannot be
recognised or released by token.

`tracked_fork_prepare` locks the table (held across the fork snapshot so the child's
copy-on-write copy cannot catch a table update in progress) and `tracked_fork_parent`
releases it. The child recovers the lock by process id instead of by token:
`tracked_process_pid` records the process that owns the lock state; the first tracked call
in a forked child (its `getpid()` differs) atomically takes over `tracked_process_pid` and
the inherited lock word with its own token, holding the lock. The child is single-threaded
at fork, so its copied table is already a consistent snapshot and taking the lock there is
safe. `tracked_fork_child` (where the runtime calls it) resets the pid and the lock word the
same way. Since Darling's fork child can have a different thread token than the parent
holder, token-based release cannot drop an inherited lock; pid takeover can.

The lock word is otherwise a token: `(pthread_self() << 1) | 1`. `tracked_lock`:
- takes the lock when free;
- returns immediately when the lock already holds its own token (the same thread);
- when another thread holds the lock, spins; after a bounded spin (4M yields) it may steal
  the lock word (covers a fork path that failed or skipped its parent handler). Waiters
  never mutate any fork-progress marker, so they cannot make the lock look adoptable to a
  fork child in an inconsistent state.

`sigbus_probe.c` verifies fault delivery and disposition round-trips; `lock_stress_probe.c`
runs concurrent `mmap`/`mprotect`/`fork` threads and a `fork()` failed with `EAGAIN` (via
`RLIMIT_NPROC`) followed by further mappings and a protection fault in a child.

## Verification notes

`mmap`/`mprotect`/`munmap` interposition through the flat namespace was verified to reach
the guest: the probe's own calls hit `pagesize.c`, and the failure modes above reproduce the
guest-visible divergence. Darling's `libsystem_kernel.dylib` exports both `_mmap` (the
public wrapper) and `___mmap` (the raw syscall stub); interposing the public symbol is what
the guest calls, so no lower-level interposition was needed. The same holds for `sigaction`
and `signal`: the guest calls the public symbols, and `sigbus_probe.c` observes the
translated `si_signo`/`si_code`/`si_addr` through them.
