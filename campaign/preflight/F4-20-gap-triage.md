# F4-20 — remaining aggregate-gate gap triage (lane F4-20, opened 2026-12-30)

Scope: triage the remaining F4 aggregate-gate non-pass IDs from the default-action matrix run
**52744536723** at main `8a2394b` (default runtime `runtime-dev-bfa7cf04`, both runners), and fix
the small compat defects among them. Preceding matrices used for stability checks: the default
`runtime-dev-1d11e306` matrix **52691910440** (`.work/tmp/defmx2-*.json`) and the pre-promotion
`runtime-dev-bfa7cf04` gate **52698531722** (`.work/tmp/f416-*.json`). Frozen corpus fixtures,
manifests, oracles and the evaluator are unchanged; the only product change is
`runtime/compat/bin/libdarwin27compat.dylib` (three small interposer fixes, sha256
`238326fcf00fd09e6550165e997e1e1aa7971134bc76da8840ffb05f8191b20d`, rebuilt from `src/fsmeta.c`,
`src/exfat.c` and `src/fileio.c`).

## Triage table

| gap | frozen ID(s) | evidence (52744536723, both runners unless noted) | root cause | disposition | next step |
|---|---|---|---|---|---|
| `cli.process.fork_exec_spawn_fd.v1` | 1 case | candidate stdout differs from oracle only at `cloexec_errno=93` vs oracle `9` (same on 52/52 historical matrix results) | compat `fsmeta.c` `stat`/`lstat`/`fstat`/`fstatat` probed the private birthtime/symlink-flags xattrs after a successful call and left `errno=ENOATTR(93)` — a successful Darwin stat never changes errno. The fixture's first `printf` calls `fstat(1)` before it reads errno after `fcntl(11, F_GETFD)`. | **fixed in this lane** (compat) | dylib `238326fc…`; container run stdout sha256 = oracle `9041925c…`; both-runner matrix on merged main |
| `usr.suite.hook_release.v1` | `mail::session::platform::tests::matches_ps_for_every_readable_process` (58/59) | `guest_ps` in the shard artifact lists 4 uid-1001 processes on both arches: `launchd` (per-user), `shellspawn`, `/bin/sh`, `ps` (26.04 PIDs 3060/3068/3104/3220) | F4-15 §4.2: Darwin `proc_pidinfo(PROC_PIDTBSDINFO)` returns EPERM for other-user records; only the caller's 4 uid-1001 processes are comparable (< 6 required). Image starts no user LaunchAgents. | **policy/owner decision** (F4-15 §4.2) | ship user-session LaunchAgents at boot or record the ID as an environment difference; no compat/fork hack |
| `xsh.suite.crate.xsh.v1` | `xsh::modules::fs::tests::an_atomic_write_reaches_a_name_whose_cut_would_split_a_character` | panics `é×200: File name too long (os error 63)` | 200 × `é` is 400 UTF-8 bytes but 200 characters; APFS allows 255 characters, the Linux ext4/overlay host fs allows 255 bytes. The test is `#[cfg(target_os = "macos")]`, so it runs in the Darling guest on the Linux fs. | host-filesystem semantic gap (not a small fix) | record as known; needs an fs name-translation layer (big scope) |
| `xsh.suite.crate.xsh.v1` | `xsh::runtime::process::tests::child_close_preserves_redirection_order_and_parent_stdio` | `run child: Os { code: 2, kind: NotFound, message: "No such file or directory" }` at `src/runtime/process.rs:6997` | the test spawns the absolute path `/usr/bin/python3`, absent from the guest image; F4-15's staged `python3` lives in `/tmp/f4-01/tools/bin` (PATH, and only for `integration`/`scripts.top`) | guest-image / upstream-xsh test path | upstream test should use `python3` from PATH, or the image ships `/usr/bin/python3`; no fork defect |
| `xshi_parity` | `builtins::bg_is_not_a_builtin` | golden (macOS) expects `/usr/bin/bg: line 4: bg: no job control` / exit 1; guest probe `ls /usr/bin/bg` → missing (macOS ships the 120-byte FreeBSD shell script `/usr/bin/bg`) | guest image lacks macOS `/usr/bin/bg`; xshi does not have a `bg` builtin and its PATH lookup finds nothing | guest-image gap | ship `/usr/bin/bg` in the image or record the ID as an image difference |
| `xshi_parity` | `catchup::git_log_pages_on_a_converged_terminal` | guest probe: `/usr/bin/git --version` rc 1, `xcrun: developer path '/Library/Developer/CommandLineTools/' is invalid, failed to execute '/Library/Developer/CommandLineTools/usr/bin/xcrun': No such file or directory`; `/usr/bin/git` is the 66,944-byte CLT shim | guest `/usr/bin/git` delegates to the absent CommandLineTools `xcrun`; the pinned real git is staged only for `integration` and `scripts.top` (`run_suite.py` `GUEST_TOOLS_CASES`) | guest-image / runner tool-staging gap | add `xshi_parity`/`scripts.stdlib` to the staged-tool cases (runner policy change) or ship a working `/usr/bin/git` + CLT |
| `xshi_parity` | `catchup::single_command_sees_one_terminal_for_all_standard_streams` | golden expects `/dev/ttys<N>`; guest `/dev` listing is the Linux `/dev` (`full mqueue null ptmx pts random shm stdin stdout stderr tty urandom zero ...`, no `ttys*`) | Darling exposes Linux ptys (`/dev/pts/N`) instead of Darwin's `/dev/ttysNNN`; `tty` in the guest prints `/dev/pts/N` | Darling-side tty naming difference (documented F4-qualification) | fork/upstream: Darwin `/dev/ttys*` alias namespace and ttyname; medium |
| `xshi_parity` | `fs::native_fs_broken_stderr_cancels_bounded_work_and_keeps_the_prompt_usable` | shard diff: expected (macOS) `/dev/full: Operation not permitted (os error 1)` + `<SHELL>: Operation not permitted (os error 1)` + `native-fs-status-2`; candidate prints no error lines and `native-fs-status-1`; guest has `/dev/full` (`crw-rw-rw- 1,7`) | Darling's `/dev` is the host Linux `/dev` (`dev -> /Volumes/SystemRoot/dev`) and provides `/dev/full`; macOS devfs has no `/dev/full` (`open("/dev/full")` → EPERM). Candidate opens it, cp's verbose stderr writes fail ENOSPC silently, status 1. | Darling-side `/dev` namespace fidelity difference | fork/compat devfs filtering (Linux-only `/dev` nodes); bigger than a lane fix, triage only |
| `xshi_parity` | `scenarios::exit_code_wraps_modulo_256` | shard assertion: expected `Code(300)`, actual `Code(44)` | `ptytest` reads exit status from `waitid` `si_status`; XNU reports the low 24 bits of the exit status (`300`), Linux waitid reports `exit & 0xff` (`44`). Probe on macOS 27.3 host: `waitid si_status=300`, `waitpid WEXITSTATUS=44`; Darling guest on `af248d07`: `waitid si_status=44`, `waitpid=44`. | **fixed in F4-38** (fork: `darling-xnu` `50b47be2`, `darlingserver` `8a81d779`, pinned in `darling` `c4d2165b`; `sys_exit` sends the full status to darlingserver when it has bits above the low 8, `waitid` reports it masked to 24 bits for `CLD_EXITED`; F4-38 doc `F4-38-waitid-status.md`) | re-gate both runners with the fork runtime artifact (run 53037817820) |
| `swift.foundation.v1` | 1 case | oracle `json={"a":1,"b":"x"}`; candidate `json={"b":"x","a":1}` — **stable in 51/51 historical both-runner results** (all runs 52142550728 → 52744536723). Fixture source `campaign/cases/fixtures/src/swift_foundation.swift` already serializes with `options: [.sortedKeys]`. Diagnostic probe on native macOS: `sorted={"a":1,"b":"x"}`; Darling: `sorted={"b":"x","a":1}` (and `directSorted={"a":1,"b":"x"}` for a Swift dictionary literal). | Darling Foundation `JSONSerialization` drops `.sortedKeys` for an object returned by `jsonObject(with:)` (it sorts Swift dictionary literals); **not** fixture key-order nondeterminism | **fork fix needed** (Darling Foundation `JSONSerialization`); no corpus epoch change needed | fix `src/external/foundation` JSONSerialization sorted-keys path; fixture is already deterministic and asks for sorted keys |
| `scripts.stdlib` — `unix_listen.xsh` (2 of 7 IDs) | `test_unix_listener_paths_around_the_address_limit`, `test_unix_listener_follows_the_cd_scope` | all 7 initially failed `unix-listen-stream: No such file or directory (os error 2)` on both arches (same set since 52691910440) | xsh `ShortName::of` abbreviates >103-byte paths (all xsht temp roots embed the long test name) with Darwin `/.vol/<dev>/<ino>`; `unix.listen_stream` binds at `/.vol/.../.xsh-PID-nonce`, then renames it with `renameatx_np(RENAME_EXCL)`. compat `exfat.c` `renameatx_np` was the only `rename*` interposer that did not translate `/.vol` paths (`vol.c` translates `rename`/`renameat`/`renamex_np` only) → `renameatx_np` got ENOENT from the untranslated path (old compat probe: `rc=-1 errno=2`; new compat probe `rc=0`). | **fixed in this lane** (compat: `renameatx_np` now translates `/.vol` paths through `compat_vol_wrap`); the 2 IDs pass in the guest `xsht` run | dylib `238326fc…`; both-runner matrix on merged main |
| `scripts.stdlib` — `unix_listen.xsh` (remaining 5 IDs) | `test_unix_listener_{exchanges_bytes_and_leaves_its_file_to_the_caller,leaves_a_stale_socket_to_the_caller,descriptors_stay_out_of_children_and_do_not_leak,reports_a_missing_or_forbidden_directory,never_replaces_an_existing_path}` | after the `renameatx_np` fix, the guest `xsht` run is 7 passed / 5 failed: the first three fail `unix-connect-stream: File name too long (os error 63)` on the 120-character socket names; `reports_missing` gets errno 63 instead of 13 (`PermissionDenied`) for its long socket paths; `never_replaces` gets `Ok` where EADDRINUSE(48) is expected for the short (103-byte) symlink path | (a) 3 IDs + `reports_missing`: Darling `sockaddr_fixup_from_bsd_for_call` (`xnu .../helper/network/duct.c`) expands the AF_UNIX path with `vchroot_expand` (which follows compat's `/proc/self/fd/<n>` magic link to the long host path), then its long-path fallback re-appends the basename as `/proc/self/fd/<dirfd>/<basename>`; a 120-byte basename makes that sockaddr exceed `sun_path` (108) → `-ENAMETOOLONG` before the kernel permission/refusal check. (b) `never_replaces`: the container temp root makes `root/s` 102 bytes (within Darwin's 103-byte limit), so `listen` binds directly; Linux `bind` follows a final dangling symlink and creates the socket at its target (returns success), while the frozen test expects `EADDRINUSE` (48). Native macOS 27.3 also follows the link when the address fits; the host oracle's `TMPDIR=/Users/josh/xsh-ot` makes the path 108 bytes and exercises the staged `/.vol` bind + `renameatx_np(RENAME_EXCL)` route instead. | **fixed in lane F4-37** (see `F4-37-unix-long-leaf.md`): fork `duct.c` falls back to `/proc/self/fd/<fd>` of the opened expanded path when `/proc/self/fd/<dirfd>/<basename>` does not fit (`darling-xnu` `38e8937b`, `darling` `7e627b79`, runtime artifact run 53028956650); compat `vol.c` `bind` refuses an existing `lstat` path with `EADDRINUSE` before the Linux bind (dylib `0119e420…`). Container fixed runtime + new compat: 12 passed / 0 failed for `unix_listen.xsh`; `fd_isolation` 90/0; `spawn_cloexec_chdir` `failures=0`. | both-runner matrix with the F4-37 runtime artifact and compat dylib |
| `scripts.stdlib` — `unix_process.xsh::test_unix_poll_fd_fifo_timeout_and_writer_error` | 1 ID | `assertion failed: "error" in unix.poll_fd(100, ["writable"])?` | xsh's Darwin `fifo_writer_without_reader` probes `write(fd, "", 0)` expecting `EPIPE` (+ SIGPIPE) when all FIFO readers are closed; Darwin does that (native probe `write0 rc=-1 errno=32 sigpipe=1`), Linux's `write(fd, buf, 0)` returns 0 before looking at readers (Darling probe `rc=0`). compat `fileio.c` `write` had no zero-length emulation, so xsh did not add the `error` event. | **fixed in this lane** (compat `write`: raw Linux `ppoll` detects POLLERR on count 0 and returns `-1/EPIPE` after `raise(SIGPIPE)`) | dylib `238326fc…`; probe matches native (`rc=-1 errno=32 sigpipe=1`); guest `xsht` `unix_process.xsh` is now 34 passed / 1 failed / 2 skipped — the FIFO ID passes, only `test_unix_exec_inherits_unsearchable_working_directory` remains; both-runner matrix on merged main |
| `scripts.stdlib` — `unix_process.xsh::test_unix_exec_inherits_unsearchable_working_directory` | 1 ID | `assertion failed: status.ok:` with stderr `thread 'main' … has overflowed its stack / fatal runtime error: stack overflow, aborting` | **compat dylib getcwd recursion, not mldr stack size** (F4-36): in a chmod-000 cwd libsystem_c `___private_getcwd` (the `getcwd` fallback) calls `lstat` on relative paths; the compat `stat`/`lstat`/`fstatat` wrappers (`runtime/compat/src/fsmeta.c`) call `compat_vol_note`, which for a relative path calls libc `getcwd` (`runtime/compat/src/vol.c`), re-entering `___private_getcwd` → unbounded recursion until the stack ends (also with an explicit 16 MiB stack: rc 134). Probes in container `f436`: `getcwd()`/`stat(".")`/`stat("/")` in a chmod-000 cwd SIGSEGV with the shipped compat `e38c15a2`, while `stat("/")` succeeds and `getcwd()` returns the path with a stub compat; `xsh --startup` from the chmod-000 cwd is rc 0 with the stub compat, rc 134 with the shipped compat | **open compat-dylib defect** (not the F4-36 mldr fix; `xsh` itself works once compat does not recurse) | fix `compat_vol_record` to not call libc `getcwd` re-entrantly (per-thread recursion guard, or read `/proc/self/cwd` via a raw syscall) in a compat lane; leave F4-36's mldr fix as is |
| `scripts.top` — `small-eval-stack.xsh::test_a_script_is_prepared_under_a_small_main_stack_limit` | 1 ID | fails `assertion failed: out.status.ok` with empty stderr; guest nested script under `ulimit -S -s 256` exits 139 (F4-15 §4.4) | mldr sized the main stack from the inherited soft `RLIMIT_STACK` before reading `LC_MAIN.stacksize`, so a linked 16 MiB stack was ignored (F4-36 §1); XNU uses the explicit size and a guard page (F4-36 §2) | **fixed in F4-36** (fork `c02c15360cc61908db8b8146690294d6aa12135b`, incremental build run 53029180679) | explicit-stack probe 128 offsets rc 0 under 256 KiB (was 139), nested script 42 rc 0, focused `xsht` ID `ok 109ms`; both-runner matrix pending |
| `scripts.stdlib` — `git.xsh` (8 IDs) | `test_git_{ancestry_and_revisions_tell_no_from_failure,ignores_variables_that_name_another_repository,lists_worktrees_with_their_state,objects_are_named_by_full_ids_and_have_the_expected_kind,output_passes_input_and_chosen_variables_and_reports_failure,reads_a_partial_clone_without_fetching_until_asked,trees_keep_every_name_and_kind_in_both_object_formats,untrusted_reads_a_repository_without_its_monitor}` | stdout tail ends in `xcrun: developer path '/Library/Developer/CommandLineTools/' is invalid, failed to execute '/Library/Developer/CommandLineTools/usr/bin/xcrun': No such file or directory` on both arches | same as xshi git: guest `/usr/bin/git` is the CLT shim calling the absent `xcrun`; `scripts.stdlib` is not in `GUEST_TOOLS_CASES`, so the pinned real git (`/tmp/f4-01/tools/bin/git`) is not on the guest PATH | guest-image / runner tool-staging gap | add `xsh.suite.scripts.stdlib.v1` to `GUEST_TOOLS_CASES` (runner change, re-validate all 20 IDs) or ship a working git + CLT in the image |
| `scripts.stdlib` — `fs_durability.xsh::test_fs_durability_reaches_the_requested_macos_fcntl` | 1 ID | test compiles a Darwin interposer dylib with guest `cc -dynamiclib`; guest shell probe: `cc` is `clang` and fails rc=1 with `xcrun: developer path '/Library/Developer/CommandLineTools/' is invalid`; the matrix stdout tail carries the same xcrun error | guest image ships clang without an SDK/CLT (`/usr/bin/xcrun` exists but `/Library/Developer/CommandLineTools` does not) | guest-toolchain/image gap | image SDK/toolchain provisioning or skip the compile-based probe in the guest profile (policy) |
| `scripts.stdlib` — `fs_prims.xsh::test_copy_file_clone_reports_the_kernel_errno_across_volumes_and_off_apfs` | 1 ID | test creates an HFS+ volume via `hdiutil`, then expects `copy_file(..., reflink: "always")` across/inside the volume to fail with EXDEV (18) / ENOTSUP (45) and `reflink: "auto"` to report that errno | compat emulates `hdiutil` volumes as directories marked `com.apple.compat.exfat` for any `-fs`, and `clone.c`'s fallback treats EXDEV/ENOTSUP as copyable, so `reflink: "always"` silently succeeds and returns no errno | compat policy gap (`clone.c` is not volume-aware; `reflink: "always"` semantics) | triage; make `clone.c` report EXDEV/ENOTSUP at marked boundaries (and distinguish HFS+ from exFAT in `hdiutil`) |
| `scripts.stdlib` — `process_command_env.xsh::test_command_argv_can_replace_or_empty_the_environment` | 1 ID | expected `["ONLY=value","PATH=/usr/bin:/bin","parent|new"]`; `/usr/bin/env` on an `env_clear: true` child sees the compat vars | compat `execenv.c` re-injects `DYLD_INSERT_LIBRARIES`/`DYLD_FORCE_FLAT_NAMESPACE` into every cleared/replaced child `envp` (F4-07a design; needed so compat hooks survive env-less children) | compat policy limitation | triage; needs a compat-free injection mechanism (Darling-native dyld hook) or hiding the compat variables from guest `env` |

## Per-ID `xshi_parity` summary

All five IDs are stable failures on both runners (372 passed / 5 failed in 52744536723, 52691910440
24.04, 52698531722 both; 26.04 had 8 in 52691910440 from the rotating load/timing class). None is
a flake of the F4-14 class; each has a deterministic cause above:

| ID | class | disposition |
|---|---|---|
| `builtins::bg_is_not_a_builtin` | guest image lacks `/usr/bin/bg` | image gap |
| `catchup::git_log_pages_on_a_converged_terminal` | guest git = CLT xcrun shim (absent CLT) | image/runner staging |
| `catchup::single_command_sees_one_terminal_for_all_standard_streams` | `/dev/pts/N` vs `/dev/ttysNNN` | Darling tty naming |
| `fs::native_fs_broken_stderr_cancels_bounded_work_and_keeps_the_prompt_usable` | `/dev/full` exists in Darling's Linux `/dev`, absent (EPERM) on macOS | Darling `/dev` namespace |
| `scenarios::exit_code_wraps_modulo_256` | `waitid` `si_status` masks to 8 bits (`300` → `44`) | fork fix F4-38 (`darling-xnu` `50b47be2`/`darlingserver` `8a81d779`/`darling` `c4d2165b`); verified in container `f438b` (probe 78/0; `exit_code_wraps_modulo_256` pass; full `xshi_parity` 373 passed / 4 failed, the 4 other gaps); re-gate both runners |

## Compatibility dylib fixes in this lane

`runtime/compat/bin/libdarwin27compat.dylib`
sha256 `238326fcf00fd09e6550165e997e1e1aa7971134bc76da8840ffb05f8191b20d` (was `66efc5934725…`),
rebuilt with `sh runtime/compat/build.sh` on the macOS 27.3 host from three source changes:

1. `src/fsmeta.c` — preserve the caller's `errno` across successful `stat`, `lstat`, `fstat`,
   `fstatat`, `futimens`, `fsetattrlist`, `fchflags`, `lchflags`. Their birthtime/symlink-flags/`/.vol`
   probes call guest xattr/stat calls whose `ENOATTR`/`ENOENT` errno otherwise leaked out of a
   successful Darwin call (the `fork_exec_spawn_fd` failure).
2. `src/exfat.c` — `renameatx_np` translates `/.vol/<dev>/<ino>` paths via `compat_vol_wrap`, the
   same translation `src/vol.c` already does for `rename`, `renameat` and `renamex_np` (the
   `unix_listen` failures).
3. `src/fileio.c` (+ `src/linuxsys.h` `COMPAT_LINUX_NR_PPOLL 73`) — `write(fd, buf, 0)` to a
   pipe/FIFO whose readers are all closed now raises `SIGPIPE` and returns `-1`/`EPIPE`, matching
   Darwin; the Linux syscall returned 0 without inspecting the reader count (the FIFO poll test).

### Verification (macOS 27.3 host + arm64 Ubuntu 24.04 container)

The `runtime-dev-bfa7cf04` runtime was extracted from `release-bfa7/darling-macho.tar.xz` +
`darling-host-arm64.tar.xz`, driven through `runtime/loader/loader.py --mode nonroot` with
`--compat-lib` pointing at the rebuilt dylib. Container `xsht` suite runs used the F4-19
`/opt/v7` candidate runtime (a bfa7-based build); under bfa7 a fresh-prefix `xsht` process stalled
in a darlingserver RPC at startup in the slow container, which is the F4-19 xsh startup race and
not exercised by the direct probes below. Those `xsht` runs used build `62455470…` (identical to
the final `238326fc…` except the `renameatx_np` NULL-path pass-through); the direct probes were
rerun on `238326fc…`.

- `cli.process.fork_exec_spawn_fd.v1` fixture (`campaign/cases/fixtures/bin/process_probe`): old
  dylib `cloexec_errno=93`; new dylib stdout sha256
  `9041925c8665bfd427cc63b5b4e20e7639e2c72c9fadc26f95fc605ae73eac6d` = oracle stdout sha256
  (`campaign/cases/oracle/cli.process.fork_exec_spawn_fd.v1.json`).
- Minimal `/.vol` rename probe (create a >103-byte dir, `stat` it, `renameatx_np(AT_FDCWD,
  "/.vol/<dev>/<ino>/from", …, RENAME_EXCL)`): native macOS `rc=0`; old dylib `rc=-1 errno=2`;
  new dylib `rc=0`.
- FIFO writer probe (open reader+writer, close reader): native macOS `write(fd,"",0)` →
  `rc=-1 errno=32 sigpipe=1`; old dylib/Darling `rc=0`; new dylib `rc=-1 errno=32 sigpipe=1`.
- Frozen `xsh.suite.scripts.stdlib.v1` selector `unix_listen.xsh` in the guest with the new
  dylib: **7 passed / 5 failed** (was 5 passed / 7 failed in the matrix); the fixed IDs are
  `paths_around_the_address_limit` and `follows_the_cd_scope`, the remaining five are the rows
  above. A direct in-guest xsh probe of short (103-byte) and long (224-byte) sockets shows long
  `listen`/`connect`/stale-connect (`48`/`0`/`61`) matching macOS once the socket basename is
  short, and the 120-byte basename failing in Darling's `sockaddr_fixup` as described above.
- Frozen `xsh.suite.scripts.stdlib.v1` selector `unix_process.xsh` in the guest with the new
  dylib: **34 passed / 1 failed / 2 skipped** — `test_unix_poll_fd_fifo_timeout_and_writer_error`
  passes, only `test_unix_exec_inherits_unsearchable_working_directory` fails (stack overflow; the
  compat `stat`/`lstat` -> `compat_vol_note` -> `getcwd` -> `lstat` recursion in an unsearchable cwd
  diagnosed in F4-36 §5.3, not mldr stack size).

No fork (`darling`, `darling-xnu`) change is needed for the fixed IDs; the remaining items are
policy, image, upstream-xsh, or larger Darling-side defects recorded above.

## Gate inputs needed

After this lane's PR merges to main, the captain runs the both-runner `f4-qualify.yml`
default-action matrix (no `fork_runtime_*` inputs): expected fixed IDs are
`cli.process.fork_exec_spawn_fd.v1` (case pass_native), `xsh.suite.scripts.stdlib.v1`
`unix_listen.xsh::{test_unix_listener_paths_around_the_address_limit,
test_unix_listener_follows_the_cd_scope}` and
`unix_process.xsh::test_unix_poll_fd_fifo_timeout_and_writer_error` (probe-verified); the other
17 stdlib IDs (including the 5 remaining `unix_listen.xsh` IDs above), `crate.xsh` 2,
`xshi_parity` 5, `hook_release`, `swift.foundation`, and the hook_release policy item are
expected to remain. No fixture, manifest, oracle or evaluator change.
