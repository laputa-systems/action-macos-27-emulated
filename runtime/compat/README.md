# runtime/compat — Darwin 27 compatibility policy layer

Status: F2/F3 component (transitional; see `campaign/preflight/compat-convergence.md`). `bin/libdarwin27compat.dylib` is a small ARM64 Mach-O compatibility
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
| `src/pagesize.c` | 16 KiB guest page semantics on the 4 KiB Linux host: `mmap` length/offset/hint/MAP_FIXED alignment, file-mapping zero-filled tail of the last 16 KiB page, `mprotect`/`munmap` 16 KiB alignment and rounding, and Darwin arm64 protection-fault `SIGBUS` reporting (`SEGV_ACCERR` → `SIGBUS`) | principal review opinion 2; tested by `cli.pagesize.mmap_alignment.v1`, `cli.pagesize.mprotect_boundaries.v1`, `cli.pagesize.munmap_rounding.v1`, `cli.pagesize.file_mmap_tail.v1` |
| `src/termios.c` | `tcgetattr` on a PTY master returns `-1`/`ENOTTY` and `isatty` on a PTY master returns `1` (Darwin behavior; Darling's `isatty` relies on the guest `ioctl(FIODTYPE)` answer, which disagreed on the hosted runners); slave and other descriptors pass through | F2-02; tested by `cli.process.pty.v1` and `runtime/process/tcgetattr_sanity.c` |
| `src/dns.c` | `getaddrinfo` resolves numeric hosts, names from the guest `/etc/hosts` (services from `/etc/services`), and other names with an in-process DNS client parsing `/etc/resolv.conf` (A/AAAA over UDP with TCP fallback, search list, `EAI_NONAME`/`EAI_AGAIN`); `AI_NUMERICHOST`/numeric and invalid inputs are unchanged | `runtime/network/README.md` (F2-05, F3-03) |
| `src/xsh.c` | `getpwuid`/`getpwnam` from the guest `/etc/passwd` (Darling's Directory Services lookup blocks on a non-root Mach bootstrap lookup), and `open`/`openat` clear `O_NOFOLLOW` for `/dev/fd` only (Darling's `/dev/fd` is a symlink) | F2-07; tested by the five `cli.xsh.*` cases; see `qualification/xsh/README.md` |
| `src/tls.c` | `gmtime`/`gmtime_r`/`localtime`/`localtime_r`/`timegm`/`tzset`: calendar conversion and TZIF v1/v2 zone data, avoiding Darling `libsystem_c` `gmt_init` → `notify_register_check` → `bootstrap_look_up2` which blocks in the non-root guest and stalled TLS certificate validation; certificate verification still uses the guest CA bundle with no bypass | `runtime/network/README.md` (F3-03) |

Limitations kept visible: the layer reaches guest code through the Darling runtime's flat
namespace, so it also intercepts library calls inside the guest; protections and mapping state are
enforced at 16 KiB granularity only for mappings created through this layer (Darling-internal
mappings made before the layer loads keep host 4 KiB semantics). No Apple content is used.

`binary.sha256` records the committed dylib digest written by `build.sh`. Workers edit
`src/*.c` in their own scope and rebuild with `sh runtime/compat/build.sh`; the coordinator owns
`bin/libdarwin27compat.dylib`, `binary.sha256` and the loader wiring.
