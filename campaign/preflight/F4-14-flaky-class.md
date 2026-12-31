# F4-14 — rotating flake class: ledger, root causes, deterministic dispositions (lane F4-14)

Owner steering (2026-12-29): stop treating intermittent crashes as benign flakes; each member of
the rotating flake class gets a deterministic pass/fail reproducer and an identified root cause —
fixed in the fork or compat layer when the cause is ours, otherwise proven external/environmental
with evidence and recorded as a precise deterministic disposition.

Inputs: the four both-runner `f4-qualify` matrices 52422279555 (`029e442b`), 52445489347
(`029e442b` default), 52490510034 (`d2607f7e8f` + compat `dc503e6`), 52506803414
(runtime-dev-d2607f7e, compat `e8c7b8d8`), their aggregated and shard artifacts, and the probe
workflow `f4-flake-probe.yml` + `qualification/xsh/repro/flake_probe.xsh` (this lane's tooling,
merged in PRs #38/#40/#41/#43/#44).

Reproducer commands (GitHub-hosted runners only, both arches):

```sh
gh workflow run f4-flake-probe.yml --repo laputa-systems/action-macos-27-emulated --ref main \
  -f probes=<comma-separated probe names>
# optional: -f repeat=N -f timeout=N -f load_sample=true
#           -f fork_runtime_run_id=<run> -f fork_runtime_sha=<sha>  (fork-built runtime artifact)
```

Probes: `lib_unlisted`, `lib_process`, `lib_integration_storm`, `lib_integration_term`,
`lib_parity_catchup`, `lib_parity_editor`, `lib_journal`, `lib_descriptors`, `lib_soundness`,
`top_bpm`, `top_scalar_routes`, `top_signal_hook`, `top_regrouped_cancel`, `top_rotating_load`,
`top_scalar_load`, `stdlib_sparse`, `stdlib_fifo`, `stdlib_daemon`, `stdlib_module`,
`fd_inherit_probe`, `fd_helper_probe`, `orphan_probe`, `rusage_probe`, `seek_walk_probe`,
`rlimit_data_probe`, `rlimit_data_free`. Every attempt records rc, duration, per-test outcomes,
failure blocks, complete stdout/stderr and (optionally) host-side proc samples.

## 1. Flake ledger (completed-run failure sets)

A run is *complete* when `missing`, `not_executed` and `cancelled` are 0 in the aggregated
result. `F` = the ID is in the run's `failed_ids` (failed, timed_out or cancelled).

| suite | arch | ID | failed / complete runs | disposition |
|---|---|---|---|---|
| `xsh.suite.scripts.stdlib.v1` | both | `fs_prims.xsh::test_copy_file_sparse_always_turns_zero_blocks_into_holes` | 3/3 (26.04), 1/1 (24.04) — `timed_out`, xsht `test did not produce a result during bounded cancellation` + abort stderr | **fixed** — compat `lseek` SEEK_HOLE/SEEK_DATA tail disagreement (PR #42) |
| `xsh.suite.crate.xsh-fuzz.v1` | both | `soundness::domain_failures_run_defers_and_report_expected_error`, `soundness::well_typed_programs_run_and_match_the_reference_evaluator`, `soundness::metamorphic::generated_programs_keep_their_output_when_reordered_renamed_and_made_explicit`, `soundness::metamorphic::generic_programs_keep_their_output_under_equivalent_rewrites`, `soundness::accepted_registry_probes_run_without_internal_or_type_errors`, `soundness::sandbox_kills_a_child_over_the_memory_limit`, `soundness::pipeline_stage_blocks_observe_loop_body_mutations` | 3–4 of 37 IDs per run, rotating (sets differ every run) | **reworked in fork (F4-17)** — `4c4b4cf2`/`ccab82973e` rejected in owner review (raised the host limit, state lost on execve, get/set contract wrong); Darwin RLIMIT_DATA emulation redone, see `F4-17-rlimit-data-rework.md` |
| `xsh.suite.crate.xsh-fuzz.v1` | both | `xsh-fuzz::generator::tests::signed_zero_equality_witnesses_are_filled_into_generated_assertions` | 4/4 every run | **not a flake** — fails identically on the native macOS oracle (pinned printer parenthesizes nested equality; recorded in `campaign/cases/suite.tsv`, F4-closing-set); candidate reproduces the oracle outcome |
| `xsh.suite.crate.oxish-client.v1` | 24.04 | `descriptors::connections_that_fail_or_close_release_their_descriptors` | 2/4 (52490510034, 52506803414) | Darling internal per-thread fd visible in `/dev/fd` (§2.3); probe 16/30 fail isolated |
| `xsh.suite.crate.xsh.v1` | both | `modules::unix::tests::macos_process_group_spawn_closes_unlisted_descriptors`, `macos_with_tty_spawn_closes_unlisted_descriptors`, `macos_logged_process_group_spawn_closes_unlisted_descriptors` | 1–2/4 each, rotating | Darling internal fds visible in the spawned child's `/dev/fd` (§2.4) |
| `xsh.suite.crate.xsh.v1` | 24.04 | `runtime::process::tests::{full_reaper_…, managed_timeout_…, stopped_pipeline_…, stream_cancel_missed_deadline_…, stream_timeout_missed_deadline_…, stream_timeout_preserves_observed_sigkill_status}` | 1/4 (52445489347 only) | **closed** — pass in every run since the F4-13 compat SIG_DFL spawn fix; probe 2/2 pass |
| `xsh.suite.crate.xsh.v1` | both | `runtime::process::tests::child_close_preserves_redirection_order_and_parent_stdio` | 4/4 | stable gap — spawns `/usr/bin/python3`, absent from the guest image (F4-07) |
| `xsh.suite.crate.xsh.v1` | both | `modules::fs::tests::an_atomic_write_reaches_a_name_whose_cut_would_split_a_character` | 4/4 | stable gap — Darling fs (F4-07) |
| `xsh.suite.crate.xsh-root.v1` | 24.04 | `journal::an_interrupted_replacement_*` (3 IDs missing, run rc 139 SIGSEGV) | rerun attempt 2 of 52490510034; `mx11`/`final0`/`forkmx2` older artifacts | **reproduced** — `lib_journal` 1/30 on 24.04, 0/30 26.04 (§2.5) |
| `xsh.suite.rust.integration.v1` | both | `runtime::signal_storm::signal_storm_leaves_no_orphans_and_runs_cleanup_once_in_order` (24.04), `runtime::process::sigterm_after_stream_output_cancels_descendants_and_reports_cleanup_failure` (26.04) | 1/3–1/4 each | **reproduced** — `lib_integration_storm` 1/3 each arch, seed/scenario rotates (§2.6) |
| `xsh.suite.rust.xshi_parity.v1` | both | `catchup::fatal_crash_signal_during_a_command_restores_the_outer_terminal`, `editor::repeated_stop_resume_preserves_command_boundaries` | 1–2/4 each | probe 5/5 pass both arches (`lib_parity_catchup`, `lib_parity_editor`) — load/timing-sensitive |
| `xsh.suite.scripts.top.v1` | 26.04 | `process-regrouped-cancel.xsh::test_pipeline_cancellation_stops_a_regrouped_first_stage` | 1/2 (52506803414) | probe 10/10 pass both arches; load-driven (§2.7) |
| `xsh.suite.scripts.top.v1` | 24.04 | `binding-publication-matrix.xsh::test_published_list_readers_in_plain_profile_and_trace`, `scalar-routes-live-contexts.xsh::test_an_owned_child_is_fed_and_its_signal_is_served_during_scalar_work`, `signal-hook-publication.xsh::test_a_hook_delivered_during_in_place_statements` | 1/2 (52506803414) | probes 3/3, 5/5, 5/5 pass isolated; **reproduced under load**: `top_rotating_load`/`top_scalar_load` (§2.7) |
| `xsh.suite.scripts.stdlib.v1` | 24.04 | `unix_daemon.xsh::test_daemon_start_forwards_startup_signals_the_worker_receives_after_setup`, `fs_prims.xsh::{test_copy_file_streams_fifo_bytes_…, test_copy_file_streams_every_byte_to_a_fifo_destination}`, `process.xsh::test_fifo_redirect_waits_end_on_signals_and_run_the_hook`, `module.xsh::test_module_contract_retained_schema_callback_crosses_programs` | 1/1–1/2 (only in the interrupted 52490510034 run or 52506803414) | probes 5/5, 2/2, 3/3 pass; load/timing-sensitive (§2.7) |
| `xsh.suite.crate.xsht.v1` | both | `integration::cli::isolated_files::each_ended_test_fails_by_name_and_the_rest_still_report` | 2/4 (closed in 52490510034) | **closed by F4-13** (launchd orphan reap 100 ms) |
| `xsh.suite.crate.xsht.v1` | 26.04 | `integration::cli::isolated_files::ordinary_selections_report_the_same_with_and_without_isolation` | 2/2 recent 26.04 gates with the XSH `df05e890` source (52764164991, 52802285367; 52720379449 passed 653/0/3); 0 on 24.04 | **fixed in fork (F4-21)** — `libsystem_kernel` `sigexc_handler`/`handler_linux_to_bsd` handler-reset race with the xsh SIGURG probe (`darling-xnu c03b1cb`, pin `darling af248d07`); see `F4-21-xsht-isolated-files.md` |
| `xsh.suite.crate.xsh-net.v1` | 24.04 | rc 141 SIGPIPE abort (52445489347) | closed in 52490510034 | **closed by F4-13** compat SIG_DFL spawn fix |

`usr.suite.hook_release` / `sync_fresh_home` / `scripts.top` guest-environment IDs (`git`,
`pgrep`, `python3`, `exec-format`, `small-eval-stack`) are stable failures, not this class.

## 2. Root causes and evidence

### 2.1 stdlib sparse-copy timeout — compat `lseek` SEEK_DATA/SEEK_HOLE disagreement (fixed, PR #42)

`fs_prims.xsh::test_copy_file_sparse_always_turns_zero_blocks_into_holes` copies a 2 MiB
zero/data/zero file with `sparse: "always"` (length 2097156, an APFS partial 4-byte tail block) and
walks `fs.data_ranges(dest)`: `SEEK_DATA(position)`, then `SEEK_HOLE(start)`, advance; repeat until
the length (`.work` copy `src/modules/fs/prims.rs` `data_extents`).

The compat `lseek` interposer (`runtime/compat/src/fileio.c`) answered `SEEK_DATA` in the final
partial block with the block start `2097152` (APFS: partial tail is data), but let `SEEK_HOLE`
return the Linux answer `2097152` (hole). The walk then saw a zero-length data extent
`{offset: 2097152, length: 0}` and set `position = end = 2097152` — never advancing; `extents`
grew until xsht's 120 s per-test timeout cancelled it (`test did not produce a result during
bounded cancellation`, and the xsht abort stderr line in `scripts.stdlib`).

Evidence:
- `seek_walk_probe` (guest, reproduces the copy_stream layout): run 52520135997 (old compat) on
  24.04/26.04 → `TIMEOUT after 2m` for `stdlib_sparse`; run 52524020299 (fixed dylib) →
  `step=0 position=0 data=1048576 hole=1052672 length=4096` / `step=1 position=1052672
  data=2097152 hole=2097156 length=4` / `walk done: steps=2 position=2097156`, and
  `stdlib_sparse` rc 0 in 8.4 s / 7.3 s. Native macOS 27.3.1 gives the same two extents
  (`{1048576,4096}`, `{2097152,4}`) and the pinned `xsh` run of the same copy+walk prints the same.
- Regression caught on the way: 07464ff rebuilt `lseek` with its `errno` read after `fstat`
  (run 52521106893): `SEEK_DATA` stopped at ENXIO; fixed in b308350 (errno captured right after
  the real `lseek`).

Fix: `runtime/compat/src/fileio.c` `lseek` also answers `SEEK_HOLE` inside the partial tail block
with `st_size`; rebuilt `libdarwin27compat.dylib` sha256
`02bcbc68294151bc18ef0862b9c421bc03cd4d3330318375f612672891ec8258`. Disposition:
**deterministic pass** on both runners.

### 2.2 xsh-fuzz `soundness::*` rotation — RLIMIT_DATA bounds mmap on Linux, not on Darwin (fixed in fork)

Probe `lib_soundness` (run 52519342465): 3/3 attempts fail on both arches with seeds rotating;
every failure block reads `killed by signal 6`, `memory allocation of <33–67 KiB> bytes failed`,
`peak_memory` 52–72 MB, `memory_exceeded: None`. The crashing minimized programs are loop/list
heavy generated programs (e.g. seed 3 loops `"ééé…".repeat` → `File name too long`; no spawn /
threads). Darwin `VmData` is not the allocator's footprint.

Mechanism: `crates/xsh-fuzz/src/harness.rs` `exec_worker` sets `limit(Resource::Data, 1 << 30)`
with the comment "Enforced on Linux only; the parent's footprint sampling is the bound
everywhere". macOS/XNU applies `RLIMIT_DATA` only to the `brk()` data segment, not to `mmap`;
Linux (since 4.7) enforces `RLIMIT_DATA` on private writable mappings. Darling's
`setrlimit(RLIMIT_DATA)` forwards the limit to the Linux host (`prlimit64`), so a sandboxed
generated program whose allocator reserved > 1 GiB of *virtual* data (RSS ~70 MB) got `mmap`
ENOMEM and aborted. The set of seeds that crosses 1 GiB depends on scheduling/allocation order,
which is why the failing ID set rotates.

Fix in the fork (`laputa-systems/darling-xnu` branch `fix/rlimit-data-darwin-v2`
`4c4b4cf2f2cfb93d213bae75c2fdb48ee1867fa1`, pinned by `laputa-systems/darling` branch
`fix/rlimit-data-darwin` `ccab82973e82cec6bc8be832c1458abc4cb14f0b`):
`emulation/src/xnu_syscall/bsd/helper/misc/datalimit.c` keeps the guest's `RLIMIT_DATA` values in
libsystem_kernel (`getrlimit` answers them), sets the host `RLIMIT_DATA` to unlimited on
`setrlimit`, and does not forward the guest limit.

Probe `rlimit_data_probe` (432–449) on the unfixed runtime, both arches (run 52527141336):
`setrlimit_data_1GiB rc=0` then `mmap failed errno=12 (Cannot allocate memory) after
reserved=503316480 chunks=30 vmdata_kib=1062448` (rc 2) — private anonymous mappings stop when
`VmData` reaches the 1 GiB limit. Without the limit (`rlimit_data_free`):
`reserved_bytes=4294967296 chunks=256` (rc 0) on both arches. Natively on macOS 27.3.1 the probe
reserves 4 GiB (rc 0) and `setrlimit(RLIMIT_DATA, 1 GiB)` returns EINVAL while `mmap` is
unaffected — **correction (F4-17)**: the EINVAL is XNU's `vm_map_set_data_limit` refusing a soft
limit below the process's VM map size (466 GiB on arm64: the dyld shared cache and its guard
regions), so the limit stayed unlimited and `mmap` was unaffected; `vm_map_enter` does bound
map growth by `data_limit` once a limit is accepted. xsh-fuzz ignores `setrlimit`'s result.

Note: the fork pins on top of `160e90384c` ("fix(poll): pin the darling-xnu fork with FIFO poll
hangup semantics", built as `darling-runtime-arm64-160e90384c…`, run 52518482390), which landed
on the fork master in parallel.

### 2.3 oxish-client `descriptors::connections_that_fail_or_close_release_their_descriptors`

Probe `lib_descriptors` (run 52519342465): 10/15 attempts fail on 24.04 and 6/15 on 26.04, always
`left: 11 right: 10` at `descriptors.rs:44` — `open_descriptors()` (read_dir(`/dev/fd`).count())
after 8 connect/exec rounds is one higher than before. Darling's mldr gives every guest thread its
own darlingserver RPC socket (`mldr.c` `__mldr_create_rpc_socket`, placed by `socket_bitmap`
counting down from 16383) and a lifetime watch (`16382`), and `/dev/fd` is the host
`/proc/self/fd`. oxish-client's `wire.rs::connect_stream` starts a detached `std::thread::spawn`
per connect; while that thread is still exiting its RPC socket fd is listed (+1). On macOS there
is no per-thread fd, so the count is deterministic 10. Root cause: Darling internal fds are
visible through guest `/dev/fd`. Disposition: **root cause identified; fix is a fork change to hide
Darling's internal descriptors from the guest `/proc/self/fd` listing** (not in this lane's
changes; recorded as next fork unit).

### 2.4 xsh `macos_*_spawn_closes_unlisted_descriptors`

The test holds one non-CLOEXEC socket at `raw` and expects the spawned `/bin/sh` to find
`/dev/fd/raw` absent; the rotating failures exit 7 from that script (`left: Some(7) right: Some(0)`,
`src/modules/unix.rs:2336`). Probes: `lib_unlisted` 15/15 pass isolated on both arches;
`fd_helper_probe` shows the xsh spawn-helper chain (helper marker argv0 → mldr → `/bin/sh`)
child's `/dev/fd` contains `0,1,2` plus Darling's internal descriptors **1000,1001,1002**
(vchroot prefix fds), **16382** (`.darlingserver.alive` lifetime watch) and **16383** (main-thread
RPC socket). The parent's `/dev/fd` also lists `1000–1002, 16382, 16383` (`fd_inherit_probe`).
The test passes when the lowest free fd (`raw`) is below those; in the full `xsh --lib` process
the fd table is denser and `raw` can land on/near an internal number (Darling's per-thread RPC
sockets are allocated in the same process before the test's socket). Root cause: same as §2.3 —
Darling's internal descriptors are visible and can hold low-to-high numbers a test can reach.
Disposition: **root cause identified; fork fix = hide internal fds from `/dev/fd`**.

### 2.5 xsh-root `journal::an_interrupted_replacement_*` SIGSEGV (24.04)

Probe `lib_journal` (run 52519342465): 30 attempts each arch; 24.04 attempt 9 → rc 139 with
stdout `running 3 tests` and no further output (the aggregated rerun showed the same rc 139 with
the 3 journal IDs missing); 26.04 0/30. Reproducer: `f4-flake-probe.yml -f probes=lib_journal
-f repeat=60`. Next probe: gdb backtrace on the crashing binary (the tests use
`renameatx_np(RENAME_SWAP)`/recovery; the compat exfat layer's `renameatx_np` routing is a
suspect).

### 2.6 integration `signal_storm` / `sigterm_after_stream` (1/4 each)

Probe `lib_integration_storm` (run 52519342465): 1/3 attempts fail on each arch;
`seed <N> <scenario> did not exit: no progress for 10.0 s after 10.x s (stall bound 10 s,
cap 60 s, signal: 9)` with `last progress Progress { stdout_bytes: 0, markers: 4,
processes: [pid] }` — the injected signal's scenario (PipelineStatus seed 45, LiveStream seed 48)
stalls in teardown after 4 markers. `lib_integration_term` 3/3 pass both arches. Disposition:
reproduced deterministically per-attempt (seed rotates); next probe: run the stall with the
sampler (as `top_scalar_load` did) and gdb.

### 2.7 scripts.top rotating IDs — load-driven xsh runtime stall (deterministic under load)

Isolated probes on both arches (runs 52516325181, 52520135997): `top_bpm` 3/3, `top_scalar_routes`
5/5, `top_signal_hook` 5/5, `top_regrouped_cancel` 10/10, `stdlib_daemon` 5/5, `stdlib_module` 3/3,
`stdlib_fifo` 2/2 all **pass**. Under load (4 concurrent xsht processes): `top_rotating_load`
(24.04 fails 3/3 attempts, 26.04 2/3) and `top_scalar_load` (24.04 1/2, 26.04 1/2) fail one lane
with `timeout: process timed out` — the test's own `run.capture --timeout=30s` on
`scalar-routes-live-contexts.xsh::test_an_owned_child_is_fed_and_its_signal_is_served_during_scalar_work`.

Sampler (`top_scalar_load` 24.04 attempt 1 lane 2, run 52524969820): the stuck `xsh context.xsh-8`
child's main thread sits in `hrtimer_nanosleep` (xsh `SignalsRoutedToWorker::join()` 1 ms loop),
its evaluator worker thread is `R/running` in an endless fused pipeline, and the test's `sh` child
(pid 4626) + subshell + `wc -c` are all blocked in `anon_pipe_read` on the managed stdin pipe
whose write end is xsh fd 4: the stdin pump (`drive_managed_input`, called from
`service_pending_signal`) does not progress while the evaluator stays in the scalar fast path
under load, so `wc` never sees 4 MiB/EOF, no `USR1` is sent, the hook never fires and the 30 s
timeout fires. This is an upstream xsh runtime pump/checkpoint progress issue under concurrent
load (not a Darling syscall stall: `sh`/`wc` are blocked on read as expected). Disposition:
deterministic repro (`top_scalar_load`, `top_rotating_load`), isolated pass, root cause located;
fix belongs upstream in xsh (or a campaign harness timeout adjustment, which is a policy change
for the captain/owner, not applied here). Same class: `stdlib_daemon` (24.04 timeout 1/1), FIFO
tests (only in the interrupted 52490510034 run), `xshi_parity` catchup/editor (5/5 pass isolated).

## 3. Verification runs

| run | what | result |
|---|---|---|
| 52516313314 | `fd_inherit_probe,rusage_probe,orphan_probe,lib_unlisted,…` (first probe build) | orphan vanish 25/59/91 ms < 2 s GRACE; internal fds `1000–1002,16382,16383`; lib probes hit the pre-fix resolver bug |
| 52516325181 | isolated xsht probes (5fa3d22) | top_bpm 3/3, top_scalar_routes 5/5, top_signal_hook 5/5, stdlib_daemon 5/5, stdlib_module 3/3 pass both arches |
| 52519342465 | lib + fd probes (0a49718) | lib_unlisted 15/15 pass; lib_descriptors 10/15 (24.04) 6/15 (26.04) fail `left: 11 right: 10`; lib_soundness 3/3 fail `memory allocation failed`; lib_journal 1/30 rc 139 (24.04); lib_integration_storm 1/3 each arch; lib_process 2/2 (only python3 + atomic-write stable gaps); parity 5/5; lib_integration_term 3/3; fd_helper_probe child `/dev/fd` = 0,1,2,1000,1001,1002,16382,16383; rusage footprint tracks RSS |
| 52520135997 | top_regrouped_cancel, top_rotating_load, stdlib_sparse (sampled), stdlib_fifo (0a49718) | regrouped 10/10, fifo 2/2 pass; stdlib_sparse TIMEOUT 2m (old compat); top_rotating_load fails 3/3 24.04 / 2/3 26.04 |
| 52521032437 | branch 4cf4e0f seek_walk_probe,stdlib_sparse | superseded (cancelled) |
| 52521106893 | branch 07464ff (errno clobber) | seek walk stops at ENXIO, stdlib fails `kept[1..]` — regression fixed in b308350 |
| 52524020299 | branch b308350 (fixed compat) | seek_walk_probe both arches: two extents; stdlib_sparse rc 0 both arches (8.4 s / 7.3 s) |
| 52524969820 | top_scalar_load with sampler (68351bd) | 24.04 1/2 lane fail, 26.04 1/2 lane fail; sampler shows stuck worker thread + `sh`/`wc` blocked on stdin pipe |
| 52527141336 | rlimit_data_probe, rlimit_data_free (9ee847d) | both arches: with RLIMIT_DATA=1 GiB, mmap fails (ENOMEM) after 480 MiB reserved (VmData 1,062,448 KiB), rc 2; without the limit 4 GiB reserved, rc 0 — confirms Linux heredity vs native macOS 4 GiB |
| fork build + verify | `fork-runtime-build` run 52527373957 (fork `ccab82973e`, baseline `160e90384c`/52518482390) | see §4 |

## 4. Fork verification (xnu `4c4b4cf2` RLIMIT_DATA)

**Superseded by F4-17** (`F4-17-rlimit-data-rework.md`): owner review rejected `4c4b4cf2` (it
raised the host `RLIMIT_DATA` to unlimited, its emulated state did not survive execve, and
`setrlimit(RLIMIT_DATA, 1 GiB)` returned success where the native oracle returns EINVAL). The
runs below remain as the evidence that the xsh-fuzz soundness rotation was caused by the guest
`RLIMIT_DATA=1 GiB` landing on Linux's mmap rule; F4-17 replaces the fix with Darwin's actual
contract and re-verifies the same probes.

Incremental build `fork-runtime-build` run 52527373957, fork `ccab82973e82cec6bc8be832c1458abc4cb14f0b`,
artifact `darling-runtime-arm64-ccab82973e82cec6bc8be832c1458abc4cb14f0b`. `f4-flake-probe.yml`
run **52528718556** (both runners, `fork_runtime_run_id=52527373957`,
`fork_runtime_sha=ccab82973e82cec6bc8be832c1458abc4cb14f0b`) — **pass**:

| probe | unfixed runtime (52519342465 / 52527141336) | fixed fork runtime (52528718556) |
|---|---|---|
| `lib_soundness` ×3 | 3/3 fail both arches (`memory allocation of N bytes failed`, SIGABRT) | **3/3 pass both arches** |
| `rlimit_data_probe` | mmap ENOMEM after 480 MiB reserved, rc 2 | **`reserved_bytes=4294967296 chunks=256`, rc 0**, `getrlimit` still reports the guest's 1 GiB |
| `lib_descriptors` ×15 | 10/15 (24.04), 6/15 (26.04) fail `left: 11 right: 10` | 10/15 (24.04), 7/15 (26.04) fail — separate cause (§2.3) |
| `lib_unlisted` ×15 | 15/15 pass isolated | 15/15 pass isolated |

The fork commits are on branches `laputa-systems/darling-xnu fix/rlimit-data-darwin-v2`
(`4c4b4cf2`) and `laputa-systems/darling fix/rlimit-data-darwin` (`ccab82973e`), based on the
fork master's post-`d2607f7e` poll-hangup pin `160e90384c`; merging them into the fork master and
a full clean rebuild + pin promotion stay with the coordinator/owner.

## 5. Remaining unknowns / next probes

- §2.3/§2.4 fork fix: **in progress in lane F4-16** (`F4-16-descriptor-isolation.md`) — split the
  descriptor namespace at OPEN_MAX (program `0..10239`, Darling internal `10240..16383`), translate
  and refuse internal numbers on every fd-taking/creating syscall entry, hide them from `/dev/fd`
  and `/proc/<pid>/fd` listings and lookups; then `lib_descriptors` and `lib_unlisted` repeat ≥30.
- §2.5 journal SIGSEGV: gdb backtrace on the 24.04 crash (`lib_journal` repeat 60 with spin/gdb
  watcher); suspect compat exfat `renameatx_np` routing.
- §2.6 signal_storm stall: sampler + gdb on the stalled scenario.
- §2.7 xsh pump starvation: upstream xsh issue (checkpoint/pump progress while a fused scalar
  pipeline runs under load); harness timeout change needs captain/owner approval.

## Status

Delivered (lane F4-14):
- PR #42 (merged `37e8e7e`): compat SEEK_HOLE fix + `seek_walk_probe` — deterministic pass for
  `test_copy_file_sparse_always_turns_zero_blocks_into_holes` both arches.
- PRs #38, #40, #41, #43, #44 (merged): probe tooling `f4-flake-probe.yml` + `flake_probe.xsh` +
  guest probes.
- Fork branches ready for the fork master: `darling-xnu fix/rlimit-data-darwin-v2` (`4c4b4cf2`),
  `darling fix/rlimit-data-darwin` (`ccab82973e`); incremental build 52527373957.
- Verified fixed: stdlib sparse-copy (§2.1); xsh-fuzz soundness rotation (§2.2 fork fix, verified
  in §4 on run 52528718556).
- Deterministic repro + root cause identified (fix pending in next fork unit): oxish descriptors
  (§2.3), xsh unlisted spawn descriptors (§2.4), journal SIGSEGV (§2.5), signal_storm (§2.6),
  scripts.top scalar-routes load stall (§2.7, upstream xsh).

## 6. Corrections and follow-ups after lane close (2026-12-29)

- §2.7 xsh load stall: the upstream root cause was located by the XSH-740 lane from our
  flake-probe artifacts (runs 52524969820/52524979591) — it is **not** stdin-pump starvation. The
  script completed, the child was reaped, the hook ran exit 7 and fd 4 closed; the stuck main
  thread is in `do_sigtimedwait` (`libc::sigwait`) inside XSH's Darwin-only
  `SignalsRoutedToWorker::relay_pending_signals` (`src/runtime/process.rs`): the joining thread
  blocks every signal and relays process-directed pending ones via `sigpending()` → `sigwait()`;
  under load the worker can take the pending signal between the two calls, so `sigwait` blocks
  forever, `join` never returns and the process never exits until `run.capture --timeout=30s`.
  The blocked `sh`/`wc` on the stdin pipe are the normal waiting state. The same class covers
  `signal-hook-publication`, `unix_daemon` startup signals, FIFO signal waits and
  `process-regrouped-cancel`. Fix lane on `laputa-systems/xsh` branch `fix/stdin-pump-starvation`
  (XSH-740 PR #1812); re-verified through the diagnostic `xsh_src_ref` input of `f4-flake-probe.yml`.
- Third load-mode observation (XSH-740 lane, `top_rotating_load` 24.04 lane 0 item 8): the
  parent was waiting in direct `posix_spawn`'s 8-byte handshake pipe that the spawned `sh`
  inherited — a Darling-side lead to check (posix_spawn handshake descriptor inheritance) if it
  recurs after the XSH fix.
- The `RLIMIT_DATA` fix from §2.2 (`darling-xnu 4c4b4cf2`) is superseded by the F4-17 rework
  (xnu `039e0176`: guest values kept in libsystem_kernel with XNU map-size/EINVAL checks, execve
  inheritance through `__mldr_rlimit_data`, host limit only read as ceiling) — see
  `campaign/preflight/F4-17-rlimit-data-rework.md`.

## 7. XSH-740 fix verified on the Darling runners (2026-12-29 ~19:45Z)

XSH-740 (the Darwin-only `sigwait` race in `SignalsRoutedToWorker::relay_pending_signals`) was
fixed upstream in `laputa-systems/xsh` PR #1815 (`fix/stdin-pump-starvation`). The decisive check
ran through the diagnostic `xsh_src_ref` input of `f4-flake-probe.yml` (`load_sample=true`, probes
`top_scalar_load` and `top_rotating_load`, `repeat=3`, both runner arches, pinned Darling default
runtime `runtime-dev-d2607f7e`):

| run | xsh ref | outcome |
|---|---|---|
| 52571346080 | `797e1c6ba` (first fix tip) | 44/48 lanes pass; 1/12 lanes fail per probe×runner (`scalar-routes` timeout), once a 10-min `binding-publication-matrix` timeout |
| 52592251951 | `edb2fe3e1` (`probe_pending_signals_shared`, kernel-observing probe) | **48/48 lanes pass** — 0/12 failing lanes in all four probe×runner combinations |
| baseline (earlier) | pinned `cbfcff17` | `top_scalar_load` 1/2 attempts failed; `top_rotating_load` 3/3 (24.04) / 2/3 (26.04) |

The first fix's probe called `sigpending()` from a spawned thread; Darling's thread-private
`sigpending` emulation (`darling-xnu a363d6c6`, ledger 0009) masks shared pending signals out of
every thread but the process main thread, so the probe answered "thread-private" and the blocking
`sigwait` relay stayed in use. `edb2fe3e1` observes the kernel instead (block handled SIGURG in
the caller, spawned thread unblocks it: Linux delivers to the unblocking thread) and skips the
relay on shared-pending kernels. This closes the `scripts.top` / `scripts.stdlib` load-stall
class on the Darling runners with the pinned corpus still unchanged (the frozen matrix runs on
`cbfcff17` and keeps rotating until XSH pins the fix).

## 8. Pending delivery and live handles (2026-12-31)

With runtime `af248d07` and frozen XSH `df05e890c`, the two full matrices
in [52894104119](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/52894104119)
both failed the pending-signal assertion. The 26.04 integration shard
also failed live-handle cancellation. A replay of that shard passed.
The two failures require separate reproducers.

[52906271859](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/52906271859)
ran the following selectors at `650e0b4` with one test per invocation.
Count test outcomes in each attempt's stdout, since the probe workflow
can complete successfully after recording a failing test.

```sh
gh workflow run f4-flake-probe.yml --ref main \
  -f probes=lib_pending_signal,lib_live_handles -f repeat=10
```

| Exact selector | Ubuntu 24.04 ARM | Ubuntu 26.04 ARM |
| --- | --- | --- |
| lib_pending_signal | 8 passed, 2 failed | 6 passed, 4 failed |
| lib_live_handles | 10 passed | 10 passed |

All six failures stopped at `src/runtime/process.rs:7254` with
“XNU pending signals belong to one thread”. The failure precedes
installation of the test's own counting handler. XSH's initialization
probe observes which thread runs the handler when a worker unblocks
SIGURG. In Darling XNU `c03b1cb`, `sys_kill` sends a process-directed
Linux signal. Filtering the set returned by `sigpending` on non-main
threads does not control which thread receives that signal. Keep the
XSH-740 load checks above when changing delivery. Both failure IDs
remain open, including the cancellation failure that did not recur
in isolation.

[Run 52908587320](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/52908587320)
at `d56a03f` ran `-f probes=pending_probe -f repeat=5` through the same
workflow. The sender blocks SIGURG before creating a worker and verifies
that it is pending before allowing the worker to unblock it. Only after
joining the worker does the sender unblock SIGURG. With `pthread_kill`
targeting the sender the handler always waited. With `kill(getpid(), ...)`
it always ran while the sender was still blocked. All five attempts on
each ARM runner returned 7 without a timeout. This reproduces the delivery
gap independently of libtest scheduling. Public XNU selects a target in
[get_signalthread](https://github.com/apple-oss-distributions/xnu/blob/f6217f891ac0bb64f3d375211650a4c1ff8ca1ea/bsd/kern/kern_sig.c#L1818-L1861).
Preserve the thread-directed control and check the actual receiving thread
when qualifying a fix. A successful workflow alone is insufficient.

**Outcome (F4-35, 2026-12-31).** Root cause and fix are recorded in
`campaign/preflight/F4-35-signal-delivery.md`: Darling's `sys_kill` left a
process-directed signal in Linux's shared pending set, so the first thread to
unblock took it, while XNU's
[get_signalthread](https://github.com/apple-oss-distributions/xnu/blob/f6217f891ac0bb64f3d375211650a4c1ff8ca1ea/bsd/kern/kern_sig.c#L1818-L1861)
attaches it to one thread at send time (first unblocked or sigwaiting thread,
else the first active thread). The fix (fork `laputa-systems/darling-xnu`
`fix/f4-35-thread-pending-delivery` `21e8c25c`, pinned in `laputa-systems/darling`
`e3a7beec`) scans `/proc/<pid>/task/*/status` and sends `tgkill` to that chosen
thread for `kill(pid > 0, ...)`; process-wide signals and the signals
darlingserver routes by siginfo code keep Linux's process kill. Verified in
container `f435` on the incremental artifact (run 53038392981): `pending_probe`
3/3 rc 0 (`kill delivered while main blocked=0`), `lib_pending_signal` 10/10
passed, full `crate.xsh` lib binary 3776 passed / 2 known failures
(`an_atomic_write…`, `child_close…`) / 17 ignored with
`pending_signal_relay_skips_shared_signals_and_re_raises_thread_private_ones`
passing, `lib_live_handles` and `lib_integration_term` passing,
`lib_integration_storm` 3/3 passing, and `fd_isolation` 90 PASS / 0 FAIL,
`spawn_cloexec_chdir` `failures=0`. Both F4-14 §8 failure IDs
(`lib_pending_signal` and the cancellation ID) need a fresh frozen-matrix
confirmation in the F4-35 re-gate before they are closed.
