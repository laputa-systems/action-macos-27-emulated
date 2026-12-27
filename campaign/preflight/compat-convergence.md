# Compat dylib convergence plan (principal opinion 2)

Status: F3-01 deliverable. The `runtime/compat` dylib is **transitional infrastructure**, not the
permanent foundation. It is injected through `DYLD_FORCE_FLAT_NAMESPACE=1` +
`DYLD_INSERT_LIBRARIES=./.compat/libdarwin27compat.dylib`, which is productive now but fragile:
every symbol it interposes is global to the guest process, it depends on load order, it cannot reach
mappings created before the layer loads, and it is not a compatibility boundary the way a runtime
component is. Important semantic fixes should migrate into the appropriate Darling components over
time. This document records the target component, the invariants, and what "honest in receipts"
means until the migration happens.

## Current interposers and their convergence destinations

| compat source | interposed symbols | what it emulates | eventual Darling component | removal condition |
|---|---|---|---|---|
| `src/identity.c` | `uname`, `sysctlbyname` (identity keys), `getpagesize`, `sysconf(_SC_PAGESIZE)` | Darwin 27 identity policy (a) and the 16 KiB guest page query | Darling `libsystem_kernel` / `libsystem_c` sysctl and uname tables (Darling's own version strings / kernel identity surface) | Darling reports the guest page size and identity policy without interposition; the identity policy itself stays an owner decision in `owner-decisions.md` |
| `src/pagesize.c` | `mmap`, `mprotect`, `munmap`, `sigaction`, `signal` | 16 KiB guest page semantics (alignment, rounding, file tail, SIGBUS translation) for **compat-tracked mappings only**; guest signal disposition chaining | Darling's memory-management / `darlingserver` mmap path and `libsystem_kernel` trap layer (page-size virtualization at the runtime boundary so every guest mapping, not only interposer-created ones, has 16 KiB semantics) | guest mappings created by any path (including runtime-internal and pre-load ones) obey 16 KiB rules; guest SIGBUS/SIGSEGV dispositions are native runtime behavior; no interposer needed |
| `src/termios.c` | `tcgetattr`, `isatty` | Darwin arm64 PTY semantics: `tcgetattr(master) = -1/ENOTTY`, `isatty(master) = 1` (Darling's `isatty` depends on `ioctl(FIODTYPE)`, which returns D_DISK on the hosted Linux runners for a PTY master where macOS returns D_TTY) | Darling's tty driver / `darlingserver` `FIODTYPE` + `libsystem_c` isatty | `ioctl(FIODTYPE)` on a PTY master returns `D_TTY` in `darlingserver` |
| `src/dns.c` | `getaddrinfo` | guest `/etc/hosts` and `/etc/services` resolution, numeric/invalid handling, `AI_*` flags, and (F3-03) an in-process DNS client reading `/etc/resolv.conf` (A/AAAA over UDP/TCP, search list) because Darling's `libsystem_info` `getaddrinfo` blocks for every input | Darling's `libsystem_info` resolver (make `/etc/nsswitch.conf` → `files dns` and the resolver config readable in the guest image; then `src/dns.c` shrinks to nothing) | `getaddrinfo` returns for numeric, `/etc/hosts` and public names without the interposer |
| `src/tls.c` (F3-03) | `gmtime`, `gmtime_r`, `localtime`, `localtime_r`, `timegm`, `tzset` | calendar/TZIF time conversion without `libsystem_c` `gmt_init` → `notify_register_check` → narrow `bootstrap_look_up2` Mach lookup, which blocks in the non-root guest and stalls TLS certificate validation | Darling `libsystem_c` / `libnotify` (`notify_register_check` must return without the per-user launchd Mach round trip, as it does for CF startup in `src/xsh.c`) | TLS certificate validation in the guest runs without the interposer |
| `src/xsh.c` | `getpwuid`, `getpwuid_r`, `getpwnam`, `getpwnam_r`, `open`, `openat` (only `/dev/fd` `O_NOFOLLOW`) | flat-file passwd lookups (Darling's Directory Services path blocks on a non-root Mach bootstrap lookup) and Darwin `/dev/fd` being a directory rather than a symlink to `/proc/self/fd` | Darling's `libsystem_info` / Directory Services and `launchd` bootstrap path; Darling's `/dev/fd` device/fdesc filesystem | `getpwuid` returns without blocking and `/dev/fd` opens as a directory in Darling natively |

Follow-up hardening recorded by the F3 independent review (non-blocking): `baseline.json` does
not freeze `compat_sha256` (results are validated against the current repository dylib digest; the
hosted artifacts anchor it per run). A later epoch should add the compat digest to the baseline so
swapping the dylib and `binary.sha256` together cannot satisfy both.

Fixed items already decided: identity aliasing is an explicit recorded policy, not a claim of
Darwin 27 equivalence; page-size virtualization is partial (see below); no real workload relies on
undocumented interposer side effects. F3-03 added `tls.c` (time functions) and the DNS client in
`dns.c`; both are recorded above with their Darling-component removal conditions, and certificate
verification still uses the guest CA bundle with no bypass.

## Page-size scope — honest statement (principal: "reporting 16 KiB globally while some mappings retain 4 KiB semantics remains a correctness risk")

What holds today:

- `getpagesize`, `sysconf(_SC_PAGESIZE)` and `sysctl hw.pagesize` report **16384** globally.
- The 16 KiB `mmap`/`mprotect`/`munmap` alignment, rounding, file-mapping tail zero-fill and
  `SIGBUS`-on-protection-fault behavior apply **only to address ranges created through the compat
  `mmap` interposer** and tracked in its range table (`runtime/compat/src/pagesize.c`,
  `runtime/fs/README.md`).
- Mappings created before the layer loads, or created through other interfaces (e.g. Mach VM
  calls, runtime-internal allocations, `darlingserver` shared memory), keep the **host 4 KiB**
  page behavior. Writes through a writable `MAP_SHARED` mapping into the zero-filled tail of the
  last guest page are not persisted (anonymous overlay).
- Host pages remain 4 KiB on the GitHub-hosted runners.

Consequences recorded honestly rather than papered over:

1. Receipts carry the compat digest (`compat_sha256` in candidate results and launcher receipts)
   and the scope statement identifier (`page-size-scope: partial-tracked-mappings-v1`) so a
   reader cannot mistake the 16384 answer for full page virtualization.
2. `cli.pagesize.*` cover the tracked-mapping contract only; they are not evidence for untracked
   or pre-init mappings. New page-size claims require new differential cases.
3. Guest code that queries page size and then relies on 16 KiB semantics not only for mappings it
   creates through public `mmap` can still observe 4 KiB behavior in untracked mappings. This is
   the known correctness risk the migration into Darling's memory-management path removes.

## Convergence milestones

- **F3 (now)**: no rewrite; keep the layer small and general (no probe-specific behavior); every
  new interposer needs a recorded rationale, a contract case and a convergence row in this table.
  F3-03 adds outbound DNS/TLS behavior in the layer only if the runtime path cannot provide it, and
  records each addition here.
- **F4-03 (dedicated lane, principal steering 2026-12-27)**: diagnose and fix the underlying
  non-root Darling launchd/Mach bootstrap hang (`bootstrap_look_up2` / `vproc_mig_look_up2` /
  `notify_register_check`) in Darling itself where possible; retire the interposers it obviates
  (candidates: `getpwuid*` hooks in `src/xsh.c`, `gmtime*`/`localtime*` hooks in `src/tls.c`) and
  update this table. A compat shim for the bootstrap path is acceptable only as a recorded
  transitional row with a removal condition.
- **F4**: when the XSH/usr end-to-end suites run, collect every place the layer changes program
  behavior; upstream clear runtime defects to Darling where the fix belongs in a runtime component
  rather than in the layer (starting with `FIODTYPE`/PTY and `/dev/fd`).
- **F5 (before the global correctness gate)**: the F5-03 reviewer must confirm each row still has
  a valid removal condition and that the "page-size-scope" statement matches `pagesize.c`; any
  interposer that has been migrated is removed (and its contract cases must still pass).
- **F6/F7**: no optimization or fleet migration may depend on the injected dylib in ways that hide
  the scope limits; the release SBOM/notices include the compat layer as transitional code built
  from this repository's sources.
