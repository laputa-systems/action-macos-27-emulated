# F4-05 upstream Darling proposals (not filed)

Base runtime: `darling-20261225-4f16480bc4` (`darling` commit
`4f16480bc4fa79c2dc51d000c416348980712863`; submodules `darling-xnu`
`535b95f68690422e25c4634672b190839ed9aa84`, `darling-Libc`
`3afdbfd4ce6a5fdfe72d0034f8c41143969dd6c0`, `darlingserver`
`06ac41301f5678170145ae254f65a8ece00b094b`).

These are issue/patch proposals for the Darling components behind the F4-05
compat interposers. They are not filed: posting outside joshuarli and
laputa-systems repositories needs Joshua's explicit consent. Each proposal
names the failing frozen XSH IDs it unblocks and the compat file that can be
retired once Darling itself behaves like Darwin 27.

## 1. Extended ACLs are dropped and sentinel `chmod` fails with EPERM

Files: `darling-xnu` `darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/impl/unistd/{chmod_extended.c,fchmod_extended.c}`,
`.../impl/stat/{stat64_extended.c,fstat64_extended.c,lstat64_extended.c}`, and
`darling-Libc` `posix1e/acl_file.c` / `gen/filesec.c`.

`sys_fchmod_extended` returns `0` immediately when `uid == KAUTH_UID_NONE ||
gid == KAUTH_GID_NONE || mode == -1`, before applying `mode` or `xsec`, so
`chmod(1) +a` reports `Operation not permitted`; `*_extended` stat syscalls
always report `xsec_size = 0`, so `acl_get_file()` never sees an ACL.
`acl_set_file` through `chmodx_np` passes the `kauth_filesec` to
`__chmod_extended`, which ignores it. Proposal: carry the `kauth_filesec` in a
private extended attribute (as `bsdflags` already does), apply `mode`/`chown`
independently, return the stored filesec from the extended stat calls, and
remove the `KAUTH_*_NONE` early return.

Unblocks `xsh.suite.rust.fs_transfer.v1`:
`macos::a_file_with_an_acl_is_copied_with_it_and_its_resource_fork`,
`macos::an_inherited_acl_neither_blocks_staging_nor_reaches_the_copy`.
Compat stand-in: `src/acl.c`.

## 2. Birth time, `ATTR_CMN_CRTIME`, symlink flags and `getumask`

Files: `darling-xnu` `.../helper/stat/birthtime.h`,
`.../helper/xattr/getattrlist_generic.c`, `.../helper/xattr/setattrlist_generic.c`,
`.../helper/misc/bsdflags.h`, `.../impl/stat/lstat.c`, `.../impl/unistd/chflags.c`,
`.../impl/unistd/fchflags.c`; `darling-Libc` `emulated/lchflags.c`.

Darling reads Linux `statx` birth time but `fsetattrlist(ATTR_CMN_CRTIME)` is
accepted and discarded, and `futimens` never applies Darwin's rule that moving
mtime earlier than creation time moves birth time back. Linux symlinks cannot
hold `user.*` xattrs, so `lchflags` writes the flag xattr through the
following `setxattr` path onto the referent and `lstat`/`fstat` never report
symlink `st_flags`. `getumask()` (Darwin 27) is not exported at all. Proposal:
store birth time and symlink flags in private xattrs (or an AppleDouble
sidecar for symlinks), apply CR TIME and the futimens rule, return flags from
`st_flags`, and export `getumask()`.

Unblocks `xsh.suite.rust.fs_transfer.v1`:
`macos::a_clone_keeps_every_kind_of_metadata`,
`macos::immutable_objects_are_published_before_they_are_locked`,
`macos::a_umask_that_hides_staging_is_refused_before_anything_is_created`.
Compat stand-in: `src/fsmeta.c`.

## 3. `O_SYMLINK` descriptors fail xattr and timestamp calls

Files: `darling-xnu` `.../conversion/fcntl/open.c`, `.../xnu_syscall/bsd/impl/fcntl/openat.c`,
`.../helper/xattr/xattr_store.c`, `.../impl/unistd/futimens.c`.

Darling maps `O_SYMLINK` to Linux `O_PATH | O_NOFOLLOW`; `fgetxattr`,
`fsetxattr`, `fremovexattr` and `futimens` on such a descriptor return
`EBADF`, while Darwin addresses the symlink itself. Proposal: resolve the
`/proc/self/fd/<n>` path and issue the no-follow path operation (as
`xattr_store.c` already does for `flistxattr` on symlinks) or keep a real
descriptor that accepts the no-follow calls.

Unblocks `xsh.suite.rust.fs_transfer.v1` symlink paths
(`immutable_objects_are_published_before_they_are_locked`,
`tree_preserves_bytes_symlinks_and_hardlink_groups`,
`generated_top_level_policy_matrix_matches_the_logical_model`).
Compat stand-in: `src/xattrfds.c`.

## 4. `fclonefileat` loses metadata and fails on non-reflink Linux filesystems

Files: `darling-xnu` `.../impl/misc/clonefile.c`.

`cloneFdToPath` uses Linux `FICLONE`; on ext4/overlay/tmpfs it returns
`EOPNOTSUPP` -> `ENOTSUP`, and on a reflink-capable filesystem the `FICLONE`
success path copies no xattrs, ACLs, BSD flags, birth time or
`com.apple.ResourceFork`. Proposal: after a successful clone, copy the
Darwin metadata (xattrs, ACL, flags, times including birth time, resource
fork), and define a documented copy fallback when the host filesystem cannot
reflink so clone semantics remain observable on Linux hosts.

Unblocks `xsh.suite.rust.fs_transfer.v1`:
`macos::a_clone_keeps_every_kind_of_metadata`.
Compat stand-in: `src/clone.c`.

## 5. `..namedfork/rsrc` path is not resolved

Files: `darling-xnu` `.../xnu_syscall/bsd/impl/unistd/openat.c` (and Libc open
wrappers).

Linux returns `ENOTDIR` for `<file>/..namedfork/rsrc`; Darwin opens the
resource fork as a readable file. Proposal: in the open path, translate a
final `..namedfork/rsrc` suffix (and `../namedfork/rsrc`) to the
`com.apple.ResourceFork` extended attribute and return a readable descriptor
over its contents.

Unblocks `xsh.suite.rust.fs_transfer.v1` resource-fork assertions in
`macos::a_clone_keeps_every_kind_of_metadata` and
`macos::a_file_with_an_acl_is_copied_with_it_and_its_resource_fork`.
Compat stand-in: `src/xsh.c` (`compat_open_resource_fork`).

## 6. PTY master `tcgetattr` and `isatty` state

Files: `darling-xnu` `.../helper/ioctl/termios.c` and ioctl conversions;
`darling-Libc` `gen/FreeBSD/isatty.c`, `gen/FreeBSD/termios.c`, `stdlib/grantpt.c`, `util/pty.c`.

Darling's `tcgetattr(master)` always succeeds (Linux ioctl), while Darwin 27
on arm64 returns `-1`/`ENOTTY` after `posix_openpt` until the peer slave has
been opened at least once (then it returns the slave's termios, as `openpty`
sees immediately). Darling's `isatty(master)` also depends on `ioctl(FIODTYPE)`
returning `D_TTY`, which disagrees on the hosted Linux runners. Proposal: in
Darling's pty clone emulation track whether the slave side has ever been
opened and return `ENOTTY` from master termios reads until then; report
`D_TTY` from `FIODTYPE` for a pty master.

Unblocks `xsh.suite.rust.xshi_cli.v1` (`terminal_storm::*`) and the ptytest
cluster in `xsh.suite.rust.core_compat_extra.v1` / `xshi_parity.v1`, while
keeping `cli.process.pty.v1` (`tcgetattr_master=-1`, `isatty_master=1`).
Compat stand-in: `src/termios.c`.

## 7. `vchroot_expand` rejects dirfd-relative paths whose expansion exceeds 4096 bytes

Files: `darling-xnu` `darling/src/libsystem_kernel/emulation/src/linux_premigration/vchroot_userspace.c`
(`struct vchroot_expand_args { char path[4096]; }` in `vchroot_expand.h`) and
`.../impl/fcntl/openat.c`, `.../impl/stat/fstatat.c`, `.../impl/stat/mkdirat.c`.

Every dirfd-relative call reads `/proc/self/fd/<n>` into a fixed 4096-byte
`current_path` and then appends components (`vchroot_run` returns
`-LINUX_ENOENT` when `len + current_path_len + 2 > sizeof(ctxt.current_path)`;
openat/mkdirat/fstatat also reject a 4096-byte path argument with
`ENAMETOOLONG`). A tree deeper than the host prefix + 4096 bytes therefore
fails even though Linux resolves each relative component against the dirfd
without materializing a full path; the XSH `fs_transfer`
`engine::iterative_transfer_preserves_a_tree_beyond_the_path_limit` test
creates and copies such a tree. Proposal: resolve dirfd-relative paths one
component at a time against the dirfd (or grow the expansion buffer
dynamically) so `openat`/`mkdirat`/`fstatat` and friends do not fail solely
because the full expanded path exceeds 4096 bytes.

Unblocks `xsh.suite.rust.fs_transfer.v1`:
`engine::iterative_transfer_preserves_a_tree_beyond_the_path_limit`.
Compat stand-in: raw Linux syscall fallback in `src/xsh.c` and
`src/fsmeta.c` (`src/linuxsys.h`), `clone.c` deep-destination fallback.

## 8. `hdiutil create/attach` for an exFAT volume

Files: Darling `src/tools`/`hdiutil` (Darling's `hdiutil` only implements
`attach`/`detach` and its `attach` needs a real mount); DiskImages /
DiskArbitration.

`xshi_cli::copies_and_moves_reach_a_volume_that_cannot_hold_the_journal`
runs `hdiutil create -size 32m -fs ExFAT` and `hdiutil attach -mountpoint`.
Proposal: implement `hdiutil create` and an unprivileged exFAT mount (or a
documented image-backed filesystem layer) whose `renamex_np`/`renameatx_np`
returns `ENOTSUP` for exclusive/exchange flags and whose mount boundaries
produce `EXDEV` on cross-volume renames, matching Darwin exFAT behavior.
Compat stand-in: `src/exfat.c` (emulated sparse image plus marked mountpoint
directory and `renameatx_np` boundary).

## 9. Children spawned with a fresh environment lose the compat layer and ignored signal dispositions

Files: Darling `src/startup/mldr` / `darlingserver` process spawn and
`libsystem_kernel` `execve`/`posix_spawn` emulation; `libsystem_c` `signal`.

Darwin keeps `SIG_IGN` dispositions across `exec`, and the campaign injects
`DYLD_INSERT_LIBRARIES` through the process environment. When a guest
program (e.g. `laputa-ptytest`) spawns a child with an explicit hermetic
`envp`, the child does not get the compat library, so under non-root Darling
its startup hangs in Directory Services/bootstrap lookup (the F4-03 issue),
and any ignored signal disposition is lost when the kernel/posix_spawn
resets it. Proposal: have Darling's `execve`/`posix_spawn` keep the injected
DYLD variables and ignored dispositions the way Darwin/macOS preserves
`SIG_IGN` across `exec`, or make the bootstrap path not depend on the compat
shim once the F4-03 launchd fix is built in.

Unblocks the `pty::*` scenarios in `xsh.suite.rust.core_compat_extra.v1`
(`pty::env_terminal_*`, `pty::cp_update_older_prompt_*`, `pty::btop_*`,
`pty::native_terminal_redirection_does_not_hang_up_its_session_leader`,
`pty::tui_terminal_signal_hook_restores_attributes_without_a_deferred_cleanup`),
`xshi.suite.rust.xshi_parity.v1` (`fdu`/`fs` PTY scenarios) and
`xsh.suite.rust.xshi_cli.v1`
(`terminal_storm::an_inherited_ignored_hangup_stays_ignored_in_raw_mode`).
Compat stand-in: `src/exfat.c` exec/spawn env preservation plus
`src/pagesize.c` ignored-signal replay.

## 10. `locale -a` omits `C.UTF-8`

Files: Darling `locale` tool (shipped in the runtime image's
`/usr/bin/locale`) and the runtime image's `/usr/share/locale/C.UTF-8`
directory.

Darling's Apple `locale` binary lists only directories in `/usr/share/locale`
that contain every category entry (`LC_COLLATE`, `LC_CTYPE`, `LC_MESSAGES`,
`LC_MONETARY`, `LC_NUMERIC`, `LC_TIME`); the image's `C.UTF-8` directory only
carries a symlink to `../UTF-8/LC_CTYPE`, so `locale -a` omits `C.UTF-8` even
though `setlocale("C.UTF-8")` works and native macOS 27 lists `C.UTF-8` and
`C`/`POSIX`. `laputa-ptytest`'s `TestEnv::hermetic_utf8("C.UTF-8")` runs
`/usr/bin/locale -a` and fails every parity/PTY scenario with
`Utf8LocaleUnavailable { locale: "C.UTF-8" }`. Proposal: make the runtime
image's `C.UTF-8` directory complete (or teach the locale tool to accept
`C.UTF-8` as macOS does).

Unblocks all `xsh.suite.rust.xshi_parity.v1` scenarios and the
`core_compat_extra::pty::*` scenarios that request a UTF-8 hermetic locale.
Compat stand-in: `src/locale.c` `readdir` synthesis for
`/usr/share/locale/C.UTF-8`.

## 11. Darwin userland tools missing from the runtime image (`/usr/bin/bg`, `/usr/bin/fg`, …)

Files: Darling `file_cmds`/`shell_cmds`/image packaging.

The runtime image's `/usr/bin` lacks macOS tools that parity scenarios invoke
by PATH lookup (observed: `bg` and `fg`, which on macOS are shell scripts
reporting `no job control` outside job control). `xshi_parity` scenario
`builtins::bg_is_not_a_builtin` therefore reports `bg: not found` instead of
`/usr/bin/bg: line 4: bg: no job control`. This is a runtime-image gap, not a
compat-layer behavior; proposal: ship the missing Darwin shell command
scripts/tools in the runtime image.

Affects `xsh.suite.rust.xshi_parity.v1` scenarios whose golden transcripts
invoke macOS `/usr/bin` tools absent from the image (observed:
`builtins::bg_is_not_a_builtin`).

## 12. `waitid` masks the exit status in `si_status`

Files: `darling-xnu` `.../impl/process/waitid.c` (or the Darwin libc waitid
wrapper) and `libsystem_c`.

Darwin's `waitid(..., WEXITED|WNOWAIT)` reports the unmasked exit code in
`si_status` (`_exit(300)` -> `si_status == 300`), while `waitpid` masks it to
8 bits (`WEXITSTATUS == 44`); Linux's `waitid` reports 44 in both. Darling
passes the Linux `si_status` through, so ptytest-based harnesses record
`Code(44)` where the native macOS oracle records `Code(300)`.

Unblocks `xsh.suite.rust.xshi_parity.v1`:
`scenarios::exit_code_wraps_modulo_256`.

## 13. PTY names are `/dev/pts/N` instead of Darwin `/dev/ttysNNN`

Files: `darling-xnu` `.../helper/ioctl/termios.c`, `.../impl/unix/grantpt.c`
(or `libsystem_c` `ttyname`/`ptsname`).

Darwin arm64 names PTY slaves `/dev/ttys000`, `/dev/ttys001`, …; Darling
exposes Linux `/dev/pts/N`, so `tty <&0` prints `/dev/pts/0` where the oracle's
normalized transcript expects `/dev/ttys<N>`. Proposal: present Darwin tty
names from `TIOCPTYGNAME`/`ptsname`/`ttyname` and map them to the host
pseudo-terminal.

Unblocks `xsh.suite.rust.xshi_parity.v1`:
`catchup::single_command_sees_one_terminal_for_all_standard_streams`, and
other scenarios whose transcript includes `tty`/`ttyname` output.

## 14. Interactive job-control stop/resume (Ctrl-Z, `fg`, stopped pipelines)

Files: `darlingserver` process/signal and `libsystem_kernel`
`wait4`/`waitid`/`posix_spawn` process-group handling (`libkqueue`
`EVFILT_PROC`).

24 `xshi_parity` scenarios that suspend a foreground job with Ctrl-Z and
resume it with `fg` fail under Darling: `xshi`'s foreground wait does not
return a stopped-job prompt and the parity harness times out. Dev-container
probes show the pieces that work and the pieces that differ:

- an isolated child in its own process group is stopped by an explicit
  `kill(-pgid, SIGTSTP)` and by a terminal `^Z` with `tcsetpgrp` handover, and
  `waitpid(..., WUNTRACED)` reports `WIFSTOPPED` (stop status `0x117f`, i.e.
  stop signal 17 rather than Darwin `SIGTSTP` 18);
- `waitid(..., WSTOPPED|WCONTINUED)` reports stopped `si_status = 19` and
  continued `si_status = 18`, swapped relative to Darwin (`SIGTSTP` 18,
  `SIGCONT` 19);
- in the real xshi flow (`scenarios::job_suspend_and_resume`) the screen shows
  `^Z` and no prompt within 30 s, as if the stop did not reach the foreground
  job's group (e.g. the spawned job's process group differs from the one
  `tcsetpgrp` was given, so the terminal stop signal stops the shell's group).

Proposal: verify `posix_spawn`/`setpgid`/`tcsetpgrp` and `wait4` stop-status
encoding and signal-number mapping under Darling, so the interactive shell's
group ownership and stopped-job notifications match Darwin.

Affects `xsh.suite.rust.xshi_parity.v1`:
`scenarios::job_suspend_and_resume`, `scenarios::exit_with_a_suspended_job_warns`,
`scenarios::ctrl_d_with_a_suspended_job_warns_before_forcing`,
`builtins::pipeline_suspend_and_resume_*`, `builtins::stopped_pipeline_discards_the_remaining_list`,
`builtins::all_external_stopped_pipeline_discards_the_remaining_list`,
`builtins::second_ctrl_z_is_refused_and_the_first_job_stays_resumable`,
`builtins::fg_reaps_a_stopped_command_killed_from_outside`,
`builtins::fg_drops_the_rest_of_a_stopped_and_or_list`,
`builtins::confirmed_exit_with_a_stopped_job_keeps_the_requested_status`,
`builtins::exit_twice_with_a_stopped_job_exits`,
`builtins::forced_exit_with_a_stopped_pipeline_leaves_no_stage_behind`,
`builtins::pipeline_stage_that_stops_itself_suspends_the_whole_job`,
`forced_exit_terminates_a_stopped_job`,
`catchup::occupied_job_slot_restores_new_job_terminal_modes_before_continuing`,
`editor::osc133_suspended_job_and_fg_emit_completion_markers`,
`editor::repeated_stop_resume_preserves_command_boundaries`,
`pickers::process_picker_can_kill_a_suspended_child_and_fg_reaps_it`,
`fs::native_fs_ctrl_z_is_ignored_during_copy_and_external_job_control_still_works`
(and the SIGPIPE-related pipeline cases after the compat SIGPIPE reset fix).
