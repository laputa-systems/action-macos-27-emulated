# F4-39 — compat `vol` getcwd recursion in an unsearchable working directory (lane F4-39)

Role: close the stdlib gap
`xsh.suite.scripts.stdlib.v1::tests/xsh/stdlib/unix_process.xsh::test_unix_exec_inherits_unsearchable_working_directory`
by keeping the compat dylib's `/.vol` path recorder from re-entering libc `getcwd` through the
compat `stat`/`lstat` wrappers. Frozen corpus, oracles, manifests, fixtures, evaluator and
`tools/eval` are unchanged; the only product change is
`runtime/compat/bin/libdarwin27compat.dylib` rebuilt from `runtime/compat/src/vol.c` and
`runtime/compat/src/fsmeta.c`.

Accepted base: `a1a43fad90927a8637b19f6f7e832f94b4428f30` (`lane/f4-39-fsmeta-getcwd`).

## 1. Evidence

Default matrix run **53056824460** at main `6e0149c` (default runtime `runtime-dev-3d0876c7`,
compat `0119e420…`): `xsh.suite.scripts.stdlib.v1::tests/xsh/stdlib/unix_process.xsh::test_unix_exec_inherits_unsearchable_working_directory`
fails on both runners with `assertion failed: status.ok` and stderr
`thread 'main' … has overflowed its stack / fatal runtime error: stack overflow, aborting` (rc 134).
The pre-existing triage row is F4-20 (`scripts.stdlib` — `unix_process.xsh` unsearchable cwd) and
the root cause is recorded in F4-36 §5.3: in a chmod-000 cwd the compat dylib's stat wrappers
recurse through libc `getcwd` until the stack ends (even an explicit 16 MiB `LC_MAIN` stack
overflows). The defect is independent of the F4-36 `mldr` stack fix.

Reproduced in container `f439` on the pinned `runtime-dev-3d0876c7` release with the former compat
dylib `0119e420…` (§5): the exact test fails `assertion failed: status.ok: thread 'main' has
overflowed its stack`, and the minimal `chmodcwd` probe SIGSEGVs (loader rc 139) in the chmod-000
cwd.

## 2. Root cause

- libsystem_c's `getcwd` fallback for a working directory the kernel refuses (`___private_getcwd`)
  walks relative path components (`lstat(".")`, …) through the guest symbol table.
- compat `stat`, `lstat` and `fstatat` (`runtime/compat/src/fsmeta.c`) call `compat_vol_note()` on
  every successful call to remember the path for `/.vol/<device>/<inode>`.
- `compat_vol_note()` → `compat_vol_record()` (`runtime/compat/src/vol.c`) resolves a relative
  path by calling libc `getcwd()`.
- In an unsearchable cwd the libc `getcwd` fallback runs again, stats relative components again,
  and enters compat `lstat` → `compat_vol_note` → `getcwd` forever until the thread stack
  overflows. The cycle is `compat lstat/stat` → `compat_vol_note` → libsystem_c
  `___private_getcwd` → `lstat` → compat `lstat` … (F4-36 §5.3 gdb frame walk).

## 3. Fix (compat `vol.c` + `fsmeta.c`)

- `runtime/compat/src/vol.c`:
  - a thread-local guard `static __thread int compat_vol_getcwd_active;` and a helper
    `char *compat_vol_getcwd(char *buffer, size_t size)`: while a compat `getcwd` is in flight
    the helper refuses re-entry (`NULL`, `errno = ERANGE`); otherwise it sets the guard around
    the libc `getcwd` call and clears it on return;
  - `compat_vol_record()` resolves a relative path through `compat_vol_getcwd()` instead of
    libc `getcwd()`, so a `lstat` issued by libsystem_c's `getcwd` fallback reaches
    `compat_vol_record()` with the guard set and skips only the relative-path recording. The
    fallback's `lstat` still reaches the real `lstat` and returns its normal result, so the
    libc `getcwd` completes on the first re-entry (nesting is bounded at one compat `getcwd`).
  - absolute paths keep the existing direct record path (no `getcwd` call, no guard involved);
    the `/.vol` cache layout, slot selection and lock are unchanged.
- `runtime/compat/src/fsmeta.c`: `fstatat()` uses the same guarded `compat_vol_getcwd()` for its
  `AT_FDCWD` birthtime base, so a `fstatat` issued inside libsystem_c's `getcwd` fallback cannot
  start a second libc `getcwd` either.
- Darwin semantics kept: `stat`/`lstat`/`fstat`/`fstatat` still save and restore the caller's
  `errno` across successful calls (a refused nested `getcwd` only sets `errno` inside the outer
  wrapper, which restores the saved value); successful calls behave as before.

## 4. Build

`sh runtime/compat/build.sh` on the macOS 27.3.1 (26C91) arm64 host (Apple clang 21.0.0,
`-target arm64-apple-macos27.0 -O2 -Wall -Wextra -dynamiclib`), sources unchanged except
`src/vol.c` and `src/fsmeta.c`:

- `runtime/compat/bin/libdarwin27compat.dylib` sha256
  `98a8d1f5ed818d634ec7943ea5ddc3de8f22a625d979c767ef921dad277b98e1`
  (was `0119e42087eabd8d3146976cd611ca576e7f6308df71a2258985514fa5638edd`), 180,328 bytes
  (was 180,184);
- `runtime/compat/binary.sha256` updated to the new digest.

## 5. Verification

### 5.1 Probes (container `f439`, Ubuntu 26.04.1 arm64, kernel 7.3.7, glibc 2.43)

Runtime `runtime-dev-3d0876c7` release archives, sha256 verified against
`runtime/manifest/manifest.json`: `darling-macho.tar.xz`
`87bcef819ececeae9a3cd25146f51e81d7ff1b5a432c27cb0263992211f8ae`, `darling-host-arm64.tar.xz`
`857f9202685874ca931c1a771ad2eed7c7ba6dde1146b7e07850259503f875bd`. Loader
`runtime/loader/loader.py --mode nonroot`, uid 1000 (`ubuntu`), one guest process at a time.
The probe is a Mach-O arm64 executable built with `toolchain/zigcc` (`zig 0.17.1`,
`-target arm64-apple-macos27.0`) from the lane probe source (modes: `chmodcwd`, `errno`, `vol`,
`threads`).

| probe | old compat `0119e420…` | new compat `98a8d1f5…` |
|---|---|---|
| `chmodcwd` (chdir, `chmod(dir, 000)`, then `getcwd`, `stat(".")`, `lstat(".")`, `fstatat(AT_FDCWD, ".", …, 0)`, `stat("missing-entry")`) | **loader rc 139** (crash, no output) | `getcwd rc=0 errno=0 <dir path>`; `stat_dot rc=0 errno=22 ino_ok=1 mode=000000`; `lstat_dot rc=0 errno=22 ino_ok=1 mode=000000`; `fstatat_dot rc=0 errno=22 ino_ok=1 mode=000000`; `stat_missing_relative rc=-1 errno=13 (Permission denied)`; loader rc 0 |
| `chmodcwd` with 4 pthreads × 100 iterations of `getcwd` + `stat(".")` (`errno=22` each) in the chmod-000 cwd | — | `threads bad=0` |
| `errno` (`errno = 22` before `stat`/`lstat`/`fstatat`/`fstat` on a regular file; missing absolute path) | `rc=0 errno=22` each, `stat_missing_absolute rc=-1 errno=2` | identical |
| `vol` (relative `lstat` then `/.vol/<dev>/<ino>` `lstat`; absolute `stat` then `/.vol` `stat`) | `vol_after_relative_lstat rc=0 errno=22 same_inode=1`; `vol_after_absolute_stat rc=0 errno=22 same_inode=1` | identical (`/.vol/60/2632725`) |

So the unsearchable-cwd recursion no longer crashes, `getcwd()` returns the path (matching the
stub-compat behavior recorded in F4-36 §5.3; the Linux host kernel lets the fallback `lstat` the
directory once the process is inside it), `stat`/`lstat`/`fstatat` keep the caller's `errno` on
success, and normal-path `/.vol` recording is unchanged. On native macOS 27.3.1 the same probe
without Darling returns `errno=13` for every lookup in a chmod-000 cwd (Darwin denies the lookup
itself, so the compat recursion never occurs natively); the injected new dylib on the host
matches the old dylib and the uninjected binary for `errno` and `vol`.

### 5.2 Guest tests (frozen `xsh.suite.scripts.stdlib.v1` case, `df05e890`)

xsh/xsht verification-profile products built in the container from the frozen source archive
`campaign/cases/fixtures/buildxsh/xsh-src.tar.gz` (sha256 `8786d24b…`) with the pinned
`nightly-2026-11-09` toolchain and `toolchain/zigcc` (`zig 0.17.1`): `xsh` sha256
`fe4ae0c00c0cf230c43a6fef1cb0134361c5657b8f5f57d3d22176ec0a0f954e`, `xsht` sha256
`9add5a25df92e805fe5a80f8dec9533736547b372a52bfd65acf427c72307100`. All runs through
`qualification/xsh/scripts/run_suite.py --mode guest` with the loader and the frozen manifest,
events JSONL, `SSL_CERT_FILE=/etc/ssl/cert.pem`, `XSH_CODEGEN=llvm`, `XSH_DEV_LINKER=system`, and
the pinned guest git staged (`stage_guest_git`); selectors via the diagnostic
`XSH_SUITE_EXTRA_ARGS`. The full 1659-ID case is not expected to pass in one guest run (F4-20/F4-37
recorded the remaining environment/policy gaps); the selectors below isolate the change.

| run | compat | selector | result |
|---|---|---|---|
| baseline exact ID | old `0119e420…` | `--exact-id tests/xsh/stdlib/unix_process.xsh::test_unix_exec_inherits_unsearchable_working_directory` | **0 passed / 1 failed**, rc 1: `assertion failed: status.ok: thread 'main' (14746) has overflowed its stack / fatal runtime error: stack overflow, aborting` (matches matrix 53056824460) |
| fixed exact ID | new `98a8d1f5…` | same `--exact-id` | **1 passed / 0 failed**, rc 0 (59.2 s including prefix setup) |
| fixed `unix_process.xsh` (37 IDs) | new `98a8d1f5…` | `tests/xsh/stdlib/unix_process.xsh` | **35 passed / 0 failed / 2 skipped**, rc 0 (109.2 s) |
| nearby subset (92 IDs: `unix_process`, `unix_poll`, `unix_listen`, `unix_daemon`, `unix_sessions`, `process_prims`) | old `0119e420…` | the six files | **84 passed / 1 failed / 7 skipped** — the only failure is `test_unix_exec_inherits_unsearchable_working_directory` |
| same nearby subset | new `98a8d1f5…` | the six files | **83 passed / 2 failed / 7 skipped** — `test_unix_exec_inherits_unsearchable_working_directory` passes; the two failures in this run are load-sensitive signal tests on the shared VM (`unix_poll.xsh::test_unix_poll_ends_for_a_captured_signal_until_it_is_taken`: `time.monotonic()? - started < 10000000000` left 39,791,800,708; `process_prims.xsh::test_spawned_children_start_with_default_dispositions`: `ignore_hup HUP 129` vs `HUP 0`) |

The two nearby failures in the `new 98a8d1f5…` subset run are host-load flakes of the shared
VM (load average 30-40 from co-tenant containers), not effects of this change: `process_prims.xsh`
+ `unix_poll.xsh` (30 IDs) rerun **28 passed / 0 failed / 2 skipped, rc 0** twice with the new compat
and once with the old compat (`new-retry1`, `new-retry2`, `old-retry1`). A later nearby-subset rerun
under even higher load failed six timing-bounded tests including `unix_exec_inherits_unsearchable_working_directory`
with `timeout: process timed out` (the frozen test's 5 s `process.run` budget; not a stack overflow),
`unix_process.xsh` `timeout: the block did not finish within 30s` and `unix_accept_after_the_client_left`
`poll_fds` timeout — the same F4-14 load class. The fixed ID passed in five runs with the new compat
(`new-exact` 1/1, `new-exact2` 1/1, `new-exact3` 1/1, `new-unix-process` 35/0, `new-nearby`
`... ok 12.0s`), while the old compat failed it in both `old-exact` (stack overflow) and `old-nearby`.

No frozen fixture, manifest, oracle or evaluator file changed. Scratch evidence (disposable):
`.work/tmp/f439/` in this worktree.

## 6. Re-gate inputs

- Compat dylib: `runtime/compat/bin/libdarwin27compat.dylib` sha256
  `98a8d1f5ed818d634ec7943ea5ddc3de8f22a625d979c767ef921dad277b98e1` (this lane), to be merged to
  `main` and rebuilt once more after the concurrent compat lanes land (the coordinator owns the
  merged digest).
- No fork, runtime, fixture, manifest, oracle or evaluator change is needed.
- After merge, the both-runner default matrix re-gate should show
  `xsh.suite.scripts.stdlib.v1::tests/xsh/stdlib/unix_process.xsh::test_unix_exec_inherits_unsearchable_working_directory`
  fixed on both runners; the other matrix rows stay as recorded in F4-20/F4-37/F4-38/F4-42.
