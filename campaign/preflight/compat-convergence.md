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
| `src/pagesize.c` | `mmap`, `mprotect`, `munmap`, `sigaction`, `signal` | 16 KiB guest page semantics (alignment, rounding, file tail, SIGBUS translation) for **compat-tracked mappings only**; guest signal disposition chaining; (F4-05) inherited `SIG_IGN` dispositions are recorded and carried across `exec` through the `DARLING_COMPAT_IGNORED_SIGNALS` environment marker and replayed in the next loaded image so `sigaction` queries see `SIG_IGN` as on Darwin | Darling's memory-management / `darlingserver` mmap path and `libsystem_kernel` trap layer (page-size virtualization at the runtime boundary so every guest mapping, not only interposer-created ones, has 16 KiB semantics) and native signal disposition state across `exec` | guest mappings created by any path (including runtime-internal and pre-load ones) obey 16 KiB rules; guest SIGBUS/SIGSEGV dispositions are native runtime behavior; ignored signal dispositions survive `exec` without the compat marker; no interposer needed (test IDs: `xshi_cli::terminal_storm::an_inherited_ignored_hangup_stays_ignored_in_raw_mode`, `core_compat_extra::pty::env_sigpipe_after_reader_closes`) |
| `src/termios.c` | `tcgetattr`, `isatty`, `openpty` | Darwin arm64 PTY semantics (corrected in F4-05 against the native Mac oracle): `tcgetattr(master)` is `-1`/`ENOTTY` only after `posix_openpt` while the peer slave has never been opened, and returns the slave's termios once a slave has been opened (e.g. `openpty`); `isatty(master) = 1` (Darling's `isatty` depends on `ioctl(FIODTYPE)`, which returns D_DISK for a PTY master where macOS returns D_TTY); `openpty` and slave opens are tracked per process | Darling's tty driver / `darlingserver` pty clone state, `FIODTYPE`, and `libsystem_c` isatty | `ioctl(FIODTYPE)` on a PTY master returns `D_TTY` and Darling's master termios follows the Darwin slave-opened state without interposition; then delete `src/termios.c` and this row |
| `src/dns.c` | `getaddrinfo` | guest `/etc/hosts` and `/etc/services` resolution, numeric/invalid handling, `AI_*` flags, and (F3-03) an in-process DNS client reading `/etc/resolv.conf` (A/AAAA over UDP/TCP, search list) because Darling's `libsystem_info` `getaddrinfo` blocks for every input | Darling's `libsystem_info` resolver (make `/etc/nsswitch.conf` → `files dns` and the resolver config readable in the guest image; then `src/dns.c` shrinks to nothing) | `getaddrinfo` returns for numeric, `/etc/hosts` and public names without the interposer |
| `src/tls.c` (F3-03) — **retired in F4-03** | ~~`gmtime`, `gmtime_r`, `localtime`, `localtime_r`, `timegm`, `tzset`~~ (deleted) | calendar/TZIF time conversion worked around `libsystem_c` `gmt_init` → `notify_register_check` → blocking bootstrap lookup | the F4-03 launchd shim makes `notify_register_check` return, so the time hooks are unnecessary and were removed (`runtime/mach-bootstrap/dev-evidence.md`: `nohooks` build passes the TLS/CF/time probes and 17 cases) | already retired |
| `src/dns.c` (F2-05 / F3-03) | `getaddrinfo` | guest `/etc/hosts` + `/etc/resolv.conf` resolution; the F4-03 shim also unblocks Darling's own resolver (`nodns` build passed the 49-case cli sweep in the dev container) but the guest `/etc/resolv.conf` symlink only resolves when `/Volumes/SystemRoot` maps the host root, which is not set up for ordinary cases on hosted runners | Darling `libsystem_info` resolver once unblocked and configured in the guest image | keep for now; candidate retirement if the resolver config/bridge becomes part of the runtime image or the prefix |
| `src/xsh.c` | `open`, `openat` (`/dev/fd` `O_NOFOLLOW`, and `<path>/..namedfork/rsrc` resource-fork opens), `mkdirat`, and dirfd-relative `openat` deep-path fallback (raw Linux syscalls in `src/linuxsys.h`) — passwd hooks **retired in F4-03** | Darwin `/dev/fd` being a directory rather than a symlink to `/proc/self/fd`; Darwin `..namedfork/rsrc` opening the resource fork as a readable file; dirfd-relative operations on paths deeper than the host `4096`-byte expansion buffer (Darling `vchroot_expand` returns `ENOENT`/`ENAMETOOLONG` when the expanded path exceeds `char path[4096]` in `vchroot_expand_args`, while Darwin/Linux resolve dirfd-relative components without expanding the full path) | Darling's `/dev/fd` device/fdesc filesystem, named-fork path resolution in `libsystem_kernel` open, and `libsystem_kernel` emulation `vchroot_expand` buffer/dirfd handling | `/dev/fd` opens as a directory, `..namedfork/rsrc` opens the resource fork, and `vchroot_expand`/`openat`/`mkdirat` accept dirfd-relative paths whose expansion exceeds 4096 bytes (upstream proposal in `runtime/fs/darling-patch/README.md` #8) without the raw-syscall fallback; then delete that fallback and this row's deep-path clause (test ID: `fs_transfer::engine::iterative_transfer_preserves_a_tree_beyond_the_path_limit`) |
| `src/acl.c` (F4-05) | `acl_get_fd`, `acl_get_fd_np`, `acl_get_file`, `acl_get_link_np`, `acl_set_fd`, `acl_set_fd_np`, `acl_set_file`, `acl_set_link_np`, `acl_delete_*`, `chmodx_np`, `fchmodx_np` | Darwin ACLs stored as a `kauth_filesec` payload in the hidden `com.apple.compat.acl` attribute (Darling's extended chmod/stat carry no ACL and `fchmod_extended` returns EPERM for the `KAUTH_UID_NONE`/`KAUTH_GID_NONE` sentinel pair); an empty ACL removes the attribute | Darling `libsystem_kernel` extended chmod/stat (`xsec` `kauth_filesec`) and `libsystem_c` ACL filesystem glue | Darling stores and returns extended ACLs through `acl_get_*`/`acl_set_*`/`chmodx_np` and `ls`/`chmod` work without the hidden attribute; then delete `src/acl.c` and this row (test IDs: `fs_transfer::macos::a_file_with_an_acl_is_copied_with_it_and_its_resource_fork`, `fs_transfer::macos::an_inherited_acl_neither_blocks_staging_nor_reaches_the_copy`) |
| `src/fsmeta.c` (F4-05) | `stat`, `lstat`, `fstat`, `fstatat`, `futimens`, `fsetattrlist`, `fchflags`, `lchflags`, `getumask` | Darwin birthtime semantics (an mtime set before the current creation time moves `st_birthtime` back; `ATTR_CMN_CRTIME` stores it), symbolic-link BSD flags (stored in a hidden `com.apple.compat.symflags.*` attribute on the link's parent directory because Linux user xattrs cannot attach to symlinks), `getumask()` (Darwin 27 API absent from Darling), and the same dirfd-relative deep-path fallback as `src/xsh.c` for `fstatat` | Darling `libsystem_kernel` stat/attrlist/birthtime emulation, `bsdflags` helper for symlinks, `libsystem_c` `getumask`, and `vchroot_expand` deep dirfd paths | Darling preserves birthtime through `futimens`/`fsetattrlist(ATTR_CMN_CRTIME)`, reports and stores symlink `st_flags` via `lchflags`/`fchflags`/`lstat`, and exports `getumask()`; then delete `src/fsmeta.c` and this row (test IDs: `fs_transfer::macos::a_clone_keeps_every_kind_of_metadata`, `fs_transfer::macos::immutable_objects_are_published_before_they_are_locked`, `fs_transfer::macos::a_umask_that_hides_staging_is_refused_before_anything_is_created`) |
| `src/xattrfds.c` (F4-05) | `fgetxattr`, `fsetxattr`, `fremovexattr` (O_SYMLINK fd fallback), `flistxattr`, `listxattr` | Darwin `O_SYMLINK` descriptor xattr calls address the link itself; Darling's `O_SYMLINK` is Linux `O_PATH|O_NOFOLLOW` where they fail `EBADF`, so the interposer resolves the fd path with `F_GETPATH` and calls the path xattr API with `XATTR_NOFOLLOW`; the private `com.apple.compat.*` attributes are hidden from the guest xattr list | Darling `libsystem_kernel` fcntl/open `O_SYMLINK` conversion and `xattr_store` descriptor handling | `O_SYMLINK` descriptors accept `fgetxattr`/`fsetxattr`/`fremovexattr` with Darwin symlink semantics and no private compatibility attributes remain to hide; then delete `src/xattrfds.c` and this row (test IDs: `fs_transfer::macos::immutable_objects_are_published_before_they_are_locked`, `fs_transfer::tree::tree_preserves_bytes_symlinks_and_hardlink_groups`, `fs_transfer::policy::generated_top_level_policy_matrix_matches_the_logical_model`) |
| `src/clone.c` (F4-05) | `fclonefileat`, `clonefileat`, `clonefile` | Darwin `clonefile` semantics: uses Linux `FICLONE` if the host filesystem supports reflink, otherwise creates the destination and copies every data byte plus the `com.apple.ResourceFork` attribute; Darling's existing `fclonefileat` always returns `ENOTSUP` on ext4/overlay hosts and even a working `FICLONE` omits the resource fork | Darling's clonefile emulation (`libsystem_kernel/misc/clonefile.c`) and the Darlingserver/host filesystem | Darling's `fclonefileat` carries all Darwin clone metadata (xattrs, resource fork, ACL, flags, times) on success and the hosted runner filesystem supports reflink (or the test workload moves to a reflink-capable volume); then delete `src/clone.c` and this row (test ID: `fs_transfer::macos::a_clone_keeps_every_kind_of_metadata`) |
| `src/exfat.c` (F4-05) | `renameatx_np`, `posix_spawn`, `posix_spawnp`, `execv`, `execvp`, `execve` | Emulates a Darwin `hdiutil` exFAT volume that cannot hold the XSH transfer journal: `create` writes a sparse image, `attach`/`detach` mark a mountpoint directory with the hidden `com.apple.compat.exfat` attribute, `renameatx_np` reports `EXDEV` across the marked boundary and `ENOTSUP` for `RENAME_SWAP`/`RENAME_EXCL` inside it (matching exFAT's refusal of exclusive/exchange renames so `xsh-root` staging fails with `Unsupported`); also preserves the compat layer and inherited ignored-signal marker in child environments built from scratch (`posix_spawn`/`exec*` with a hermetic `envp`, as `laputa-ptytest` starts shells without `DYLD_INSERT_LIBRARIES` and those children would otherwise hang on the non-root launchd bootstrap path) | Darling `hdiutil` (DiskImages/DiskArbitration) and a guest-visible exFAT filesystem implementation; Darling's launcher/mldr keeping `DYLD_INSERT_LIBRARIES` and signal dispositions for guest-spawned children | Darling's `hdiutil create`/`attach` can create and mount an ExFAT image in the unprivileged guest, `renamex_np`/`renameatx_np` returns `EXDEV`/`ENOTSUP` through real mount boundaries, and Darling children always inherit the loaded compat layer and ignored signal dispositions without env rewriting; then delete `src/exfat.c` and this row (test IDs: `xshi_cli::copies_and_moves_reach_a_volume_that_cannot_hold_the_journal`, the `core_compat_extra::pty::*` and `xshi_parity::*` PTY scenarios) |
| `src/launchd.c` (F4-03) | `bootstrap_look_up`, `bootstrap_look_up2`, `bootstrap_look_up3` | liblaunch's bootstrap lookup when the system launchd answers `VPROC_ERR_TRY_PER_USER`: performs liblaunch's first MIG request and returns `BOOTSTRAP_UNKNOWN_SERVICE` (fast fail, as Darwin does for an absent service) instead of liblaunch's per-user retry that blocks forever in `mach_msg`; successful replies keep liblaunch's `BOOTSTRAP_PRIVILEGED_SERVER` audit check | Darling `src/launchd` (root cause: the per-user launchd inherits `DARLING_NONROOT=1` and starts as a second system launchd instead of checking in on `com.apple.launchd.peruser.<uid>`; patch proposed in `runtime/mach-bootstrap/darling-patch/0001-launchd-per-user-launchd-in-non-root-mode.patch`) | per-user launchd checks in so lookups return without the shim; then delete `src/launchd.c` and this row |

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
