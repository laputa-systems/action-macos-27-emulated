# F4-45 — devfs-absent nodes in metadata calls (lane F4-45)

Role: fix the regression the F4-40 `/dev` masking introduced in the default-action matrix on main
`6f8bea10875d2688f35af0beec68cc6a82d0f3af` (run **53072126202**, both runners): `xsh.suite.scripts.stdlib.v1`
went from 1425 passed / 4 failed / 230 skipped to **1426 / 3 / 230** with three new failures
(`tests/xsh/stdlib/fs_prims.xsh::test_copy_file_reflink_always_reports_the_kernel_errno_for_devices`,
`tests/xsh/stdlib/fs_prims.xsh::test_copy_file_streams_to_devices_without_truncating_or_claiming_holes`,
`tests/xsh/stdlib/io.xsh::test_io_flush_stdout_reports_full_device`).

## 1. Root cause

F4-40 (`runtime/compat/src/tty.c` `compat_devfs_check_open`, called from `open`/`openat` in
`src/xsh.c`) presents Darwin's `/dev` view by refusing `open` on the Linux-only nodes
`full`, `shm`, `mqueue`, `core` (`ENOENT`, or `EPERM` for `O_CREAT`) and translating
`/dev/ttysNNN` to `/dev/pts/N`. It did not interpose the metadata calls (`stat`, `lstat`,
`fstatat`, `access`) — F4-40 documented this as a residual because `src/fsmeta.c` and
`src/vol.c` belonged to F4-39 at the time.

So in the guest `stat("/dev/full")` still succeeded with a character device, and the three frozen
tests above — which guard their `/dev/full` branch with `p"/dev/full".exists()` (`std::fs::metadata`,
i.e. `stat`) — took the branch, opened `/dev/full` (now refused with `ENOENT`/`EPERM` instead of
the Linux node's `ENOSPC` behaviour) and failed. On the macOS 27.3 oracle `/dev/full` does not
exist (devfs), so `test_io_flush_stdout_reports_full_device` is **skipped** ("/dev/full is
unavailable") and the two `fs_prims.xsh` tests pass without entering their `/dev/full` branch
(`campaign/cases/oracle/xsh.suite.scripts.stdlib.v1.json` `per_test`).

## 2. Fix

- `runtime/compat/src/tty.c`: new `compat_devfs_check_meta(path, out, out_size)` sharing the F4-40
  node list: returns `-1` (`ENOENT`) for `/dev/full`, `/dev/shm`, `/dev/mqueue`, `/dev/core`
  and any path beneath them; `1` with `/dev/ttysNNN` translated to `/dev/pts/N`; `0` otherwise.
- `runtime/compat/src/fsmeta.c`: `stat`, `lstat` and `fstatat` call the check before resolving
  the volume path (a masked node reports `ENOENT` like devfs; a translated `/dev/ttysNNN` is
  stat'ed as its devpts node). `fstat` on an already-open fd is unchanged.
- `runtime/compat/src/vol.c`: `access` calls the same check before the hidden-path test.
- Rebuilt `runtime/compat/bin/libdarwin27compat.dylib` with `sh runtime/compat/build.sh` on the
  macOS 27.3 host: sha256 `9a96a756f7f2240a352ef17e587d90e25ff3752910ef80e2dd793c0cb6ab7586`
  (was `53d1fe30fd49ed3bf6a9b40708dc4fad54d5695ade58bfecab52013543cd7be7`), `binary.sha256`
  updated.

No frozen corpus, manifest, oracle, fixture or evaluator file changed. The `open` masking and
`/dev/ttysNNN` open translation from F4-40 are unchanged; the F4-40 parity IDs keep their open
behaviour (`open(/dev/full, O_CREAT)` → EPERM, `O_WRONLY` → ENOENT).

## 3. Verification

Hosted diagnostic (`f4-xsh-debug.yml` run **53082657368** on `lane/f4-45-devfs-meta` at `12e05d4`,
ubuntu-26.04-arm, pinned `runtime-dev-3d0876c7`, forked runtime not used): `xsh.suite.scripts.stdlib.v1`
with selector `tests/xsh/stdlib/fs_prims.xsh tests/xsh/stdlib/io.xsh` → **56 passed / 0 failed /
6 skipped** (rc 0). The three IDs from the 6f8bea1 matrix now match the oracle `per_test`:
`test_io_flush_stdout_reports_full_device` → **skipped** ("/dev/full is unavailable", as on
macOS 27.3), `test_copy_file_streams_to_devices_without_truncating_or_claiming_holes` → **passed**,
`test_copy_file_reflink_always_reports_the_kernel_errno_for_devices` → **passed**.

Re-gate inputs: compat dylib sha256 `9a96a756f7f2240a352ef17e587d90e25ff3752910ef80e2dd793c0cb6ab7586`
(the coordinator rebuilds after merging). No fork, runtime, fixture, manifest, oracle or evaluator
change. Expected matrix effect: `xsh.suite.scripts.stdlib.v1` 1426/3/230 → 1429/0/230 on both
runners (the 4 IDs F4-39/42/43/44 fixed stay fixed, the 3 regression IDs return to the oracle).

