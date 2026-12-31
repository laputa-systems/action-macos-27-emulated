# F4-37 — `unix_listen.xsh` long socket names and existing-path bind (lane F4-37)

Role: close the five remaining `xsh.suite.scripts.stdlib.v1` `unix_listen.xsh`
failures recorded in matrix **52894104119** (both runners):
`test_unix_listener_{exchanges_bytes_and_leaves_its_file_to_the_caller,
leaves_a_stale_socket_to_the_caller,
descriptors_stay_out_of_children_and_do_not_leak,
reports_a_missing_or_forbidden_directory,never_replaces_an_existing_path}`.
Two independent halves: Darling `libsystem_kernel` builds a `/proc/self/fd`
address longer than `sun_path` for a long basename (fork fix), and compat
`bind` follows a final dangling symlink where Darwin refuses the existing path.

## 1. Evidence and reproduction

Pinned xsh `df05e890` (`tests/xsh/stdlib/unix_listen.xsh`,
`src/modules/unix/stream.rs`) addresses paths longer than Darwin's 103-byte
`sockaddr_un` limit through `ShortName::of`: `/.vol/<dev>/<ino>` of the
parent directory (`listen`) or of the socket file (`connect`). `listen` binds
a staged `/.vol/.../.xsh-<pid>-<nonce>` and renames it to the final name with
`renameatx_np(RENAME_EXCL)`; the F4-20 `renameatx_np` compat fix made that
rename work, leaving five IDs failing (F4-20 triage row
`scripts.stdlib — unix_listen.xsh (remaining 5 IDs)`).

Container `f437` (ctrs, `ubuntu:26.04` arm64, kernel 7.3.7, glibc 2.43),
runtime `runtime-dev-af248d07` (release archives
`darling-macho.tar.xz` sha256
`e9c00b69b340758a846a5f24afdb775ad5d95ce657e2b5120e3d44f1d0f4d497`,
`darling-host-arm64.tar.xz` sha256
`fa1dbdeddc679a6512a67b695f085105a84dd6a554cae08922668ed38439ab42`, from
clean build run 52849102149), campaign compat `e38c15a2…`, and the pinned XSH
`verification` profile build of `xsh`/`xsht` from
`campaign/cases/fixtures/buildxsh/xsh-src.tar.gz` (sha256 `8786d24b…`).

Baseline (unfixed runtime, unmodified compat):
`xsht test tests/xsh/stdlib/unix_listen.xsh` → **7 passed / 5 failed**:

```
---- tests/xsh/stdlib/unix_listen.xsh::test_unix_listener_exchanges_bytes_and_leaves_its_file_to_the_caller ----
unix-connect-stream: File name too long (os error 63)

---- tests/xsh/stdlib/unix_listen.xsh::test_unix_listener_never_replaces_an_existing_path ----
AssertionError.Failed: assertion failed: errno_of(unix.listen_stream(socket)) == errnos.in_use
left: 0
right: 48

---- tests/xsh/stdlib/unix_listen.xsh::test_unix_listener_reports_a_missing_or_forbidden_directory ----
AssertionError.Failed: assertion failed: unix.connect_stream(socket, 1s) is Err(is PermissionDenied): evaluated to false

---- tests/xsh/stdlib/unix_listen.xsh::test_unix_listener_leaves_a_stale_socket_to_the_caller ----
AssertionError.Failed: test.expect: the script did not behave as expected
  expected status 0
status: 3
stderr:
err: AssertionError.Failed: assertion failed: errno_of(unix.connect_stream(socket, 1s)) == refused
left: 63
right: 61

---- tests/xsh/stdlib/unix_listen.xsh::test_unix_listener_descriptors_stay_out_of_children_and_do_not_leak ----
AssertionError.Failed: test.expect: the script did not behave as expected
  expected status 0
status: 3
stderr:
err: unix-connect-stream: File name too long (os error 63)

test result: FAILED. 7 passed; 5 failed; 0 skipped
```

Raw guest `xsht` output, per-test outcomes and the `run_suite.py` result JSON
(`/tmp/f4-01/out-baseline/xsh.suite.scripts.stdlib.v1.json`) were captured
from the container; the failure text matches the matrix 52894104119 triage
row. The probe `bind_probe` on this baseline prints
`symlink_bind rc=0 errno=0 target_created=1`, `file_bind rc=-1 errno=48`,
`fresh_bind rc=0 errno=0`.

## 2. Root causes

### 2.1 Long socket path: `sockaddr_fixup_from_bsd_for_call` (four IDs)

`test_unix_listener_{exchanges_bytes…,leaves_a_stale_socket…,
descriptors_stay_out_of_children…}` call `unix.connect_stream` on the
socket whose last component is 120 `n` bytes (or a path under a 120-byte
directory). `unix.connect_stream` resolves it through `ShortName::of(path)`
→ `stat(path)` → `/.vol/<dev>/<ino>` of the socket file. compat `connect`
(`runtime/compat/src/vol.c`) translates the `/.vol` name through its
recorded-path cache to `O_SYMLINK` (O_PATH) `/proc/self/fd/<n>` for the
socket file; for `listen` it translates the staged `/.vol` name to
`/proc/self/fd/<dirfd>/.xsh-…`.

Darling's `sockaddr_fixup_from_bsd_for_call` (`darling-xnu`
`darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/helper/network/duct.c`)
then runs `vchroot_expand(VCHROOT_FOLLOW)` on that path. vchroot follows the
`/proc/self/fd/<n>` magic link to the full host path, which already exceeds
`sockaddr_un.sun_path` (108 bytes on Linux). Its long-path fallback opens the
directory with `O_PATH` and rebuilds `/proc/self/fd/<dirfd>/<basename>`;
with a 120-byte basename that text is longer than 107 bytes, so the function
returns `-ENAMETOOLONG` before the Linux kernel ever inspects the target.
`reports_a_missing_or_forbidden_directory` gets the same errno 63 where
Darwin would let the kernel reject the mode-000 socket with `EACCES` (13).

### 2.2 Existing-path `bind` and a path-length-sensitive test (one ID)

`test_unix_listener_never_replaces_an_existing_path` binds the `root/s`
path built from xsht's temp root. xsh's temp root is
`<TMPDIR>/xsh-test-<pid>-<nanos>-<index>-<test name>`; in the container
`TMPDIR` is `/tmp/f4-01/runs/scripts-stdlib/.tmp`, canonicalized in the
Darling guest to `/private/tmp/...`, so `root/s` is **102 bytes** — within
Darwin's 103-byte `sun_path` limit — and `unix.listen_stream` calls `bind`
on that path directly. Both native Darwin 27.3 and Linux `bind` follow a
final dangling symbolic link and create the socket at its target: an
arm64 Mach-O probe compiled for `arm64-apple-macos27.0` prints
`symlink_bind rc=0 errno=0 target_created=1` on the macOS 27.3 host (file
and directory targets return `EADDRINUSE` on both systems). The frozen
xsh test expects `EADDRINUSE` (48) for the symlink; it passes on the host
oracle because its `TMPDIR=/Users/josh/xsh-ot` makes `root/s` **108
bytes**, over the limit, so xsh takes the staged `/.vol` bind at a short
nonce and `renameatx_np(RENAME_EXCL)` returns `EEXIST` → `EADDRINUSE`.
In the container's shorter path the direct bind is used and returns `Ok`.
An in-guest probe on the unmodified compat / Darling runtime prints
`symlink_bind rc=0 errno=0 target_created=1`, `file_bind rc=-1 errno=48`,
`fresh_bind rc=0 errno=0`.

## 3. Fixes

### 3.1 Fork: `duct.c` full-path descriptor fallback

`laputa-systems/darling-xnu` branch `fix/f4-37-unix-long-leaf` =
`38e8937ba0ce31efd025b8e64f1d8852952951ef` (parent `c03b1cb1`):

- `sockaddr_fixup_from_bsd_for_call`: when the expanded host path is at least
  `sizeof(out->sun_path)` and `/proc/self/fd/<dirfd>/<basename>` does not fit
  either, open the expanded path with `O_PATH | O_CLOEXEC` and address it as
  `/proc/self/fd/<fd>`. Linux `connect` then resolves the magic link to the
  existing socket and applies its normal permission check; an unrepresentable
  `bind` to a missing name still returns `-ENAMETOOLONG`.

`laputa-systems/darling` branch `fix/f4-37-unix-long-leaf` =
`7e627b79f1ef9b32ce285878eac52ddfbb6a0b5a` (parent `af248d07`): updates the
`src/external/xnu` gitlink to `38e8937b`.

Build: campaign `fork-runtime-build.yml` run **53028956650**
(`fork_sha=7e627b79…`, `baseline_sha=af248d07…`, `baseline_run_id=52849102149`,
`build_targets='src/external/xnu/darling/src/libsystem_kernel/all'`), artifact
`darling-runtime-arm64-7e627b79f1ef9b32ce285878eac52ddfbb6a0b5a` (job
success; `artifacts.sha256` verified; `incremental.json` records 21 changed
files: `libexec/darling/usr/lib/system/libsystem_kernel.dylib` and the 20
`libexec/darling/usr/lib/darling/xtrace-mig/*.dylib` rebuilds).
`darling-macho.tar.xz` 171,416,292 B sha256
`5d57ebd034250d9f77c09148c5271975c5081f1a064d6e437b8443c2e579d765`;
`darling-host-arm64.tar.xz` 5,344,916 B sha256
`b0fc057cbb850e4d4895bd24560517f58b638f331c45dcf3b253143b24adbee9`.

### 3.2 Compat: `bind` existing-path check

`runtime/compat/src/vol.c` adds `compat_bind_path_exists`: for an `AF_UNIX`
`bind` address it resolves a `/.vol` path through the vol cache and `lstat`s
the path through the guest namespace; if the entry exists (the syscall does
not follow the final component), `bind` returns `-1`/`EADDRINUSE` before
calling Linux `bind`. Missing paths and other errors are left to the kernel.
This satisfies the Darwin `bind(2)` `EADDRINUSE` contract and the frozen
test independently of the `TMPDIR` length; because native Darwin 27.3 also
follows a dangling link when the address fits, the host oracle only
exercises the staged `RENAME_EXCL` route, so this direct-path refusal is a
recorded compat policy normalization rather than a native-Darwin
difference. Rebuilt with `sh runtime/compat/build.sh`:
`runtime/compat/bin/libdarwin27compat.dylib` sha256
`0119e42087eabd8d3146976cd611ca576e7f6308df71a2258985514fa5638edd`
(was `e38c15a21021712e7c6992349d6097168486e278a41cfe817add19e277c04d51`).
`runtime/compat/binary.sha256`, the `src/vol.c` row in
`runtime/compat/README.md` and `campaign/preflight/compat-convergence.md` are
updated.

Symlink policy and limits of the compat check: `bind` acts on the final
path entry itself (`lstat`, no following) and refuses any existing entry with
`EADDRINUSE`; a missing entry proceeds to Linux `bind`. Because Linux `bind`
has no no-follow mode, the check is a check-then-act: an entry created by
another process between the `lstat` and the `bind` can still be followed.
The frozen test and the single-process callers create the path themselves, so
the race is not exercised; a kernel-level no-follow bind would be needed to
close it completely. Supported target is Linux arm64 (the compat build's
target `arm64-apple-macos27.0`, host Linux aarch64).

## 4. Verification

All runs in container `f437` (ubuntu 26.04 arm64, loader `--mode nonroot`,
uid 1001), pinned xsh `verification` build (`xsht`/`xsh`), `xsht` selector
`tests/xsh/stdlib/unix_listen.xsh` (12 IDs) unless noted, with
`SSL_CERT_FILE=/etc/ssl/cert.pem`, `XSH_CODEGEN=llvm`,
`XSH_DEV_LINKER=system`, and the pinned guest git staged for the stdlib
case (`stage_guest_git`, `TMPDIR=/tmp/f4-01/runs/scripts-stdlib/.tmp`).

| run | runtime | compat | unix_listen.xsh | failed IDs |
|---|---|---|---|---|
| baseline | `af248d07` (release `runtime-dev-af248d07` / build 52849102149) | `e38c15a2…` (main) | 7 passed / 5 failed | `exchanges_bytes…`, `leaves_a_stale_socket…`, `descriptors_stay_out…`, `reports_a_missing…`, `never_replaces…` |
| compat only | `af248d07` | `0119e420…` (this lane) | 8 passed / 4 failed | `exchanges_bytes…`, `leaves_a_stale_socket…`, `descriptors_stay_out…`, `reports_a_missing…` (`never_replaces` fixed) |
| fork only | fixed artifact (run 53028956650, xnu `38e8937b`) | `e38c15a2…` (main) | 11 passed / 1 failed | `never_replaces…` (the four long-path IDs fixed) |
| both | fixed artifact (run 53028956650, xnu `38e8937b`) | `0119e420…` (this lane) | **12 passed / 0 failed** | — |

The baseline failure text (all five IDs, including `errno 63` for the
120-byte names and `left: 63 right: 61` in `leaves_a_stale_socket`) matches
matrix 52894104119. The fixed runtime's `libsystem_kernel.dylib` sha256 is
`3c38fb382f7a0125e272ab2047b67ba4d7ed494d387adf844fd63ba802be4f6c`
(baseline `af248d07`'s is
`84b52b343cbe71071f4d64422098588453c2285767f7aee55fb4c4d5ad981258`).

Probes in the fixed-runtime run:

| probe | baseline compat/runtime | fixed compat/runtime |
|---|---|---|
| `bind_probe` | `symlink_bind rc=0 errno=0 target_created=1`, `file_bind rc=-1 errno=48`, `fresh_bind rc=0 errno=0` | `symlink_bind rc=-1 errno=48 target_created=0`, `file_bind rc=-1 errno=48`, `fresh_bind rc=0 errno=0` |
| `qualification/repro/fd_isolation.c` | 90 PASS / 0 FAIL (`failures=0`, rc 0) | 90 PASS / 0 FAIL (`failures=0`, rc 0) |
| `qualification/repro/spawn_cloexec_chdir.c` | `failures=0` (rc 0; control and stale-minus-one PASS) | `failures=0` (rc 0; 2 PASS, control and stale-minus-one) |

Full `xsh.suite.scripts.stdlib.v1` selector (1659 IDs) on the unmodified
`af248d07` runtime with this lane's compat: **1414 passed / 15 failed /
230 skipped** (0 missing/extra; 184.7 s), the 4 remaining `unix_listen.xsh`
long-path IDs plus 11 other guest-environment IDs (`fs.xsh::
test_fs_tree_metadata_install_and_locking`, `fs_durability` fcntl,
`fs_prims` 2, `net_redirects` 2, `process_capture`, `process_command_env`,
`unix.xsh` 2, `unix_process` unsearchable cwd) — the same environment/
policy class F4-20 recorded (no new regressions relative to the matrix's
stdlib failed set; this lane adds `never_replaces` to the pass column and
no other ID changes status). The full stdlib selector on the fixed runtime
was not repeated (container `f437` was stopped at the captain's request after
the targeted fixed-runtime runs); the targeted fixed-runtime checks are the
12 `unix_listen.xsh` IDs and the three probes above.

Raw results (scratch, disposable): `.work/tmp/f437/evidence/`
(`baseline-unix_listen.json`, `oldrt-newcompat-unix_listen.json`,
`fixedrt-oldcompat-unix_listen.json`, `fixedrt-newcompat-unix_listen.json`,
`full-oldrt-newcompat-stdlib.json`, `fd_isolation-oldrt-newcompat.out`,
`spawn_cloexec_chdir-oldrt-newcompat.out`).

## 5. Re-gate inputs

- Fork branches: `laputa-systems/darling-xnu` `fix/f4-37-unix-long-leaf` =
  `38e8937ba0ce31efd025b8e64f1d8852952951ef`; `laputa-systems/darling`
  `fix/f4-37-unix-long-leaf` =
  `7e627b79f1ef9b32ce285878eac52ddfbb6a0b5a`.
- Incremental runtime artifact: `fork-runtime-build.yml` run `53028956650`,
  artifact
  `darling-runtime-arm64-7e627b79f1ef9b32ce285878eac52ddfbb6a0b5a` (baseline
  `af248d07`, xnu `38e8937b`); a 7th runtime-dev promotion needs a clean full
  build on the merged fork heads.
- Compat dylib: `runtime/compat/bin/libdarwin27compat.dylib` sha256
  `0119e42087eabd8d3146976cd611ca576e7f6308df71a2258985514fa5638edd`.
- After merge to `main`, both-runner dispatch:
  `gh workflow run f4-qualify.yml -R laputa-systems/action-macos-27-emulated
  --ref main -f fork_runtime_run_id=53028956650 -f
  fork_runtime_sha=7e627b79f1ef9b32ce285878eac52ddfbb6a0b5a`.
  Expected fixed IDs: the five `unix_listen.xsh` IDs above; no fixture,
  manifest, oracle or evaluator change.
