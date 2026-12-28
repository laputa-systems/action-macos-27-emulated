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
