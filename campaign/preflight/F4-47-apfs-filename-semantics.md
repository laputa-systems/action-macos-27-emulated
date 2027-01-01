# F4-47 — APFS filename semantics (lane F4-47)

Status: the invalid-UTF-8 filename divergence (A) is fixed in the campaign compat dylib and
verified on the macOS 27.3 host and in a Linux container; the 255-character name length
divergence (B) is recorded as a known host-filesystem semantic gap with probe evidence. No
frozen corpus, manifest, oracle, fixture, evaluator, workflow or pin changed.

## 1. Remaining `scripts.top` divergence (A)

The macOS 27.3 oracle (`campaign/cases/oracle/xsh.suite.scripts.top.v1.json`) skips 58 IDs; the
guest skipped 53 and passed 5 of them, so `xsh.suite.scripts.top.v1` reported "5 test outcomes
differ from oracle" (24.04 `scripts.top` 5238 passed / 0 failed / 53 skipped at re-gate matrix
53084759735 vs oracle 5233 / 0 / 58). The five IDs are the ones whose skip condition tests for
Darwin's EILSEQ (92) from a creation call:

| frozen ID | oracle skip reason | guest operation |
|---|---|---|
| `tests/xsh/byte-paths.xsh::test_fs_children_name_bytes_preserves_non_utf8_filename` | host filesystem rejected invalid UTF-8 filename | write `entry\xff.txt` |
| `tests/xsh/native-path-arguments.xsh::test_path_interpolation_keeps_native_filename_and_redirection_bytes` | host filesystem rejected invalid UTF-8 filename | write `source\xff name` |
| `tests/xsh/prepared-cache-policy-cli.xsh::test_raw_dynamic_module_paths_have_distinct_initializers` | the filesystem refuses file names that are not valid UTF-8 | write `plugin-\xff.xsh` |
| `tests/xsh/prepared-cache-raw-selected-resolution.xsh::test_prepared_cache_initializes_a_module_in_a_non_utf8_directory_once` | host filesystem rejected invalid UTF-8 directory name | mkdir `plugins-\xff` |
| `tests/xsh/test-selection-cli.xsh::test_selection_refuses_duplicate_discovered_ids_before_listing_or_execution` | the filesystem refuses file names that are not valid UTF-8 | write `tests/a\x80.xsh` |

The other two invalid-name oracle skips (`cli-byte-arguments.xsh::test_xsh_byte_main_opens_non_utf8_path_without_display_conversion`,
`system-report.xsh::test_system_report_pci_collection_reports_non_utf8_names_without_losing_valid_functions`)
skip unconditionally on `uname` `Darwin` and already matched in the guest.

### 1.1 macOS 27.3 host probes

Host: `Darwin sentry 27.3.0` (`sw_vers` 27.3.1, 26C91), APFS root. Scratch probes `utf8probe`,
`utf8probe2`, `utf8probe3`, `utf8probe4` ran `open`, `openat`, `creat`, `mkdir`, `mkdirat`,
`mkfifo`, `symlink`, `symlinkat`, `link`, `linkat`, `rename`, `renameat`, `renamex_np`,
`renameatx_np`, `stat`, `lstat`, `fstatat`, `access`, `unlink`, `chmod`, `utimensat`, xattrs,
`truncate`, `readlink`, `chdir`, `getattrlist` with malformed names (`a\xff`, `\xff`, `a\x80` `b`,
truncated `a\xc3`/`a\xe2\x82`, overlong `a\xc0\xaf`, surrogate `a\xed\xa0\x80`, `a\xf5\x80\x80\x80`,
`a\xfe`).

- Creation calls refuse a malformed **final** component with **EILSEQ (92)**:
  `open`/`openat` with `O_CREAT` (and `O_EXCL`), `creat`, `mkdir`/`mkdirat` (including
  `okdir/bad\xff/`), `mkfifo`/`mkfifoat`, `symlink`/`symlinkat`/`link`/`linkat` new name,
  `rename`/`renameat`/`renamex_np`/`renameatx_np` destination when the source exists.
  `open(dir/bad\xff/, O_CREAT|O_WRONLY)` reports **ENOENT** (the trailing slash makes the
  component a lookup); `open(..., O_CREAT|O_DIRECTORY)` reports **EINVAL** regardless of name.
- Lookup calls report **ENOENT (2)** for a malformed name that does not exist (`open` without
  `O_CREAT`, `stat`, `lstat`, `fstatat`, `access`, `unlink`, `rename`/`link` with a missing
  source, `chmod`, `utimensat`, xattr calls, `truncate`, `readlink`, `chdir`, `getattrlist`).
  `open(okdir/bad\xff/file, O_CREAT)` reports ENOENT for the malformed intermediate component.
- `rename`/`link` check the existing source before the new name: missing source + invalid
  destination reports ENOENT (2), existing source + invalid destination reports EILSEQ (92).
- A symlink **target** may contain invalid UTF-8 (`symlink("tar\xffget", "oklink")` succeeds);
  only the new link name is validated.
- `open` on a valid path whose symlink target has invalid UTF-8 and `O_CREAT` reports EILSEQ
  (92); the compat layer validates only the literal final component (residual, §5).

### 1.2 Invalid UTF-8 validator evidence

`runtime/compat/src/fsnames.c` validates strict RFC 3629 UTF-8 (rejects continuation-only
starts, overlong forms, UTF-16 surrogates `U+D800..U+DFFF`, values above `U+10FFFF` and
truncated sequences). Host differential probe `fsnames_diff` compared
`compat_fsname_path_refused()` with APFS `open(O_CREAT|O_EXCL)` for **33,889 names** (every
1-byte name, every 2-byte suffix of `0x80..0xff`, the boundary 3/4-byte lead/second-byte
combinations with 1–4 following bytes, and mixed/overlong/surrogate/truncated cases):
**33,803 matched; 86 mismatched**, all in one direction: well-formed UTF-8 code points that
are unassigned (Unicode category `Cn`, e.g. `U+0378`, `U+17DF`, `U+1FF9A`, `U+40000`) and
that APFS refuses with EILSEQ while the RFC 3629 validator accepts them. No malformed sequence
was accepted or valid assigned code point refused.

## 2. Fix (A)

New `runtime/compat/src/fsnames.c`:

- `compat_fsname_component()` extracts the final component (with an option to strip trailing
  slashes for `mkdir`/`mkdirat`, matching the APFS probes), `compat_fsname_utf8_valid()` is
  the strict validator, `compat_fsname_check_create()` returns `-1`/`EILSEQ` for a refused
  creation name and leaves `errno` untouched on success.
- `compat_fsname_path_refused()` and `compat_fsname_check_target()` implement the source-first
  ordering for `rename`/`link`: the destination is refused only when the existing source
  resolves (via the compat `fstatat`, so `/.vol` and devfs paths keep working; `linkat`
  passes `AT_SYMLINK_FOLLOW` through, so a dangling symlink source reports ENOENT with the
  flag and EILSEQ without it). The source probe saves and restores the caller's `errno` when
  it does not resolve.
- Wrappers for `creat`, `mkdir` (in `xsh.c`), `mkfifo`, `mkfifoat`, `symlink`, `symlinkat`,
  `link`, `linkat` resolve the real symbol with `dlsym(RTLD_NEXT, ...)` and pass valid paths
  through unchanged.

Hooks in existing sources:

- `runtime/compat/src/xsh.c`: `open`/`openat` validate when `O_CREAT` is set and `O_DIRECTORY`
  is not; `mkdir` (new wrapper) and `mkdirat` validate with trailing slashes stripped. Lookup
  paths are unchanged (Linux already reports ENOENT for a malformed nonexistent name, matching
  the macOS probe).
- `runtime/compat/src/vol.c`: `compat_two_path_call()` (`rename`, `renameat`, `renamex_np`)
  checks the translated destination against the source with the caller's dirfd (or
  `AT_FDCWD`).
- `runtime/compat/src/exfat.c`: `renameatx_np` applies the same destination check after its
  `/.vol` translation.

`libdarwin27compat.dylib` rebuilt on the macOS host with `sh runtime/compat/build.sh`:
sha256 `699fdeb80bbd3d16873e8ebe2bf0351828006b3790ab843486027a0a4af61d78`
(198,376 B; was `9a96a756f7f2240a352ef17e587d90e25ff3752910ef80e2dd793c0cb6ab7586`),
`runtime/compat/binary.sha256` updated.

## 3. Name length divergence (B) — recorded as known

`xsh.suite.crate.xsh.v1::xsh::modules::fs::tests::an_atomic_write_reaches_a_name_whose_cut_would_split_a_character`
writes to `é` × 200 = 400 UTF-8 bytes. The test is `#[cfg(target_os = "macos")]` and the
oracle passes it; the guest fails with ENAMETOOLONG (63).

### 3.1 macOS 27.3 probes

APFS limits a filename to **255 UTF-16 code units**, not 255 bytes and not 255 Unicode scalar
values:

| name | UTF-16 units | UTF-8 bytes | macOS 27.3 result |
|---|---|---|---|
| `a` × 255 / × 256 | 255 / 256 | 255 / 256 | ok / ENAMETOOLONG 63 |
| `é` (U+00E9) × 255 / × 256 | 255 / 256 | 510 / 512 | ok / ENAMETOOLONG 63 |
| `€` (U+20AC) × 255 / × 256 | 255 / 256 | 765 / 768 | ok / ENAMETOOLONG 63 |
| 😀 (U+1F600) × 127 / × 128 | 254 / 256 | 508 / 512 | ok / ENAMETOOLONG 63 |
| 127 😀 + `a` / `a` + 128 😀 | 255 / 257 | 509 / 513 | ok / ENAMETOOLONG 63 |
| `é` × 200 (the frozen test) | 200 | 400 | ok |

Linux ext4/overlay limits a component to 255 bytes, so the guest returns ENAMETOOLONG for the
400-byte test name. This is the only observed shape of the gap: valid names of >255 bytes and
≤255 UTF-16 units.

### 3.2 Why a compat-only translation layer is not warranted

A compat-only scheme would map a valid long component to a short mangled name and keep the
original bytes out of line (e.g. a private xattr or sidecar). Every path-taking Darwin entry
point would then have to translate both directions consistently — `open`/`openat`/`stat`/
`lstat`/`fstatat`/`access`/`mkdir`/`rename`/`link`/`symlink`/`unlink`/`getxattr`/`listxattr`/
`realpath`/`chdir`/`execve`/`posix_spawn`/`getcwd`/`readdir`/`opendir`, plus the `/.vol`
translation already in the layer — because a caller may observe the mangled name through any
unhooked call. `readdir` of a directory holding a mapped entry must synthesize the original
name (up to 765 bytes, fitting Darwin's `d_name`), `getcwd` and `/proc/self/fd` `readlink`
must map directories back, `rename` between mapped and unmapped names needs the mapping moved
atomically with the inode (xattr on the destination inode leaves a crash/rename window where
the mangled name is visible or lookups fail), hard links share one inode but have distinct
original names, and recursive directory renames would invalidate cached parent paths. The
layer would also be visible to programs that call syscalls directly. This is a filesystem
name-translation layer, not a small interposer fix, and a partial one would trade the frozen
ID for silent name corruption. Disposition: **recorded as a known host-filesystem divergence**
(F4-20 triage row stands); the frozen test and ID are unchanged, and the guest keeps returning
ENAMETOOLONG (63) for names over 255 bytes.

## 4. Verification

### 4.1 Host probes and unit checks

- `fsnames_test` (validator unit checks, UTF-8 boundary table): `failures=0`.
- `fsnames_diff` (differential against APFS, 33,889 names): 33,803 match; 86 unassigned
  code-points residual above.
- `fsname_probe` compiled `-target arm64-apple-macos27.0`, run natively on the macOS 27.3
  host: **0 failures** (all invalid creation calls EILSEQ 92, source-missing ENOENT 2, valid
  namespace calls pass, `é` × 200 succeeds, `U+0378` EILSEQ).

### 4.2 Container (`ctrs`, container `f447`, Ubuntu 26.04.1 arm64, kernel 7.3.7)

Runtime `runtime-dev-aa590ee8` (`darling-macho.tar.xz` sha256
`88444e3b6a590f273c2a69903d4cbcbce52767a8fff758c0bbf8b22787a713e0`;
`darling-host-arm64.tar.xz` sha256
`e7bf4ddadcd9ff4de07d8f0167dc53b3757697a492b83b3b69055ca3dcff3fa3`, extracted with
`--strip-components=2` to `/opt/runtime/darling`, setuid/gid bits stripped for `--mode nonroot`);
loader `runtime/loader/loader.py`; frozen `df05e890` `verification` products (`xsh`, `xsht`)
and `xsh` crate libtest binary built on the macOS host with Rust `nightly-2026-11-09`, target
`aarch64-apple-darwin`; guest `f401_shim` compiled on the host from
`qualification/xsh/scripts/guest_shim.c`. Baseline compat = committed
`9a96a756…`; fixed compat = `699fdeb80bbd…`.

Guest `fsname_probe` (same binary as the native oracle run):

| probe | baseline `9a96a756…` | fixed `699fdeb80bbd…` | native macOS |
|---|---|---|---|
| invalid `open O_CREAT` / `O_EXCL` / `openat O_CREAT` / `creat` | succeeds (fd) | **-1/92** | -1/92 |
| invalid `mkdir` / `mkdirat` / `mkdir` trailing slash / `mkfifo` / `mkfifoat` | succeeds | **-1/92** | -1/92 |
| invalid `symlink` / `symlinkat` / `link` / `linkat` / `rename` / `renameat` / `renamex_np` / `renameatx_np` destination | succeeds | **-1/92** | -1/92 |
| `linkat` with dangling-symlink source, invalid destination: `AT_SYMLINK_FOLLOW` / no flag | -1/2 / succeeds | **-1/2 / -1/92** | -1/2 / -1/92 |
| missing source + invalid destination (`rename`/`link`) | -1/2 | -1/2 | -1/2 |
| invalid lookup `stat`/`lstat`/`access`/`unlink`/`open O_RDONLY`/`openat O_RDONLY` | -1/2 | -1/2 | -1/2 |
| invalid `open O_CREAT` through missing parent / trailing slash | parent -1/2; trailing slash succeeds | parent -1/2; **trailing slash succeeds** (pre-existing Linux/Darling difference) | -1/2 |
| invalid `open O_CREAT\|O_DIRECTORY` | -1/22 | -1/22 | -1/22 |
| valid `open`, `stat`, `mkdir`, `mkdirat`, `symlink`, `symlinkat`, `link`, `linkat`, `rename`, `renameat`, `renamex_np`, `renameatx_np`, `mkfifo`, `mkfifoat`; errno 0 preserved | all pass | **all pass** | all pass |
| `open O_CREAT` `é` × 200 | -1/63 | **-1/63** | 0 (B, §3) |
| `open O_CREAT` `U+0378` | 0 | **0** | -1/92 (unassigned residual) |

The fixed guest probe differs from native only in the pre-existing trailing-slash `open`
row and the two documented residuals (B and the unassigned code point); baseline differs on
20 invalid-name operations.

Frozen XSH runs in the same container (compat staged via loader `--compat-lib`; `xsht test --jobs 4`):

| suite selection | baseline `9a96a756…` | fixed `699fdeb80bbd…` | oracle |
|---|---|---|---|
| `xsh.suite.scripts.top.v1` files `byte-paths.xsh native-path-arguments.xsh prepared-cache-policy-cli.xsh prepared-cache-raw-selected-resolution.xsh test-selection-cli.xsh` | 39 passed / 0 failed / 1 skipped (the 5 IDs pass) | **34 passed / 0 failed / 6 skipped** | 34 passed / 0 failed / 6 skipped |
| `xsh.suite.scripts.stdlib.v1` files `fs.xsh fs_prims.xsh path.xsh` | 110 passed / 0 failed / 8 skipped (with `.git` marker and pinned guest git staged, as `candidate_run.sh`/`run_suite.py` do) | **110 passed / 0 failed / 8 skipped** (109/1/8 before staging git, same failure `test_fs_tree_metadata_install_and_locking` = `not-a-git-repo` on both) | 110 passed / 0 failed / 8 skipped |
| `xsh.suite.scripts.stdlib.v1` files `process_script_path.xsh fs_root_methods.xsh codec-file-context.xsh sqlite.xsh` | 73 passed / 0 failed / 3 skipped | **73 passed / 0 failed / 3 skipped** | 73 passed / 0 failed / 3 skipped |
| `xsh.suite.scripts.stdlib.v1` files `unix_listen.xsh fs_root_write_atomic.xsh fs_write_mode.xsh fs_control.xsh fs_xattr.xsh path_sinks.xsh path_sinks_argv.xsh` | 42 passed / 0 failed / 1 skipped | **42 passed / 0 failed / 1 skipped** | 42 passed / 0 failed / 1 skipped |
| `xsh.suite.crate.xsh.v1` libtest full run (`--test-threads=4`) | 3679 passed / 99 failed / 17 ignored | **3679 passed / 99 failed / 17 ignored; 0 outcome differences vs baseline** | 3778 passed / 0 failed / 17 ignored |
| `xsh.suite.crate.xsh.v1::modules::fs::tests::an_atomic_write_reaches_a_name_whose_cut_would_split_a_character` alone | 0 passed / 1 failed — `File name too long (os error 63)` at `src/modules/fs.rs:4677` | **0 passed / 1 failed — same `File name too long (os error 63)`** | passed |
| `xsh.suite.rust.fs_transfer.v1` binary | 85 passed / 0 failed | **85 passed / 0 failed** | 85 passed / 0 failed |
| `xsh.suite.scripts.top.v1` files `prepared-cache-*.xsh` (17 files) | (baseline raw-file behavior covered above) | **36 passed / 0 failed / 2 skipped** | 36 passed / 0 failed / 2 skipped |
| `xsh.suite.scripts.top.v1` file `tests/xsh/run.xsh` | — | **69 passed / 0 failed / 0 skipped** | 69 passed / 0 failed / 0 skipped |
| `xsh.suite.crate.xsh-fs.v1` binaries `xsh_fs` lib + `discover` + `planned` + `remove` + `newest` + `stale` | 55 passed / 0 failed | **55 passed / 0 failed** | 55 passed / 0 failed |
| `xsh.suite.scripts.stdlib.v1` files `unix_process.xsh process.xsh` | (fixed only) | **86 passed / 0 failed / 2 skipped** | 86 passed / 0 failed / 2 skipped |
| `xsh.suite.scripts.stdlib.v1` all 20 `fs*.xsh` files except `fs_durability.xsh` (needs the staged guest `cc`) | — | **186 passed / 0 failed / 18 skipped** | 186 passed / 0 failed / 18 skipped |
| `xsh.suite.scripts.stdlib.v1` all `process*.xsh` files (11 files) | — | **111 passed / 0 failed / 24 skipped** | 111 passed / 0 failed / 24 skipped |
| `xsh.suite.scripts.stdlib.v1` all `unix*.xsh` files (5 files) | — | **88 passed / 0 failed / 7 skipped** | 88 passed / 0 failed / 7 skipped |
| `xsh.suite.scripts.stdlib.v1` all `path*.xsh` and `io*.xsh` files | — | **83 passed / 0 failed / 1 skipped** | 83 passed / 0 failed / 1 skipped |
| `xsh.suite.scripts.stdlib.v1` the remaining 102 files (everything not in the `fs*`, `process*`, `unix*`, `path*`, `io*` groups above) | — | **958 passed / 0 failed / 180 skipped** | 958 passed / 0 failed / 180 skipped |
| `xsh.suite.scripts.stdlib.v1` `fs_durability.xsh` (guest `cc` wrapper staged over the pinned Zig 0.17.1) | — | **2 passed / 0 failed / 1 skipped** | 2 passed / 0 failed / 1 skipped |
| `xsh.suite.crate.xsh-root.v1` binaries `xsh_root` lib + `mutation` + `security` + `journal` | 31 passed / 0 failed | **31 passed / 0 failed** | 31 passed / 0 failed |

The 5 IDs in the fixed `scripts.top` selector skip with the oracle's exact reasons:
`byte-paths::…` and `native-path-arguments::…` → `host filesystem rejected invalid UTF-8
filename`; `prepared-cache-policy-cli::…` and `test-selection-cli::…` → `the filesystem
refuses file names that are not valid UTF-8`; `prepared-cache-raw-selected-resolution::…` →
`host filesystem rejected invalid UTF-8 directory name`. The 6th skip in that selection is
`test-selection-cli.xsh::test_event_write_failure_preserves_failed_case_status` (`the event
write limit fixture is qualified on Linux`), also skipped in the oracle.

The container full `crate.xsh` libtest run has 99 failures on **both** baseline and fixed:
97 are test binaries built at the host checkout path (their baked `CARGO_MANIFEST_DIR` path
`/Users/josh/.../.work/tmp/xsh-src` is not staged in the guest prefix, so `lean_corpus` and
docs checks report `cannot open /Users/josh/.../formal/corpora/...: No such file or
directory`), plus the two known IDs (B above, and
`runtime::process::tests::child_close_preserves_redirection_order_and_parent_stdio`
because `/usr/bin/python3` is absent from the guest image). Zero outcomes changed between
baseline and fixed across 3,792 observed test results. The container's stdlib runs staged the
frozen guest `.git` marker (`/tmp/f4-01/xsh-src/.git`, as `candidate_run.sh` does) and the
pinned Git distribution (sha256 `05f072a8…`) so `fs.gitroot()` passes. Every probe and selection recorded in this
section was rerun on the final `699fdeb8…` dylib after the standards refinement
(`compat_fsname_check_target` errno restore and `linkat` `AT_SYMLINK_FOLLOW` ordering), with
the identical results recorded here (including 0 outcome differences against baseline across
3,792 crate tests). The final dylib's event streams match the oracle
`per_test` entries and skip reasons exactly for every selection checked: 40 `scripts.top` IDs,
38 `prepared-cache` IDs, 72 `tooling-check` IDs, 69 `run.xsh` IDs, and **all 1,659
`xsh.suite.scripts.stdlib.v1` IDs** (the 20 `fs*` files, `process*`, `unix*`, `path*`/`io*`,
the remaining 102 files and `fs_durability.xsh` with the guest `cc` wrapper staged over the
pinned Zig 0.17.1): the disjoint stdlib selections total 1,428 passed / 231 skipped, matching
the oracle entries and skip reasons with 0 mismatches. The `xsh.suite.crate.xsh-fs.v1` `indexed_scan` binary aborted with an
alternative-stack allocation failure in the shared container on both baseline and fixed
(`failed to allocate an alternative stack: Cannot allocate memory`), so its 6 IDs are not
counted as evidence here; one first container run of the `xsh-root` `journal` binary returned
rc 139 before any test line, and two reruns passed 3/3 on fixed (baseline 3/3).

### 4.3 Hosted runner check

`f4-xsh-debug.yml` run **53091725129** on `lane/f4-47-apfs-names` at `0f44c56`
(`ubuntu-26.04-arm`, `cases=xsh.suite.scripts.top.v1`, `extra_args` = the five script files
above) completed **success**. The diagnostics artifact
`f4-xsh-diag-ubuntu-26.04-arm-53091725129` reports `counts: passed 34 / failed 0 / skipped 6`
(40 selected of the 5,291 manifest IDs; `missing 5251` is that diagnostics selector's
unselected remainder), `failed_ids []`, scripts run `rc 0`, `timed_out False`, and the five
IDs above are `skipped` with the oracle reasons (`host filesystem rejected invalid UTF-8
filename` for `byte-paths` and `native-path-arguments`; `the filesystem refuses file names
that are not valid UTF-8` for `prepared-cache-policy-cli` and `test-selection-cli`; `host
filesystem rejected invalid UTF-8 directory name` for
`prepared-cache-raw-selected-resolution`). The earlier dispatch 53091441759 was cancelled
when the standards refinement changed the dylib digest; it was at `80bdb01`.

## 5. Residual and re-gate inputs

- No fork runtime artifact, corpus, manifest, oracle, fixture, evaluator or workflow change;
  the only product change is the compat dylib `699fdeb80bbd…` (`src/fsnames.c` new; hooks in
  `src/xsh.c`, `src/vol.c`, `src/exfat.c`).
- Expected matrix effect: `xsh.suite.scripts.top.v1` 5238/0/53 → **5233/0/58** on both
  runners (the 5 IDs become `skipped` with the oracle reasons). `xsh.suite.crate.xsh.v1` keeps
  the B ID failing (ENAMETOOLONG 63); no other ID changes.
- Residual compat-layer limits (recorded, not fixed): (1) valid names longer than 255 bytes
  and at most 255 UTF-16 units fail ENAMETOOLONG on the Linux host filesystem (B; the frozen
  crate.xsh test and any long-name workflow); (2) well-formed UTF-8 code points unassigned in
  macOS's Unicode tables are accepted by the layer instead of EILSEQ (86/33,889 probe cases);
  (3) `open(O_CREAT)` with a trailing slash follows Darling/Linux behavior instead of
  Darwin's ENOENT for a nonexistent path (pre-existing; both baseline and fixed succeed);
  (4) `open(O_CREAT)` through a symlink whose target has invalid UTF-8 bytes is not validated
  because the layer checks only the literal final component; (5) `mknod` is not interposed
  (macOS refused the probe with EPERM before name validation as an unprivileged user).
- Coordinator note for `runtime/compat/README.md` and
  `campaign/preflight/compat-convergence.md`: add a `src/fsnames.c` row — APFS refuses
  invalid-UTF-8 creation names with EILSEQ in `open`/`openat` (`O_CREAT`), `creat`, `mkdir`/
  `mkdirat`, `mkfifo`/`mkfifoat`, `symlink`/`symlinkat`, `link`/`linkat`, and `rename`/
  `renameat`/`renamex_np`/`renameatx_np` destinations; lookup calls stay ENOENT; the 255
  UTF-16 code-unit APFS name limit is a known Linux-host divergence.
