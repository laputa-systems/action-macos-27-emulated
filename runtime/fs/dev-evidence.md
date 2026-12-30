# F4-05 fs/PTY capability development evidence

Development-only evidence collected 2026-12-27 on the macos27 campaign lanes. It
changes no fixture, oracle, evaluator, baseline or manifest; hosted runner runs
are tracked under `campaign/preflight/f4-runs/` by the coordinator. Root-cause
notes and the per-interposer convergence rows live in
`campaign/preflight/compat-convergence.md`; the upstream Darling proposals are
in `runtime/fs/darling-patch/README.md`; the compat source table is in
`runtime/compat/README.md`.

## Root causes found against pinned XSH `cbfcff17` and Darling `4f16480bc4`

1. **Termios PTY master (xshi_cli terminal_storm, ptytest cluster).** The
   previous `termios.c` forced `tcgetattr(master) = ENOTTY` for every PTY
   master. A native macOS 27.3 arm64 probe shows Darwin returns `-1/ENOTTY`
   only for a `posix_openpt` master whose slave has never been opened; once
   the slave is opened (`openpty` always does) `tcgetattr(master)` returns 0
   and reflects the slave termios (`cli.process.pty` still expects `-1`
   before the slave is opened, `isatty(master)=1`). The compat layer now
   tracks opened slave names per process (`openpty` plus `open`/`openat`) and
   returns ENOTTY only until then.
2. **ACL API (fs_transfer macos ACL tests).** Darling `acl_set_file` reached
   `chmodx_np` -> `__chmod_extended` and returned `EPERM` because
   `sys_fchmod_extended` returns early for the `KAUTH_UID_NONE`/`KAUTH_GID_NONE`
   sentinel pair and the extended stat calls always report `xsec_size=0`.
   `src/acl.c` stores the `kauth_filesec` binary (`acl_copy_ext_native`) in the
   hidden `com.apple.compat.acl` xattr and reconstructs the `acl_t`.
3. **BSD flags on symlinks and birthtime (fs_transfer immutable/clone/umask).**
   `futimens` never applied Darwin's mtime-before-birthtime rule and Darling
   ignores `fsetattrlist(ATTR_CMN_CRTIME)`; symlink `st_flags` were never
   reported or stored (Linux cannot set user xattrs on symlinks); `getumask()`
   is missing. `src/fsmeta.c` stores birthtime/the CRTIME in the hidden
   `com.apple.compat.birthtime` attribute, keeps symlink flags in a hidden
   parent-directory attribute keyed by link name, wraps `stat`/`fstat`/
   `lstat`/`fstatat` to surface both, and exports `getumask()` from
   `/proc/self/status`.
4. **O_SYMLINK descriptor calls and named forks (fs_transfer tree/policy).**
   Darling maps `O_SYMLINK` to Linux `O_PATH|O_NOFOLLOW`, where
   `fgetxattr`/`fsetxattr`/`fremovexattr` and `futimens` return `EBADF`;
   `src/xattrfds.c` retries path-based calls with `XATTR_NOFOLLOW` and hides
   `com.apple.compat.*` from the guest xattr list. Darwin's
   `<path>/..namedfork/rsrc` is a 404/ENOTDIR on Linux; `src/xsh.c` opens a
   readable snapshot of `com.apple.ResourceFork` instead.
5. **Clone and resource fork (fs_transfer macos::a_clone...).**
   `FICLONE` is unsupported on the hosted ext4/overlay host and Darling's
   `fclonefileat` neither copies the resource fork on a working FICLONE nor
   handles its absence; `src/clone.c` uses FICLONE when available and
   otherwise copies data plus the ResourceFork attribute in chunks.
6. **exFAT volume for hdiutil (xshi_cli copies_and_moves...).** Darling
   `hdiutil` implements only attach/detach and an unprivileged Linux container
   cannot mount an image; `src/exfat.c` emulates `hdiutil create/attach/detach`
   (sparse image plus marked mountpoint directory) and makes `renameatx_np`
   report EXDEV across the marked boundary and ENOTSUP for `RENAME_EXCL`/
   `RENAME_SWAP` inside it (so `Session::start` fails with `Unsupported` like
   Darwin exFAT and xshi takes the direct-copy/lossy-move paths).

7. **Deep dirfd-relative paths (fs_transfer iterative transfer).** Darling's
   `vchroot_expand` expands every dirfd-relative path into its 4096-byte
   `char path[4096]` buffer and returns `ENOENT`/`ENAMETOOLONG` once the
   expanded absolute path exceeds it; native openat(2) resolves each
   component relative to the dirfd without that expansion. `src/xsh.c`'s
   `openat`/`mkdirat` and `src/fsmeta.c`'s `fstatat` fall back to raw Linux
   syscalls (`src/linuxsys.h`) when the Darling call fails with
   `ENOENT`/`ENAMETOOLONG` on a non-absolute path with a dirfd, and
   `src/clone.c` treats `ENAMETOOLONG`/`ENOENT` from `fclonefileat` like
   `ENOTSUP` and creates the destination through the interposed `openat`
   before copying data and the resource fork. Verified in the dev container
   with `deepprobe` (64 nested dirs via `mkdirat`/`openat`: all created and
   opened through 4160 path bytes) and the `fs_transfer`
   `engine::iterative_transfer_preserves_a_tree_beyond_the_path_limit` test
   (passes, 1.84 s).
8. **Hermetic child environments (ptytest cluster).** `laputa-ptytest` builds
   a fresh environment for each spawned shell without inheriting
   `DYLD_INSERT_LIBRARIES`; under Darling those children therefore run
   without the compat layer and hang in Directory Services/launchd startup,
   producing empty PTY captures. `src/exfat.c`'s `posix_spawn`/
   `posix_spawnp`/`execv`/`execvp`/`execve` wrappers append the captured
   absolute `DYLD_INSERT_LIBRARIES` and `DYLD_FORCE_FLAT_NAMESPACE=1` (and
   the inherited ignored-signal marker) when the caller's envp lacks them.
   With this and the `termios.c` slave-open tracking, the whole
   `core_compat_extra::pty::*` cluster (28 IDs) passes in the dev container
   (27/28 in one parallel run; the remaining `btop_replay_updates_after_
   resize_and_quits_with_restored_terminal` assertion passed standalone in
   1.36 s and in the container re-run, i.e. load-sensitive).

9. **`xshi_parity` locale check and the missing-`C.UTF-8` locale index.**
   After the PTY/env fixes, the remaining `xsh.suite.rust.xshi_parity.v1`
   failures (368/377 in run 52119352005) all aborted in
   `ptytest::TestEnv::hermetic_utf8("C.UTF-8")` with
   `Utf8LocaleUnavailable`, because `locale_has_utf8` runs
   `/usr/bin/locale -a` in the guest and Darling's Apple `locale` tool only
   lists `/usr/share/locale` directories that carry every `LC_*` category
   entry (the image's `C.UTF-8` directory only has a symlink to
   `../UTF-8/LC_CTYPE`). Native macOS 27 `locale -a` lists `C.UTF-8`, `C`, and
   `POSIX`. `src/locale.c` synthesizes the five missing category names when
   the tool scans `/usr/share/locale/C.UTF-8`. In the dev container, the
   parity test `builtins::bg_is_not_a_builtin` then ran the real PTY scenario
   and failed on `bg: not found`: the Darling runtime image lacks macOS
   `/usr/bin/bg` and `/usr/bin/fg` shell scripts (an image gap, upstream
   proposal #11 in `runtime/fs/darling-patch/README.md`). The `scenarios::`
   subset (149 real PTY parity scenarios) passed the first ~30 scenarios
   (aliases, bracketed paste, cd, ctrl-c, etc.) before the container budget
   ran out; the hosted runner run 52122825333 records the full per-ID result.

## Hosted runner runs (`f4-xsh-debug.yml`, ubuntu-26.04-arm)

| run | lane SHA | case | outcome | note |
|---|---|---|---|---|
| 52105343484 | 72a1832 (before F4-05) | `fs_transfer.v1` | 76/85, 9 failed | ACL, immutable flags, clone, policy matrix, tree, hardlink, iterative |
| 52105343484 | 72a1832 | `xshi_cli.v1` | 13/16, 3 failed | terminal_storm tcgetattr ENOTTY (2) + hdiutil volume |
| 52112638901 | cdcce9e (first F4-05 commit) | `fs_transfer.v1` | 83/85, 2 failed | only iterative + sync_read_only |
| 52112638901 | cdcce9e | `xshi_cli.v1` | 15/16, 1 failed | `an_inherited_ignored_hangup_stays_ignored_in_raw_mode` (ignored SIGHUP lost across exec) |
| 52112638901 | cdcce9e | `core_compat_extra.v1` | 22 passed/18 failed/2 skipped | all failing IDs are `pty::*` (hermetic env + termios) |
| 52115990872 | 51f0c2e | `fs_transfer.v1` | 84/85, 1 failed | iterative still failed: raw openat fallback used x86 `O_DIRECTORY`/`O_NOFOLLOW` values on aarch64 |
| 52115990872 | 51f0c2e | `xshi_cli.v1` | 16/16 pass | `copies_and_moves...` and both terminal_storm IDs pass |
| 52115990872 | 51f0c2e | `core_compat_extra.v1` | 20 passed/20 failed/2 skipped | ptytest children still lacked DYLD env (env injection added afterwards) |
| 52119352005 | 11e6f5e | `fs_transfer.v1` | 85/85 pass_native | all F4-05 fs IDs pass |
| 52119352005 | 11e6f5e | `core_compat_extra.v1` | 40 passed + 2 skipped pass_native | all 28 `pty::*` IDs pass (skips match the native oracle) |
| 52119352005 | 11e6f5e | `xshi_cli.v1` | 16/16 pass_native | |
| 52119352005 | 11e6f5e | `xshi_parity.v1` | 9 passed / 368 failed | all abort in `TestEnv::hermetic_utf8("C.UTF-8")` (`Utf8LocaleUnavailable`) |
| 52122825333 | da7b38d | `xshi_parity.v1` | 349 passed / 28 failed | after the `C.UTF-8` locale index fix; remaining failures cluster as below |
| 52127554597 | a5d7104 | `xshi_parity.v1` | 350 passed / 27 failed | after excluding SIGPIPE from ignored-signal replay (`pipeline_status_tolerates_an_upstream_sigpipe` now passes; `builtins::pipeline_keeps_running_stages_when_a_later_stage_is_not_found` passes) |

Remaining 28 `xshi_parity` failures at 52122825333 and their diagnosed causes:

- `builtins::pipeline_status_tolerates_an_upstream_sigpipe`: compat's ignored-signal
  marker re-applied `SIG_IGN` for SIGPIPE in the spawned `yes`, turning the
  Darwin SIGPIPE termination into an `EPIPE` diagnostic (`yes: stdout: Broken
  pipe`). Fixed in `src/pagesize.c` (SIGPIPE is never carried across `exec`,
  matching Darwin's exec reset); verified passing in the dev container
  (1.52 s) and re-verified by run 52127554597.
- `builtins::bg_is_not_a_builtin`: Darling runtime image has no `/usr/bin/bg`
  (or `/usr/bin/fg`), so xshi reports `bg: not found` instead of macOS's
  `bg: no job control` script message (image gap, proposal #11).
- `scenarios::exit_code_wraps_modulo_256`: native Darwin `waitid` reports the
  unmasked exit code (`si_status == 300` for `_exit(300)`); Darling passes the
  Linux masked `si_status == 44` (proposal #12).
- `catchup::single_command_sees_one_terminal_for_all_standard_streams`: tty
  name is `/dev/pts/0` in Darling vs Darwin `/dev/ttysNNN` (proposal #13).
- The remaining 24 IDs are job-control stop/resume scenarios (`Ctrl-Z` /
  `SIGTSTP` / `SIGCONT` / `fg` / stopped-pipeline accounting, e.g.
  `scenarios::job_suspend_and_resume`, `builtins::pipeline_suspend_and_resume_*`,
  `editor::repeated_stop_resume_preserves_command_boundaries`,
  `fs::native_fs_ctrl_z_is_ignored_during_copy_and_external_job_control_still_works`).
  In the dev container `scenarios::job_suspend_and_resume` shows `^Z` on the
  screen and no prompt within 30 s: the foreground job never reports a
  stopped state to xshi's `waitpid`/`waitid` under Darling, so the shell
  keeps waiting instead of returning a stopped-job prompt. This is Darling
  signal/process-group job-control emulation, outside the compat layer.

After the `linuxsys.h` flag fix, `clone.c` deep-path fallback and DYLD env
injection, the dev container reproduces `fs_transfer`
`engine::iterative_transfer_preserves_a_tree_beyond_the_path_limit` passing
(0.78–1.84 s) and the `pty::*` cluster passing (see above). Hosted re-run
evidence is recorded by the coordinator in `campaign/preflight/f4-runs/`.

---

# F2-01 pagesize development evidence

Development-only evidence collected on 2026-12-26 in local Docker context `ctrs` on an arm64
macOS host (16 KiB host pages). It is not hosted qualification and changes no fixture, oracle,
loader, baseline or `runtime/compat/bin` digest. The coordinator rebuilds and commits
`runtime/compat/bin/libdarwin27compat.dylib` and `binary.sha256` on integration.

## Artifacts

| item | observed |
|---|---|
| host | macOS 27.3 (`26C62`), arm64, 16 KiB pages: the oracle epoch |
| container | `docker --context ctrs`, `f2-01-dev`, `ubuntu:26.04` arm64, kernel `7.3.7` |
| runtime | `/opt/darling-user` nonroot copy of nightly `darling-20261225-4f16480bc4` (cached archives) |
| dylib build | `sh runtime/compat/build.sh` from this worktree, clang target `arm64-apple-macos27.0` (host SDK 27.2), all `runtime/compat/src/*.c` |
| dylib sha256 | `d0aa8dac3b819173c92ca1ab3e19e0beae05bc3ba259f79cd115b0b5d5c92f35` |
| probes | `runtime/fs/sigbus_probe.c`, `runtime/fs/lock_stress_probe.c`, compiled on the host with `clang -target arm64-apple-macos27.0 -O1 -Wall -Wextra` |
| case timeout | `--timeout 300` for dev runs only; host load average was 85-120, so a fresh Darling prefix startup took 20-45 s |

## Case commands

Each case runs in its own fresh case directory under `/tmp/case-<tag>` with a pre-created prefix:

```sh
case_dir=/tmp/case-<tag>
mkdir -p "$case_dir/.home" "$case_dir/.tmp"
cp -a /work/fixtures/bin "$case_dir/bin"
cp -a /work/fixtures/malformed "$case_dir/malformed"
mkdir -p "$case_dir/probes"; cp -a /work/fs/. "$case_dir/probes/"
cd "$case_dir"
HOME="$case_dir/.home" TMPDIR="$case_dir/.tmp" DARLING_NONROOT=1 \
  /opt/darling-user/bin/darling prefix create >/dev/null 2>&1 || true
env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin LANG=C.UTF-8 \
  HOME="$case_dir/.home" TMPDIR="$case_dir/.tmp" \
  python3 /work/runtime/loader/loader.py --runtime-root /opt/darling-user \
    --case-dir "$case_dir" --timeout 300 --mode nonroot -- <guest argv...>
```

Oracle cases are driven by `/work/runoracle.py <case_id>` in the container, which reads
`argv` from `/work/oracle/<case_id>.json` and compares stdout, stderr and exit code
byte-exact with the receipt.

## Results (observed vs oracle)

`oracle` digests are `stdout_sha256` from `campaign/cases/oracle/<case>.json`.

| case | loader rc | exit code | observed stdout sha256 | oracle stdout sha256 | observed stderr sha256 | match |
|---|---|---|---|---|---|---|
| `cli.pagesize.query.v1` | 0 | 0 | `90e836b78de71cc73d0a512bcd6f2322ae7a82f81efb3f46531f428f8178bd1c` | `90e836b7…` | `e3b0c442…` (empty) | byte-exact |
| `cli.pagesize.mmap_alignment.v1` | 0 | 0 | `734d36c9e68d9e8fa0e94bcb84300f3b746a2a055f7fbbfcaf70c65d70da2b18` | `734d36c9…` | `e3b0c442…` | byte-exact |
| `cli.pagesize.mprotect_boundaries.v1` | 0 | 0 | `b96e81789040cf588e21a62ab4cc3285839e8850c8e5ebae8994ed035b65482c` | `b96e8178…` | `e3b0c442…` | byte-exact |
| `cli.pagesize.munmap_rounding.v1` | 0 | 0 | `34fd7224d8c7aafda506f346dbd63eea0bf3ef7bf3209923fb1a8e866c8081e6` | `34fd7224…` | `e3b0c442…` | byte-exact |
| `cli.pagesize.file_mmap_tail.v1` | 0 | 0 | `db14e0fa2c89e66a44eac894c6a1fe4cc3e6311a66dfb037f5e05019e023b08e` | `db14e0fa…` | `e3b0c442…` | byte-exact |

The same probe binary run natively on the 16 KiB macOS host produces byte-identical stdout for
all five modes, which cross-checks the oracle receipts.

Non-regression cases run with the signal-disposition and lock changes (batch 2, byte-exact
against their oracle receipts: stdout, stderr and exit code):

| case | loader rc | exit code | observed stdout sha256 | oracle stdout sha256 | match |
|---|---|---|---|---|---|
| `cli.fs.mmap.v1` | 0 | 0 | `5979d69c5d75c61b773bf5bcff4f2e47bc2a4113af3caf4fc30466e988523d33` | `5979d69c…` | byte-exact |
| `cli.macho.hello.v1` | 0 | 0 | `26a4759ec4ba0104c99fb85f99cf69be761aaa5a019bfc4dd717cc184b30d439` | `26a4759e…` | byte-exact |
| `cli.process.pty.v1` | 0 | 0 | `0e674f24ca67cdd949d06cad27be0d08576ab92471ceddb01bbfb56bf8b3b078` | `0e674f24…` | byte-exact |
| `cli.net.dns_localhost.v1` | 0 | 0 | `b9eb5e4c44e957289214c6904497ed1eac5b394f3429422696c9cd0fbe982a44` | `b9eb5e4c…` | byte-exact |
| `cli.xsh.prebuilt_smoke.v1` | 0 | 0 | `81abdbaf1dbf0a66b3a6edc803f7a653f84414e6b9e5fda1893c6b20ad1ed481` | `81abdbaf…` | byte-exact |
| `cli.signal.handler_usr1.v1` | 0 | 0 | `1efb035ca75d2cdacc5c997f4922386649d97fd5c9b8cc99c801ef6ee922c89a` | `1efb035c…` | byte-exact |
| `cli.signal.child_kill_wait.v1` | 0 | 0 | `675d4ddb46691e6e2e0ba8c0d6d5751fc479ee582b4190da213f16fa6aecca66` | `675d4ddb…` | byte-exact |

The previous F2-01 landing verified `cli.fs.basic.v1` (`9440fb7a…`), `cli.fs.dir_iter.v1`
(`45121492…`), `cli.fs.locks_shm.v1` (`2eccebaf…`) and `cli.fs.errno.v1` (`228c8a8c…`)
byte-exact before the signal-disposition and lock changes; `runtime/compat/src/pagesize.c`
changes do not touch those paths.

## Fault-delivery ground truth and probe

`sigbus_probe.c` run natively on the macOS 27.3 host (stdout sha256
`d9f9e7e15f5dd9bd42f18c4e2af674e7bfbe71f925024c206ddb493474ca8d79`):

```
consts SIGBUS=10 SIGSEGV=11
query_initial_default segv=1 bus=1
query_null_act_ok=1
prot_read_write signo=10 code=1 addr_match=1 bus_called=1 segv_called=0
prot_read_write_signal_api signo=10
prot_read_write_default termsig=10
prot_none_read signo=10 code=1 addr_match=1 bus_called=1 segv_called=0
file_beyond_eof_read signo=10 code=1 addr_match=1 bus_called=1 segv_called=0
file_beyond_eof_default termsig=10
unmapped_read signo=11 code=2 addr_match=1 bus_called=0 segv_called=1
unmapped_write signo=11 code=2 addr_match=1 bus_called=0 segv_called=1
unmapped_default termsig=11
sigaction_roundtrip=1
sigaction_restore_default=1
```

The same binary run in the dev container through the loader (Darling + compat dylib
`d0aa8dac…`) produced byte-identical stdout (`rc=0`, stderr empty). This is the evidence that
a guest-installed `SIGBUS` handler receives the translated `SIGBUS` with `si_code=1` and the
faulting `si_addr` for a 16 KiB-page protection violation and for a file-mapping access past
EOF, a guest-installed `SIGSEGV` handler still receives `SIGSEGV` with `si_code=2` for an
unmapped access, the `signal()` API round-trips, and `SIG_DFL` terminates with signal 10/11.
A separate host check with `signal(SIGBUS, SIG_IGN)` and `alarm(1)` showed Darwin retries the
faulting access indefinitely under `SIG_IGN`, which the shim mirrors by returning from the
handler.

## Lock recovery probe

`lock_stress_probe.c` run natively on the macOS 27.3 host:

```
concurrent map_failures=0 fork_failures=0 fork_children_failed=0
failed_fork limit_set=1 failed=1 eagain=1 worker_started=1 worker_map_failures=0
failed_fork_child_map_ok=1
post_failed_fork_prot_ok=1
post_failed_fork_prot_termsig=10
lock_stress_done=1
```

In the dev container through the loader (`rc=0`, stderr empty, stdout sha256
`c52099d67c970f7cdabb6cffb12fc603112eef8401d8bf989cc0a9ff2aeab429`):

```
concurrent map_failures=0 fork_failures=0 fork_children_failed=0
failed_fork limit_set=1 failed=1 eagain=1 worker_started=0 worker_map_failures=0
failed_fork_child_map_ok=1
post_failed_fork_prot_ok=1
post_failed_fork_prot_termsig=10
lock_stress_done=1
```

The concurrent mapper and forker threads complete without failure; the `RLIMIT_NPROC`-forced
`fork()` failure returns `EAGAIN`, and the same process then maps, protects, unmaps and forks a
child that faults with `SIGBUS` 10. Under Darling `pthread_create` itself fails under the
zero `RLIMIT_NPROC` limit (`worker_started=0`), so the failed-fork-while-another-thread-holds-
the-lock interleaving is not exercised there; that path is covered by the bounded-spin stale
lock steal, whose logic is reviewed rather than observed under Darling.

## Diagnosis record

1. The committed draft (`pagesize.c` at `c519aa6`) made all five cases exit 138 (Darwin
   `SIGBUS`) with empty stdout: it enforced 16 KiB alignment and rounding on `mprotect` calls
   that the runtime itself makes on pre-existing 4 KiB mappings during guest startup. Fix:
   track only ranges created by the compat `mmap`; pass untracked `mprotect`/`munmap` through.
2. With tracking, `cli.pagesize.mprotect_boundaries.v1` produced correct output up to the first
   fork, then the child spun. A gdb attach to the spinning guest showed the program counter in
   the `tracked_lock` acquire loop of the compat dylib.
3. Variant builds isolated the cause: interposition without the constructor passed,
   constructor without interposition passed, both together hung after fork. A debug build
   printing from the `pthread_atfork` handlers showed `prepare` and `parent` running but the
   child handler never running in this Darling runtime; the child inherited the table lock
   held and waited forever. Fix: `tracked_fork_epoch` goes odd in `prepare` and even in
   `parent`; `tracked_lock` treats an odd epoch with a different `getpid()` as an inherited
   lock and adopts it.
4. F2 review findings 3 and 6: the original handler did `signal(SIGBUS, SIG_DFL);
   raise(SIGBUS)` on `SEGV_ACCERR`, discarding guest `SIGBUS` handlers and the Darwin
   `si_code`, and the lock could spin forever after a failed or handler-skipping fork. Fix:
   interpose `sigaction`/`signal`, record guest `SIGSEGV`/`SIGBUS` dispositions, synthesize
   the Darwin `si_signo`/`si_code`/`si_addr`, chain to the guest handler or terminate/retry,
   and make the table lock a token lock with own-token adoption, fork-child adoption and
   bounded stale-lock steal (see `runtime/fs/README.md`).
5. F4-19 re-gate 52764164991: the epoch-based child adoption still deadlocked. A sibling
   thread spinning between `prepare` and the fork snapshot cleared the epoch (and could
   steal the lock); Darling's fork child then ran with an even epoch, a different
   `pthread_self`, and an inherited lock word it could never clear, so its first
   `mprotect`/`mmap` spun forever (gdb: `mprotect+0xb8` in `tracked_lock`, epoch=2, spins
   saturated). In the xsh crate libtest that hung spawn child blocks the parent's
   `posix_spawn` status-pipe read under `CHILD_STATUS_AUTHORITY`. Fix: pid-based recovery
   (first tracked call in a forked child takes `tracked_process_pid` and the lock word over;
   child handler resets both; waiters never mutate the epoch). See
   `campaign/preflight/F4-19-xsh-spawn-race.md` §6.

## Interposition path

`libsystem_kernel.dylib` in the Darling runtime exports both `_mmap` (the public wrapper the
guest binds) and `___mmap` (the raw syscall stub). The compat dylib interposes the public
`_mmap`/`_mprotect`/`_munmap` symbols and they do intercept guest calls through the flat
namespace; no lower-level interposition was needed. `sigaction` and `signal` are interposed the
same way and `sigbus_probe.c` observes the translated signal through them.
