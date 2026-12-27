# runtime/compat — Darwin 27 compatibility policy layer

Status: F2/F3/F4 component (transitional; see `campaign/preflight/compat-convergence.md`). `bin/libdarwin27compat.dylib` is a small ARM64 Mach-O compatibility
library built from `src/` on the macOS oracle host by `build.sh` (clang, target
`arm64-apple-macos27.0`). The loader (`runtime/loader/loader.py`) stages it into every candidate
case directory as `.compat/libdarwin27compat.dylib` and runs the guest through Darling's guest
`/usr/bin/env` with `DYLD_FORCE_FLAT_NAMESPACE=1` and
`DYLD_INSERT_LIBRARIES=./.compat/libdarwin27compat.dylib`, so the compatibility layer applies to
every guest process of the campaign runtime.

The layer is an explicit, recorded compatibility policy, not a claim of full Darwin 27 equivalence:

| file | behavior | policy source |
|---|---|---|
| `src/identity.c` | aliases identity fields to the Darwin 27 epoch: `uname` sysname/release/machine (`Darwin`/`27.3.0`/`arm64`), `sysctlbyname` `kern.ostype` (`Darwin`), `kern.osproductversion` (`27.3`), `kern.osversion` (`26C62`); reports the 16 KiB guest page size for `getpagesize`, `sysconf(_SC_PAGESIZE)` and `sysctl hw.pagesize` | `campaign/preflight/owner-decisions.md` identity policy (a) and principal review opinion 2; tested by `cli.identity.alias_policy.v1` (identity fields only) and `cli.pagesize.query.v1` |
| `src/pagesize.c` | 16 KiB guest page semantics on the 4 KiB Linux host: `mmap` length/offset/hint/MAP_FIXED alignment, file-mapping zero-filled tail of the last 16 KiB page, `mprotect`/`munmap` 16 KiB alignment and rounding, and Darwin arm64 protection-fault `SIGBUS` reporting (`SEGV_ACCERR` → `SIGBUS`); the tracked-range table reclaims ranges `mincore` reports unmapped when full and never fails `mmap` for bookkeeping, leaving overflow mappings untracked | principal review opinion 2; tested by `cli.pagesize.mmap_alignment.v1`, `cli.pagesize.mprotect_boundaries.v1`, `cli.pagesize.munmap_rounding.v1`, `cli.pagesize.file_mmap_tail.v1`, and `xsh.suite.crate.xsh-fs.v1::indexed_scan::a_cancelled_scan_returns_interrupted` |
| `src/termios.c` | `tcgetattr` on a PTY master returns `-1`/`ENOTTY` and `isatty` on a PTY master returns `1` (Darwin behavior; Darling's `isatty` relies on the guest `ioctl(FIODTYPE)` answer, which disagreed on the hosted runners); slave and other descriptors pass through | F2-02; tested by `cli.process.pty.v1` and `runtime/process/tcgetattr_sanity.c` |
| `src/dns.c` | `getaddrinfo` resolves numeric hosts, names from the guest `/etc/hosts` (services from `/etc/services`), and other names with an in-process DNS client parsing `/etc/resolv.conf` (A/AAAA over UDP with TCP fallback, search list, `EAI_NONAME`/`EAI_AGAIN`); `AI_NUMERICHOST`/numeric and invalid inputs are unchanged | `runtime/network/README.md` (F2-05, F3-03) |
| `src/xsh.c` | `open`/`openat` clear `O_NOFOLLOW` for `/dev/fd` only (Darwin `/dev/fd` is a directory; Darling maps it to a symlink to `/proc/self/fd`). The F2 passwd hooks were retired in F4-03 once `src/launchd.c` unblocked Directory Services | `runtime/mach-bootstrap/README.md` (F4-03) |
| `src/launchd.c` | `bootstrap_look_up`/`bootstrap_look_up2`/`bootstrap_look_up3`: when the system launchd answers `VPROC_ERR_TRY_PER_USER`, performs liblaunch's first MIG request and returns `BOOTSTRAP_UNKNOWN_SERVICE` (fast fail, as Darwin does for an absent service) instead of liblaunch's per-user retry that blocks forever; successful replies keep the `BOOTSTRAP_PRIVILEGED_SERVER` audit check. Root cause and Darling patch in `runtime/mach-bootstrap/` | `runtime/mach-bootstrap/README.md` (F4-03) |
| `src/spawn.c` | `execve`/`execv`/`execvp`/`execvP`/`posix_spawn`/`posix_spawnp`: capture the injected `DYLD_INSERT_LIBRARIES` path, clear both loader variables from the process environment after the layer loads, and re-inject the absolute library path into children whose environment lacks it (frozen `env_clear` children otherwise hit the per-user launchd lookup hang). All other child spawns receive the same environment the oracle host gives them | `runtime/compat/README.md` (F4-07a); convergence row in `campaign/preflight/compat-convergence.md` |
| `src/proc.c` | `proc_pidinfo(PROC_PIDTBSDINFO)`: return `0` with `errno = EPERM` when the caller is not root and the target process's uid differs from the caller's euid (Darwin's full-process-record rule; `PROC_PIDT_SHORTBSDINFO` and `proc_listallpids` stay readable) | `runtime/process/README.md` (F4-07a) |

Limitations kept visible: the layer reaches guest code through the Darling runtime's flat
namespace, so it also intercepts library calls inside the guest; protections and mapping state are
enforced at 16 KiB granularity only for mappings created through this layer (Darling-internal
mappings made before the layer loads keep host 4 KiB semantics). No Apple content is used.

`binary.sha256` records the committed dylib digest written by `build.sh`. Workers edit
`src/*.c` in their own scope and rebuild with `sh runtime/compat/build.sh`; the coordinator owns
`bin/libdarwin27compat.dylib`, `binary.sha256` and the loader wiring.
