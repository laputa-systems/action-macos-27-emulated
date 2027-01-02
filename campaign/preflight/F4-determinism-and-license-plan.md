# F4 determinism, source fixes and license closure plan (owner review 2026-12-28)

Owner review (via Chief of Staff, request 6bb94ab3): stop treating intermittent crashes as benign
flakes; concentrate on deterministic reproductions of signal delivery, process teardown and
cancellation, then fix them in Darling's underlying implementation (source-level fixes in the
fork `laputa-systems/darling`, upstream where general — not interposers); close the license and
corresponding-source obligations before publishing another runtime release (the legal sign-off is
the owner's; prepare the bundle, notice set and provenance manifest and put them in the repo /
release checklist — for `runtime-dev-9b3855c` too).

Constraints: Sentry is shared/heavy again → GitHub-hosted runs and light local work only.

## 1. Deterministic reproducers first (order)

Each gets a minimal standalone reproducer (guest via the existing harness + native Mac oracle
where applicable), a deterministic pass/fail command, then a fork source patch.

1. **Socket backlog hang** — `xsh.suite.rust.integration.v1::integration::runtime::unix_connect_stream::unix_connect_stream_full_backlog_is_refused_at_once`
   hangs past 60 s in every run (nightly `6fb6914`, fork `e05cdeb`, pinned `05f29c9`, all
   `rc 124` at the suite cap). Reproducer: AF_UNIX listener with backlog N, fill N+ pending
   connects, next connect must fail immediately (`ECONNREFUSED`/`EAGAIN`) as on macOS — shows
   whether Darling's `listen`/`connect`/accept path waits instead of refusing.
2. **Job control / wait status** — `xsh.suite.rust.integration.v1::runtime::pipeline_job::*` 4 IDs
   (`pipeline_job_reports_exit_while_another_stage_stays_stopped`,
   `pipeline_job_stop_of_one_stage_stops_its_running_peer`,
   `pipeline_job_stops_and_resumes_three_stages`, `pipeline_job_stops_and_resumes_two_stages`) and
   `xshi_parity` pipeline IDs (`pipeline_reports_a_missing_stage_while_the_job_runs`,
   `pipeline_stage_that_stops_itself_suspends_the_whole_job`,
   `pipeline_suspend_and_resume_keeps_job_owned`,
   `pipeline_suspend_and_resume_retains_every_stage`) plus `exit_code_wraps_modulo_256` and
   `bg_is_not_a_builtin`. Reproducer: pipeline of stopped/resumed stages; assert
   `waitid(WNOWAIT|WSTOPPED)` reporting (`si_status` masking, continuation) and terminal
   foreground process-group ownership (fix targets: xnu `wait4`/`waitid` emulation, `libsystem_c`,
   `job control` TTY pgrp in `libsystem_kernel`; `/usr/bin/bg` is a missing guest binary —
   image-side, not a signal bug).
3. **Process teardown and cancellation** — `signal_storm_oracle_rejects_a_descendant_that_escapes_cleanup`,
   `sigterm_mid_frame_runs_cleanup_and_closes_the_socket`,
   `unix_stream_signal_during_deadline_wait_closes_peer`,
   `unix_pid1_wake_descriptor_preserves_bytes_and_validates_readiness`; xsht
   `isolated_files` (`timed out stopping isolated file descendants`); `scripts.top` /
   `scripts.stdlib` early abort after the xsht cancellation hang (`native test thread remains
   running after 6s of cancellation`). Reproducer: spawn a process family, SIGTERM the leader,
   assert every descendant is signalled and reaped within a bound; plus the cancellation path's
   process-family enumeration (`proc_listpids`/session details) through `libsystem_kernel`
   proc_info and `libproc`.
4. **Signal delivery under pipes and terminal** — the intermittent `rc 139` (SIGSEGV after
   `test_broken_pipe` in `xsh.suite.rust.core_compat_boundaries.v1` on 26.04 once) and
   `rc 141` (SIGPIPE death in `xsh.suite.crate.xsh-net.v1` and `xsh.suite.scripts.stdlib.v1`
   on 26.04) plus `fatal_crash_signal_during_a_command_restores_the_outer_terminal` and
   `native_fs_broken_stderr_cancels_bounded_work_and_keeps_the_prompt_usable`. Reproducer: writer
   writes to a pipe whose read end is closed, with SIGPIPE default/ignored/blocked and across
   exec/spawn (the `execenv` signal replay is compat today — the fix belongs in
   `libsystem_c`/kernel signal delivery), and the broken-pipe test family run in a loop to turn
   the 1-in-N crash into a recorded deterministic failure.
5. **Terminal and PTY discrepancies** — `git_log_pages_on_a_converged_terminal`,
   `single_command_sees_one_terminal_for_all_standard_streams` (`/dev/pts` vs `/dev/ttysNNN`,
   `ioctl(FIODTYPE)`, pty env). Reproducer: pty pair check on Darwin naming and `tcgetattr`
   semantics; fix in Darling's pty/devfs implementation.

Out of this set, not signal/teardown: `xsh-fuzz` generator/soundness tests, `xsh` atomic-write
char-boundary and `/usr/bin/python3`-absent IDs, `usr.suite.hook_release.v1` population (needs
the per-user session running as the user — the fork runtime changed the launchd ownership but
the system agents are still uid 0; follow-up in `src/launchd`), `usr.suite.sync_fresh_home.v1`
(F4-08 host-provisioning lane).

## 2. Where the fixes land

- Fork `laputa-systems/darling` master first (runtime is pinned to `runtime-dev-9b3855c`), each
  fix a small commit with the reproducer in its message; host-side source in
  `src/external/xnu` (darling branch), `src/launchd`, `src/libsystem_c`, `src/libsystem_kernel`
  as applicable.
- Upstream: for each fix, a `darlinghq/darling` (or submodule repo) PR draft with the native-Mac
  oracle result and removal condition; posting to `darlinghq` needs Joshua's explicit consent —
  drafts only until then.
- When a source fix lands, delete the matching compat interposer row (convergence map): the
  `src/execenv.c` signal-disposition replay, `src/proc.c` (done upstream via F4-07a patch when
  folded in), `src/sockets.c`, etc.
- Each fix is validated on GitHub-hosted runs: the targeted frozen case(s) + the
  `f4-qualify` matrix on the rebuilt runtime, comparing exact passing IDs.
- No new runtime release until the license bundle below is attached (republishing
  `runtime-dev-9b3855c` content is a separate owner-gated step).

## 3. License-notice and corresponding-source bundle plan

For `runtime-dev-9b3855c` (pinned `9b3855c`, upstream base `20a5aba22f89`) now, and as a standing
release checklist afterwards:

1. **Notices set** (`darling-license-notices`, currently `pending_build` in the manifest):
   - top-level `LICENSE` (GPL-3.0) and `THIRD-PARTY-NOTICES.md` from the fork tree at `9b3855c`
     (already authored: Nimbus Sans AGPL, Adwaita LGPL, etc.);
   - per-submodule license/notice files for all recursive submodules at their pinned commits
     (source tree scan; shipped once as a bundle; include a `NOTICES-INDEX.tsv` mapping path →
     license file → submodule commit).
2. **Corresponding source offer**:
   - `SOURCE-MANIFEST.tsv` at `9b3855c`: fork repository URL + commit, every recursive submodule
     path, repository URL (resolving the relative `.gitmodules` URLs to `darlinghq/…`), and the
     pinned commit — plus the build script/recipe (`fork-runtime-build.yml` at `62f2643`, run
     52221344775) and the component selection/CMake flags.
   - a `darling-source-9b3855c.tar.xz` (or a checksummed git-archive pointer) of the superproject
     at `9b3855c`; submodules remain obtainable by commit from their public repositories. Written
     source offer statement in the bundle README.
3. **Provenance manifest**: build run/commit, components, static-libxml2 flags, artifact
   sha256/size (macho `391b3716…` 171,295,776 B; host `d222e169…` 5,253,632 B), SBOM-style
   package list (the build image's Debian packages) where feasible.
4. **Publish**: attach the bundle files to the `runtime-dev-9b3855c` GitHub release (asset set
   under the same immutable tag), record `darling-license-notices` `size_bytes`/`sha256` +
   immutable release coordinate in `runtime/manifest/manifest.json`, and record the toolchain
   identity/digest (Ubuntu 26.04 clang, cmake 4.4.5 from `.github/tools.lock.json`) and the SDK
   identity (macho archive digest) so `runtime_digest` can move to `built` — with the license
   review still `open` until the owner signs off.
5. **Release checklist** (new doc `runtime/license/README.md` or
   `campaign/preflight/runtime-release-checklist.md`): before any runtime release — notices bundle
   attached + indexed, source manifest current for the exact commit, provenance manifest, manifest
   artifacts built, legal-review status line; the `runtime-dev-9b3855c` release notes updated to
   link the notices/source bundle.

## Status (2026-12-28T13:55Z)

- **License bundle published** for `runtime-dev-9b3855c`: `darling-license-notices-9b3855c.tar.xz`
  (68,140 B, sha256 `0575bf28…`; `LICENSE`, `THIRD-PARTY-NOTICES.md`, `SOURCE-MANIFEST.tsv` with
  all 187 submodules + commits, `NOTICES-INDEX.tsv` with 70 submodule licence files fetched at
  their pinned commits, `submodules/…`, `NOTICES-DIGESTS.tsv`, `PROVENANCE.json`, `SOURCE-OFFER.md`)
  and `darling-source-9b3855c.tar.gz` (24,318,791 B, sha256 `77d8dfbb…`, GitHub snapshot of the
  fork at `9b3855c`), with sha256 sidecars, attached to the release; release notes updated.
  Generator + release checklist: `runtime/license/source_manifest.py`, `runtime/license/README.md`.
  Manifest: `darling-license-notices` `built` (size/sha/immutable coordinate), `toolchain` and
  `sdk_sysroot` `built` with identity/digest, `runtime_digest` `built`; `legal_review` stays
  `open` (owner). 27 manifest + 17 launcher tests pass, preflight OK.
- **Deterministic reproducers** not started yet (next: socket backlog, job control, teardown,
  signal delivery, PTY naming as ordered above).

### Reproducer 1 — AF_UNIX full backlog (deterministic, fixed in fork source)

- Reproducer: `qualification/repro/unix_backlog.c`, run via `.github/workflows/f4-repro.yml`
  (run 52309684463 at `94a03b4`, both runners, pinned runtime `runtime-dev-9b3855c`):
  `connect#1: OK (0 ms)`, then `connect BLOCKED for >3s` (SIGALRM watchdog; loader rc 3) on both
  ubuntu-26.04-arm and ubuntu-24.04-arm → deterministic, matches the frozen case
  `xsh.suite.rust.integration.v1::integration::runtime::unix_connect_stream::unix_connect_stream_full_backlog_is_refused_at_once`
  which hangs past the 60 s per-test warning in every matrix run (rc 124 at the suite cap).
- Root cause (source): Darling's xnu emulation `sys_connect_common` in
  `darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/impl/network/connect.c`
  (`darlinghq/darling-xnu` submodule) passes AF_UNIX stream `connect` straight to the Linux
  kernel, where a blocking connect on a full `listen()` backlog sleeps until the queue drains.
  Darwin returns `ECONNREFUSED` at once.
- Fix: `laputa-systems/darling-xnu` branch `fix/af-unix-full-backlog-econnrefused`
  (`c5eb8fd2c8a4b0c7b5e2886a80ff8a328ab4429a`): for AF_UNIX `SOCK_STREAM`, issue the connect
  non-blocking when the fd is blocking (restore the flags afterwards) and map Linux `EAGAIN`
  (full backlog) to `ECONNREFUSED`.
- Fork pin: `laputa-systems/darling` master `2eeb6d37c0b43f5c4353d2d5051ed1c9d7a25886` updates
  `src/external/xnu` to `c5eb8fd2…`, its `.gitmodules` URL to
  `https://github.com/laputa-systems/darling-xnu.git`, and the build workflows add a longer
  self-map so the blanket `laputa-systems → darlinghq` insteadOf does not rewrite it.
  Rebuild dispatched: run 52310315496 (fork `2eeb6d37`, `fork-runtime-build.yml` at `f1106a1`).
- Upstream: draft PR text for `darlinghq/darling-xnu` to be recorded under
  `runtime/process/darling-patch/` (posting needs Joshua's consent).

### Reproducer 2 — job control stop/resume (deterministic failure detail)

Diagnostic run 52313030761 at `b6fac70` (pinned runtime, filter `runtime::process::pipeline_job`):
4 passed / 4 failed in 10.2 s — same four IDs the matrices report:
`pipeline_job_reports_exit_while_another_stage_stays_stopped`,
`pipeline_job_stop_of_one_stage_stops_its_running_peer`,
`pipeline_job_stops_and_resumes_three_stages`, `pipeline_job_stops_and_resumes_two_stages`.

The three "stops/resumes" tests all fail identically:
`expected exited pipeline job stage, got Stopped { signal: 17 }` (17 = SIGSTOP after
Linux→BSD signal translation). The mixed test fails at
`pipeline job stage did not become ready: …/done-fast` (the continued fast stage never finishes).
So after `job.resume()` (SIGCONT to the group) a stage is still reported stopped with SIGSTOP —
the SIGSTOP the `PipelineJob::wait` sends to the process group when it observes the job's first
stop (`signal_process_group_checked(self.group, SIGSTOP)`), delivered after SIGCONT on Linux.
Reproducer `qualification/repro/unix_job_control.c` mirrors the test steps (SIGTSTP, wait
WUNTRACED, SIGSTOP to the group, SIGCONT, wait WUNTRACED|WCONTINUED per stage) and prints each
wait event. Source fix to follow after the reproducer confirms the sequence on the runtime.

### Reproducer 2 result + source fix — SIGCONT-pending stop drop

Reproducer run 52316296631 at `300cc7e` (pinned runtime, both runners) confirms the frozen
failure deterministically:
`SIGTSTP → wait: STOPPED sig=17 (×2) → kill(-pgid, SIGSTOP) → SIGCONT → wait: continued,
STOPPED sig=17 (again), continued, exited code=4; repeated_stop=2`, loader rc 1. (17 is Darwin
SIGSTOP: Darling's sigexc turns SIGTSTP/SIGSTOP into a self-sent LINUX_SIGSTOP stop.)

Root cause: `signum_bsd_to_linux()` (xnu emulation `conversion/signal/duct_signals.c`) maps
Darwin `SIGSTOP` to `LINUX_SIGSTKFLT` (16) so sigexc's handler runs; Linux does not treat STKFLT
as a kernel stop signal (`SIG_KERNEL_STOP_MASK`), so a SIGCONT arriving while the stop is queued
does not discard it. STKFLT (16) is delivered before SIGCONT (18); sigexc's default-effect
branch then self-sends `LINUX_SIGSTOP`, stopping the process again right after SIGCONT. The xsh
`PipelineJob::wait` sends `SIGSTOP` to the group as a safeguard on the first stop and `SIGCONT`
on `resume()`, hitting exactly this.

Fix: `laputa-systems/darling-xnu` branch `fix/sigstop-continued-restop`, commit
`40e534b5fee8e0e3b1c326aee21cdf5753e64bb2` (on top of the backlog fix `c5eb8fd2`), file
`darling/src/libsystem_kernel/emulation/src/linux_premigration/signal/sigexc.c`: in the
SIGTSTP/SIGSTOP default-effect branch, query `rt_sigpending`; when `LINUX_SIGCONT` is pending,
skip the emulated stop (as the kernel would discard a pending stop on SIGCONT).
Pinned in fork master `laputa-systems/darling` `587fb69f4c8b7176094f2bc675261d8839479ac8`
(xnu gitlink `40e534b5`; includes the AF_UNIX backlog fix). Combined rebuild dispatched: run
52317841691 (`fork-runtime-build.yml`, fork `587fb69f`). Backlog-fix-only rebuild (fork
`2eeb6d37`) succeeded: run 52310315496.

#### Backlog fix verification and errno correction

Backlog reproducer on the rebuilt runtime (build 52310315496, fork `2eeb6d37`, run 52317825039):
`connect#1: OK (0 ms)`; `connect#2: errno=35 (Resource temporarily unavailable) after 0 ms`
(both runners, loader rc 0) — the hang is gone (immediate failure), but the errno was Darwin
`EAGAIN` (35), not `ECONNREFUSED` (61): `connect.c` compared the Linux syscall return against the
BSD `EAGAIN`. Corrected to `-LINUX_EAGAIN` (xnu commit `6ae0ec74efc6ea0df7a5ac248d6644304ee86e69`,
amended backlog branch). The SIGCONT-pending fix (`dca607b50432714e079b485688d8968bde772c41`) is
cherry-picked on top; fork superproject `laputa-systems/darling` master
`b97fbc81de38c0bfc09fc298f02d6b4f50ca0b55` pins both; rebuild dispatched: run 52319841424.

### Diagnostic: signal_storm_oracle_rejects_a_descendant_that_escapes_cleanup

Run 52316523393 at `453a856` (pinned runtime, filter `signal_storm_oracle_rejects`):
1 passed, 1 failed in 60.07 s:
`seed 9000001 HandlesAndPipeline did not exit: no progress for 33 ms after 60.000 s (cap 60 s,
signal 9 (SIGKILL)); last progress … processes: [22782, 22787, 24655]`.

Cause: the macOS variant of the test (`ESCAPED_DESCENDANT`, `#[cfg(target_os = "macos")]`) runs
`python3 -c 'import os,sys; os.setsid(); open(sys.argv[1],"w").close(); os.execlp("sleep","sleep","30")' …`
and then `while [ ! -e "$0" ]; do sleep 0.01; done`. The guest image ships `/usr/bin/python` (2.7)
and **no `python3`** (Darling packages `python2` only; `python3` is absent from the
`runtime-dev-9b3855c` macho manifest). The command fails, the detached marker file never appears,
and the shell loop spins until the 60 s cap. Same guest gap as
`xsh.suite.crate.xsh.v1::xsh::runtime::process::tests::child_close_preserves_redirection_order_and_parent_stdio`
(records `/usr/bin/python3` absent). Not a signal/teardown defect: **fix direction = ship a guest
python3 (runtime image component), or an upstream-supported `/usr/bin/python3` in the CLI-dev
component**, which clears two frozen IDs. Recorded as an image gap next to the signal work.

### Diagnostic: sigterm_mid_frame_runs_cleanup_and_closes_the_socket (blocked_in_poll)

Run 52334703809 at `5185c28` (pinned runtime, filter `sigterm_mid_frame`): fails at
`tests/runtime/unix_connect_stream.rs:691: client never entered its poll`. The test waits for the
child to satisfy `blocked_in_poll()` (`tests/runtime/common.rs`): `proc_pidinfo(PROC_PIDLISTTHREADS)`
then `PROC_PIDTHREADINFO` per thread, requiring `pth_run_state == TH_STATE_WAITING`. Darling's
`_proc_pidinfo_pidthreadinfo` returned a zeroed `proc_threadinfo` (`// TODO: Other proc_threadinfo
fields`), so `pth_run_state` was always 0 and the check never matched — the test kills the child
and panics. Same for `unix_stream_signal_during_deadline_wait_closes_peer`. Source fix in the fork:
`laputa-systems/darling-xnu` `34c71909` fills `pth_run_state` from the thread's
`/proc/<pid>/task/<tid>/stat` state letter (0004 in `runtime/process/darling-patch/README.md`);
fork master `375003d7db`, rebuild run 52335930348.

Run 52334715067 at `5185c28` (filter `unix_stream_signal_during_deadline_wait`): fails at
`tests/runtime/unix_connect_stream.rs:410: client did not enter poll` — the child exited by
itself after the 1 s poll (`stdout: "unexpected\ncleanup\n"`) because the test's
`while !blocked_in_poll(child.id())` loop never matched (same `pth_run_state` cause as
`sigterm_mid_frame`). Both IDs should pass with the fork `34c71909` proc_info fix.

### Diagnostic: libc_hygiene::no_migratable_libc_calls (guest cargo missing)

Run 52334726406 at `5185c28` (filter `no_migratable_libc_calls`): fails at
`tests/libc_hygiene.rs:149: cargo metadata failed: No such file or directory`. The test shells out
to `cargo metadata --format-version=1` to locate the crate source; in guest mode `cargo` is the
Linux-host rustup binary and no Mach-O cargo exists in the guest (`dev-evidence.md` notes the
native-Mac oracle run adds the toolchain's cargo dir to PATH when cargo is missing — the guest has
no equivalent). Not a Darling runtime defect: an environment gap for this one frozen ID (needs a
guest-runnable cargo/rustc, or classifies as delegated/host-side lint). Recorded; not a
signal/teardown fix.

### Diagnostic: unix_pid1_wake_descriptor_preserves_bytes_and_validates_readiness

Run 52334737583 at `5185c28` (filter `unix_pid1_wake_descriptor`): 2 passed, 1 failed in 0.25 s.
The failing assertion is the FIFO hangup check (`tests/runtime/unix.rs:127`:
`unix.wait_pid1_event(timeout: 0ms, wake_fd: reader)?.kind == "timeout"` on macOS):
`err: unix-wait-pid1-event: wake descriptor is closed or has a terminal condition`. Linux
`poll()` reports `POLLHUP` on a FIFO read end after its last writer closes; macOS poll never
reports `POLLHUP` for a FIFO whose writer closed (the test's own comment), so on macOS the same
call times out. Darling passes the Linux `POLLHUP` through — a poll emulation divergence
(`sys_poll` in the xnu emulation), candidate fix 0005: suppress `POLLHUP` for FIFO/pipes as
macOS does. Not yet patched.

### Fix verification on the rebuilt runtime (build 52319841424, fork `b97fbc81de`)

Reproductor run 52338658054 (both runners, artifact `darling-runtime-arm64-b97fbc81de…`):

- `unix_backlog`: `connect#1: OK (0 ms)`; `connect#2: errno=61 (Connection refused) after 0 ms`,
  loader rc 0 — the AF_UNIX full-backlog hang is fixed with the Darwin errno (0002, xnu `6ae0ec74`).
- `unix_job_control`: `SIGTSTP → STOPPED sig=17 ×2`, `SIGSTOP` group (guest `/proc/<pid>/status`
  shows `State: T (stopped)`, `ShdPnd 0x8000` = LINUX_SIGSTKFLT pending), `SIGCONT → continued,
  exited` — `repeated_stop=0` (was 2). No STOPPED after the resume (0003, xnu `dca607b5`). The
  reproducer's own child exit code 4 is its SIGCONT handler not running; the frozen tests have
  no SIGCONT handler (they loop until the go file appears), so the fork-runtime integration run
  below is the decisive check.
- Build 52335930348 (fork `375003d7db`, adds 0004 `pth_run_state` in `PROC_PIDTHREADINFO`) was in
  progress; next: `f4-fork-runtime` with `xsh.suite.rust.integration.v1`.

### Integration suite on the all-fixes runtime (build 52335930348, fork `375003d7db`)

`f4-fork-runtime` run 52346272243 (`xsh_cases=xsh.suite.rust.integration.v1`, ubuntu-26.04-arm):
**335 passed / 7 failed / 0 missing, finished in 123 s** (the suite no longer hits the 3600 s cap;
the backlog hang is gone). Cleared vs the nightly matrix `52142550728` (9 failed + 1 missing):
`unix_connect_stream_full_backlog_is_refused_at_once` (missing), `pipeline_job_stops_and_resumes_two_stages`,
`pipeline_job_stops_and_resumes_three_stages`, `pipeline_job_stop_of_one_stage_stops_its_running_peer`,
`sigterm_mid_frame_runs_cleanup_and_closes_the_socket`,
`unix_stream_signal_during_deadline_wait_closes_peer` — 6 IDs.

Remaining 7:
- `libc_hygiene::no_migratable_libc_calls` — guest cargo missing (environment).
- `signal_storm_oracle_rejects_a_descendant_that_escapes_cleanup` — guest python3 missing (environment).
- `unix_pid1_wake_descriptor_preserves_bytes_and_validates_readiness` — FIFO POLLHUP pass-through
  (candidate 0005, not patched).
- `pipeline_job_reports_exit_while_another_stage_stays_stopped` — still `got Stopped { signal: 17 }`
  after `job.resume()`: the mixed test has stage 0 exited + stage 1 stopped; `resume()` sends
  SIGCONT; the queued STKFLT (from the earlier group SIGSTOP) is delivered before SIGCONT and
  re-stops stage 1. The SIGCONT-pending check misses it because SIGCONT with default disposition
  is consumed by the kernel immediately (never pending). Fix 0005: make `kill(SIGSTOP)` a real
  kernel stop (`LINUX_SIGSTOP`) and keep `LINUX_SIGSTKFLT` only for the ptrace attach paths that
  consume the sigexc stop — `laputa-systems/darling-xnu` `191d38e0d775f995d90b7b23e388724676a819e3`,
  fork master `2a4197b143f954b6fd4d8850b3bcc82b7d0301b5`, rebuild run 52350266761.
- `runtime::modules::net_wait_on_a_stalled_https_body_exits_three_after_a_close_signal_pair`
  (`timed out waiting for canceled xsh process: signal: 9`),
  `runtime::process::sigterm_after_stream_output_cancels_descendants_and_reports_cleanup_failure`
  (`owned process group was not reaped`),
  `runtime::signal_storm::signal_storm_leaves_no_orphans_and_runs_cleanup_once_in_order`
  (`seed 10 LiveStream did not exit: no progress for 10.37s … cap 60s`): timing-sensitive tests;
  the last one also failed on the earlier fork matrix `52228983216`, the middle one on the pinned
  matrix `52242996201` (neither in the nightly matrix `52142550728`). Suspected load/timing
  flakes, to be confirmed by the rebuild run and targeted reruns; not attributed to the fixes yet.

## License sign-off (owner, 2026-12-29T03:55Z) and release `runtime-dev-029e442b`

The owner approved the formal license sign-off on 2026-12-29T03:55Z (Chief of Staff relay,
owner directive). Recorded in `runtime/manifest/manifest.json`: `backend.license.legal_review`
`open` → `approved`, `legal_review_decision` = owner approval phrase, `redistribution_claim`
`true`; `manifest_tool.py` now accepts `open` (claim false) or `approved` (claim true, decision
required) and the manifest test suite covers the consistency rules (28 tests pass).

First release published under the approved state: prerelease `runtime-dev-029e442b` on
`laputa-systems/darling`, tag `runtime-dev-029e442b` at `029e442b739fd565e9cfc282db81653b79b59c5c`
(full clean build run 52414321228, workflow commit `62055c7c`). Assets (all anonymous-download 200):

| asset | size (B) | sha256 |
|---|---|---|
| `darling-macho.tar.xz` | 171,345,968 | `e886e95d06bfeaeb6b29c2e8a1f52a31a468d3ef4c10b20508b23d63d8403b41` |
| `darling-host-arm64.tar.xz` | 5,344,492 | `cc5f6158f5f128ff040db14fe3c6a99578e9e4f0a671d7bf2e5c1ec9f227c7ad` |
| `darling-license-notices-029e442b.tar.xz` | 68,412 | `e8369540eb5e447e7bd3d6c4d2e5eac7865fb77ea5d79054e8ad5f7a01f14d94` |
| `darling-source-029e442b.tar.gz` | 24,320,494 | `5ff972ae5a2c90454c5b6691558abde0da84cfa232daab90dc07aa6b2cb560d0` |

plus `artifacts.sha256`, the mode/size manifests and the two `.sha256` sidecars. The notices
bundle (`PROVENANCE.json` license `approved`, `owner_decision`, `redistribution_claim: true`;
`SOURCE-OFFER.md`; `SOURCE-MANIFEST.tsv` with the fork darlingserver row
`laputa-systems/darlingserver f407c5b4`; 76 digested files) and source archive are attached to
the same tag. Manifest pin moved to `029e442b` (artifacts, toolchain run 52414321228,
`sdk_sysroot` digest `sha256:e886e95d…`, `source_notice_blobs` `.gitmodules`
`239284c522213e28962f7bc08450ec39a54d4d13`; `runtime_digest` `sha256:fb9c2b1b…`,
`manifest_digest` `sha256:15ca8349…`), `action.yml` defaults, `launcher/action_provenance.py`,
`campaign/references.tsv`, tests and READMEs; `runtime-dev-9b3855c` is superseded.


## Default-action end-to-end matrix on the switched default (`runtime-dev-029e442b`, run 52445489347)

`f4-qualify.yml` run **52445489347** at main `aa6933e17f96` (profile `cli`, no `fork_runtime_*`
inputs — the `./` composite action installs the default release runtime): both runners,
13 shards, baseline sweeps and aggregates.
- Launcher receipt (release shard, both runners): `marker: source_pinned`, `source_pinned: true`,
  archives `https://github.com/laputa-systems/darling/releases/download/runtime-dev-029e442b/darling-macho.tar.xz`
  sha256 `e886e95d…` (171,345,968 B) and `…/runtime-dev-029e442b/darling-host-arm64.tar.xz`
  sha256 `cc5f6158…` (5,344,492 B); `backend_sha` `029e442b…`, `runtime_digest` =
  `runtime_definition_digest` `sha256:fb9c2b1bc53067e14480833fb4a21e97ca48d4f565d0b9f786fb1cf35faff107`.
  The default switch works end to end through the action (download, digest verify, install,
  provenance marker, receipt).
- Statuses: 26.04 104 cases = 3 `pass_cross`, 54 `pass_native`, 14 `pass_host`, 22 `pass_suite`,
  11 `incorrect` (same set as matrix 52422279555); 24.04 = 21 `pass_suite` / 12 `incorrect`
  (`xsh-net` SIGPIPE abort flake returned in this run; it passed in 52422279555). Baseline
  regression sweeps: success both runners. Aggregate gates: fail (expected, the known gaps).
- Per-suite counts vs the synced-candidate matrix 52422279555 (same candidate, load-band noise):
  26.04 integration 338/4 → **339/3**; `xshi_parity` 371/6 → 372/5; `crate.xsh` 3735/3 →
  3736/2; `scripts.stdlib` 1363/19/0/0/1/0 → 574/8/0/0/0/907 missing (early abort);
  `scripts.top` 712 passed / 4556 not executed (same class of early abort). 24.04 integration
  338/3/1 → 339/3; `xshi_parity` 371/6 → 370/7; `crate.xsh` 3734/4 → 3728/10;
  `scripts.stdlib` 646/9/824 missing → 82/1/1494 (early abort); `scripts.top` 527/4738 →
  601/4664. Remaining failed IDs unchanged: three environment gaps in integration,
  `xshi_parity` job-control/terminal IDs, `isolated_files` x2, `hook_release`, `sync_fresh_home`.
- Next lever (owner steering): xsht cancellation / process-family teardown (lane F4-12); issue #5
  loader compat path (lane F4-11).


## F4-10 promotion: default runtime `runtime-dev-d2607f7e` (2026-12-29, F4-13 fixes)

Owner-approved license sign-off stands (`legal_review: approved`). Published prerelease
`runtime-dev-d2607f7e` on `laputa-systems/darling` (tag at
`d2607f7e8f5add8877f8c3fb6a15b51a85dc250b`; **full clean build** run **52497721709**, workflow
commit `d0d1b26`, 10:07→11:00Z; fork commits 0007 launchd orphan reap, 0008 `executable_path`
(xnu `9aba0106b4a0`), 0009 thread-private `sigpending` (xnu `a363d6c6`), on top of 029e442b).
Assets (anonymous download 200 after propagation):
- `darling-macho.tar.xz` 171,361,508 B sha256 `16863a36ab048c44f91d25401e1bc74f2c6746e83cf8950b68b6f1d96b3349f3`
- `darling-host-arm64.tar.xz` 5,344,080 B sha256 `7007ca6a6656d5722447cef9066595763f86b3baa4f700fbc94f74a896b46807`
- `darling-license-notices-d2607f7e.tar.xz` 68,564 B sha256 `cc95a057644a1f87d0bebb17383c5c7fd9d62708aea22cb1875023b0d279361b`
  (PROVENANCE license approved + owner decision; xnu `a363d6c6ebfa784cbfcfb5fdfa9af28a76c2e8a8`; 76 files)
- `darling-source-d2607f7e.tar.gz` 24,318,803 B sha256 `16cff7865f67bccff249df19dacc1221983604550d99694bf3bdc1d2cd2df51d`
- plus `artifacts.sha256`, manifests, sidecars.
Qualification on the build (incremental artifact, with fixed compat library): `f4-qualify` run
52490510034 — `xsht` pass_suite 641/0/3 both runners, `scripts.top` all 5,278 IDs execute both
runners (5,219 / 6 / 53, not_executed 0), `xshi_parity` 372/5, integration 339/3 (26.04) /
338/4 (24.04), `oxish-client` 24.04 rerun pass (flake confirmed).
Manifest pin moved to `d2607f7e` (artifacts, toolchain run 52497721709, `sdk_sysroot` digest
`sha256:16863a36…`; `runtime_digest` `sha256:d48b7f0e…`, `manifest_digest`
`sha256:ef6841f3…`), `action.yml` defaults, `launcher/action_provenance.py`, `campaign/references.tsv`,
tests and READMEs; `runtime-dev-029e442b` superseded. Default-action end-to-end matrix follows.

### Default-action end-to-end matrix on the switched default (`runtime-dev-d2607f7e`, run 52506803414)

`f4-qualify.yml` run **52506803414** at main `792eb44645b4` (profile `cli`, no `fork_runtime_*`
inputs — the `./` composite action installed the default release runtime): both runners,
13 shards, baseline sweeps and aggregates. Baseline regression sweeps: success both runners.
Aggregate gates: fail (expected — remaining gaps). 104 cases per runner: 26.04 = 3 pass_cross,
54 pass_native, 14 pass_host, 23 pass_suite, 10 incorrect (identical status set to matrix
52490510034); 24.04 = 22 pass_suite / 11 incorrect.

- Launcher receipt (release shard): `backend_sha` `d2607f7e8f5a…`, `runtime_digest` =
  `runtime_definition_digest` `sha256:d48b7f0e9ce9246c8f91d285753d4656966427de989a7eb0cd7d3d7386c9c4cb`,
  archives `https://github.com/laputa-systems/darling/releases/download/runtime-dev-d2607f7e/darling-macho.tar.xz`
  and `…/runtime-dev-d2607f7e/darling-host-arm64.tar.xz` — the default switch works end to end.
- `xsh.suite.crate.xsht.v1`: pass_suite 641/0/3 both runners.
- `xsh.suite.scripts.top.v1`: both runners execute all 5,278 IDs (`not_executed 0`, `missing 0`,
  `cancelled 0`): 26.04 5218 passed / 7 failed (6 environment IDs + new flake
  `process-regrouped-cancel::test_pipeline_cancellation_stops_a_regrouped_first_stage`), 53 skipped;
  24.04 5216 passed / 7 failed + 2 timed_out (6 environment IDs + flakes
  `binding-publication-matrix::test_published_list_readers_in_plain_profile_and_trace`,
  `scalar-routes-live-contexts::test_an_owned_child_is_fed_and_its_signal_is_served_during_scalar_work`,
  `signal-hook-publication::test_a_hook_delivered_during_in_place_statements`), 53 skipped.
- `xsh.suite.scripts.stdlib.v1`: **24.04 completes** — 1362 passed / 19 failed / 213 skipped,
  `not_executed 0`, `missing 0`, 2 timed_out (was 1143/19/219 not_executed/4 cancelled in
  52490510034 and 646/9/824 missing in 52422279555); 26.04 1363 passed / 19 failed / 1 timed_out.
  The 24.04 early-abort gap is closed by the `runtime-dev-d2607f7e` default.
- `xsh.suite.rust.integration.v1`: 339/3 on both runners (the three environment gaps only).
- `xsh.suite.rust.xshi_parity.v1`: 372/5 both runners. `xsh.suite.crate.xsh.v1`: 26.04 3735/3
  (was 3736/2 in 52490510034), 24.04 3736/2 (unchanged). `xsh.suite.crate.xsh-fuzz.v1`: 26.04
  34/3 (improved from 33/4), 24.04 33/4.
- Remaining F4 gaps: guest cargo/python3 (integration 3 IDs), FIFO POLLHUP, `xshi_parity` 5 IDs,
  `scripts.top` 6 environment IDs, `hook_release`, `sync_fresh_home`; the `scripts.*` flaky class
  rotates a few IDs per run.


## F4-10 promotion: default runtime `runtime-dev-1d11e306` (2026-12-30, F4-15/F4-17 fixes)

Owner-approved license sign-off stands (`legal_review: approved`). Published prerelease
`runtime-dev-1d11e306` on `laputa-systems/darling` (tag at
`1d11e30663db9759d31e03bb5a6778a13a9ba4df`, the fork master fast-forward; **full clean build**
run **52678413615**, workflow commit `52bd484`, 04:22→05:17Z; fork commits: F4-17 RLIMIT_DATA
rework xnu `039e0176`+`2d072333`, F4-15 dyld pin `426d5164`, narrowed FIFO poll xnu `8cbf1be3`,
on top of `d2607f7e`). Assets:
- `darling-macho.tar.xz` 171,401,540 B sha256 `8caf16a876183e20ef592915de6cf93cd8a7c51c9b37a0be2f7d0524e21cef00`
- `darling-host-arm64.tar.xz` 5,346,592 B sha256 `03ffd57981fe631d6f261d39064bb2b3924013a8ee913d2052ba7935a251c983`
- `darling-license-notices-1d11e306.tar.xz` 68,464 B sha256 `0c7767b6947c5a3c365208b5f4b696c392bbc9d7a41faea94090cdd34637620a`
  (PROVENANCE license approved + owner decision; xnu `8cbf1be3b039807a0deb3b9eda2984d8d3c056a0`; 77 files)
- `darling-source-1d11e306.tar.gz` 24,318,458 B sha256 `f23873ebbd0fe93d5e62ac4eda0ff46880cea478b94424743bc3941fb6ffe626`
- plus `artifacts.sha256`, manifests, sidecars.
Qualification: both-runner gate `f4-qualify` run **52662787481** at main `52bd484` with the
candidate artifact (build 52615621831 of the same fork commit; dyld untouched) — 104 cases both
runners: `xsht` pass_suite 653/0/3 both, `oxish-client` pass_suite 124/0/5 (26.04) and 123/1/5
(24.04, known F4-14 `descriptors` flake), `integration` pass_suite 358/0/2 both, `xsh-fuzz`
pass_suite 36/1 both (oracle-expected), `cli.identity.alias_policy.v1` pass_native both (compat
identity alias advanced to the `darwin27.3.1-26C91` oracle epoch in PR #67); remaining
non-passing cases are the pre-existing F4 gaps (vs the default-action matrix run 52506803414:
`xsh-fuzz`/`integration` improved; only new non-pass = one load-driven `scripts-spec` timeout
on 26.04, 78/79 — 79/79 in run 52651700681).
Manifest pin moved to `1d11e306` (artifacts, toolchain run 52678413615, `sdk_sysroot` digest
`sha256:8caf16a8…`; `runtime_digest` `sha256:e5a94fca…`, `manifest_digest`
`sha256:e4fd8412…`), `action.yml` defaults, `launcher/action_provenance.py`, `campaign/references.tsv`,
tests and READMEs; `runtime-dev-d2607f7e` superseded.

### Default-action end-to-end matrix on the switched default (`runtime-dev-1d11e306`, run 52691910440)

`f4-qualify.yml` run **52691910440** at main `04822e5` (profile `cli`, no `fork_runtime_*`
inputs — the `./` composite action installed the default release runtime): both runners,
13 shards, baseline sweeps pass both runners. 104 cases per runner: 24.04 = 3 pass_cross,
54 pass_native, 14 pass_host, 24 pass_suite, 9 incorrect (was 11 incorrect at 52506803414);
26.04 = 3 pass_cross, 54 pass_native, 14 pass_host, 25 pass_suite, 8 incorrect (was 10).
Aggregate gate: fail expected (remaining gaps); **passed 90 (24.04) / 91 (26.04) of 100**
(was 88 / 89 at 52506803414).

- Launcher receipt (both release shards): `backend_sha` `1d11e30663db97…`, `runtime_digest` =
  `runtime_definition_digest` `sha256:e5a94fca3fc74f246573ed2e0ce0621426a5f00c6b163d1cbaec9bb11a1bbf59`,
  `action_sha` `04822e508eb0`, archives
  `https://github.com/laputa-systems/darling/releases/download/runtime-dev-1d11e306/darling-macho.tar.xz`
  (sha256 `8caf16a8…`) and `…/darling-host-arm64.tar.xz` (sha256 `03ffd579…`), `receipt_status`
  `built_runtime` — the default switch works end to end.
- `xsh.suite.crate.xsht.v1` pass_suite 653/0/3 both; `xsh.suite.crate.oxish-client.v1` 24.04
  123/1/5 (known F4-14 `descriptors` flake; 26.04 124/0/5 pass); `xsh.suite.rust.integration.v1`
  pass_suite 358/0/2 both (was 339/3 at 52506803414; the F4-15 environment gaps are closed);
  `xsh.suite.crate.xsh-fuzz.v1` pass_suite 36/1 both (known macOS-pinned `signed_zero_…`, was
  33/4); `cli.identity.alias_policy.v1` pass_native both (compat alias at `darwin27.3.1-26C91`).
- Remaining F4 non-pass gaps: `cli.process.fork_exec_spawn_fd.v1`, `swift.foundation.v1`,
  `usr.suite.hook_release.v1`, `xshi_parity` (5-8 IDs), `crate.xsh` (2-3 IDs), `scripts.stdlib`
  (20-22 IDs), `scripts.top` (load partial: 24.04 2599/3/32 ne 2652 to 3, 26.04 2092/2/24
  ne 3168 to 4 — runner queue load), plus `usr.suite.sync_fresh_home.v1` in the host-provisioning
  alongside list. Compared with 52506803414: no new failures; `xsh-fuzz` and `integration` now
  pass. The matrix's aggregate gate artifacts (`f4-results-*`) were computed from the same merged
  shards locally (run's aggregate jobs queued behind runner backlog).


## F4-10 promotion: default runtime `runtime-dev-bfa7cf04` (2026-12-30, F4-16 descriptor isolation)

Owner-approved license sign-off stands (`legal_review: approved`). CoS approved the 4th promotion
(`51ee5dbe`). Published prerelease `runtime-dev-bfa7cf04` on `laputa-systems/darling` (tag at
`bfa7cf04eb24b46e9a603fe009f35db06f95da0b`, fork master fast-forward from `1d11e306`;
**full clean build** run **52736997937**, workflow commit `8d7a0bb`, 11:06→11:45Z; fork commits:
F4-16 descriptor isolation xnu `4be89a63`..`accc18a5` + mldr OPEN_MAX + libkqueue fork `55e313da`
kqmap + Darwin `MAP_ANON` fd-as-VM-flags rule `accc18a5`, on top of `1d11e306`). Assets:
- `darling-macho.tar.xz` 171,408,256 B sha256 `729c33c71c459c83968ed588b308fdca2ab97bbfea470b3a3d4bb04402398366`
- `darling-host-arm64.tar.xz` 5,348,596 B sha256 `2c30a6b206177f9b3a083486db8594279215a546e73d41f1fc3512039f434601`
- `darling-license-notices-bfa7cf04.tar.xz` 68,552 B sha256 `87dda623a22adb4f4c2ff102c05caa267c6dd73318a5e0e872ecff9d6303156e`
  (PROVENANCE license approved + owner decision; xnu `accc18a5b5b74d6b793d80959d9568b13a17950e`, libkqueue `55e313da5a84`; 77 files; uploaded digests re-verified)
- `darling-source-bfa7cf04.tar.gz` 24,323,358 B sha256 `d8d6e8a71fdc0edc1aa3c8a3936eb55312cf894ec70fb437d76019a037e5ef41`
- plus `artifacts.sha256`, manifests, sidecars.
Qualification: both-runner re-gate `f4-qualify` run **52720379449** at main `8d7a0bb` with the
candidate artifact (build 52717584706 of the same fork commit) + `f4-repro` fd_isolation run
52720391066 (90 PASS / 0 FAIL both runners): `hook_notices` and `libc_hygiene` pass both (the
v6 `sys_mmap` MAP_ANON regression fixed), `oxish-client` pass_suite 124/0/5 both runners (the F4-14
descriptors flake now deterministic pass), `crate.xsh` same failed IDs as baseline (the three
`macos_*_spawn_closes_unlisted_descriptors` IDs pass), `xshi_parity` 371/6 / 372/5, `stdlib`
1409/20/230. Delta vs the `runtime-dev-1d11e306` default-action matrix (52691910440): FIXED
24.04 `oxish-client`; NEW failing only three known load-flake `integration` IDs (24.04
`signal_storm_handled_signal_leaves_cleanup_and_hook_waits_running`; 26.04
`sigterm_cancels_live_spawned_process_handles` and
`native_xsh_net_runtime_descriptors_do_not_survive_exec` — the last a pre-existing xsh spawn
descriptor race, recorded not-fixed in `F4-16-descriptor-isolation.md` §9); non-pass 9 both runners.
Manifest pin moved to `bfa7cf04` (artifacts, toolchain run 52736997937, `sdk_sysroot` digest
`sha256:729c33c7…`; `runtime_digest` `sha256:3358c6ee…`, `manifest_digest`
`sha256:90167dbf…`), `action.yml` defaults, `launcher/action_provenance.py`, `campaign/references.tsv`,
tests and READMEs; `runtime-dev-1d11e306` superseded. Default-action end-to-end matrix follows.


### Default-action end-to-end matrix on the switched default (`runtime-dev-bfa7cf04`, run 52744536723)

`f4-qualify.yml` run **52744536723** at main `8a2394b` (profile `cli`, no `fork_runtime_*`
inputs — the `./` composite action installed the default release runtime): both runners,
13 shards, baseline sweeps pass both runners. 104 cases per runner: both = 3 pass_cross,
54 pass_native, 14 pass_host, 24 pass_suite, 9 incorrect. Aggregate gate: fail expected
(remaining gaps); **passed 90 of 100 on both runners** (the 1d11e306 default matrix was 90 / 91).

- Launcher receipts (all shards): `backend_sha` `bfa7cf04eb24b46…`, `runtime_digest` =
  `runtime_definition_digest` `sha256:3358c6ee02132887297a3072e1902a472167e5b376fbfa65715d3196b758839e`,
  `action_sha` `8a2394be8549`, archives
  `https://github.com/laputa-systems/darling/releases/download/runtime-dev-bfa7cf04/darling-macho.tar.xz`
  (sha256 `729c33c7…`) and `…/darling-host-arm64.tar.xz` (sha256 `2c30a6b2…`), `receipt_status`
  `built_runtime` — the default switch works end to end.
- Delta vs the `runtime-dev-1d11e306` default matrix (52691910440): **FIXED** 24.04
  `xsh.suite.crate.oxish-client.v1` (pass_suite 124/0/5 both runners — the F4-14 descriptors flake
  now deterministic pass); **NEW failing only load/network flakes**: 24.04
  `xsh.suite.rust.integration.v1` 357/1/2 `integration::runtime::process::sigterm_cancels_live_spawned_process_handles`;
  26.04 `cli.net.https_badcert.v1` (`badcert_curl_exit=28` — curl timeout to the external
  wrong.host.badssl.com endpoint, 33 s; stdout hash differs 68 B; a live-network flake, the case
  passed in every other run). No runtime regression attributable to `runtime-dev-bfa7cf04`.
- `xsh.suite.scripts.top.v1` executed **all 5,291 IDs** on both runners this run (`not_executed 0`):
  24.04 5235 passed / 3 failed / 53 skipped (`run.xsh` exec-kind, `small-eval-stack`,
  `tooling-test.xsh` runner_cov), 26.04 5234 passed / 4 failed / 53 skipped (`run.xsh`,
  `scalar-routes-live-contexts` deadline, `small-eval-stack`, `test-selection-cli` duplicate IDs) —
  the known F4-14/load class; `xsh.suite.scripts.stdlib.v1` 1409/20/230 both; `crate.xsh`
  3776/2/17 both; `xshi_parity` 372/5 both; `xsht` pass_suite 653/0/3 both; `xsh-fuzz` 36/1 both;
  `usr.suite.hook_notices` and `usr.suite.library_bootstrap` pass both; `cli.identity.alias_policy.v1`
  pass_native both.
- Remaining F4 non-pass gaps: `cli.process.fork_exec_spawn_fd.v1`, `swift.foundation.v1`,
  `usr.suite.hook_release.v1`, `crate.xsh`, `xshi_parity`, `scripts.stdlib`, `scripts.top`
  (plus `usr.suite.sync_fresh_home.v1` in the host-provisioning alongside list).

## F4-19/F4-20/F4-22 fixes and fifth promotion (`runtime-dev-a09399c0`)

Fork `a09399c003c276e4cef3319720072fe39f7d7622` (xnu `ac2f55c4ced24e7a73819d01ab1fff5fc7a3d724` on `accc18a5`: the
`sys_posix_spawn` `POSIX_SPAWN_CLOEXEC_DEFAULT` sweep compares descriptors only for the action types that define one,
so a `PSFA_CHDIR` action cannot skip `FD_CLOEXEC` for unrelated descriptors — the F4-19 spawn-descriptor race; on top
of `bfa7cf04`) promoted together with the campaign compat library `e38c15a21021712e7c6992349d6097168486e278a41cfe817add19e277c04d51`
(F4-20 fixes: `fsmeta` errno preservation, `exfat` `renameatx_np` `/.vol` translation, `fileio` zero-length write
EPIPE/SIGPIPE; F4-22 page-table fork-lock protocol rework: ownership-safe, no time-based lock stealing).

- Full clean build run **52812675666** on ubuntu-26.04-arm (artifact `darling-runtime-arm64-a09399c003c276e4cef3319720072fe39f7d7622`,
  177,484,268 B; same toolchain identity as `bfa7cf04`). Release `runtime-dev-a09399c0` (tag at `a09399c003`):
  `darling-macho.tar.xz` 171,373,076 B sha256 `3f2e0a7e9b262797b990d4646f3a5919a7f35239b0062c743f6c0e9b509974a6`;
  `darling-host-arm64.tar.xz` 5,345,176 B sha256 `0a89cb77b270176555e2f11c81cd8d00993f163de3064e1b72fad3d5ba2e0d9f`;
  `darling-license-notices-a09399c0.tar.xz` 69,496 B sha256 `ce6282b7485a383e68c44b76599bfb82d297553afe729863876ea635560022ef`
  (PROVENANCE license approved + owner decision; xnu `ac2f55c4`; 75 files; uploaded digests re-verified);
  `darling-source-a09399c0.tar.gz` 24,322,060 B sha256 `6fba2c3691653fbfe89165302d34dcf02307ba527083e03732463d7fac07c73a`;
  plus `artifacts.sha256`, manifests and sidecars.
- Qualification: both-runner gate `f4-qualify` run **52821820751** at main `533f2a6` (with compat `e38c15a2`) +
  `f4-repro` run **52821842098** (`spawn_cloexec_chdir`, `fd_isolation`: 92 PASS / 0 FAIL both runners) on the clean-build
  artifact: aggregate gate fail expected, **passed 92/100 (26.04) and 91/100 (24.04)** vs 90/100 each for
  `runtime-dev-bfa7cf04`. FIXED both runners: `cli.process.fork_exec_spawn_fd.v1` pass_native (F4-20 compat);
  `xsh.suite.scripts.stdlib.v1` 16 failed (was 20; four `unix_listen`/`unix_process` compat IDs); the spawn-descriptor
  race ID `native_xsh_net_runtime_descriptors_do_not_survive_exec` no longer occurs (24.04 integration 357/1, 26.04
  358/0); 26.04 `xsh.suite.crate.xsh.v1` 3776/2/17 (pre-existing 16 KiB page-table fork-lock hang fixed by F4-22);
  26.04 `xsh.suite.crate.xsht.v1` 653/0/3. Remaining: standing gaps (`hook_release`, `crate.xsh` 2, `xshi_parity` 5,
  `stdlib` 16, `scripts.top`, `swift.foundation`, `sync_fresh_home`) + F4-14 load/timing flakes (24.04 `integration`
  `sigterm_cancels_live_spawned_process_handles`; PTY screen-timeout `xshi_parity` IDs). No candidate regression
  attributable to `a09399c003`.
- Manifest pin moved to `a09399c003c276e4cef3319720072fe39f7d7622` (artifacts, toolchain run 52812675666, `sdk_sysroot`
  digest `sha256:3f2e0a7e…`; `runtime_digest` `sha256:f5376327022c898a5bcddf5f0f6d57dd58931938b8e0922e9a643e52359a862d`,
  `manifest_digest` `sha256:d533d73c513afafcb3dcc8e9d8075ab59667a82cfeff06f132db5fef3f2d0954`), `action.yml`,
  `launcher/action_provenance.py`, `campaign/references.tsv`, tests and READMEs; `runtime-dev-bfa7cf04` superseded.
  Default-action end-to-end matrix follows.

### Default-action end-to-end matrix on the switched default (`runtime-dev-a09399c0`, run 52835551820)

`f4-qualify.yml` run **52835551820** at main `3646208` (profile `cli`, no `fork_runtime_*`
inputs — the `./` composite action installed the default release runtime; 2026-12-30T20:39Z →
21:56Z): both runners, 13 shards, baseline sweeps pass both runners. 104 cases per runner:
both = 3 pass_cross, 55 pass_native, 14 pass_host, 23 pass_suite, 9 incorrect. Aggregate gate:
fail expected (remaining gaps); **passed 90 of 100 on both runners** (`runtime-dev-bfa7cf04`
default matrix 52744536723: 90 on 24.04, 91 on 26.04).

- Launcher receipts (release shards): `backend_sha` `a09399c003c2…`, `runtime_digest` =
  `runtime_definition_digest` `sha256:f5376327022c898a5bcddf5f0f6d57dd58931938b8e0922e9a643e52359a862d`,
  `receipt_status` `built_runtime`, archives
  `https://github.com/laputa-systems/darling/releases/download/runtime-dev-a09399c0/darling-macho.tar.xz`
  (sha256 `3f2e0a7e…`) and `…/darling-host-arm64.tar.xz` (sha256 `0a89cb77…`) — the default switch
  works end to end.
- Delta vs the `runtime-dev-bfa7cf04` default matrix (52744536723): **FIXED** both runners
  `cli.process.fork_exec_spawn_fd.v1` (incorrect → pass_native; campaign compat `fsmeta` errno
  preservation) and four `xsh.suite.scripts.stdlib.v1` IDs (`unix_listen.xsh` ×3,
  `unix_process.xsh` FIFO; 1413/16/230 both, was 20 failed); 24.04
  `xsh.suite.rust.integration.v1` pass_suite (358/0/2 — the sigterm flake did not occur); 26.04
  `cli.net.https_badcert.v1` pass_native (the live-network flake gone).
- NEW failing = the pre-existing F4-21 `sig_handlers[]` TOCTOU crash class (see
  `F4-21-xsht-isolated-files.md`: xsh's process-wide SIGURG `probe_pending_signals_shared()`
  races a `sigaction` restore to `SIG_DFL`, `libsystem_kernel` `handler_linux_to_bsd()` then calls
  the NULL handler and the process dies by SIGSEGV; reachable in any xsh process, reproduced on the
  bfa7 and a09399c0 runtimes alike): 24.04 `xsh.suite.crate.xsht.v1` 652/1/3
  `integration::cli::isolated_files::ordinary_selections_report_the_same_with_and_without_isolation`
  (isolated xsht child killed by signal; 26.04 passed 653/0/3), 24.04 `xsh.suite.crate.xshi.v1`
  359 passed / 1 missing (`stdlib_preparation` run exit 139), 26.04 `xsh.suite.scripts.spec.v1`
  79 missing (`scripts` run exit 139). Plus F4-14 load flake IDs: 26.04 `xsh.suite.rust.integration.v1`
  357/1 `integration::runtime::process::sigterm_cancels_live_spawned_process_handles`; 26.04
  `xsh.suite.rust.xshi_parity.v1` 371/6 (the 5 stable IDs + `editor::repeated_stop_resume_preserves_command_boundaries`
  PTY screen timeout; 24.04 372/5). No runtime regression attributable to `a09399c0`: the F4-21
  fork fix (xnu `c03b1cb1`, darling `af248d07`) is the next promotion candidate.
- Other suites: `xsh.suite.crate.xsh.v1` 3776/2/17 both (2 stable gaps); `xsh.suite.scripts.top.v1`
  ran all IDs both (5236 passed / 2 failed / 53 skipped each: `run.xsh` exec-kind and
  `small-eval-stack`); `xsh.suite.rust.xshi_parity.v1` as above; `usr.suite.hook_notices` and
  `usr.suite.library_bootstrap` pass both.
- Remaining F4 non-pass: `usr.suite.hook_release.v1`, `swift.foundation.v1`,
  `xsh.suite.crate.xsh.v1`, `xsh.suite.rust.xshi_parity.v1`, `xsh.suite.scripts.stdlib.v1`,
  `xsh.suite.scripts.top.v1` (plus `usr.suite.sync_fresh_home.v1` in the host-provisioning
  alongside list), and this run's F4-21 crash class (`crate.xsht` 24.04, `crate.xshi` 24.04,
  `scripts.spec` 26.04) + `rust.integration` 26.04 flake.

## Sixth development pin (runtime-dev-af248d07)

[Clean ARM64 build 52849102149](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/52849102149)
used workflow `908247d0735383b5ed0c1589d0fead27b2910a86` and Darling
`af248d074a2530bc9780edc629a79494b89b616f`. Only the XNU gitlink changed since
`a09399c0`. XNU `c03b1cb150eba276fbf1efba0b5d0025e511dbee` captures the handler
once during exception dispatch. Both runners passed all 92 checks in
[52859381968](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/52859381968).

The [candidate matrix](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/52859368427)
failed both aggregate gates at 91/100. The previous default scored 90/100 on
both runners in 52835551820. The 24.04 runner recovered `crate.xshi` and
`crate.xsht`. The 26.04 runner recovered `scripts.spec`. The only newly
failing suite relative to that run was `rust.integration` on 24.04.

Compare the Ubuntu 24.04 ARM `f4-results-*` artifacts from 52821820751
(previous clean build) and 52859368427 by `case_id`. Both report 357 passed,
one failed, two skipped and no missing IDs for `xsh.suite.rust.integration.v1`.
The sole failed ID on both is
`integration::runtime::process::sigterm_cancels_live_spawned_process_handles`.
The error text and the corpus, evaluator, contract, compatibility, test ID and
oracle receipt hashes match. This failure predates the handler change.
Keep it in the closing set and rerun the matrix without fork overrides after
the default switch.

The [development release](https://github.com/laputa-systems/darling/releases/tag/runtime-dev-af248d07)
pairs both binaries with the source snapshot and notices. The manifest records
the actual `.gitmodules` blob from this commit. The source index now gives the
superproject the same four TSV fields as each of its 187 submodules.
The owner's existing license decision is unchanged.

## Sixth default matrix

[Default run 52872719411](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/52872719411)
used action `2819e8ffc0351e43cddffe73ce8fbf129bafc372`. All 28 jobs with a
fork override step skipped it. The 26 suite receipts recorded Darling
`af248d074a2530bc9780edc629a79494b89b616f`, zero fallbacks and runtime digest
`sha256:94ef3e83a52d7fe7a708232024199cfd32c71502e318276056a67ae024a0061b`.

| Ubuntu ARM | Native passes | Suite passes | Host passes | Cross passes | Incorrect | F4 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 24.04 | 55 | 24 | 14 | 3 | 8 | 91/100 |
| 26.04 | 55 | 25 | 14 | 3 | 7 | 92/100 |

Both gates rejected the default. All 104 case IDs, corpus and evaluator
digests matched [candidate run 52859368427](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/52859368427)
on each runner. Neither gate reported missing cases. The host provisioning
check for `usr.suite.sync_fresh_home.v1` remains separate. Three XSH release
cases still report `pass_suite` where F4 requires `pass_release`.

Only `xsh.suite.rust.integration.v1` on 26.04 changed case status. It passed
358 tests and skipped two. On 24.04 the same SIGTERM ID above still failed
with 357 passes and two skips. The error, contract, test IDs, compatibility
and oracle receipt hashes match the 24.04 candidate. Both parity suites
still failed five IDs. Relative to the candidate, the 24.04 failure list
lost `xshi_parity::catchup::sigterm_and_sighup_end_a_foreground_child_that_ignores_hangup`
and the 26.04 list lost `xshi_parity::editor::repeated_stop_resume_preserves_command_boundaries`.
No new failing test IDs appeared. Keep intermittent failures open.

To replay, download the `f4-results-*` artifacts from the default run. Run
`make gate PHASE=F4 RESULTS=path/to/results.json CANDIDATE_SHA=2819e8ffc0351e43cddffe73ce8fbf129bafc372`
on each. Merging the 13 suite shards and three baseline files per runner
with the workflow's `tools/eval/run.py merge` command reproduced each hosted
file byte for byte. The result SHA-256 digests were
`429106861ac99a3198a8f4019b2fc787d2ec847e16bdc2e79499f30d01041f64` (24.04)
and `0d5287486fd0e2a83186d4edd542ed05bb8faa462706aa42225544d5439ac8ea` (26.04).

## Default matrix on main `72b1c448` (2026-12-31, run 53027869654)

[Run 53027869654](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/53027869654)
at `72b1c44830f232e21f332fbfc0d58adb187c77f6` (profile `cli`, no `fork_runtime_*` inputs — the
default `runtime-dev-af248d07`; compat `e38c15a2…`), 2026-12-31T19:46Z → 20:57Z: both runners,
13 shards, baseline sweeps pass both runners. 104 cases per runner: 55 native, 22 suite, 14 host,
3 cross, 3 release passes; 7 incorrect (`swift.foundation.v1` and `usr.suite.sync_fresh_home.v1`
outside the closing set). **Both aggregate gates: passed 95/100** (the previous default matrix
52894104119 was 94/100 on both).

- Launcher receipts (release shards): `backend_sha` `af248d074a2530bc9780edc629a79494b89b616f`,
  `runtime_digest` `sha256:94ef3e83a52d7fe7a708232024199cfd32c71502e318276056a67ae024a0061b`,
  `receipt_status` `built_runtime`, zero fallbacks.
- Delta vs 52894104119 (both runners, same runtime): **FIXED** `xsh.suite.rust.integration.v1`
  → pass_suite 358/0/2 both runners (the 24.04 signal_storm and 26.04 sigterm flakes did not
  occur); `xsh.suite.scripts.stdlib.v1` 16 → **8** failed (1421/8/230 both; the eight `git.xsh`
  IDs pass with the pinned Darwin git staged by PR #90/#92). Remaining stdlib IDs:
  `fs_durability` (guest cc SDK), `fs_prims` clone/hdiutil, `process_command_env` execenv
  `DYLD_*`, the four `unix_listen` long-path IDs (fixed on main by PR #94 / F4-37, merged after
  this run) and `unix_process::test_unix_exec_inherits_unsearchable_working_directory` (compat
  recursion diagnosed in F4-36 §5.3).
- Flakes observed this run (keep open, no new class): 24.04 `xsh.suite.crate.xsh.v1` 3775/3/17
  (the two stable IDs + `pending_signal_relay_skips_shared_signals_and_re_raises_thread_private_ones`;
  26.04 3776/2/17 — F4-35 in flight); 26.04 `xsh.suite.rust.xshi_parity.v1` 371/6 (+
  `catchup::sigterm_and_sighup_restore_the_terminal_and_exit_with_the_signal_status`; 24.04 372/5 —
  the five stable IDs unchanged). Unchanged: `xsh.suite.scripts.top.v1` 5236/2/53 both
  (`run.xsh` exec-kind; `small-eval-stack` fixed on main by PR #95 / F4-36, merged after this run),
  `usr.suite.hook_release.v1` (58/59 policy item), `swift.foundation.v1` (outside closing set).
- Correction: the F4-35/36/37/38 fixes live on fork branches only; campaign main carries the
  compat change (`0119e420`) and docs, so the default runtime (`af248d07`, xnu `c03b1cb1`) does not
  include them. They arrive with `runtime-dev-3d0876c7` (below); see run 53041136614 for the
  default matrix on main `ec46802` with compat `0119e420`.

## Default matrix on main `ec46802` (2026-12-31, run 53041136614)

[Run 53041136614](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/53041136614)
at `ec46802ca25b8d9430fabd33e40b9924343521fb` (profile `cli`, default `runtime-dev-af248d07`,
compat `0119e420…` — the F4-37 `vol.c` bind lstat change), 2026-12-31T21:28Z → 22:20Z: both
runners, 13 shards, baseline sweeps pass both runners. 104 cases per runner: 55 native, 21 suite,
14 host, 3 cross, 3 release passes; 8 incorrect (6 in the closing set). **Both aggregate gates:
passed 94/100** (53027869654 was 95/100; 52894104119 was 94/100).

- Receipts: `backend_sha` `af248d074a25…`, `runtime_digest`
  `sha256:94ef3e83a52d7fe7a708232024199cfd32c71502e318276056a67ae024a0061b`, `built_runtime`;
  results `compat_sha256` `0119e42087ea…`.
- Delta vs 53027869654 (same runtime, compat `e38c15a2` → `0119e420`): only
  `xsh.suite.rust.integration.v1` changed — it failed on both runners on the F4-14 signal_storm
  load flakes (24.04 `signal_storm_handled_signal_leaves_cleanup_and_hook_waits_running`; 26.04
  `signal_storm_leaves_no_orphans_and_runs_cleanup_once_in_order`). All other statuses are
  identical: `scripts.stdlib` 1421/8/230 with the same eight IDs, `crate.xsh` 3775/3/17 (24.04) /
  3776/2/17 (26.04), `xshi_parity` 372/5 both, `scripts.top` 5236/2/53 both, `hook_release`,
  `swift.foundation`. No compat regression from `0119e420`.
- The fork-branch fixes merged as docs in #94/#95/#97/#98 (F4-37 long AF_UNIX paths, F4-36 mldr
  stack size, F4-38 waitid `si_status`, F4-35 pending-signal thread ownership) are not in this
  default runtime; the next promotion (`runtime-dev-3d0876c7`) carries them.

## Seventh development pin (runtime-dev-3d0876c7)

[Clean ARM64 build 53041312259](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/53041312259)
used workflow `ec46802ca25b8d9430fabd33e40b9924343521fb` and Darling
`3d0876c7d39b21c4dddc606da53d2497766c4e0b` (parent `149a3746` = F4-36 `mldr` LC_MAIN stack size,
parent `af248d07`). It pins `darling-xnu` `promote/f4-r7` `aebe92702a0a848144a3d9f3bf800490f640b5ae`
(merges F4-35 `21e8c25c` pending-signal thread ownership, F4-37 `38e8937b` long AF_UNIX sockaddr
`O_PATH` fallback and F4-38 `50b47be2` full `waitid` exit status on `c03b1cb1`) and
`darlingserver` `8a81d779f164d0c577eeadf609bdb08d25e07231` (`fix/f4-38-waitid-si-status`).
Darling fork master was fast-forwarded `af248d07` → `3d0876c7`. Both runners passed all 170 checks
in [reproducer run 53049091232](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/53049091232)
(`spawn_cloexec_chdir`, `fd_isolation`, `waitid_status`).

The [candidate matrix](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/53049080230)
dispatched on main `ec46802` with `fork_runtime_run_id=53041312259`,
`fork_runtime_sha=3d0876c7…` (launcher receipts: `runtime_provenance.installed_commit = 3d0876c7`,
zero fallbacks) failed both aggregate gates at **95/100** (the previous default 53041136614 was
94/100 on `ec46802`, 53027869654 95/100 on `72b1c448`). Delta vs 53041136614 on both runners:
FIXED `xsh.suite.scripts.stdlib.v1` 16/8 → 4 failed (1425/4/230; the four `unix_listen.xsh` IDs pass),
`xsh.suite.scripts.top.v1` → 5237/1/53 (`small-eval-stack` passes; only `run.xsh` exec-kind fails),
`xsh.suite.crate.xsh.v1` 3776/2/17 both (`pending_signal_relay_skips_shared_signals_and_re_raises_thread_private_ones`
passes), `xsh.suite.rust.xshi_parity.v1` 373/4 on 26.04 (`exit_code_wraps_modulo_256` passes; 24.04
372/5 with the `editor::repeated_stop_resume_preserves_command_boundaries` PTY flake), and
`xsh.suite.rust.integration.v1` pass both (358/0/2). Unchanged: `usr.suite.hook_release.v1` (58/59
policy), `swift.foundation.v1` (outside the closing set), the remaining `stdlib` 4 IDs
(`fs_durability` guest cc SDK, `fs_prims` clone/hdiutil, `process_command_env` execenv `DYLD_*`, and
`unix_process.xsh::test_unix_exec_inherits_unsearchable_working_directory`, diagnosed in F4-36 §5.3 as
a compat `fsmeta` `stat`/`lstat` → `compat_vol_note` → `getcwd` → `lstat` recursion in a chmod-000
cwd), `crate.xsh` 2 stable IDs, and the F4-14 flakes.

The [development release](https://github.com/laputa-systems/darling/releases/tag/runtime-dev-3d0876c7)
pairs both binaries with the source snapshot (`darling-source-3d0876c7.tar.gz`, sha256 `849d5efc…`)
and notices bundle (`darling-license-notices-3d0876c7.tar.xz`, sha256 `be104400…`). Manifest pin
moved to `3d0876c7` (artifacts `sha256:87bcef81…` / `857f9202…`, toolchain run 53041312259;
`runtime_digest` `sha256:cfcb77f58b65ed682f81a2188f3b5e40e1285f4db31dc0b6e9c8fcf33952f481`,
`manifest_digest` `sha256:59d5c7d402a04798bf35f0b4f3120cc8ef24d132390ee810acec8fff895df6fe`),
`action.yml`, `launcher/action_provenance.py`, `campaign/references.tsv`, tests and READMEs.
`runtime-dev-af248d07` superseded. Default-action end-to-end matrix follows.

### Default-action end-to-end matrix on the switched default (`runtime-dev-3d0876c7`, run 53056824460)

`f4-qualify.yml` run **53056824460** at main `6e0149c` (profile `cli`, no `fork_runtime_*`
inputs — the `./` composite action installed the default release runtime; 2026-12-31T23:40Z →
2027-01-01T00:41Z): both runners, 13 shards, baseline sweeps pass both runners. 104 cases per
runner: both = 3 pass_cross, 55 pass_native, 14 pass_host, 3 pass_release; 24.04 22 pass_suite /
7 incorrect, 26.04 21 / 8. Aggregate gate: fail expected (remaining gaps); **passed 95 of 100
on 24.04 and 94 on 26.04** (the 26.04 difference is one F4-14 flake ID; the re-gate 53049080230
on `ec46802` with the fork override passed 95 on both).

- Launcher receipts (release shards): `backend_sha` `3d0876c7d39b21c4dddc606da53d2497766c4e0b`,
  `runtime_digest` = `runtime_definition_digest`
  `sha256:cfcb77f58b65ed682f81a2188f3b5e40e1285f4db31dc0b6e9c8fcf33952f481`, `receipt_status`
  `built_runtime`, `action_sha` `6e0149c0cedb…`, `fallback_count` 0, `host_qualified` true,
  archives `https://github.com/laputa-systems/darling/releases/download/runtime-dev-3d0876c7/darling-macho.tar.xz`
  (sha256 `87bcef81…`) and `…/darling-host-arm64.tar.xz` (sha256 `857f9202…`) — the default switch
  works end to end.
- Delta vs the re-gate (53049080230, main `ec46802` + fork override, same runtime): identical
  per-case status on every case except 26.04 `xsh.suite.rust.integration.v1` 357/1/2
  `integration::runtime::process::sigterm_cancels_live_spawned_process_handles` — the documented
  F4-14 load/timing flake (previously seen in 52802285367 26.04, 52821820751 24.04 and both
  runners of the a09399c0/af248d07 matrices); 24.04 `rust.integration` passed 358/0/2. No
  compatibility regression against `runtime-dev-3d0876c7`.
- Non-pass cases (both runners unless noted): `usr.suite.hook_release.v1` (policy),
  `xsh.suite.crate.xsh.v1` 3776/2/17 (2 stable IDs), `xsh.suite.rust.xshi_parity.v1` 372/5 on
  24.04 / 373/4 on 26.04 (`editor::repeated_stop_resume_preserves_command_boundaries` PTY
  screen-timeout flake on 24.04 only), `xsh.suite.scripts.stdlib.v1` 1425/4/230,
  `xsh.suite.scripts.top.v1` 5237/1/53 (`run.xsh` exec-kind), 26.04 `rust.integration` flake as
  above. Host-provisioning alongside: `usr.suite.sync_fresh_home.v1`.

### Default-action end-to-end matrix on the switched default (`runtime-dev-3d0876c7`, run 53072126202)

`f4-qualify.yml` run **53072126202** at main `6f8bea10875d2688f35af0beec68cc6a82d0f3af`
(profile `cli`, no `fork_runtime_*` inputs; 2027-01-01T02:05Z → 03:29Z): both runners, 13 shards,
baseline sweeps pass both runners. Aggregate gate: fail expected (remaining gaps); **passed 96 of
100 on 24.04 and 94 on 26.04** — the first matrix with the F4-39..F4-44 compat and runner fixes
(PR #102–#108; compat dylib `53d1fe30…`).

- Delta vs the previous default matrix (53056824460, 95/94 on 6e0149c): **FIXED both runners**
  `xsh.suite.rust.xshi_parity.v1` → pass (377/0, the four F4-40 IDs `bg_is_not_a_builtin`,
  `git_log_pages_on_a_converged_terminal`,
  `single_command_sees_one_terminal_for_all_standard_streams`,
  `native_fs_broken_stderr_cancels_bounded_work_and_keeps_the_prompt_usable`), and four
  `xsh.suite.scripts.stdlib.v1` IDs (`fs_durability` F4-42 guest cc over Zig, `fs_prims` reflink
  clone errno F4-43, `process_command_env` F4-44, `unix_process` unsearchable cwd F4-39). 24.04
  `rust.integration.v1` pass_suite 358/0/2.
- **NEW failing (regression from F4-40, fixed by F4-45)**: `xsh.suite.scripts.stdlib.v1` 1426/3/230
  on both runners — `tests/xsh/stdlib/io.xsh::test_io_flush_stdout_reports_full_device` (oracle:
  skipped, "/dev/full is unavailable"), `fs_prims.xsh::test_copy_file_streams_to_devices_without_truncating_or_claiming_holes`,
  `fs_prims.xsh::test_copy_file_reflink_always_reports_the_kernel_errno_for_devices`. F4-40's
  devfs masking covered only `open`/`openat`, so `stat("/dev/full")` still succeeded and the
  tests' `exists()` guard entered the `/dev/full` branch. F4-45 (`runtime/compat/src/tty.c`
  `compat_devfs_check_meta` called from `stat`/`lstat`/`fstatat`/`access`; PR #109, main
  `161fa6d`) restores the oracle statuses; hosted `f4-xsh-debug` run 53082657368 on the lane
  branch shows `fs_prims.xsh` + `io.xsh` 56 passed / 0 failed / 6 skipped with the three IDs
  skipped/passed/passed.
- 26.04 F4-14 load flakes on the long shard: `xsh.suite.crate.xshi.v1` 359/1
  `xshi::xshi::interactive::pk::tests::native_tcp_ownership_ipv4_ipv6_wildcard_and_socket_closure`
  and `xsh.suite.rust.integration.v1` 356/1/2 (`sigterm_drains_process_net_job_and_parallel_workers_with_trace_parentage`
  failed, `pipeline_job_stops_and_resumes_two_stages` missing; the shard ran > 80 minutes).
- Unchanged: `usr.suite.hook_release.v1` (58/59, policy), `xsh.suite.crate.xsh.v1` 3776/2/17
  (2 stable IDs), `xsh.suite.scripts.top.v1` 5237/1/53 (`run.xsh` exec-kind — fixed by the
  eighth runtime, below), host-provisioning alongside `usr.suite.sync_fresh_home.v1`.

### Default-action end-to-end matrix on the switched default (`runtime-dev-aa590ee8`, run 53090032560)

`f4-qualify.yml` run **53090032560** at main `cfffa52eb3f3e98cfd1f1178d22327fd2e455157`
(profile `cli`, no `fork_runtime_*` inputs — the `./` composite action installed the default
release runtime; 2027-01-01T04:43Z → 05:41Z): both runners, 13 shards, baseline sweeps pass both
runners. 104 cases per runner: 24.04 = 3 pass_cross, 55 pass_native, 14 pass_host, 23 pass_suite,
6 incorrect, 3 pass_release; 26.04 = 3 / 54 / 14 / 24 / 6 / 3. Aggregate gate: fail expected
(remaining gaps); **passed 96 of 100 on both runners**.

- Launcher receipts (release shards): `backend_sha` `aa590ee8bc43003623862b86b672af9fdaf064e7`,
  `runtime_digest` = `runtime_definition_digest`
  `sha256:909ed2bd1c34e31033ae91c5e08fd88ffd7c44e8fcb94fcb3f7c958616780203`, `receipt_status`
  `built_runtime`, `action_sha` `cfffa52eb3f3…`, `fallback_count` 0, `host_qualified` true,
  archives `https://github.com/laputa-systems/darling/releases/download/runtime-dev-aa590ee8/darling-macho.tar.xz`
  (sha256 `88444e3b…`) and `…/darling-host-arm64.tar.xz` (sha256 `e7bf4ddd…`) — the default switch
  works end to end. Gate computed with the evaluator at `cfffa52` (compat digest `9a96a756…`).
- Non-pass cases (both runners unless noted): `usr.suite.hook_release.v1` (58/59, policy),
  `xsh.suite.crate.xsh.v1` 3776/2/17 — the two stable IDs
  `an_atomic_write_reaches_a_name_whose_cut_would_split_a_character` (F4-47 B: known host-fs name
  length divergence) and `child_close_preserves_redirection_order_and_parent_stdio` (F4-46: guest
  `/usr/bin/python3`; fixed by PR #111 on main `0cadd38`), `xsh.suite.scripts.top.v1`
  5238/0/53 — the five invalid-UTF-8 IDs the macOS oracle skips (F4-47: fixed by PR #112 on main
  `bd7cea8`). F4-14 flakes: 24.04 `xsh.suite.rust.xshi_parity.v1` 376/1
  (`catchup::sigterm_and_sighup_end_a_blocked_foreground_child_and_exit_promptly`);
  26.04 `cli.net.https_badcert.v1` (stdout hash). `xshi_parity` passed 377/0 on 26.04; `stdlib`
  and `xshi_parity` passed on 24.04 otherwise. Host-provisioning alongside:
  `usr.suite.sync_fresh_home.v1`.
- The next matrix on main `bd7cea8` (F4-46 + F4-47 merged) is recorded below when it lands.

### Default matrix on main `bd7cea8` (2027-01-01, run 53096012659, runtime `runtime-dev-aa590ee8`)

`f4-qualify.yml` run **53096012659** at main `bd7cea8e21a2042b5005d2da3ada0d9f60dbb175` (profile
`cli`, no overrides; 2027-01-01T05:42Z → 06:29Z): both runners, 13 shards, baseline sweeps pass
both runners. 104 cases per runner: 24.04 = 3 pass_cross, 55 pass_native, 14 pass_host,
24 pass_suite, 5 incorrect, 3 pass_release; 26.04 = 3 / 55 / 14 / 23 / 6 / 3. Aggregate gate:
fail expected (remaining gaps); **passed 97 of 100 on 24.04 and 96 of 100 on 26.04**.

- Receipts (release shards): `backend_sha` `aa590ee8…`, `runtime_digest`
  `sha256:909ed2bd1c34e31033ae91c5e08fd88ffd7c44e8fcb94fcb3f7c958616780203`, `action_sha`
  `bd7cea8…`, `fallback_count` 0, archives `runtime-dev-aa590ee8/darling-macho.tar.xz`
  (sha256 `88444e3b…`) and `…/darling-host-arm64.tar.xz` (`e7bf4ddd…`). Gate computed with the
  evaluator at `bd7cea8` (compat dylib `699fdeb8…`).
- Fixed vs the `cfffa52` default matrix (53090032560, 96/96): **`xsh.suite.scripts.top.v1`
  pass_suite on both runners** (5233 passed / 0 failed / 58 skipped, the five invalid-UTF-8 IDs
  skipped with the oracle reasons; F4-47 #112), `xsh.suite.crate.xsh.v1` 3777/1/17 (the
  `/usr/bin/python3` ID passes; F4-46 #111), `xsh.suite.rust.xshi_parity.v1` pass 377/0 on both
  runners, `xsh.suite.scripts.stdlib.v1` pass 1428/0/231 on 24.04.
- Remaining non-pass: `usr.suite.hook_release.v1` (58/59, owner policy) and
  `xsh.suite.crate.xsh.v1` 3777/1/17 — only `xsh::modules::fs::tests::an_atomic_write_reaches_a_name_whose_cut_would_split_a_character`
  (F4-47 B: APFS 255 UTF-16 code-unit name limit vs the Linux host 255-byte limit, recorded
  known host-filesystem divergence). F4-14 load flakes in this run: 24.04
  `xsh.suite.crate.xsh-root.v1` 28 passed / 3 missing (`journal` run exit 139 before any test
  line; the F4-47 container saw the same first-run rc 139 then 3/3 on reruns); 26.04
  `xsh.suite.rust.integration.v1` 357/1/2
  (`integration::runtime::signal_storm::signal_storm_leaves_no_orphans_and_runs_cleanup_once_in_order`)
  and `xsh.suite.scripts.stdlib.v1` 1426/0/2 timed_out (`unix_poll.xsh` captured-signal waits).
  Without these flakes the matrix is 98/100 on both runners (only `hook_release` and crate.xsh B).
  Host-provisioning alongside: `usr.suite.sync_fresh_home.v1`.

### Default-action end-to-end matrix on the switched default (`runtime-dev-c6606824`, run 53124244748)

`f4-qualify.yml` run **53124244748** at main `7dd6555d4436ce2cc3ddcfbd8b6532b14a804e0d`
(profile `cli`, no `fork_runtime_*` inputs — the `./` composite action installed the default
release runtime; 2027-01-01T10:14Z → 11:21Z): both runners, 13 shards, baseline sweeps pass both
runners. 104 cases per runner: both = 3 pass_cross, 55 pass_native, 14 pass_host, 24 pass_suite,
5 incorrect, 3 pass_release. Aggregate gate: fail expected (remaining gaps); **passed 97 of 100
on both runners** (98 without the F4-14 integration flakes below).

- Launcher receipts (release shards): `backend_sha` `c6606824b4a9e3a71f634e32f1a4edae47c3e7c2`,
  `runtime_digest` = `runtime_definition_digest`
  `sha256:3d43a0811508dad0951da06613ef48431488cb17324215b6cf61da2116df44b3`, `receipt_status`
  `built_runtime`, `action_sha` `7dd6555d4436…`, `fallback_count` 0, archives
  `https://github.com/laputa-systems/darling/releases/download/runtime-dev-c6606824/darling-macho.tar.xz`
  (sha256 `7bb72ec4…`) and `…/darling-host-arm64.tar.xz` (sha256 `60396cd9…`) — the default switch
  works end to end. Gate computed with the evaluator at `7dd6555` (compat `3c9938e3…`).
- Fixed vs the bd7cea8 default matrix (53096012659, 97/96): `xsh.suite.rust.integration.v1` had
  no signal_storm/sigterm failures in the candidate re-gate 53116439381 (pass 358/0/2 both) and
  in this run the only non-pass cases are the two known items plus F4-14 load flakes:
  `xsh.suite.rust.integration.v1` 356/2/2 on 24.04
  (`integration::runtime::process::sigterm_cancels_live_spawned_process_handles` and
  `integration::runtime::signal_storm::signal_storm_leaves_no_orphans_and_runs_cleanup_once_in_order`)
  and 357/1/2 on 26.04 (`sigterm_cancels_live_spawned_process_handles`) — the documented F4-14
  load/timing flake IDs, both seen before separate from the F4-50 sigpending fix (which removed
  the isolated storm stalls: `lib_integration_storm` 30/30 with the fork override).
- Other suites on both runners: `xsh.suite.scripts.stdlib.v1` pass 1428/0/231, `xsh.suite.scripts.top.v1`
  pass 5233/0/58, `xsh.suite.rust.xshi_parity.v1` pass 377/0, `xsh.suite.crate.xsh.v1` 3777/1/17
  (only `an_atomic_write_reaches_a_name_whose_cut_would_split_a_character`, F4-47 B known host
  name-length divergence), `usr.suite.hook_release.v1` (58/59, owner policy). Host-provisioning
  alongside: `usr.suite.sync_fresh_home.v1`.

### Default matrix on main `cfe142b` (2027-01-01, run 53138769285, compat `5f79ca4d`)

`f4-qualify.yml` run **53138769285** at main `cfe142bc24e761cce99d3800d1c223d742244b5c` (profile
`cli`, no overrides; 2027-01-01T12:31Z → 13:41Z): both runners, 13 shards, baseline sweeps pass
both runners. 104 cases per runner: 24.04 = 3 pass_cross, 55 pass_native, 14 pass_host,
24 pass_suite, 5 incorrect, 3 pass_release; 26.04 = 3 / 55 / 14 / **25 pass_suite** / 4 incorrect /
3. Aggregate gate: fail expected (remaining gaps); **passed 97 of 100 on 24.04 and 98 of 100 on
26.04 — the first default matrix at 98**. Gate computed with the evaluator at `cfe142b`
(compat `5f79ca4d…`).

- Receipts (release shards): `backend_sha` `c6606824…`, `runtime_digest`
  `sha256:3d43a0811508dad0951da06613ef48431488cb17324215b6cf61da2116df44b3`, `action_sha`
  `cfe142b…`, `fallback_count` 0, archives `runtime-dev-c6606824/darling-macho.tar.xz`
  (`7bb72ec4…`) and `…/darling-host-arm64.tar.xz` (`60396cd9…`).
- Effect of the F4-52 compat exec ignored-signal guard (PR #124, in this main): the `leaked` class
  is gone — `integration::runtime::process::sigterm_cancels_live_spawned_process_handles` and
  `sigterm_drains_process_net_job_and_parallel_workers_with_trace_parentage` pass on both runners
  (26.04 `rust.integration` pass 358/0/2). The only remaining non-pass beyond the two known rows is
  the diagnosed storm residual (F4-52 §5) on 24.04: `xsh.suite.rust.integration.v1` 357/1/2 —
  `integration::runtime::signal_storm::signal_storm_leaves_no_orphans_and_runs_cleanup_once_in_order`
  (darlingserver synchronous signal-handler RPC latency plus xsh `wait_children` ordering under
  full-binary load).
- Pass on both runners: `xsh.suite.scripts.stdlib.v1` 1428/0/231, `xsh.suite.scripts.top.v1`
  5233/0/58, `xsh.suite.rust.xshi_parity.v1` 377/0, `xsh.suite.crate.xsh.v1` 3777/1/17 (only
  `an_atomic_write_reaches_a_name_whose_cut_would_split_a_character`, F4-47 B known host
  name-length divergence), `usr.suite.hook_release.v1` (58/59, owner policy). Host-provisioning
  alongside: `usr.suite.sync_fresh_home.v1`.

## usr workflow coverage on 2026-12-31

The [usr workflows at cacc05cd](https://github.com/joshuarli/usr/tree/cacc05cd40e336ecddba1ddfcc02611cc4ed5d5b/.github/workflows)
have six Darwin jobs across five files. The [inventory](../inventory/classifications.tsv)
classifies them as headless. That describes what the jobs need. It does
not establish that the action passes them. The [frozen usr suite](../../qualification/usr/README.md)
still uses `99ad59773c5ddd86c25909697e6512c576168c53`.

| Workflow | Darwin behavior to compare on the same commit | Current coverage |
| --- | --- | --- |
| `pk.yml` | Run `sh -n dotfiles/base/.local/bin/pk` and `sh dotfiles/xsh-test.sh pk` in the guest. Check that the bootstrap selects the locked Darwin executable. | No F4 pk case. ShellCheck runs only on Linux. |
| `usr-hook-release.yml` | Check notices, run the locked release tests, build the Darwin binary and run its version check. | F4 tests an earlier hook. It separates host cross-builds from guest execution. Packaging and publication stay outside the comparison. |
| `pi-code-mode.yml` | Run `sh tools/code-mode/ci-pi.sh host` with the locked Darwin Node and Pi runtime. | The hook tests do not run this probe. |
| `pi-offline-verify.yml` | Exercise fresh-home setup, the runtime driver and isolated Python environment, then both `sh sync check` shards. | Neither shard is a frozen F4 case. |
| `ci.yml` | Exercise Homebrew cleanup, pnpm metadata resolution, fresh-home sync and the grep and find wrapper comparisons. | The separate HP gate covers the pinned sync case. It cannot qualify this entire job. |

[Run 52894104119](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/52894104119)
reported 58 of 59 hook tests passing on Ubuntu 24.04 ARM. The shard's
`runner_detail.guest_ps` shows per-user launchd, shellspawn, the shell
and transient ps. The [process comparison](F4-15-environment-gaps.md)
needs six stable, readable records. Preserve the per-user access boundary
and the test threshold. A pass at the frozen revision would still leave
the current hook's resource reporting, session changes and new bootstrap
inputs to compare.

After F4, the smallest independent comparison here is the pk job. Run both
commands unchanged and capture the selected executable digest, test exits
and process outcomes. Confirm a failure reaches the job result and reject
host fallback. Keep this outside the frozen denominator. The [migration
gate](../../ROADMAP.md) requires twenty comparable successful runs per
workload, failure-path proof and owner approval before switching required
contexts. No routing changes are part of this assessment.

## Release evidence and regressions on 2026-12-31

[Run 52894104119](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/52894104119)
tested evaluator `eb4a6d23747f416b14a1780ac46b3b78b22c8e8e` against
`runtime-dev-af248d07`. Both Ubuntu ARM runners scored **94/100**. Each
reported 55 native, 14 host, 3 cross, 21 suite and 3 release passes across
104 results. All 26 launcher receipts recorded zero fallbacks. The ratchet
passed and the F4 gate rejected both matrices.

The three release cases now retain their validated `pass_release` results.
Guest parity and native hardware evidence refer to the same 24,125,232-byte
Linux-built XSH with SHA-256
`a29bebb59a5aa36ec421da1237a5b415a64cf18faafe3b0979cbeae4cd6709c5`.
The pipeline checked five fresh artifacts and strict closure for XSH and
XSHT. The rebuilt XSH digests start with `e9274e4f` on 24.04 and
`459f4848` on 26.04. Neither rebuild has a native execution receipt.

Relative to [the sixth default matrix](#sixth-default-matrix), 26.04 lost
the integration pass on `sigterm_cancels_live_spawned_process_handles`,
also seen on [the same runtime before this change](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/52859368427).
On 24.04 integration failed on the signal storm instead of cancellation.
Both runners failed the XSH crate's pending-signal test, previously failing
only on 24.04. In [three diagnostic repetitions on main](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/52899707434)
the pending-signal test failed once on 26.04 and the storm passed all six
attempts. Retain all failures. The remaining four failing F4 groups are
terminal parity, standard library scripts, top-level scripts and hook
release. Swift Foundation and fresh-home sync are outside this closing set.

Download both `f4-results-*` artifacts. At the evaluator revision above,
run `make gate PHASE=F4 RESULTS=path/to/results.json CANDIDATE_SHA=$(git rev-parse HEAD)`
for each runner. Independently merging the baseline and suite shards
reproduced the hosted JSON byte for byte. SHA-256 digests were
`3d46f3e0af6d55592b9a0b840b2db711c46d98f7f1ae47fd2a492c0c6987570c`
on 24.04 and
`bfc73704fd305efc239810b8f5fee81ec773c8819b05b6ecadbbc0675f466654`
on 26.04.

## Eighth development pin (runtime-dev-aa590ee8)

[Clean ARM64 build 53072841987](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/53072841987)
used workflow `cc7595a57ebcc4d4ea6450b5c36b782b4d36620c` and Darling
`aa590ee8bc43003623862b86b672af9fdaf064e7` (parent `3d0876c7` seventh pin). It pins
`darling-xnu` `promote/f4-r8` `e297c1d5b3ba6e773d403749ded1bc3f5bb544f8` (F4-41: `posix_spawn`
returns `ENOEXEC` for a shebang-less text file while direct `execve` keeps Darling's script
fallback) on `aebe9270`, and `darlingserver` `8a81d779f164d0c577eeadf609bdb08d25e07231`
(unchanged). Darling fork master was fast-forwarded `3d0876c7` → `aa590ee8` (promote/f4-r8).
Both runners passed the three reproducers (`spawn_cloexec_chdir`, `fd_isolation`, `waitid_status`)
in [run 53084762517](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/53084762517).

The candidate matrix
[run 53084759735](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/53084759735)
on main `161fa6d` with `fork_runtime_run_id=53072841987`, `fork_runtime_sha=aa590ee8…`
(launcher receipts: `runtime_provenance.installed_commit = aa590ee8`, zero fallbacks):
failed both aggregate gates at **97/100 on 24.04 and 96/100 on 26.04** (the previous default
`runtime-dev-3d0876c7` scored 95/94 on main `6e0149c`; with the F4-39..F4-44 compat fixes on
main `6f8bea1` it scored 96/94, and the three `/dev` metadata regressions that matrix exposed are
fixed by F4-45 on main `161fa6d`). Delta vs 53072126202: **FIXED** both runners
`xsh.suite.scripts.stdlib.v1` → pass_suite 1428/0/231 (the 3 `/dev/full` IDs back to the oracle's
skipped/passed/passed and the 4 F4-39/42/43/44 IDs stay fixed); `xsh.suite.rust.xshi_parity.v1`
pass 377/0 both; `xsh.suite.scripts.top.v1` 5238 passed / 0 failed / 53 skipped on 24.04 — the
`run.xsh` exec-format ID passes (5 remaining oracle-skip divergences: non-UTF-8 filename /
native-path-argument tests the macOS oracle skips, pre-existing). 26.04 F4-14 load flakes:
`xsh.suite.rust.integration.v1` 357/1/2 `integration::runtime::process::sigterm_cancels_live_spawned_process_handles`
and `xsh.suite.scripts.top.v1` 5237/0/53 with one timed-out ID
(`tests/xsh/process-failure-ownership.xsh::test_children_inherit_only_descriptors_a_script_installs_deliberately`).
Remaining F4 non-pass: `usr.suite.hook_release.v1` (policy), `xsh.suite.crate.xsh.v1` (2 stable
IDs), `xsh.suite.scripts.top.v1` (the 5 oracle-skip divergences, plus the 26.04 flake), and the
26.04 integration flake. No regression attributable to `aa590ee8`.

The [development release](https://github.com/laputa-systems/darling/releases/tag/runtime-dev-aa590ee8)
pairs both binaries (`darling-macho.tar.xz` 171,472,692 B sha256
`88444e3b6a590f273c2a69903d4cbcbce52767a8fff758c0bbf8b22787a713e0`;
`darling-host-arm64.tar.xz` 5,369,144 B sha256
`e7bf4ddadcd9ff4de07d8f0167dc53b3757697a492b83b3b69055ca3dcff3fa3`) with the source snapshot
(`darling-source-aa590ee8.tar.gz`, 24,323,814 B, sha256 `e6ac183b…`) and notices bundle
(`darling-license-notices-aa590ee8.tar.xz`, 67,844 B, sha256 `685732b0…`). Manifest pin moved to
`aa590ee8` (toolchain run 53072841987; `runtime_digest` `sha256:909ed2bd1c34e31033ae91c5e08fd88ffd7c44e8fcb94fcb3f7c958616780203`,
`manifest_digest` `sha256:6e3d8ca725e1ecf72d0696afbff8379875b34e905838bb7bd1372b404efcf58e`),
`action.yml`, `launcher/action_provenance.py`, `campaign/references.tsv`, tests and READMEs.
`runtime-dev-3d0876c7` superseded. Default-action end-to-end matrix follows.


## F4-14 flake hardening round (2027-01-01, lanes F4-48..F4-51)

Coordinated after the eighth-promotion matrices, on the default runtime `runtime-dev-aa590ee8`:

- **F4-48 — `xsh-root` `journal` SIGSEGV (compat `compat_once.h`)**: the compat layer's
  multi-symbol lazy `dlsym` tables used the first resolved pointer as the "ready" sentinel, so a
  concurrent first caller could see `real_stat != NULL` while `real_fgetxattr` was still NULL and
  call NULL (SIGSEGV, `pc=0x0`, link register inside `_compat_birthtime_apply_fd`). New
  `runtime/compat/src/compat_once.h` publishes the whole table from one elected initializer
  (release/acquire, fork-child takeover); applied to `fsmeta.c`, `exfat.c`, `xattrfds.c`, `acl.c`,
  `clone.c`, `locale.c`, `xsh.c`. Container `journal` loop baseline 28/200 SIGSEGV → fixed 0/200;
  race probe 49/100 → 0/100; hosted `f4-flake-probe.yml` `lib_journal` repeat=60: 60/60 rc 0 on
  both runners (run 53102893225). Dylib `3c9938e3…`; PR #115.
- **F4-49 — `stdlib` `unix_poll` timeouts**: both 26.04 `timed_out` blocks in 53096012659 were
  xsht's 2-minute per-test timeout with the child `xsh` killed (status 137) and empty stdout; not
  reproduced in a 26.04 container (isolated, 48/48 loaded, 64/64 pinned+burn, full stdlib
  1428/0/0) or on hosted probes (run 53102692538: 68/68; run 53103238917 full stdlib 26.04
  pass_native 1428/0/0/231). Recorded as a known F4-14 load/timing class; probes
  `stdlib_unix_poll`/`stdlib_unix_poll_load` added; the only lead is the fork's `posix_spawn`
  parent status-pipe read being an unbounded EINTR-retried read (proposal in
  `F4-49-unix-poll-timeouts.md` §6, not applied). PR #116.
- **F4-50 — `rust.integration` signal-storm/sigterm stalls (fork Fix A)**: the stalls traced to
  XSH's main-thread signal relay: XSH runs the script on a worker thread and the main thread
  blocks all signals then loops `sigpending()` → blocking `sigwait()`; Darling's `sigpending`
  filtered to thread-private pending only for non-main threads (`tid != pid`), so main saw
  kernel/shared-pending `SIGCHLD` and blocked in `sigwait()` for a signal another thread already
  took. A container differential probe hangs deterministically under Darling (rc 124) and exits 0
  natively. Fix A (darling-xnu `promote/f4-r9` `1e8ecd02`): `sigpending` applies
  `thread_pending_only` to every thread like XNU `uu_siglist`, with a host fixture
  (`darling/tests/sigpending-host.c`). Hosted with the fork override: `lib_integration_storm`
  30/30 both runners (baseline control 4/60 stalls), `lib_integration_full` 24.04 9/10 clean /
  26.04 4/10 clean (baseline 6/10 and 2/10), `lib_live_handles`/`lib_net_job`/
  `lib_pipeline_resume`/`lib_integration_term`/`pending_probe`/`top_scalar_load`/`top_rotating_load`
  10/10 both. Residual: seed-15 cleanup-order (~1/10, also on baseline), `live_handles leaked`
  and the `pipeline_job` `wait4(-pgid)` hang are separate pre-existing classes. PR #120 and this
  ninth promotion.
- **F4-51 — `xshi_parity` catchup sigterm/sighup**: an upstream `xsh` interactive handler/
  evaluator race in the frozen `df05e890` pin (the evaluator can re-enter the prompt after the
  handler restored the terminal and before `_exit`): 24.04 container 8/10 isolated and 376/1 in
  2/4 full runs; native 35/35; editor flake 10/10 isolated. A validated upstream fix proposal
  (`TERMINATING` `AtomicBool` checked in `RawMode::enable()`) is in
  `F4-51-parity-catchup-flake.md` §2 and was filed upstream as XSH-781. Probe
  `lib_parity_catchup_sigterm` added. PR #118.

## Ninth development pin (runtime-dev-c6606824)

[Clean ARM64 build 53116424694](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/53116424694)
used workflow `e1fecf671c2a95a6e712906520e46de1d676bcdf` and Darling
`c6606824b4a9e3a71f634e32f1a4edae47c3e7c2` (parent `aa590ee8` eighth pin). It pins
`darling-xnu` `promote/f4-r9` `1e8ecd0271eb956d6e61243faf2f254c11414c2d` (F4-50 Fix A: `sigpending`
reports only the calling thread's own pending set on every thread, main included, matching XNU
`uu_siglist`, with the `sigpending-host.c` fixture) on `e297c1d5`, and `darlingserver`
`8a81d779f164d0c577eeadf609bdb08d25e07231` (unchanged). Darling fork master was fast-forwarded
`aa590ee8` → `c6606824` (promote/f4-r9). Both runners passed the three reproducers
(`spawn_cloexec_chdir`, `fd_isolation`, `waitid_status`) in
[run 53116462397](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/53116462397).

The candidate matrix
[run 53116439381](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/53116439381)
on main `e1fecf6` with `fork_runtime_run_id=53107178521`, `fork_runtime_sha=c6606824…`
(the incremental artifact: the launcher `darling --version` probe reports the baseline's
`aa590ee8`) failed both aggregate gates at **98/100 on each runner** — the first matrix at 98.
Both runners: 3 pass_cross, 55 pass_native, 14 pass_host, 25 pass_suite, 3 pass_release, 4
incorrect. Non-pass (both runners): `usr.suite.hook_release.v1` (58/59, owner policy) and
`xsh.suite.crate.xsh.v1` 3777/1/17 (`an_atomic_write_reaches_a_name_whose_cut_would_split_a_character`,
F4-47 B known host name-length divergence). `xsh.suite.scripts.stdlib.v1` pass 1428/0/231,
`xsh.suite.scripts.top.v1` pass 5233/0/58, `xsh.suite.rust.xshi_parity.v1` pass 377/0,
`xsh.suite.rust.integration.v1` pass 358/0/2, all on both runners; no F4-14 flakes in this run.

The [development release](https://github.com/laputa-systems/darling/releases/tag/runtime-dev-c6606824)
pairs both binaries (`darling-macho.tar.xz` 171,441,624 B sha256
`7bb72ec4e467191dd64a4e7dd07abb4338a8e55dc9ce303c59f3097e6c2136e1`;
`darling-host-arm64.tar.xz` 5,368,564 B sha256
`60396cd95b463cae2fcd81737e3eed0aa1af38176dedab7a0e1c446e5c035da9`) with the source snapshot
(`darling-source-c6606824.tar.gz`, 24,320,808 B, sha256 `7353b3b6…`) and notices bundle
(`darling-license-notices-c6606824.tar.xz`, 67,892 B, sha256 `bba6a959…`). Manifest pin moved to
`c6606824` (toolchain run 53116424694; `runtime_digest`
`sha256:3d43a0811508dad0951da06613ef48431488cb17324215b6cf61da2116df44b3`, `manifest_digest`
`sha256:b85e61ddf89927f8f9d5d1a335b3162974d8d9a4e09b27dc1a4f52a403fe6e94`), `action.yml`,
`launcher/action_provenance.py`, `campaign/references.tsv`, tests and READMEs.
`runtime-dev-aa590ee8` superseded. Default-action end-to-end matrix follows.

## Native-oracle splits: first F4 100/100 on 26.04 (2027-01-02, run 53235533636)

Matrix [run 53235533636](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/53235533636)
at main `05d745272` (workload pin `df05e890`, `campaign/cases/native-oracle-scope.tsv`, no fork override;
runtime `runtime-dev-c6606824`, compat `5f79ca4d`) — the interim run dispatched after #130 and completed
before #131 was reverted. F4 gate (`tools/eval/run.py gate --phase F4` at `05d7452` on the merged
`f4-results-*` artifacts):

- `ubuntu-26.04-arm`: **`gate: ok`, expected 100, passed 100**.
- `ubuntu-24.04-arm`: `gate: fail`, passed 99 — the one failing case is the known F4-14 load flake
  `xsh.suite.crate.xshi.v1` (`xshi::xshi::interactive::pk::tests::native_tcp_ownership_ipv4_ipv6_wildcard_and_socket_closure`;
  the shard ran long).
- `native_oracle` alongside (both runners): both split IDs `failed`, `pass: true` —
  `xsh.suite.crate.xsh.v1::xsh::modules::fs::tests::an_atomic_write_reaches_a_name_whose_cut_would_split_a_character`
  and `usr.suite.hook_release.v1::mail::session::platform::tests::matches_ps_for_every_readable_process`
  (owner-approved native-oracle coverage; reported alongside instead of failing the gate).
- `host_provisioning` alongside: `usr.suite.sync_fresh_home.v1` `incorrect` (sync mismatch) on both runners.
- Results: 24.04 104 = 3 pass_cross, 55 pass_native, 14 pass_host, 3 pass_release, 26 pass_suite, 3 incorrect
  (the xshi flake, `usr.suite.sync_fresh_home.v1`, `swift.foundation.v1` F5); 26.04 = 3 / 55 / 14 / 27 / 3 / 2
  incorrect (`usr.suite.sync_fresh_home.v1`, `swift.foundation.v1`).
- The run's overall conclusion is `failure` because the shard jobs for the expected-failing host-provisioning
  case and the 24.04 load flake exit 1; the F4 gate evaluated from the merged results is ok on 26.04.

## XSH revision c7b60060 (#131): Hypervisor framework regression, revert (#133, main 87fae967)

The corpus revision merged as #131 (main `cc711d0a`) advanced `workload-xsh` to `c7b60060` (XSH-781 +
XSH-782) and re-recorded the oracle receipts on sentry. The definitive matrix
[run 53239581337](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/53239581337) on
`cc711d0a` failed every `xsh.suite.*` shard on both runners and `xsh.release.parity.v1`:

- The pin links `-framework Hypervisor` (`src/modules/darwin/hv.rs`, `darwin.hv_*`, 21 `hv_*` symbols).
  Candidate cross-build: `error: linking with .../toolchain/zigcc failed ... error: unable to find system
  framework "Hypervisor"` (#131 added the stub only to `toolchain/relink/stubs`, not `toolchain/darwin-stubs`).
- `runtime-dev-c6606824` ships no `/System/Library/Frameworks/Hypervisor.framework` in the guest root
  (0 `hyper*` entries in the runtime archive; confirmed in a sentry `ctrs` container). The c7b60060 release
  fixture in the guest: `dyld: Library not loaded: /System/Library/Frameworks/Hypervisor.framework/Versions/A/Hypervisor
  ... Reason: image not found` (rc 134).
- Shards not building the XSH candidate (`usr-hook-release`, `usr-hook-notices`, `usr-library`, release
  `native_hardware`/`pipeline`, baseline sweeps) passed on both runners; `usr-sync` failed as expected
  (host-provisioning).
- #131 was validated on the native sentry oracle (macOS has Hypervisor.framework) and the release build,
  but not by a guest run or a hosted candidate matrix; it landed before the interim matrix finished.

Reverted by PR #133 (main `87fae967`; pin `df05e890`, preflight OK 54/54). Lane F4-66 adds a
Hypervisor.framework stub to the Darling fork (21 `hv_*` returning `HV_UNSUPPORTED = 0xfae9400f`) and
`toolchain/darwin-stubs/Hypervisor.framework/Hypervisor.tbd`, builds and verifies it; the revision re-lands
after the tenth promotion.

## F4-65 storm residual fork fix (#132, main 9d597b37)

[F4-65](F4-65-storm-residual.md): fork `darling` `98a7f41ab` (darling-xnu `7ae57755`, darlingserver `c03c3198`)
delivers untraced ordinary guest signals locally (`__dserver_signals_reported` flag byte 0), removing the
three blocking darlingserver RPCs from the handler path. Build run 53237158621; hosted: storm-family 13/20 →
4/20, `scope_outcome` INT/TERM 3/20 → 0/20, `lib_integration_full` 8/10 clean on both runners (5–6/10 before),
siblings `lib_integration_storm`/`lib_live_handles` 10/10 both. Remaining seed-15 failures are the frozen
harness's gated injection (`progress()` 0.85–1.0 s stall; upstream XSH-790, PR #1964) and the corpus's
pre-XSH-782 `wait_children` ordering (XSH-782 is in `c7b60060`, not in `df05e890`).

## Tenth development pin (runtime-dev-7b8ff61d)

Fork `laputa-systems/darling` master fast-forwarded `c6606824` → `7b8ff61daba422647d6e53feaff635f7195435d8`
(`promote/f4-r10`, [clean build 53260796974](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/53260796974),
incremental=false): the ninth runtime plus F4-65 (`fix/f4-65-signal-handler-rpc` darling `98a7f41ab`,
darling-xnu `promote/f4-r10` `7ae57755a06a7a24a6168a3895f0265072f9689d`, darlingserver
`c03c319847deb15f0af75f4afec7fb02ce519c11`) and F4-66 (`fix/f4-66-hypervisor-framework` darling
`3ce44e5ae8cd1fa37ec060e46fa4d987df779ce1`: fail-closed guest `Hypervisor.framework`, 21 `hv_*` returns
`HV_UNSUPPORTED 0xfae9400f`).

Artifacts: `darling-macho.tar.xz` 171,457,584 B sha256
`0957090eef353ef0a0fcae792b1c28f9fdb53d99548cf1d0a64e3cf56ed5aaf5` (archive contains
`/opt/darling/libexec/darling/System/Library/Frameworks/Hypervisor.framework/Versions/A/Hypervisor`),
`darling-host-arm64.tar.xz` 5,376,952 B sha256
`41f5d0aaa7654ddd41b5f2d977a06f915b3108d36b2d3f13fb4587aa7e393ad4`, notices bundle
`darling-license-notices-7b8ff61d.tar.xz` 69,736 B sha256
`7af6789f198fbe3fa455b57fcd5d9495ed0921b0a65acfec84460f74c7732130` (187 submodules),
source snapshot `darling-source-7b8ff61d.tar.gz` 24,296,393 B sha256
`86e250240d8f7b40349bdc8bc5dfaa7442b496ee375ceadfda7f7ee0b19393ed`; release
[runtime-dev-7b8ff61d](https://github.com/laputa-systems/darling/releases/tag/runtime-dev-7b8ff61d)
(9 assets). Manifest pin `7b8ff61d`: `runtime_digest`
`sha256:9a27c760fc368ec61f8057dd98d59f7e07b8c273f6476832304d80512ae44e46`, `manifest_digest`
`sha256:356b695ea123471493219cd4a747511a9e1f13a20f693707302321636bce1712`; toolchain identity
unchanged (runner image 20261213.214.1, Clang 21.1.8, tools.lock `e6e1edbc…`).

Evidence before the pin: hosted probe matrix [run 53248256944](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/53248256944)
on `probe/hypervisor-stub` (`d364e4c2` = `c7b60060` corpus + Hypervisor TBD) with fork override
`3ce44e5ae` passed the F4 aggregate gate **on both runners (100/100 each)**; run overall conclusion
`failure` only from the expected host-provisioning `usr-sync` shard. The `c7b60060` corpus re-landed
(PR #137, main `76783a0f`); the definitive default-action matrix follows.

## Definitive F4 matrix at 100/100 on both runners (2027-01-02, run 53268942409)

Matrix [run 53268942409](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/53268942409)
at main `76783a0f` (no fork override, default-action path): launcher receipt `action_sha 76783a0f…`,
`backend_sha 7b8ff61daba422647d6e53feaff635f7195435d8` (release `runtime-dev-7b8ff61d`), `runtime_digest`
`sha256:9a27c760fc368ec61f8057dd98d59f7e07b8c273f6476832304d80512ae44e46`; workload pin `c7b60060`;
compat `5f79ca4d`; native-oracle scope record in force.

- **Both runners** (`ubuntu-24.04-arm`, `ubuntu-26.04-arm`): 104 results = 3 pass_cross, 55 pass_native,
  14 pass_host, 27 pass_suite, 3 pass_release, 2 incorrect. The two `incorrect` are `usr.suite.sync_fresh_home.v1`
  (host-provisioning alongside) and `swift.foundation.v1` (F5-gated, not in F4).
- **F4 aggregate gate jobs: success on both runners.** Local `tools/eval/run.py gate --phase F4` on the
  merged `f4-results-*` artifacts at main: **`gate ok`, expected 100, passed 100** on both; `native_oracle`
  alongside both split IDs `failed`, `pass: true` (`xsh.suite.crate.xsh.v1::…an_atomic_write_reaches_a_name_whose_cut_would_split_a_character`,
  `usr.suite.hook_release.v1::…matches_ps_for_every_readable_process`); `host_provisioning` alongside
  `usr.suite.sync_fresh_home.v1` `incorrect`.
- Baseline regression sweeps: success both runners. `rust-integration` (including the F4-52/F4-65 storm
  cases) passed on both — no F4-14 flakes in this run. The run's overall conclusion is `failure` only from
  the expected-failing host-provisioning `usr-sync` shard.
