# F4-43 — `fs_prims.xsh` reflink clone errno across volumes and off APFS (lane F4-43)

Role: close
`xsh.suite.scripts.stdlib.v1::tests/xsh/stdlib/fs_prims.xsh::test_copy_file_clone_reports_the_kernel_errno_across_volumes_and_off_apfs`
(F4-20 triage row "`scripts.stdlib` — `fs_prims.xsh::test_copy_file_clone_reports_the_kernel_errno_across_volumes_and_off_apfs`";
default matrix run 53056824460, `xsh.suite.scripts.stdlib.v1` 1425 passed / 4 failed / 230 skipped on both
runners). Owner paths: `runtime/compat/src/clone.c`, `runtime/compat/src/exfat.c`,
`runtime/compat/bin/libdarwin27compat.dylib`, `runtime/compat/binary.sha256`, this document.

Status: compat fix implemented and built; container verification recorded below.

## 1. Expected Darwin semantics (frozen test)

`tests/xsh/stdlib/fs_prims.xsh::test_copy_file_clone_reports_the_kernel_errno_across_volumes_and_off_apfs`
(pinned `df05e890`) creates an HFS+ volume through `hdiutil create -size 8m -fs HFS+ …` and
`hdiutil attach -nobrowse -mountpoint <root>/mount <root>/volume.dmg`, then checks:

- `copy_file(source, mount/other, reflink: "always")` fails with `errno == 18` (EXDEV: the
  clone cannot cross the volume boundary) and leaves nothing behind;
- `copy_file(source, mount/other, reflink: "auto")` succeeds with `method == "read_write"` and
  `reflink_error.errno == 18`;
- `copy_file(mount/other, mount/inside, reflink: "always")` fails with `errno == 45` (ENOTSUP:
  HFS+ cannot hold a clone) and leaves nothing behind;
- `copy_file(mount/other, mount/inside, reflink: "auto")` succeeds with `method == "read_write"`
  and `reflink_error.errno == 45`.

On the native macOS 27.3 oracle host the same sequence gives those four answers (probe below).
XSH's `copy_file` (`src/modules/fs/prims.rs`) implements `reflink: "always"` as a single
`fclonefileat` and `"auto"` as an `fclonefileat` attempt that records the kernel errno in
`reflink_error` and falls back to copying.

## 2. Baseline gap

The compat layer emulates Darling's `hdiutil` (which only knows `attach`/`detach`) as a marked
directory: `hdiutil create` writes a sparse image and `hdiutil attach` sets the private xattr
`com.apple.compat.exfat` on the mountpoint for any `-fs` (`src/exfat.c`), so `renameatx_np`
reports the EXDEV/ENOTSUP behavior of an exFAT journal volume. `src/clone.c`'s `fclonefileat`
ignored that marker entirely: it ran the Linux `FICLONE` attempt and treated EXDEV/ENOTSUP as
copyable (the fallback copy then succeeded), so `reflink: "always"` silently produced a copy
across the emulated volume boundary and inside the HFS+ volume, and `reflink: "auto"` reported
`reflink_error == null`. The HFS+ volume was also indistinguishable from exFAT.

## 3. Fix

### 3.1 `src/exfat.c` — record the hdiutil filesystem type

- `compat_hdiutil_run` resolves the real xattr symbols first (the helpers below read and write
  the private attributes).
- `hdiutil create` parses `-fs` and stores the filesystem name (`HFS+` when `-fs` is absent) in a
  new private xattr `com.apple.compat.volume.type` on the image file.
- `hdiutil attach` reads that attribute from the image (default `HFS+` for an image without it),
  sets `com.apple.compat.exfat` on the mountpoint as before, and copies the filesystem name to
  `com.apple.compat.volume.type` on the mountpoint (rolling back the marker if the second xattr
  fails).
- `hdiutil detach` removes both attributes. `renameatx_np` behavior is unchanged.

### 3.2 `src/clone.c` — volume-aware clone refusals

`compat_clone_file` (the shared body of `fclonefileat`, `clonefileat` and `clonefile`) now
resolves the containing marked hdiutil volume of the source file's parent directory and of the
destination path's parent directory (walking `..` up to the filesystem root, checking
`com.apple.compat.exfat`, reading `com.apple.compat.volume.type` from the first marked
directory). The destination parent is derived from `openat(dst_dir, parent)` (or
`AT_FDCWD` for an absolute path); the source parent is derived from the descriptor path
(`fcntl(F_GETPATH)` with a `/proc/self/fd` `readlink` fallback). Unmarked paths keep the
existing emulated-APFS behavior (`FICLONE` when supported, copy plus resource-fork fallback).

When either side is inside a marked volume:

- both sides must be inside the same marked volume (same stored mountpoint id); otherwise the
  clone fails with `EXDEV` before creating the destination;
- inside that volume the filesystem type must allow clones (`apfs`, case-insensitive; HFS+,
  ExFAT and unrecorded types do not); otherwise the clone fails with `ENOTSUP` before creating
  the destination.

Because the refusal happens before `fclonefileat`/destination creation, `reflink: "always"`
returns the Darwin errno and leaves no destination file, and `"auto"` records the same errno in
`reflink_error` and falls back to its normal copy (`read_write`). Symlink policy: the source
descriptor and the destination parent are followed (the destination's final component is the
clone target as in `clonefile(2)`); the supported target is the Linux arm64 guest
(`arm64-apple-macos27.0` guest objects compiled by `build.sh`).

## 4. Build

`sh runtime/compat/build.sh` (clang, target `arm64-apple-macos27.0`) on the macOS host:

- `runtime/compat/bin/libdarwin27compat.dylib` sha256
  `92c6aaced4c95deec56260c6cc3a524d263922e80b17dcdafc646b430bd21362` (was
  `0119e42087eabd8d3146976cd611ca576e7f6308df71a2258985514fa5638edd`), recorded in
  `runtime/compat/binary.sha256`. The verification runs below used the lane-only build
  `92c6aaced4c95deec56260c6cc3a524d263922e80b17dcdafc646b430bd21362`; after merging `main`
  (F4-39 `vol.c`/`fsmeta.c`, F4-40 `termios.c`/`tty.c`/`xsh.c`, F4-42 `run_suite.py`), the
  combined `build.sh` rebuild is sha256
  `ed9b0ccd014bc2a01bac1c7a62241c72fe8983d9afe0459609a17cae8e83530e` (source tree contains
  this lane's `clone.c`/`exfat.c` plus the other lanes; the coordinator owns the final
  rebuild after all compat lanes merge).

## 5. Verification

### 5.1 Native macOS 27.3 oracle probe

`clone_volume_probe.c` (guest probe rebuilt for the container; native arm64 host build run first on
this macOS 27.3 host as the oracle): creates an HFS+ volume and an APFS volume through the real
`hdiutil create/attach`, then runs `fclonefileat` with no compat library loaded:

```
PASS in_volume_apfs_unmarked rc=0 errno=0
PASS cross_volume_to_hfs rc=-1 errno=18
PASS same_volume_hfs_clone rc=-1 errno=45
PASS same_volume_apfs_clone rc=0 errno=0
PASS cross_volume_from_apfs rc=-1 errno=18
checks=5 failures=0
```

### 5.2 Container `f443` (`ctrs`, ubuntu:26.04 arm64, kernel 7.3.7, user `runner` uid 1001)

Runtime: pinned release `runtime-dev-3d0876c7` (`darling-macho.tar.xz` sha256 `87bcef81…`,
`darling-host-arm64.tar.xz` sha256 `857f9202…`) extracted to the container root; loader
`runtime/loader/loader.py --mode nonroot`; `/Volumes/SystemRoot -> /`; fresh prefix per case;
pinned XSH verification binaries built from the frozen `xsh-src.tar.gz` (`xsh` sha256
`03e71595…`, `xsht` sha256 `e16de47c…`) with the guest shim at the baked source root. Baseline
compat `0119e420…` (main) against this lane's `92c6aace…`.

Clone volume probe (the same five `fclonefileat` checks, guest HFS+/APFS volumes via the compat
`hdiutil`):

| probe | baseline `0119e420…` | this lane `92c6aace…` |
|---|---|---|
| `in_volume_apfs_unmarked` | PASS rc=0 | PASS rc=0 |
| `cross_volume_to_hfs` | FAIL rc=0 errno=0 (want -1/18) | **PASS rc=-1 errno=18** |
| `same_volume_hfs_clone` | FAIL rc=0 errno=0 (want -1/45) | **PASS rc=-1 errno=45** |
| `same_volume_apfs_clone` | PASS rc=0 | PASS rc=0 |
| `cross_volume_from_apfs` | FAIL rc=0 errno=0 (want -1/18) | **PASS rc=-1 errno=18** |
| totals | checks=5 failures=3 | **checks=5 failures=0** |

`xsht test --jobs 1 --exact-id
tests/xsh/stdlib/fs_prims.xsh::test_copy_file_clone_reports_the_kernel_errno_across_volumes_and_off_apfs`
(the frozen test):

- baseline compat `0119e420…`: `FAILED 151ms` —
  `AssertionError.Failed: assertion failed: crossing is Err(_): evaluated to false`
  (0 passed; 1 failed; 0 skipped), the F4-20 triage row and matrix 53056824460 failure;
- this lane `92c6aace…`: **`ok 123ms` — `1 passed; 0 failed; 0 skipped`**, event
  `case_finished outcome=passed`.

Full `tests/xsh/stdlib/fs_prims.xsh` file on this lane compat (`xsht test --jobs 1`):
**`45 passed; 0 failed; 5 skipped`** (event stream `run_finished counts={passed:45, failed:0,
skipped:5}`; the skips are the environment-guarded IDs, e.g. `cross_device_fallback requires
Linux tmpfs` and `the filesystem reports no holes`). The nearby clone/reflink tests all pass:
`test_copy_file_reflink_clones_or_fails_with_an_errno`,
`test_copy_file_reflink_clones_on_apfs_and_keeps_destination_semantics`,
`test_copy_file_auto_clone_respects_sparse_and_existing_destination`,
`test_copy_file_clone_copies_only_the_creation_mode`,
`test_copy_file_clone_declines_flagged_source`,
`test_copy_file_clone_declines_immutable_source`,
`test_copy_file_reflink_always_reports_the_kernel_errno_for_devices`.

Evidence paths (scratch, disposable): `.work/tmp/probe/clone_volume_probe.c`,
`.work/tmp/f443-evidence.txt` (captured probe/exact-ID logs). Container `f443` was removed after
the runs.

## 6. Re-gate inputs

- Compat dylib: `runtime/compat/bin/libdarwin27compat.dylib` sha256
  `92c6aaced4c95deec56260c6cc3a524d263922e80b17dcdafc646b430bd21362` (was
  `0119e42087eabd8d3146976cd611ca576e7f6308df71a2258985514fa5638edd`); changed files
  `runtime/compat/src/clone.c` and `runtime/compat/src/exfat.c` (no fork, runtime, corpus,
  fixture, manifest, oracle, evaluator or workflow change).
- After merge to `main`, the standard matrix gate re-runs both runners: the expected fixed ID is
  `xsh.suite.scripts.stdlib.v1::tests/xsh/stdlib/fs_prims.xsh::test_copy_file_clone_reports_the_kernel_errno_across_volumes_and_off_apfs`
  (stdio counts `xsh.suite.scripts.stdlib.v1` 1425/4/230 → 1426/3/230 expected if the other
  three documented stdlib IDs stay); no new runtime artifact is needed.
- Coordinator note for `runtime/compat/README.md` and `campaign/preflight/compat-convergence.md`:
  the `src/exfat.c` row should record the new `com.apple.compat.volume.type` attribute (`hdiutil
  create` records `-fs`, default `HFS+`; `attach` marks the mountpoint) and the `src/clone.c` row
  should record the volume-aware refusal (`EXDEV` across marked hdiutil volumes, `ENOTSUP`
  inside a marked volume whose filesystem is not APFS; unmarked paths keep emulated-APFS
  behavior).

## 7. Residual scope

- The emulated volume is still a directory, so the clone refusal is a compat policy layer, not a
  mount boundary: any guest path under a marked mountpoint inherits the volume id by upward
  walk; a symlink or hard link into the mountpoint is classified by its resolved parent, not by
  the descriptor's filesystem tree. The `hdiutil attach` marker survives until `detach`,
  matching the emulated-volume lifetime already used for `renameatx_np`.
- Only the `hdiutil` `-fs` name is classified; `APFS` (case-insensitive) is the only cloneable
  emulated type, every other name (including `HFS+`, `ExFAT`, absent) is `ENOTSUP`, as Darwin's
  clonefile refuses HFS+/exFAT clones with `ENOTSUP`.
- `openat`/parent resolution for the source descriptor uses `fcntl(F_GETPATH)` with a
  `/proc/self/fd` `readlink` fallback; the host container probe confirms `F_GETPATH` returns
  `/private/tmp/...` while `readlink` returns the prefix path, and both include the mountpoint
  directory component the upward walk needs.
- No symlink-specific reflink policy was changed; destination final-component following stays as
  in base `src/clone.c`.
