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
| `src/pagesize.c` | `mmap`, `mprotect`, `munmap`, `sigaction`, `signal` | 16 KiB guest page semantics (alignment, rounding, file tail, SIGBUS translation) for **compat-tracked mappings only**; guest signal disposition chaining. The tracked-range table (F4-07a) reclaims entries whose range `mincore` reports unmapped (thread stacks freed inside the runtime never reach the interposed `munmap`) and, when the table still cannot hold a new mapping, leaves that mapping untracked instead of failing `mmap` with `ENOMEM`; contract IDs `cli.pagesize.*` and `xsh.suite.crate.xsh-fs.v1::indexed_scan::a_cancelled_scan_returns_interrupted` | Darling's memory-management / `darlingserver` mmap path and `libsystem_kernel` trap layer (page-size virtualization at the runtime boundary so every guest mapping, not only interposer-created ones, has 16 KiB semantics) | guest mappings created by any path (including runtime-internal and pre-load ones) obey 16 KiB rules; guest SIGBUS/SIGSEGV dispositions are native runtime behavior; no interposer needed |
| `src/termios.c` | `tcgetattr`, `isatty` | Darwin arm64 PTY semantics: `tcgetattr(master) = -1/ENOTTY`, `isatty(master) = 1` (Darling's `isatty` depends on `ioctl(FIODTYPE)`, which returns D_DISK on the hosted Linux runners for a PTY master where macOS returns D_TTY) | Darling's tty driver / `darlingserver` `FIODTYPE` + `libsystem_c` isatty | `ioctl(FIODTYPE)` on a PTY master returns `D_TTY` in `darlingserver` |
| `src/dns.c` | `getaddrinfo` | guest `/etc/hosts` and `/etc/services` resolution, numeric/invalid handling, `AI_*` flags, and (F3-03) an in-process DNS client reading `/etc/resolv.conf` (A/AAAA over UDP/TCP, search list) because Darling's `libsystem_info` `getaddrinfo` blocks for every input | Darling's `libsystem_info` resolver (make `/etc/nsswitch.conf` → `files dns` and the resolver config readable in the guest image; then `src/dns.c` shrinks to nothing) | `getaddrinfo` returns for numeric, `/etc/hosts` and public names without the interposer |
| `src/tls.c` (F3-03) — **retired in F4-03** | ~~`gmtime`, `gmtime_r`, `localtime`, `localtime_r`, `timegm`, `tzset`~~ (deleted) | calendar/TZIF time conversion worked around `libsystem_c` `gmt_init` → `notify_register_check` → blocking bootstrap lookup | the F4-03 launchd shim makes `notify_register_check` return, so the time hooks are unnecessary and were removed (`runtime/mach-bootstrap/dev-evidence.md`: `nohooks` build passes the TLS/CF/time probes and 17 cases) | already retired |
| `src/dns.c` (F2-05 / F3-03) | `getaddrinfo` | guest `/etc/hosts` + `/etc/resolv.conf` resolution; the F4-03 shim also unblocks Darling's own resolver (`nodns` build passed the 49-case cli sweep in the dev container) but the guest `/etc/resolv.conf` symlink only resolves when `/Volumes/SystemRoot` maps the host root, which is not set up for ordinary cases on hosted runners | Darling `libsystem_info` resolver once unblocked and configured in the guest image | keep for now; candidate retirement if the resolver config/bridge becomes part of the runtime image or the prefix |
| `src/xsh.c` | `open`, `openat` (only `/dev/fd` `O_NOFOLLOW`) — passwd hooks **retired in F4-03** | Darwin `/dev/fd` being a directory rather than a symlink to `/proc/self/fd` | Darling's `/dev/fd` device/fdesc filesystem | `/dev/fd` opens as a directory in Darling natively |
| `src/launchd.c` (F4-03) | `bootstrap_look_up`, `bootstrap_look_up2`, `bootstrap_look_up3` | liblaunch's bootstrap lookup when the system launchd answers `VPROC_ERR_TRY_PER_USER`: performs liblaunch's first MIG request and returns `BOOTSTRAP_UNKNOWN_SERVICE` (fast fail, as Darwin does for an absent service) instead of liblaunch's per-user retry that blocks forever in `mach_msg`; successful replies keep liblaunch's `BOOTSTRAP_PRIVILEGED_SERVER` audit check | Darling `src/launchd` (root cause: the per-user launchd inherits `DARLING_NONROOT=1` and starts as a second system launchd instead of checking in on `com.apple.launchd.peruser.<uid>`; patch proposed in `runtime/mach-bootstrap/darling-patch/0001-launchd-per-user-launchd-in-non-root-mode.patch`) | per-user launchd checks in so lookups return without the shim; then delete `src/launchd.c` and this row |
| `src/spawn.c` (F4-07a) | `execve`, `execv`, `execvp`, `execvP`, `posix_spawn`, `posix_spawnp` | re-injects the absolute compat dylib into child environments that were cleared or replaced (frozen XSH tests spawn children with `env_clear`; without the layer those children hang in `libsystem` `getpwuid`/bootstrap lookups), and removes `DYLD_INSERT_LIBRARIES`/`DYLD_FORCE_FLAT_NAMESPACE` from the process environment after the layer loads so child environments match the oracle; contract/oracle IDs `xsh.suite.scripts.top.v1::tests/xsh/{generic-map-local-ownership,lint-cache-trace,mixed-coverage-cli,prepared-cache-policy-cli,profile-module-reporting}.xsh::*` and the `env_clear` tests in `xsh.suite.scripts.stdlib.v1` (`tests/xsh/stdlib/process_command_env.xsh`) | Darling `src/launchd` per-user launchd check-in (same root cause as `src/launchd.c`; patch proposed in `runtime/mach-bootstrap/darling-patch/0001-launchd-per-user-launchd-in-non-root-mode.patch`) | the per-user launchd checks in so children without the layer no longer hang; then delete `src/spawn.c` together with `src/launchd.c` and their rows |
| `src/proc.c` (F4-07a) | `proc_pidinfo` (`PROC_PIDTBSDINFO` only) | Darwin returns `EPERM` for the full `proc_bsdinfo` record of a process owned by another user while `proc_listallpids` and `PROC_PIDT_SHORTBSDINFO` still expose it; contract/oracle ID `xsh.suite.crate.xshi.v1::xshi::xshi::interactive::pk::macos::tests::ancestry_passes_through_a_process_of_another_user` (plus the same-id oracle receipt) | Darling `libsystem_kernel` proc_info emulation (`_proc_pidinfo_tbsdinfo` in the `src/external/xnu` submodule; patch proposed in `runtime/process/darling-patch/0001-libproc-tbsdinfo-eperm-other-user.patch`) | `_proc_pidinfo_tbsdinfo` checks the target's uid against the caller's euid and returns `EPERM`; then delete `src/proc.c` and this row |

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
  page behavior.
- The tracker reclaims ranges that `mincore` reports unmapped when the table would overflow
  (thread stacks freed inside the runtime bypass the interposed `munmap`), and a mapping that
  still cannot be tracked is returned with host semantics instead of failing `mmap` with
  `ENOMEM` (F4-07a; `runtime/compat/src/pagesize.c`). A process whose live mappings exceed the
  16384-entry table therefore keeps 4 KiB semantics on the untracked overflow mappings. Writes through a writable `MAP_SHARED` mapping into the zero-filled tail of the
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
- **F4-03 (done, principal steering 2026-12-27)**: the non-root launchd/Mach bootstrap hang root
  cause is fixed by the proposed Darling launchd patch (`runtime/mach-bootstrap/darling-patch/`);
  on the recorded runtime the transitional `src/launchd.c` shim makes the same lookups fail fast
  as Darwin does. The hooks it obviated (`getpwuid*` in `src/xsh.c`, all of `src/tls.c`) were
  retired and removed; `src/dns.c` stays with its removal condition recorded above.
- **F4**: when the XSH/usr end-to-end suites run, collect every place the layer changes program
  behavior; upstream clear runtime defects to Darling where the fix belongs in a runtime component
  rather than in the layer (starting with `FIODTYPE`/PTY and `/dev/fd`).
- **F5 (before the global correctness gate)**: the F5-03 reviewer must confirm each row still has
  a valid removal condition and that the "page-size-scope" statement matches `pagesize.c`; any
  interposer that has been migrated is removed (and its contract cases must still pass).
- **F6/F7**: no optimization or fleet migration may depend on the injected dylib in ways that hide
  the scope limits; the release SBOM/notices include the compat layer as transitional code built
  from this repository's sources.
