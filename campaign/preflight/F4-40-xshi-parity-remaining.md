# F4-40 — remaining `xshi_parity` gaps (lane F4-40)

Role: close the four remaining deterministic gaps in `xsh.suite.rust.xshi_parity.v1`
(`builtins::bg_is_not_a_builtin`, `catchup::git_log_pages_on_a_converged_terminal`,
`catchup::single_command_sees_one_terminal_for_all_standard_streams`,
`fs::native_fs_broken_stderr_cancels_bounded_work_and_keeps_the_prompt_usable`) that remained
after F4-38 fixed `scenarios::exit_code_wraps_modulo_256` (373 passed / 4 failed on 26.04;
372 / 5 on 24.04 including the F4-14 PTY flake `editor::repeated_stop_resume_preserves_command_boundaries`,
runs 53049080230 / 53056824460).

Base: accepted main `a1a43fa`; published runtime `runtime-dev-3d0876c7`
(`darling-macho.tar.xz` sha256 `87bcef81…`, `darling-host-arm64.tar.xz` sha256 `857f9202…`).
Frozen corpus, manifests, oracles, fixtures and `tools/eval` unchanged.

## 1. Triage and platform facts

Each gap was re-checked against the frozen `df05e890` source and a macOS 27.3 oracle probe
(`devprobe`, `devprobe2`, `shprobe` built with `zig cc -target aarch64-macos.27.0` and run under a
PTY on the oracle host):

| ID | observed on macOS 27.3 oracle | observed in the Darling guest before this lane | layer that can close it |
|---|---|---|---|
| `builtins::bg_is_not_a_builtin` | `/usr/bin/bg` is the 120-byte FreeBSD public-domain script (`sha256 6b84445c…`) that runs `builtin bg` under `/bin/sh`; it prints `/usr/bin/bg: line 4: bg: no job control` and exits 1 | guest `/usr/bin/bg` missing; xshi reports `bg: not found` | guest image `/usr/bin` content: the parity harness sets `PATH=/usr/bin:/bin:/usr/sbin:/sbin` in a hermetic environment (`crates/xshi/tests/parity.rs`), so PATH staging cannot reach it |
| `catchup::git_log_pages_on_a_converged_terminal` | `/usr/bin/git` is Apple Git 2.54, `less` pages, and the CommandLineTools system gitconfig (`/Library/Developer/CommandLineTools/usr/share/git-core/gitconfig`) sets `[init] defaultBranch = main` so the prompt reads `~/repo main` | guest `/usr/bin/git` is the 66,944-byte CommandLineTools launcher calling `xcrun`, failing on the absent CLT; the pinned Darwin Git distribution is staged for other suites only on PATH, which the parity PTY harness ignores | guest image `/usr/bin/git` content (or runner staging into the guest prefix) plus `init.defaultBranch=main` |
| `catchup::single_command_sees_one_terminal_for_all_standard_streams` | `ttyname(0)`/`ttyname_r(0)`/`ptsname(master)` return `/dev/ttys009`/`/dev/ttys010` (`TIOCPTYGNAME` also returns `/dev/ttys010`); `/usr/bin/tty` imports only `_ttyname` | `tty` prints `/dev/pts/N`; the PTY harness normalizes only `/dev/ttys<digits>` on the macOS target (`normalize_pty_paths`) | compat Darwin `/dev` view (`ttyname`/`ttyname_r`/`ptsname`/`ptsname_r` return `/dev/ttysNNN`, `open`/`openat` translate back to `/dev/pts/N`); proper convergence is Darling's own tty naming |
| `fs::native_fs_broken_stderr_cancels_bounded_work_and_keeps_the_prompt_usable` | `/dev/full` does not exist: `stat` returns `ENOENT`, `open(..., O_WRONLY)` returns `ENOENT`, `open(..., O_WRONLY\|O_CREAT\|O_TRUNC)` returns `EPERM` (devfs refuses node creation); the same holds for `/dev/shm`, `/dev/mqueue`, `/dev/core` and `/dev/pts` | guest `/dev` is the host Linux `/dev`: `/dev/full` exists (`crw-rw-rw- 1,7`), the redirect opens, verbose output writes fail `ENOSPC` inside the child, status 1 with no error line | compat Darwin `/dev` view: the Linux-only devtmpfs nodes Darwin's devfs does not carry report `ENOENT` (`EPERM` on `O_CREAT` at the node) |

## 2. Changes

### 2.1 Compat dylib `runtime/compat/bin/libdarwin27compat.dylib`

`src/tty.c` (new) + `src/xsh.c` + `src/termios.c`; rebuilt with `sh runtime/compat/build.sh`
on the macOS 27.3 host. Lane dylib sha256 `c0f9709270fcaeb87c6bd9ff3ce5c8e15f7df43d1a9ee8657e631d6e37c2ff43`
(was `0119e42087eabd8d3146976cd611ca576e7f6308df71a2258985514fa5638edd`).

After merging main (`5b650bd`, which carries F4-39 `vol.c`/`fsmeta.c` and F4-42 `run_suite.py`
guest-cc staging) the coordinator rebuilt the dylib from the combined sources:
`runtime/compat/bin/libdarwin27compat.dylib` sha256
`a2c7323807fe5e25efec2075a96a054a6b4a988986e9b88929c50ce98cf41894` (`runtime/compat/binary.sha256`),
same source set (F4-40 + F4-39 changes), and combined `suite_environment` so `stdlib` keeps both
the guest `cc` and the git PATH wrapper while `xshi_parity` gets the staged git tree for the shim
with no PATH change.

- `src/tty.c`: presents Darwin's `/dev` view over Darling's host Linux `/dev`.
  `ttyname`, `ttyname_r`, `ptsname`, `ptsname_r` rewrite a `/dev/pts/<n>` answer to
  `/dev/ttysNNN` (n zero-padded to three digits, the shape of Darwin's names; the number is the
  Linux devpts index). `compat_devfs_check_open` translates `/dev/ttysNNN` paths back to
  `/dev/pts/N` and hides the Linux-only nodes `full`, `shm`, `mqueue`, `core`: `ENOENT`, or
  `EPERM` for `open`/`openat` with `O_CREAT` on the node itself, matching macOS devfs.
  `compat_tty_raw_ptsname` keeps the compat PTY slave-open tracking in `termios.c` keyed on the
  raw Linux name.
- `src/xsh.c`: `open`/`openat` call `compat_devfs_check_open` before noting slave opens and
  passing the (possibly translated) path to the real call.
- `src/termios.c`: `compat_is_pty_master` asks `compat_tty_raw_ptsname` so `openpty` and
  `tcgetattr`/`isatty` keep matching `/dev/pts/N` opens now that `ptsname_r` answers Darwin names.

Native unit check of the path mapping (`clang -O1 -Wall -Wextra` on `src/tty.c` + a test main):
`tty_unit failures=0` (23 checks: `/dev/ttysNNN` ↔ `/dev/pts/N` for 0/9/1000, non-matching
names untouched, `/dev/full` `ENOENT`/`EPERM`, `/dev/shm` node vs child, `/dev/mqueue`,
`/dev/core`, `/dev/fullness` untouched).

### 2.2 Runner guest staging `qualification/xsh/scripts/guest_shim.c` + `run_suite.py`

The PTY parity harness starts shells with a hermetic environment whose `PATH` is
`/usr/bin:/bin:/usr/sbin:/sbin`, so the F4-15 staged-tools PATH cannot serve `git` inside a parity
scenario (commit `149f9fa` tried and `82e80ae` reverted it). The guest shim that already exposes
the pinned source tree at `/tmp/f4-01/xsh-src` now also installs the two `/usr/bin` tools the
runtime image lacks, inside the per-case Darling prefix (written to a temporary name and renamed,
so a hard-linked prefix copy cannot alter the installed image):

- `/usr/bin/bg`: the macOS 27.3 `/usr/bin/bg` script verbatim (120 bytes, public domain
  `$FreeBSD$` script, host sha256 `6b84445c57c474382fd4083629b8308d189e10a9a2bbd66c06b288e56b5b08a8`),
  not derived from the golden transcript;
- when the pinned Darwin Git distribution is staged under
  `/Volumes/SystemRoot/tmp/f4-01/tools/git` (13 MB; `git-2.56.0-aarch64-apple-darwin.tar.xz`
  sha256 `05f072a8…`, `bin/git` sha256 `c60d3e4a…`): `/usr/bin/git` runs it, and
  `/etc/gitconfig` sets `[init] defaultBranch = main` — the setting the oracle host's
  CommandLineTools gitconfig carries (the staged Git's compiled system config path is
  `/etc/gitconfig`).

`run_suite.py`: `GUEST_GIT_CASES = ("xsh.suite.rust.xshi_parity.v1", "xsh.suite.scripts.stdlib.v1")`.
`suite_environment` calls `stage_guest_git(tools)` for both; only `scripts.stdlib` keeps the
guest PATH wrapper (unchanged behavior). `xshi_parity` gets the staged tree for the shim and no
PATH change. Full tools (`GUEST_TOOLS_CASES`: `integration`, `scripts.top`) already include the
git tree.

## 3. Verification

Container `f440` (`docker --context ctrs`, Ubuntu 26.04 arm64, user `runner` uid 1001,
`DARLING_NONROOT=1`): published runtime `runtime-dev-3d0876c7` extracted from the two release
archives (sha256 above), `runtime/loader/loader.py` driving the guest, baseline compat dylib
`0119e42087eabd8d3146976cd611ca576e7f6308df71a2258985514fa5638edd` and fixed dylib
`c0f9709270fcaeb87c6bd9ff3ce5c8e15f7df43d1a9ee8657e631d6e37c2ff43` (`work-base` / `work-fix` are
the loader trees with the matching digest files). The frozen `df05e890` `verification`-profile
`xshi_parity` binary and `xsh` product were built from the frozen source archive on the macOS
27.3 host (Rust `nightly-2026-11-09`, target `aarch64-apple-darwin`, 377 IDs). The guest shim
(`qualification/xsh/scripts/guest_shim.c`) was compiled with `zig cc -target aarch64-macos.27.0`
from `HEAD` (baseline) and from the lane change (fixed). The test binary was staged at its baked
`CARGO_MANIFEST_DIR` path (`/Users/josh/.../f4-40-xshi-parity/.work/tmp/xsh-src`) as a real
directory inside each case's Darling prefix: a prefix symlink to `/Volumes/SystemRoot/tmp/f4-01/xsh-src`
resolved for `ls` but Darling's `execve` of the `xshi` link whose target traversed that symlink
returned `ENOENT` (procedure finding, not a product difference).

### 3.1 Host oracle and static checks

- Native macOS 27.3 run of the built binary, the four IDs: `builtins::bg_is_not_a_builtin ... ok`
  (0.99 s), `catchup::git_log_pages_on_a_converged_terminal ... ok` (1.75 s),
  `catchup::single_command_sees_one_terminal_for_all_standard_streams ... ok` (0.36 s),
  `fs::native_fs_broken_stderr_cancels_bounded_work_and_keeps_the_prompt_usable ... ok` (1.20 s);
  the full binary natively: `test result: ok. 377 passed; 0 failed; 0 ignored; 0 measured;
  0 filtered out; finished in 290.90s`.
- Oracle probes (`devprobe`, `devprobe2`, `shprobe` under a PTY): `ttyname(0)=/dev/ttys009`,
  `ttyname_r(0)=rc:0 '/dev/ttys009'`, `ptsname(master)=/dev/ttys010`,
  `ptsname_r(master)=rc:0 '/dev/ttys010'`, `TIOCPTYGNAME(master)='/dev/ttys010'`;
  `stat(/dev/full)=-1 errno=2`, `open(/dev/full,O_WRONLY|O_CREAT|O_TRUNC)=-1 errno=1`,
  `open(/dev/full,O_WRONLY)=-1 errno=2`; `/dev/shm`, `/dev/mqueue`, `/dev/core`, `/dev/pts`
  absent, `/dev/null`/`zero`/`random`/`urandom`/`tty`/`ptmx`/`fd`/`stdin`/`stdout`/`stderr`
  present. `/usr/bin/bg` (`sha256 6b84445c…`, 120 bytes) run under `/bin/sh` prints
  `/usr/bin/bg: line 4: bg: no job control` and exits 1; `/usr/bin/git` is Apple Git 2.54.0
  (`/Library/Developer/CommandLineTools/usr/share/git-core/gitconfig` sets
  `[init] defaultBranch = main`).
- `tty_unit` (clang `-O1 -Wall -Wextra`, `src/tty.c` + test main): `tty_unit failures=0`
  (23 checks: `/dev/ttysNNN` ↔ `/dev/pts/N` for 0/9/1000, non-matching names untouched,
  `/dev/full` `ENOENT`/`EPERM`, `/dev/shm` node vs child, `/dev/mqueue`, `/dev/core`,
  `/dev/fullness` untouched).
- `run_suite.suite_environment` unit check with a staged git tree: `xshi_parity` returns only
  `SSL_CERT_FILE` after staging `<tools>/git`, `stdlib` still appends the git PATH wrapper,
  `integration` still requires the full tool set, `crate.xsh` unchanged.
- `zig cc -target aarch64-macos.27.0 -Wall -Wextra guest_shim.c`: no output; `python3 -m
  py_compile qualification/xsh/scripts/run_suite.py`: ok.

### 3.2 Guest probes before and after (container `f440`)

All through `loader.py --mode nonroot` with the staged probes (`devprobe`, `devprobe2`,
`shprobe`); the loader's stdin is not a PTY, so `ttyname(0)` answers `ENOTTY` in both runs and
the master/slave names come from `posix_openpt`/`ptsname`.

| probe | baseline `0119e420` + HEAD shim | fixed `c0f97092` + lane shim |
|---|---|---|
| `ptsname(master)` / `ptsname_r(master)` | `/dev/pts/0` | `/dev/ttys000` |
| `TIOCPTYGNAME(master)` | `/dev/pts/0` | `/dev/pts/0` (residual, §4) |
| `stat(/dev/full)` | `0` (char device) | `0` (residual, §4) |
| `open(/dev/full, O_WRONLY\|O_CREAT\|O_TRUNC)` | fd 3 | `-1 errno=1` `EPERM` |
| `open(/dev/full, O_WRONLY)` | fd 3 | `-1 errno=2` `ENOENT` |
| `/dev/shm`, `/dev/mqueue`, `/dev/core` node `open(..., O_CREAT)` | succeeds (dir or node) | `-1 errno=1` `EPERM` |
| `/dev/shm`, `/dev/mqueue`, `/dev/core` node `open(O_RDONLY)` | fd 3 | `-1 errno=2` `ENOENT` |
| `/dev/shm/x` `open(..., O_CREAT)` | fd 3 | `-1 errno=2` `ENOENT` |
| `shm_open("/f440probe")` | fd 3, errno 0 | fd 3, errno 0 |
| `/dev/null`, `/dev/zero`, `/dev/random`, `/dev/urandom`, `/dev/ptmx`, `/dev/fd`, `/dev/stdin`, `/dev/stdout`, `/dev/stderr`, `/dev/console` | unchanged | unchanged |
| `/usr/bin/bg` | absent; `/usr/bin/bg` → `sh: No such file or directory`, 127 | 120-byte script; prints `/usr/bin/bg: line 4: bg: no job control`, rc 1 |
| `/usr/bin/git` | 66,944-byte CLT launcher; `--version` → `xcrun: developer path '/Library/Developer/CommandLineTools/' is invalid…`, rc 1 | 68-byte wrapper; `git version 2.56.0`, rc 0 |
| `/etc/gitconfig`, `git init` HEAD | absent | `[init]\n\tdefaultBranch = main`; `ref: refs/heads/main` |

The loader's own `--env` injection still applies compat to the shim and every guest child; the
`shprobe` run of `/usr/bin/bg` and `/usr/bin/git` is the same guest prefix and environment the
parity tests use.

### 3.3 Frozen IDs (container `f440`)

| ID | baseline `0119e420` + HEAD shim | fixed `c0f97092` + lane shim |
|---|---|---|
| `xshi_parity::builtins::bg_is_not_a_builtin` | **FAILED** 4.53 s: expected `\|/usr/bin/bg: line 4: bg: no job control`, actual `\|bg: not found` | **ok** 14.76 s |
| `xshi_parity::catchup::git_log_pages_on_a_converged_terminal` | **FAILED** 36.74 s: `wait for screen text: Timeout { … deadline: Some(30s) … }` (git never printed `line 000`) | **ok** 28.06 s |
| `xshi_parity::catchup::single_command_sees_one_terminal_for_all_standard_streams` | **FAILED** 9.34 s: expected `\|/dev/ttys<N>`, actual `\|/dev/pts/0` (three rows) | **ok** 5.62 s |
| `xshi_parity::fs::native_fs_broken_stderr_cancels_bounded_work_and_keeps_the_prompt_usable` | **FAILED** 8.50 s: expected EPERM lines and `native-fs-status-2`, actual no error lines and `native-fs-status-1` | **ok** 26.54 s |

(Test wall times in the shared-VM container are several times the native 0.36–1.75 s; each
scenario's per-step deadline is 30 s and the full case timeout 1800 s.)

### 3.4 Full `xshi_parity` run

Frozen binary args (`--test-threads=4`), `--timeout 1800`, fixed compat and shim, shared ctrs
VM (lane F4-39's container was also running during the run): `test result: FAILED. 374 passed;
3 failed; 0 ignored; 0 measured; 0 filtered out; finished in 362.23s` (loader rc 101). The four
lane IDs and `scenarios::exit_code_wraps_modulo_256` all `ok`. The three failures are the
load/timing class of the shared VM:

- `builtins::pipeline_reports_a_missing_stage_while_the_job_runs`: `xshi: no new prompt within
  30s` after `fg` / `^C` (screen showed `xshi: resuming: nosuch | ./bin/late` and `^C`).
- `fs::native_fs_ctrl_z_is_ignored_during_copy_and_external_job_control_still_works`: the
  documented F4-14 loaded-host 30 s step timeout (`xshi: no new prompt within 30s`) while
  `cp -r --jobs 1 source-tree` was at `7184/7442 files`.
- `scenarios::history_resize_rerenders_pager`: the `after_resize` frame was recorded with
  `cursor=0,9` instead of `1,1` (resize repaint race under load).

Rerunning those three exact IDs standalone with `--test-threads=1` in the same prefix:
`pipeline_reports_a_missing_stage_while_the_job_runs ... ok` (2.57 s),
`native_fs_ctrl_z_is_ignored_during_copy_and_external_job_control_still_works ... ok` (34.21 s,
close to the 30 s step bound), `history_resize_rerenders_pager ... ok` (1.47 s). They are the
known F4-14 load class, not caused by this change; the native macOS 27.3 run of the same binary
is 377/0 (§3.1) and the both-runner matrix remains the gate.

## 4. Residual differences and removal conditions

1. **Raw `ioctl(TIOCPTYGNAME)`** (Darling `darling-xnu`
   `darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/helper/ioctl/termios.c`,
   `BSD_TIOCPTYGNAME`) still formats `/dev/pts/%d`; `src/tty.c` presents the Darwin name at the
   libc `ttyname`/`ttyname_r`/`ptsname`/`ptsname_r` boundary and translates open paths, so
   programs that call the ioctl directly still see the Linux name. Convergence: format
   `/dev/ttys%03d` in the fork and map open paths natively, then delete the name mapping from
   `src/tty.c`. (`rustix::pty::ptsname` on macOS uses `ptsname_r` through `dlsym`, so xsh's
   `unix.open_pty` and `unix.ttyname` both see `/dev/ttysNNN` and stay consistent with each
   other, including the frozen `stdlib/tty_prims.xsh` invariants.)
2. **`stat`/`lstat`/`fstatat`/`access`** on the masked nodes and on `/dev/ttysNNN` are not
   interposed (`src/fsmeta.c` belongs to lane F4-39 and was not edited here): `stat("/dev/full")`
   still succeeds in the guest while `open` reports `ENOENT`/`EPERM`. The frozen ID only depends
   on the open path. Follow-up: extend the same devfs policy to `fsmeta.c` (or native Darling
   devfs). Likewise `/dev/pts` stays reachable (the devpts the PTY harness and Darling libc use
   underneath); Darwin has no `/dev/pts`.
3. **`/usr/bin/bg`, `/usr/bin/git`, `/etc/gitconfig` are runner staging**, installed into the
   per-case Darling prefix by `qualification/xsh/scripts/guest_shim.c` (rename-based, so a
   hard-linked prefix copy does not alter the installed image) and only when the pinned Git tree
   is staged; the installed runtime image is unchanged. Removal condition: when the runtime
   image ships the macOS `/usr/bin/bg` script and a working `/usr/bin/git` (or a CLT
   replacement) with the CommandLineTools `init.defaultBranch = main` system gitconfig, delete
   the staging block from `guest_shim.c` and revert `GUEST_GIT_CASES` in `run_suite.py`.
4. **`xshi_parity` stages the pinned Git distribution on demand** through the existing
   `stage_guest_git` (as `scripts.stdlib` already did); the guest PATH of the parity suite is
   unchanged, because the PTY harness sets `PATH=/usr/bin:/bin:/usr/sbin:/sbin` itself
   (`crates/xshi/tests/parity.rs` lines 698/715) and would ignore a PATH prefix.
5. **Frozen corpus, manifests, oracles, fixtures and `tools/eval` are unchanged.** No fork
   branch or fork build is needed for these four IDs. Re-gate input for the captain: the compat
   dylib digest `c0f97092…` (`runtime/compat/binary.sha256`) plus the runner changes in
   `qualification/xsh/scripts/guest_shim.c` and `run_suite.py`; expected `xshi_parity` 377
   passed / 0 failed on both runners (or 376/1 only if the F4-14
   `editor::repeated_stop_resume_preserves_command_boundaries` load flake appears on 24.04).
