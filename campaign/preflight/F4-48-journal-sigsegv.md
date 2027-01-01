# F4-48 — `xsh-root` `journal` SIGSEGV: compat lazy dlsym publication race

Status: root cause identified and fixed in `runtime/compat/src/`; verified in a
`ctrs` Ubuntu 24.04 container against `runtime-dev-aa590ee8` and the pinned
`df05e890` xsh-root binaries. No frozen corpus, manifest, oracle, fixture,
workflow or pin changed.

Base: accepted main `1c2d125` (default runtime `runtime-dev-aa590ee8`; compat
dylib before this lane `699fdeb80bbd3d16873e8ebe2bf0351828006b3790ab843486027a0a4af61d78`).

## 1. Symptom

The `xsh.suite.crate.xsh-root.v1` `journal` libtest binary intermittently exits
`139` (SIGSEGV) right after printing `running 3 tests` with no test result line
and no Rust panic (matrix run 53096012659 on 24.04; F4-14 `lib_journal` attempt
9/30 on 24.04; F4-47 observed the same on the pre-F4-47 compat baseline in a
container). The three tests start concurrently (default libtest threads), and
the first syscall set each test makes is
`tempfile::tempdir` → `open`/`mkdir` → `fstatat`/`fstat` → `renameatx_np`.

## 2. Root cause — one-pointer sentinel for a multi-symbol lazy dlsym table

Every compat wrapper resolves its `RTLD_NEXT` symbols lazily on first use.
Several files use the **first** resolved pointer as the "already resolved"
sentinel for a table of several pointers, for example `src/fsmeta.c`:

```c
static int compat_meta_resolve(void) {
    if (real_stat != NULL)
        return 0;
    real_stat = dlsym(RTLD_NEXT, "stat");
    real_lstat = dlsym(RTLD_NEXT, "lstat");
    ...
    real_fgetxattr = dlsym(RTLD_NEXT, "fgetxattr");
    ...
}
```

When two guest threads enter the table for the first time, another thread can
observe `real_stat != NULL` and return `0` from `compat_meta_resolve()` while
the remaining pointers (for example `real_fgetxattr`) are still NULL. The
wrapper then calls the NULL pointer: `pc = 0x0`, `addr = 0x0`, `SIGSEGV`
(`SEGV_MAPERR`) with no output. The same shape exists in `exfat.c`,
`xattrfds.c`, `acl.c`, `clone.c`, `locale.c` and `xsh.c`'s named-fork
resolver.

### 2.1 Crash-site evidence (diagnostic compat build, baseline sources)

A diagnostic copy of the baseline dylib printed the fault context from the
compat SIGSEGV path (`pagesize.c` handler) for `race_probe`:

```
COMPAT_DIAG signo=11 code=2 addr=0x0 pc=0x0 lr=0x300008320 fp=0x5190838b0 sp=0x519083440 base=0x30000bba4 init=0x0
```

`base` is `&compat_segv_handler` (`nm` offset `0xbba4`), so the image base is
`0x300000000` and the link register `lr - base = 0x8320`. In the same dylib
`nm -n` / `llvm-objdump` show offset `0x8320` is the instruction after
`0x831c blr x8` inside `_compat_birthtime_apply_fd` (`src/fsmeta.c`), where
`x8` was loaded from `0x28cb8` = fsmeta's static `real_fgetxattr`. The
faulting call was therefore `real_fgetxattr(...)` with `real_fgetxattr == NULL`
after `compat_meta_resolve()` returned success because another thread had set
`real_stat`.

This also explains the timing dependence: the crash needs one thread in the
initialization window and another entering the same table after the first
store but before the later ones (staggered arrivals). Perfectly simultaneous
arrivals all see NULL and each completes the assignments, which is why the
crash is intermittent per process and load/scheduler sensitive.

## 3. Fix

New `runtime/compat/src/compat_once.h` provides a small publish protocol for
lazy symbol tables:

- `compat_once_ready()` is one acquire load (`word == READY`).
- `compat_once_begin()` uses a single 64-bit word holding
  `(pid << 2) | state`; a CAS elects one initializer, other threads of the
  same process wait (`sched_yield`) until `READY`. A fork child that inherited
  an in-progress state from a parent thread sees a different pid and takes the
  state over instead of waiting for a thread that does not exist in the child.
- `compat_once_publish()` is a release store after all table entries are
  written.

Each multi-symbol resolver now resolves its symbols into locals first, calls
`compat_once_begin()`, the elected thread writes the table entries and
publishes `READY`; the other threads return only after the release/acquire
pair, so every entry is visible before any wrapper uses it. The dlsym calls
happen before the CAS, so a thread elected by the CAS never runs `dlsym`
inside the published-state window and cannot deadlock against itself.

Applied to the multi-entry resolvers:

| file | table |
|---|---|
| `runtime/compat/src/fsmeta.c` | 15 stat/flags/xattr/readlink pointers |
| `runtime/compat/src/exfat.c` | 5 renameatx_np/xattr/openat pointers |
| `runtime/compat/src/xattrfds.c` | 8 xattr/listxattr pointers |
| `runtime/compat/src/acl.c` | 9 acl/xattr pointers |
| `runtime/compat/src/clone.c` | 8 clonefile/xattr/pread/openat pointers |
| `runtime/compat/src/locale.c` | 3 opendir/readdir/closedir pointers |
| `runtime/compat/src/xsh.c` | 2 named-fork openat/fgetxattr pointers |

Single-pointer lazy resolvers (`xsh.c` open/openat/mkdir/mkdirat, `vol.c`,
`execenv.c`, `fileio.c`, `pagesize.c`, `tty.c`, `sockets.c`, `proc.c`,
`fsnames.c`, `ownership.c`, `identity.c`) use the pointer itself as the
sentinel and are not affected; `ownership.c` checks each pointer individually.
`pagesize.c` already resolves in an initializer with atomic stores.

`libdarwin27compat.dylib` rebuilt with `sh runtime/compat/build.sh` on the
macOS 27.3 host: sha256
`3c9938e37aa9f5ec548e1493ee41fb013bffaf139f911c44b47545106a54bbce` (198,600 B,
was `699fdeb80bbd3d16873e8ebe2bf0351828006b3790ab843486027a0a4af61d78`,
198,376 B); `runtime/compat/binary.sha256` updated.

Host unit check of the protocol (`once_test.c`, clang `-O2 -Wall -Wextra
-pthread`): 16 threads race the table → `failures=0 publishers=1 ready_seen=16`;
a fork child inheriting a parent in-progress state publishes it itself →
`failures=0`.

## 4. Reproduction evidence (container `f448`, ctrs Ubuntu 24.04 arm64)

Runtime: `runtime-dev-aa590ee8` (`darling-macho.tar.xz` sha256
`88444e3b6a590f273c2a69903d4cbcbce52767a8fff758c0bbf8b22787a713e0`,
`darling-host-arm64.tar.xz` sha256
`e7bf4ddadcd9ff4de07d8f0167dc53b3757697a492b83b3b69055ca3dcff3fa3`), extracted
with `tar -xJf ... -C /` to `/opt/darling`, setuid/gid bits stripped, loader
`runtime/loader/loader.py --mode nonroot`. Frozen `df05e890` source extracted
from `campaign/cases/fixtures/buildxsh/xsh-src.tar.gz`
(sha256 `8786d24b…`); `xsh-root` test binaries, `fs_transfer` and `xsh-fs`
test binaries built on the macOS 27.3 host with Rust `nightly-2026-11-09`,
target `aarch64-apple-darwin`, profile `verification`; guest `f401_shim`
compiled from `qualification/xsh/scripts/guest_shim.c`. Baseline compat =
`699fdeb8…`, fixed = `3c9938e3…`, each loaded through `--compat-lib`.

`qualification/xsh/repro/journal_race_probe.c` (compiled `clang -target
arm64-apple-macos27.0 -O2`, run through the shim + loader) reproduces both
the isolated resolver races and the full journal loop. Earlier scratch
variants of the same shapes measured the per-process rates:

- 8-thread single process (staggered threads: `open` ×2, `fstatat`, `stat`,
  `renameatx_np` `RENAME_SWAP`): baseline **15/40 rc=139**.
- 8-thread `fstatat`/`stat`/`fstat` loop: baseline **3/20 rc=139**.
- 8-thread `renameatx_np` swap/excl loop: baseline **2/20 rc=139**.
- `journal_race_probe race 100 MODE` (one guest process forks 100 children,
  each 8 threads on a spin barrier; modes isolate the resolver): baseline
  - mode 0 (fsmeta only): **1/100** children died by `signal 11`,
  - mode 1 (exfat only, parent initialized fsmeta before fork): **12/100**
    children died by `signal 11`,
  - mode 2 (combined, journal test shape): **49/100** children died by
    `signal 11`;
  fixed `3c9938e3…`: **0/100, 0/100, 0/100** children died by a signal.

The `f401_shim`/loader runs used the same invocation as the flake probe
(`--env XSH_CODEGEN=llvm --env XSH_DEV_LINKER=system --env
SSL_CERT_FILE=/etc/ssl/cert.pem`). A loader run is:

```sh
python3 runtime/loader/loader.py --runtime-root /opt/darling \
  --compat-lib <compat>/bin/libdarwin27compat.dylib --case-dir <case> \
  --timeout 600 --mode nonroot --env XSH_CODEGEN=llvm \
  --env XSH_DEV_LINKER=system --env SSL_CERT_FILE=/etc/ssl/cert.pem \
  -- ./bin/f401_shim /Volumes/SystemRoot<case>/bin/journal_race_probe \
  loop /Volumes/SystemRoot<case>/bin/journal 200
```

### 4.1 `journal` binary loops

`journal_race_probe loop <journal-binary> 200` (source in
`qualification/xsh/repro/journal_race_probe.c`) forks and execs the frozen
`journal` libtest binary once per run inside one guest (fresh process image
and fresh compat lazy state per run, each `journal` run creates its own
`tempfile::tempdir` in the loader-provided `TMPDIR`), recording the child's
signal/exit status:

| compat | runs | signaled (SIGSEGV) | failed |
|---|---|---|---|
| baseline `699fdeb8…` | 200 | **28** (`run N signal 11`) | 0 |
| fixed `3c9938e3…` | 200 | **0** | 0 |

The crash rate (14%) is higher than the matrix's occasional 1/30 because the
guest loop schedules the three libtest threads back to back; the crashed runs
are the same first-syscall race (the same baseline loop crashes `race_multi2`
children and the broader `race_probe` at 15/40). The fresh-prefix loader probe
(`f4-flake-probe.yml -f probes=lib_journal -f repeat=60`, both runners) is
recorded in §5.3.

## 5. Verification

### 5.1 `xsh.suite.crate.xsh-root.v1` (all five binaries)

Container `f448`, fixed compat `3c9938e3…` (and baseline `699fdeb8…` for
comparison):

| binary | baseline | fixed |
|---|---|---|
| `xsh_root` (lib) | 6 passed / 0 failed | 6 passed / 0 failed |
| `journal` | 3 passed / 0 failed | 3 passed / 0 failed |
| `mutation` | 14 passed / 0 failed | 14 passed / 0 failed |
| `security` | 8 passed / 0 failed | 8 passed / 0 failed |
| `thread_limit` | 0 passed / 0 failed | 0 passed / 0 failed |
| total | **31 passed / 0 failed** | **31 passed / 0 failed** |

### 5.2 Nearby sanity

All in container `f448`, fixed compat `3c9938e3…` unless noted:

| check | baseline `699fdeb8…` | fixed `3c9938e3…` |
|---|---|---|
| `xsh.suite.scripts.stdlib.v1` files `tests/xsh/stdlib/fs_prims.xsh` + `tests/xsh/stdlib/path.xsh` (`xsht test --jobs 4`) | 58 passed / 0 failed / 5 skipped | **58 passed / 0 failed / 5 skipped** |
| `xsh.suite.crate.xsh-fs.v1` binaries `xsh_fs` + `discover` + `planned` + `remove` + `newest` + `stale` | **55 passed / 0 failed** | **55 passed / 0 failed** (`xsh_fs` 16, `discover` 8, `planned` 14, `remove` 8, `newest` 2, `stale` 7) |
| `xsh.suite.rust.fs_transfer.v1` binary | 84 passed / 1 failed | **84 passed / 1 failed** (identical) |

The single `fs_transfer` failure is `engine::sync_overlap_is_rejected_for_operand_aliases`
(`tests/fs_transfer/engine.rs:1436`: got `NotFound`, expected `InvalidInput`)
and occurs identically on the baseline and fixed compat in this container
(Ubuntu 24.04); F4-47 recorded 85/0 on Ubuntu 26.04 with both baselines, so it
is a pre-existing container/environment difference and not a regression from
this change. Every other `fs_transfer` ID passes on both compat versions.

### 5.3 Hosted `f4-flake-probe.yml` `lib_journal` on both runners

Run [53102893225](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/53102893225)
on branch `lane/f4-48-journal-crash` at `469edbb` (`-f probes=lib_journal -f
repeat=60`, fixed compat `3c9938e3…`): both jobs passed — `ubuntu-24.04-arm`
in 9m33s, `ubuntu-26.04-arm` in 9m18s.

Artifact `f4-flake-probe-<runner>-53102893225/lib_journal/results.json`:

| runner | attempts | `rc` distribution | failed attempts | per-attempt result |
|---|---|---|---|---|
| `ubuntu-24.04-arm` | 60 | `{0: 60}` | none | `3 passed; 0 failed` ×60 |
| `ubuntu-26.04-arm` | 60 | `{0: 60}` | none | `3 passed; 0 failed` ×60 |

F4-14's baseline `lib_journal` probe (run 52519342465, 30 attempts per runner)
had 1/30 `rc 139` on 24.04 and 0/30 on 26.04; the fixed branch has 0/120
across both runners.

## 6. Files changed

- `runtime/compat/src/compat_once.h` (new)
- `runtime/compat/src/acl.c`, `clone.c`, `exfat.c`, `fsmeta.c`, `locale.c`,
  `xattrfds.c`, `xsh.c`
- `runtime/compat/bin/libdarwin27compat.dylib`, `runtime/compat/binary.sha256`
- `qualification/xsh/repro/journal_race_probe.c` (new standalone probe; not
  wired into `flake_probe.xsh`)
- `campaign/preflight/F4-48-journal-sigsegv.md`

## 7. Next steps

- Coordinator: merge this lane; re-gate the default matrix; existing
  `xsh.suite.crate.xsh-root.v1` `journal` flake should be gone with no runtime
  artifact rebuild (compat dylib only).
- The `runtime/compat/README.md` row for the lazy-resolution policy is not in
  this lane's owned paths; coordinator can note the `compat_once.h` protocol.
