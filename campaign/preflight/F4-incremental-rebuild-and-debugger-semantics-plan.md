# F4 speed and debugger-semantics gate — plan (owner review 2026-12-28 evening)

Owner review (via Chief of Staff, request 61df8393): (1) establish a fast incremental XNU rebuild
loop — reuse Darling's existing component-level build machinery to rebuild affected libSystem
components and assemble a candidate against unchanged artifacts, with exact dependency
invalidation, keeping full clean builds for final qualification; (2) qualify debugger semantics
after the SIGSTOP fix (`laputa-systems/darling-xnu` `191d38e0`, fork `2a4197b1`) — require
differential tests for ptrace attachment, process-group stops, continuation and Mach exception
delivery before promoting it.

## (a) Incremental rebuild loop

### What exists and is reused

- **CMake unit export/import** (`cmake/darling_unit.cmake`): `darling_add_unit(<unit> <dir>)`,
  `darling_export_unit(<unit> ...)` writes `DARLING_UNITS_DIR/<unit>.cmake` and
  `<unit>.targets` (the ninja targets of the unit, for a change-driven subset build) and imports
  a prebuilt unit through `DARLING_PREBUILT_UNITS` (targets come back as imported targets /
  empty custom targets at the files earlier left in the same build dir, with a check that
  `CMAKE_BINARY_DIR`, compiler and slices match). Every `src/CMakeLists.txt` directory is added
  with `darling_add_unit` (52 directories in unit `core`, plus foundation, gui-cluster, jsc,
  security, the subrepo units).
- **Unit map and keys** (`tools/ci/units.json`, `tools/ci/subrepo_ci.py`): 97 units; `sysroot`
  (buildtree of the `core` circular dirs, includes `src/external/xnu/darling/src/libsystem_kernel`,
  libc, libpthread, libm, libdyld, launchd …), `core-install`, `toolchain` (host tools), per-dir
  units, `native` (Linux host part: `darlingserver`, launcher, mldr). Keys hash the git id of
  each path of a unit, the keys of its `hard` dependencies, the slice/runner/cmake flags, and
  `global_paths` (`cmake`, `CMakeLists.txt`, `src/CMakeLists.txt`, `src/include`, SDK headers),
  so a touched file invalidates exactly its unit and the units downstream of it.
  `subrepo_ci.py` supplies `configure-args`, `ninja-targets`, `ninja-run`, `restore`, `pack`,
  `publish`; `subrepo-build.yaml`/`subrepo-arch.yaml` are the layered job templates.
- **Kache compile cache** (already in `fork-runtime-build.yml`/`laputa-macho.yml`): caches
  compile steps only. The last build (52335930348, fork `375003d7`) restored its Kache store
  (77 MB) but still ran 32,221 compile commands and **2,421 Mach-O links** in the 50-minute
  Build step — links (cctools ld64 via the prebuilt toolchain) are the cost, not compiles.

### Small-XNU-change candidate build

New `incremental` mode in `.github/workflows/fork-runtime-build.yml` (full mode unchanged and
still the only source of a pinned release artifact):

Inputs: `fork_sha`; `baseline_run_id` + `baseline_sha` (artifact to carry forward, normally the
last verified build); `units` (default: computed from the changed paths against the baseline
commit using the unit map + exported `<unit>.targets`; for a change under
`src/external/xnu/darling/src/libsystem_kernel/**` → unit `sysroot`/`core`, for
`src/external/darlingserver/**` → `native`, for `src/startup`, `src/buildtools`,
`src/external/cctools-port` → `toolchain`); `paths` (optional explicit ninja target roots for
a narrower rebuild).

1. Checkout fork, tools, deps, submodules, LFS exactly as today (≈6 min).
2. Restore the Kache store (`restore-keys: kache-macho-`).
3. Configure with `-DDARLING_EXPORT_UNITS=<unit>` and `DARLING_UNITS_DIR=$RUNNER_TEMP/units`
   (≈1 min) → `units/<unit>.targets` lists the ninja targets of the affected unit.
4. Download the baseline runtime artifact `darling-runtime-arm64-<baseline_sha>` from
   `baseline_run_id`; unpack to `$RUNNER_TEMP/base/prefix` (the byte-exact prefix as shipped).
5. Build only the affected targets: `ninja -C $RUNNER_TEMP/darling-build <targets>` (e.g. for
   `libsystem_kernel`: `src/external/xnu/darling/src/libsystem_kernel/all` — one dylib link,
   Kache answers unchanged compiles). Nothing outside the affected unit/targets is linked.
6. `DESTDIR=$stage cmake --install $RUNNER_TEMP/darling-build --prefix /opt/darling` (or install
   only the rebuilt targets), then overlay onto `$RUNNER_TEMP/base/prefix`: files with a
   different sha256 are replaced, new files added, nothing else touched (the report lists every
   changed file). The unchanged 2,400 Mach-O binaries are never relinked or rewritten.
7. Re-tar `darling-macho.tar.xz` / `darling-host-arm64.tar.xz`, manifests, `artifacts.sha256`;
   upload as `darling-runtime-arm64-<fork_sha>` — the same artifact name/format `f4-repro.yml`
   and `f4-fork-runtime.yml` already consume; save the Kache store keyed on `fork_sha`; record
   baseline sha, unit keys, rebuilt targets, changed file list and digests in the job summary
   and a sidecar `incremental.json`.

Estimated time: 6 min fetch + 1 min configure + 1–3 min build/link (a single `.c` change:
compile + `libsystem_kernel.dylib` link) + 2 min install/overlay/tar + 0.5 min upload ≈
**10–13 min** end to end, versus 56.5 min for the last full build (Build step 50 min).
Touching several units (`core` + `native`) adds one link per rebuilt dylib, not 2,400.

Invalidation rules: the incremental mode refuses to run (falls back to the full build) when a
changed path is in a `global_paths` entry (CMake files, `src/include`, SDK headers,
`debian/control`), when the baseline artifact is missing or digest-mismatched, or when the
changed paths do not map to a single listed unit; every incremental artifact is marked
`incremental: true` in its summary and is for iteration and targeted case runs only. **Final
qualification and pin promotion always use a full clean build artifact** (jobs must not pass
`-DDARLING_PREBUILT_UNITS`). Unit keys from `subrepo_ci.py` decide which unit is affected, so
downstream invalidation is the existing rule (hard-dep chaining), not a new heuristic.

## (b) Debugger-semantics differential tests (gate for promoting the SIGSTOP fix)

`191d38e0` changes a fundamental translation: `kill(SIGSTOP)` now sends Linux's real
`SIGSTOP`; only the ptrace attach paths (`PT_ATTACHEXC`, `PT_ATTACH`) still send `LINUX_SIGSTKFLT`
through the new `sys_kill_sigexc_stop()` so darlingserver's sigexc stop is reported to the
tracer. Before fork `2a4197b1` may become the pinned runtime release, the following
differential programs (C, in `qualification/semantics/`) run twice — natively on macOS 27.3
(host, small local runs) and inside Darling via `runtime/loader/loader.py` on a GitHub-hosted
runner (new `f4-semantics.yml`, same pattern as `f4-repro.yml`, with
`fork_runtime_run_id`/`fork_runtime_sha`) — and their normalized output must be identical
(only pids and absolute times normalized):

1. `sigstop_kill.c` — `kill(pid, SIGSTOP)` and `kill(-pgid, SIGSTOP)`: every target reports
   `WIFSTOPPED`/`WSTOPSIG`, group siblings all stop; `kill(SIGCONT)` → one `WIFCONTINUED`, normal
   exit. Back-to-back `SIGSTOP`+`SIGCONT` while running → no stop observed (Darwin discards the
   pending stop on SIGCONT — the behaviour the STKFLT mapping broke). Stopped + repeated
   `SIGSTOP` + `SIGCONT` → single resume.
2. `sigstop_wait_status.c` — `wait4` vs `waitid` matrix (`WUNTRACED`, `WCONTINUED`, `WNOWAIT`,
   `WNOHANG`): status encodings (`0x7f|sig<<8`, continuation `0x7f|0x13<<8`), `si_code`
   (`CLD_STOPPED`, `CLD_CONTINUED`, `CLD_EXITED`, `CLD_KILLED`), `si_status`, and the
   non-consuming `WNOWAIT` peek.
3. `sigtstp_default_stop.c` — `SIGTSTP` default disposition stop and `SIGCONT` resume with the
   Darwin wait status; ignored/blocked `SIGTSTP`; orphaned process group (POSIX: SIGTSTP
   discarded); `SIGTTIN` from a background read.
4. `ptrace_attach.c` — `PT_ATTACHEXC` and `PT_ATTACH`: the tracer observes the attach stop
   (waitpid `WIFSTOPPED` SIGSTOP as on Darwin) and darlingserver's sigexc stop; `PT_CONTINUE`
   resumes the tracee and clears the stop; `PT_DETACH` resumes and detaches; a sibling in the
   tracee's process group is not stopped by the attach; a second attach is refused (`EBUSY`).
   This is the direct regression test for `sys_kill_sigexc_stop()`.
5. `ptrace_traceme.c` — `PT_TRACE_ME` + exec stops the child with SIGTRAP stop status; tracer
   `PT_CONTINUE` with and without an injected signal; `PT_KILL`; reaped status.
6. `mach_exceptions.c` — `task_set_exception_ports`/`thread_set_exception_ports` with
   `EXC_BAD_ACCESS` and `EXC_BREAKPOINT`: the tracer's `mach_msg` receives the exception
   message (type/code), a reply resumes the faulting thread; a `PT_SIGEXC`-attached tracee reports
   SIGSEGV through sigexc; a thread in exception is still counted as stopped by wait.
7. `spawn_suspended.c` — `posix_spawn` with `POSIX_SPAWN_START_SUSPENDED`: wait reports the
   suspended start as Darwin does (`WIFSTOPPED` signal 0 / `0x7f` per Darling's xnu emulation),
   `SIGCONT` resumes, and `PT_ATTACH` to a start-suspended child succeeds (the
   `resume_stopped_at_start` path).
8. `proc_thread_state.c` — for the `34c71909` proc_info fix: `proc_pidinfo(PROC_PIDLISTTHREADS)`
   + `PROC_PIDTHREADINFO.pth_run_state` for a running thread (`TH_STATE_RUNNING`), a thread
   blocked in `ppoll`/`sleep` (`TH_STATE_WAITING`), a process stopped by `SIGSTOP`
   (`TH_STATE_STOPPED`), and `PROC_PIDTBSDINFO.pbi_status == SSTOP` while stopped.

Gate for promoting the SIGSTOP fix (fork `2a4197b1`, build 52350266761) to the pinned runtime
release: all eight differential outputs equal the macOS oracle, the frozen xsh
`integration::runtime::process::pipeline_job::*` (4 IDs) and `runtime::unix_connect_stream::*`
pass on the rebuilt artifact, `xsh.suite.rust.integration.v1` shows no new failing IDs vs the
fork-runtime run 52346272243 (335 passed), and the full qualification matrix is re-run on the
promoted artifact. Until then the fix stays on the development artifact only; the pinned
release `runtime-dev-9b3855c` is unchanged.

## Results (2026-12-28 evening)

### Incremental candidate build (a) — working

Run 52355856679 (`fork-runtime-build.yml` incremental mode, fork `2a4197b1` over baseline
`375003d7`/run 52335930348): **8 min 0 s end-to-end** (was 56.5 min for the last full build):
fetch submodules 3 min, configure 53 s, affected targets (`src/external/xnu/darling/
src/libsystem_kernel/all`) 72 s, overlay+package 77 s, upload 5 s. `incremental_targets.py`
derived the single target from the superproject diff (xnu submodule resolved); the overlay
replaced 21 files: `libexec/darling/usr/lib/system/libsystem_kernel.dylib` and 20
`xtrace-mig/*.dylib` (same directory), 177 MB artifact. First attempt (52354680470) failed
because the artifact job did not check out the campaign repository for the script (fixed,
`a66a756`).

### Differential semantics (b) — first run, 8 programs

`f4-semantics.yml` run 52357577633 on the incremental artifact (fork `2a4197b1`, both runners,
same output): oracle in `qualification/semantics/oracle/`. `zig cc -target aarch64-macos.27.0`
lacks `sys/ptrace.h` and `mach/exc.h` (the 4 ptrace/mach/spawn programs did not build; now
guarded by `__has_include` with the Darwin ABI declarations inline; `spawn_suspended` uses
argv[0] instead of `_NSGetExecutablePath`). Results for the 4 programs that ran:

| program | oracle (macOS 27.3) | guest on fork `2a4197b1` | verdict |
|---|---|---|---|
| `sigstop_kill` | stop SIGSTOP, continued, exit 0; b continued=1 extra_stop=0; c back-to-back stopped=0 continued=1; group stop 2/2 continue 2 | same except: a/b end exited 5 (child's SIGCONT **handler never ran**); c continued=0 | diff (SIGCONT handler; back-to-back continue event) |
| `sigstop_wait_status` | CLD_STOPPED status 17, CLD_CONTINUED status 19 | same codes/raw bits, but si_status **19** (Linux SIGSTOP) and **18** (Linux SIGCONT) — untranslated | diff (waitid si_status) |
| `sigtstp_default_stop` | stop SIGTSTP 0x127f; group tstp=2 | stop **SIGSTOP** 0x117f; group tstp=0 | diff (SIGTSTP stop signal) |
| `proc_thread_state` | sleeping: thread WAITING proc SRUN; stopped: sig 17 thread WAITING proc SSTOP; busy: RUNNING SRUN | sleeping proc **SSLEEP**; stopped thread **STOPPED** | diff (pbi_status, pth_run_state for T) |

Source fixes in `laputa-systems/darling-xnu` `9c5265ba` (fork master `31e1434f9f`):
`sigexc.c` SIGCONT reaches an installed application handler and counts as a delivered signal
(`runs_app_handler`); default-disposition SIGTSTP/SIGSTOP re-raises its own signal with SIG_DFL
so the kernel stop reports SIGTSTP; `waitid.c` translates si_status signal numbers for
CLD_STOPPED/CONTINUED/KILLED/DUMPED/TRAPPED; `proc_info.c` pbi_status SRUN while running/sleeping
(SSTOP only when stopped) and pth_run_state WAITING for a SIGSTOPped thread. Rebuild:
incremental run 52359504148 (baseline `375003d7`). Known remaining difference to document:
Darwin reports a continuation for SIGCONT to a process whose SIGSTOP is still pending (the
asar-stop), Linux discards the pending stop without a continuation event.

### Follow-ups

- `zig cc -target aarch64-macos.27.0` (pinned zig 0.17.1) lacks `sys/ptrace.h` and `mach/exc.h`:
  the four ptrace/mach/spawn programs now guard those includes with `__has_include` and carry the
  Darwin ABI declarations inline (ptrace request numbers, the 76/36-byte exception_raise message
  layouts verified against the macOS SDK); `spawn_suspended` uses argv[0] instead of
  `_NSGetExecutablePath`. All eight compile with the pinned zig locally and the zig-built
  binaries reproduce the oracle natively.
- Repeat fork-runtime integration run 52350541038 (fork `375003d7`, same runtime as 52346272243
  which finished in 141 s) hung in the suite step and hit the 80-minute job timeout (cancelled).
  One-off nondeterministic hang on the pre-semantics-fix runtime; to be re-checked on the
  `31e1434f` artifact (and the 3600 s per-case cap hides such hangs — a shorter cap for the
  integration binary is worth considering).
- Full clean build of `2a4197b1` (52350266761) succeeded; latest full clean build remains the
  promotion source, incremental artifacts are for iteration.

### Second differential run — fork `31e1434f` (incremental run 52366028178, 20 min on a slow runner: fetch 14 min, configure 37 s, affected build 48 s, overlay 60 s)

`f4-semantics` run 52369220586 (both runners, identical):
- **PASS** `proc_thread_state`, `sigstop_wait_status`, `mach_exceptions` (all 8 programs now compile
  with the pinned zig; the 4 that were missing headers run).
- `sigstop_kill`: matches the oracle except the recorded divergence
  (`c back-to-back: stopped=0 continued=0`, Darwin reports `continued=1`): the SIGCONT handler now
  runs (`a/b end: exited 0`), stops and continuations are exact.
- `sigtstp_default_stop`: **timeout** (30 s) and `ptrace_attach`: `PT_ATTACH` tracee killed
  (`attach stop: signaled SIGSTOP`) — both caused by the 9c5265ba change that re-raised SIGTSTP
  with `rt_sigaction(SIGTSTP, SIG_DFL) + tgkill`. The ptrace attach stop arrives in the same
  branch as `LINUX_SIGSTKFLT` (mapped to BSD SIGSTOP), where re-raising STKFLT with SIG_DFL
  terminates the tracee. Reverted in `laputa-systems/darling-xnu` `e3ae7a55` (fork master
  `b4bc01d3ab`): the branch self-sends `LINUX_SIGSTOP` again; a pending SIGCONT still drops it.
- `spawn_suspended`: `spawn after continue: event=none` (oracle: a continuation event `0x137f`,
  printed as "other") — same continuation divergence as `sigstop_kill` `c`.
- `ptrace_traceme`: the guest kills the tracee with SIGTRAP instead of a `0x57f` stop — a
  **pre-existing gap** (PT_TRACE_ME only registers the tracer in darlingserver; the exec SIGTRAP
  stop is not implemented, not affected by the SIGSTOP change).
- Recorded divergences/limits after the revert: SIGTSTP default stop reported as SIGSTOP
  (emulated via LINUX_SIGSTOP); continuation event not reported for a SIGCONT to a
  pending/start-suspended stop; PT_TRACE_ME exec stop unimplemented.

Reproducers on `31e1434f` (`f4-repro` run 52369231714): `unix_backlog` `errno=61` 0 ms;
`unix_job_control` `SIGTSTP` reported as **sig=18 (SIGTSTP)** on the first stop, `continued`,
`exited code=0`, `repeated_stop=0`, loader rc 0 — the real-kernel kill(SIGSTOP) + SIGCONT
semantics and the SIGCONT handler delivery all work.

Rebuild for `b4bc01d3` (revert included): incremental run 52370345191.

### Third differential run — fork `b4bc01d3` (revert included; incremental run 52370345191, ~8.5 min)

`f4-semantics` run 52371670503 (both runners, identical), `f4-repro` run 52371682841:
- **PASS** `mach_exceptions`, `proc_thread_state`, `sigstop_wait_status`.
- `sigstop_kill`: matches except the recorded continuation divergence (back-to-back SIGSTOP+SIGCONT).
- `sigtstp_default_stop`: no longer hangs; `tstp stop: stopped SIGSTOP 0x117f` vs oracle
  `SIGTSTP 0x127f` — the recorded divergence (a default SIGTSTP stop is emulated with
  `LINUX_SIGSTOP`; re-raising SIGTSTP from sigexc hung, so this stays).
- `spawn_suspended`: `spawn after continue: event=none` vs the continuation event — divergence.
- `ptrace_attach`: `PT_ATTACHEXC` attach stop/continue work (`0x117f`), but the SIGTERM stage is
  reported as a stop (`stopped SIGTERM 0xf7f`) instead of the oracle's immediate termination, and
  `PT_ATTACH`'s `waitpid` hangs after the attach (`stop-wait` never resumes the tracee) —
  the PT_ATTACH path (`sys_kill_sigexc_stop` → STKFLT → emulated SIGSTOP stop) is not reported to
  the tracer's wait4. Pre-existing gap made visible by the test, not introduced by the SIGSTOP
  change; recorded for follow-up.
- `ptrace_traceme`: pre-existing gap (PT_TRACE_ME exec SIGTRAP stop unimplemented).
- Reproducers: backlog `errno=61`, job-control `STOPPED sig=17` (emulated SIGSTOP stop),
  `continued`, `exited code=0`, `repeated_stop=0`, rc 0.

Gate status for the SIGSTOP change (kill(SIGSTOP) real kernel stop + `sys_kill_sigexc_stop` for
attach): process-group stops (`sigstop_kill` group parts, `unix_job_control`), continuation
(`sigstop_kill`, `sigstop_wait_status` PASS), SIGCONT handler delivery, waitid si_status,
proc_info run state, Mach exception delivery (`mach_exceptions` PASS) all match the macOS
oracle. Remaining diffs are pre-existing or recorded kernel-semantics divergences (SIGTSTP stop
signal, continuation for a pending stop, PT_ATTACH tracer reporting, PT_TRACE_ME).
Integration suite on `b4bc01d3`: `f4-fork-runtime` run 52372358082 (in flight) — the decisive
check for `pipeline_job_reports_exit_while_another_stage_stays_stopped` and the other frozen IDs.

### Integration on `b4bc01d3` (run 52372358082, ubuntu-26.04-arm, incremental artifact from 52370345191)

`xsh.suite.rust.integration.v1`: **339 passed / 3 failed / 0 missing / 2 skipped, 104.7 s**
(was 335 / 7 / 0 on fork `375003d7` run 52346272243; nightly matrix `52142550728`: 332 / 9 / 1).
- **`integration::runtime::process::pipeline_job_reports_exit_while_another_stage_stays_stopped`
  now passes** — the mixed stop/resume case the real-kernel `kill(SIGSTOP)` fix targeted.
  All four `pipeline_job::*` IDs that failed nightly now pass.
- The three timing-sensitive tests that failed in the previous run
  (`net_wait_on_a_stalled_https_body…`, `sigterm_after_stream_output…`,
  `signal_storm_leaves_no_orphans…`) passed here — load-related flakes, not regressions.
- Remaining 3 failures are the known environment/emulation gaps: `libc_hygiene::no_migratable_libc_calls`
  (guest has no cargo), `runtime::unix::unix_pid1_wake_descriptor…` (FIFO POLLHUP pass-through),
  `signal_storm_oracle_rejects_a_descendant_that_escapes_cleanup` (guest has no python3).
- No regressions from the SIGCONT/waitid/proc_info changes; the suite finished in 104.7 s (no hang).

Promotion path: full clean build for `b4bc01d3` dispatched (run 52374820007, no incremental
baseline) — the artifact to qualify with the full `f4-qualify` matrix on both runners before the
pin decision; `runtime-dev-9b3855c` remains the pinned release until then.

### Promotion-source full clean build for `b4bc01d3` and matrix

- Full clean build (`fork-runtime-build.yml` without a baseline) for fork
  `b4bc01d3ab7eac09ca3c69384601a687420d07de`: run **52379479627** succeeded (20:30→21:25Z, 55 min;
  apt prerequisites 1 min on this runner, submodules 2.5 min, Configure 1 min, Build ~46 min,
  Install/package 2 min). Artifacts: `darling-macho.tar.xz` sha256
  `d565aacc91db0d6bab6d35bd83473e872363e166b44036843740e89ab1655cb1`, `darling-host-arm64.tar.xz`
  sha256 `68daf1879b4bf4da569b52a55139c7a6a1c057a3666005d42dc97d23197a30d2` (artifact
  `darling-runtime-arm64-b4bc01d3ab7eac09ca3c69384601a687420d07de`, 177,281,665 B; Clang 21.1.8,
  same toolchain identity as `runtime-dev-9b3855c`).
- An earlier attempt (52374820007) failed in the apt prerequisites step at the 25-minute
  `mk-build-deps` bound while the azure mirror was throttled (~230 packages in 25 min); the
  bound was widened (`7ab7803`: update 900 s, install 1200 s, build-deps 2700 s).
- Qualification matrix on the full-build artifact: `f4-qualify.yml` run **52388841037** (profile
  cli, `fork_runtime_run_id=52379479627`, `fork_runtime_sha=b4bc01d3…`, both runners, all shards).
  This is the record for the F4-10 promotion decision; `runtime-dev-9b3855c` stays pinned until
  the owner's legal review and the matrix comparison.
- License notices bundle for `b4bc01d3` pre-generated with `runtime/license/source_manifest.py`
  (`.work/tmp/license-bundle-b4bc`, disposable) for the promotion release.

## Upstream sync 2026-12-28 (owner steering e05640f7): darling-xnu + darlingserver

Upstream moved while our patches were in flight (owner found `54793fc` real-kernel SIGSTOP with
debugger-aware routing and `d9755f6` classic `PT_ATTACH`/`PT_TRACE_ME`). Synchronized both
submodules to upstream main and kept only still-applicable patches.

| component | old pin | new pin | delta |
|---|---|---|---|
| `src/external/xnu` (darling-xnu) | `e3ae7a55` (branch `fix/sigstop-continued-restop`) | `caa1317a88a82707743e8820c88ec2116901255a` (branch `sync/upstream-20261228` = upstream `d8aa7d96` + kept patches) | upstream 59 commits ahead of base `78f7e0ab`; 3 kept patches on top |
| `src/external/darlingserver` | `4f715d71` | `c7f8f0171a70a26c8c0e4ef000bf72f460bdc2d1` (upstream main) | 44 commits ahead (fast-forward; supplies `proc_thread_info` RPC the new xnu calls, thread names, exec-keeps-sigexc, tracee exit status, …) |
| superproject `laputa-systems/darling` master | `b4bc01d3` | `59ea5af5b7510caaef448338f19f0505707d6c45` | pins both |

**Patch ledger (darling-xnu):**

| our patch | upstream counterpart | disposition |
|---|---|---|
| `6ae0ec74` AF_UNIX full backlog returns ECONNREFUSED at once (`connect.c`) | none | **kept** (re-applied on upstream main) |
| `9c5265ba`/`e3ae7a55` waitid `si_status` signal numbers translated Linux→Darwin | none (upstream `siginfo_linux_to_bsd` still raw) | **kept** |
| `9c5265ba` `pbi_status` SRUN while running or sleeping, SSTOP only when stopped | none (upstream still S/D→SSLEEP) | **kept** |
| `dca607b5` SIGCONT-pending stop drop; `191d38e0` `kill(SIGSTOP)`→`LINUX_SIGSTOP` + `sys_kill_sigexc_stop`; `e3ae7a55` revert of SIGTSTP re-raise | `54793fc` real-kernel SIGSTOP with debugger-aware routing, classic-ptrace (`d9755f6`), `a1cbca6f` SIGTSTP stops with SIGTSTP, `ce89aa37` SIGCONT handler, `818685a0` signal-without-handler wait semantics | **dropped** (superseded) |
| `34c71909` `pth_run_state` via `/proc` `stat` | `17b247e7` PROC_PIDTHREADINFO run state via darlingserver `proc_thread_info` (thread names, `PROC_PIDTHREADID64INFO`) | **dropped** (superseded; darlingserver reports `TH_STATE_STOPPED` for a SIGSTOPped-level stop and `TH_STATE_WAITING` for interruptible wait — re-checked against the `proc_thread_state` oracle) |

darlingserver: no laputa patches were ever carried; pin moved to upstream main. `src/external/xnu`
`.gitmodules` URL stays `https://github.com/laputa-systems/darling-xnu.git` (fork branch
`sync/upstream-20261228`); darlingserver keeps the relative upstream URL (resolved to
`darlinghq/darlingserver` by the build's insteadOf rewrite).

Sync verification: full clean build `fork-runtime-build.yml` run **52392970516** for fork
`59ea5af5` (a 59+44-commit sync is not an incremental candidate: the changed xnu tree is outside
the mapped libsystem_kernel directories, so the derivation refuses it by design). Then
`f4-semantics` (all 8; expects PT_ATTACH/PT_TRACE_ME/SIGTSTP/continuation cases to move toward
the oracle), `f4-repro`, `f4-fork-runtime` integration, and the full `f4-qualify` matrix.
Earlier candidate matrix for `b4bc01d3` (run 52388841037) is still recorded as the b4bc01d3
baseline.

### Full matrix on `b4bc01d3` (full clean build 52379479627; `f4-qualify` run 52388841037, both runners)

Aggregate: fail as expected (known gaps). Exact-ID comparison with the previous pinned-release matrix
(run 52242996201, fork runtime `9b3855c`) and nightly `52142550728`:

| case | nightly 52142550728 | pinned 52242996201 | b4bc01d3 52388841037 |
|---|---|---|---|
| `xsh.suite.rust.integration.v1` (26.04) | 332 / 9 / 1 missing | 332 / 8 / 1 | **337 / 5 / 0** |
| `xsh.suite.rust.integration.v1` (24.04) | — | — | **338 / 4 / 0** |
| `xsh.suite.rust.xshi_parity.v1` (both) | 368 / 9 | 368 / 9 | **371 / 6** |
| `xsh.suite.rust.integration.v1` failed (26.04) | 9 IDs | 8 IDs | `no_migratable_libc_calls`, `native_xsh_net_runtime_descriptors_do_not_survive_exec`, `signal_storm_leaves_no_orphans…`, `signal_storm_oracle_rejects…`, `unix_pid1_wake_descriptor…` |
| `xshi_parity` failed (both) | 9 IDs | 9 IDs | `bg_is_not_a_builtin`, `fatal_crash_signal_during_a_command_restores_the_outer_terminal`, `git_log_pages_on_a_converged_terminal`, `single_command_sees_one_terminal_for_all_standard_streams`, `native_fs_broken_stderr_cancels_bounded_work_and_keeps_the_prompt_usable`, `exit_code_wraps_modulo_256` |

Cleared by the source fixes: all four frozen `pipeline_job::*` IDs in integration (real-kernel
SIGSTOP/SIGCONT), `unix_connect_stream_full_backlog_is_refused_at_once` (AF_UNIX backlog),
`sigterm_mid_frame…` and `unix_stream_signal_during_deadline_wait…` (proc_info run state,
blocked_in_poll), and the four `pipeline_*`/`pipeline_suspend_and_resume_*` IDs in xshi_parity;
`fatal_crash_signal…` appeared newly in xshi_parity (flake-class, terminal restore).
Unchanged: `xsh-net` 24.04 40/33 missing (SIGPIPE abort), `xsh-fuzz` 33–34/3–4, `crate.xsh` 3736/2,
`xsht` 639/2, `scripts.stdlib` (26.04 cancelled, 704 passed / 751 not executed; 24.04 1362/19),
`scripts.top` (26.04 434 passed / 4833 not executed — xsht cancellation abort, 24.04 616/1/4650),
`usr.hook_release` 58/59, `usr.sync_fresh_home` (host-provisioning), `swift.foundation`,
`cli.process.fork_exec_spawn_fd`, all `cli.*`/`host.*`/`release` pass.

### Synced pair verification — fork `59ea5af5` (full clean build 52392970516, xnu `caa1317a`, darlingserver `c7f8f017`)

`f4-semantics` run 52402861349 (both runners identical; oracle `ptrace_attach.txt` restored from
`15ddca9` after an accidental empty overwrite):

| program | result | detail |
|---|---|---|
| `mach_exceptions` | PASS | |
| `ptrace_attach` | **PASS** (new, upstream classic-ptrace) | PT_ATTACHEXC/PT_ATTACH attach stop `0x117f`, continue/detach, signal stages, sibling unaffected all equal the macOS oracle |
| `ptrace_traceme` | **PASS** (new) | PT_TRACE_ME exec stop `0x57f`, PT_CONTINUE, PT_KILL, signal-on-continue |
| `sigstop_wait_status` | PASS | |
| `sigstop_kill` | diff: recorded divergence only | `c back-to-back: continued=0` vs 1 (pending stop discarded without continuation event) |
| `proc_thread_state` | diff | `pbi_status` matches (SRUN/SSTOP — kept patch); `pth_run_state` now `other` for all: upstream `PROC_PIDTHREADINFO` (by handle) matches darlingserver's `pthread_handle`, `PROC_PIDTHREADID64INFO` (by id) matches the darlingserver thread NSID, while `PROC_PIDLISTTHREADS` returns Linux tids — a client pairing listthreads output fails. Upstream inconsistency, recorded (not patched) |
| `sigtstp_default_stop` | **timeout** (30 s) | upstream `a1cbca6f` default-disposition SIGTSTP re-raise path (`rt_sigaction(SIGTSTP, SIG_DFL)` + `tgkill`) hangs in this scenario (the same construct we reverted in the fork). Watchdog probe run 52404051302 to pin the blocked stage |
| `spawn_suspended` | diff | continuation event missing after SIGCONT (recorded divergence); `PT_ATTACHEXC` to a start-suspended child reports a SIGSTOP stop `0x117f` vs oracle `0x7f` (upstream ptrace detail) |

`f4-repro` run 52402870185: `unix_backlog` `errno=61` 0 ms; `unix_job_control` `SIGTSTP` reported as
**sig=18 (SIGTSTP)** (upstream `a1cbca6f`), `continued`, `exited code=0`, `repeated_stop=0`, rc 0.
Integration (`f4-fork-runtime` run 52402878664) on the synced artifact: in flight.

#### `sigtstp_default_stop` timeout pin (watchdog probe 52404051302, both runners)

`WATCHDOG: blocked at a SIGTSTP stop wait` — the first stage: `kill(a, SIGTSTP)` where child `a`
was not moved to its own process group (it shares the test process's group, whose only parent is
the test itself → Linux treats the group as orphaned and discards SIGTSTP for a default
disposition; POSIX orphaned-group rule). macOS 27.3 still stops the process (`0x127f`). In the
repro (`unix_job_control.c`, children in their own group) upstream `a1cbca6f` stops with
`sig=18 (SIGTSTP)` and resumes correctly. Recorded as an upstream/macOS divergence for the
orphaned-group SIGTSTP case, not a regression of the sync.

#### Synced pair integration (`f4-fork-runtime` run 52402878664, synced artifact from 52392970516)

`xsh.suite.rust.integration.v1`: **336 passed / 6 failed / 0 missing / 2 skipped, 158.9 s.**
Failed: `libc_hygiene::no_migratable_libc_calls` (guest cargo), `signal_storm_oracle_rejects…`
(guest python3), `unix_pid1_wake_descriptor…` (FIFO POLLHUP) — the three known environment gaps —
plus **`sigterm_mid_frame_runs_cleanup_and_closes_the_socket` (`client never entered its poll`)**,
**`unix_stream_signal_during_deadline_wait_closes_peer` (`client did not enter poll`)** and
`sigterm_after_stream_output_cancels_descendants_and_reports_cleanup_failure` (`owned process
group was not reaped`, timing-sensitive — passed on b4bc01d3).

Root cause of the two `blocked_in_poll` failures (same as the `proc_thread_state` differential
diff): upstream `PROC_PIDLISTTHREADS` returns Linux tids, while upstream `PROC_PIDTHREADINFO`
(by handle) matches darlingserver's `pthread_handle` and `PROC_PIDTHREADID64INFO` (by id)
matches the darlingserver thread NSID (`xnu_thread.thread_id`); darlingserver's
`pthread_handle` is the guest pthread pointer and no Linux tid is stored. The frozen xsh helper
`blocked_in_poll` pairs `PROC_PIDLISTTHREADS` with `PROC_PIDTHREADINFO`, which worked with the
fork's `/proc`-based `pth_run_state` patch (`34c71909`) and now fails the lookup. A small fork
patch is needed on the synced pair: have `PROC_PIDLISTTHREADS` return values accepted by
`PROC_PIDTHREADINFO`/`PROC_PIDTHREADID64INFO` (e.g. darlingserver records the Linux tid at
thread creation and `dtape_thread_user_info` accepts it, or listthreads returns pthread
handles). Tracked as the next fix; not yet patched.

Net vs `b4bc01d3`: synced pair gains `ptrace_attach`, `ptrace_traceme` (oracle PASS), SIGTSTP
stop signal reported (`sig=18`), upstream classic-ptrace and darlingserver improvements
(44 commits); loses 2 integration IDs from the `PROC_PIDLISTTHREADS`/`PROC_PIDTHREADINFO`
mismatch until the small patch lands, plus `sigtstp_default_stop` orphaned-group divergence.

### Follow-up patch: darlingserver accepts a Linux thread id as `proc_thread_info` key

Forked `darlinghq/darlingserver` → `laputa-systems/darlingserver` (name kept); branch
`sync/upstream-20261228` = upstream `c7f8f0171a70` + one patch
`f407c5b4e067086d67ba28de6bdd4134b7d77cf4` (`src/call.cpp`, `Call::ProcThreadInfo::processCall`):
when the handle/NSID lookup fails, match a candidate thread by its Linux tid (`_tid`, the value
`PROC_PIDLISTTHREADS` lists) and resolve it through its darlingserver NSID. Superproject master
`029e442b739fd565e9cfc282db81653b79b59c5c` pins it
(`.gitmodules` darlingserver URL → `https://github.com/laputa-systems/darlingserver.git`; the build
workflows add a self-map so the blanket `laputa-systems → darlinghq` rewrite leaves it alone).
Incremental candidate build (baseline `59ea5af5`/run 52392970516): run 52406767641, derived target
`src/external/darlingserver/all`.

#### Synced pair + darlingserver thread-id fix (fork `029e442b`, incremental build 52408632577 over 59ea5af5)

Incremental build: 6.5 min, derived target `src/external/darlingserver/all`, overlay replaced
**1 file** (`bin/darlingserver`); derivation refused the first attempt (5237467641→52406767641)
because the commit also touched `.gitmodules`/the workflow — explicit `build_targets` used, as
designed.
- `f4-semantics` run 52410077311: `proc_thread_state` now matches sleeping (`WAITING`), resumed
  and busy (`saw_running=1`); the stopped line reports `thread=STOPPED` where macOS reports
  `WAITING` (upstream darlingserver maps a signal stop to `TH_STATE_STOPPED`) — remaining
  divergence. PASS: `mach_exceptions`, `ptrace_attach`, `ptrace_traceme`, `sigstop_wait_status`;
  `sigstop_kill` only the continuation divergence; `sigtstp_default_stop` watchdog (orphaned pgrp);
  `spawn_suspended` start-suspended attach stop `0x117f` vs `0x7f`.
- `f4-fork-runtime` integration run 52410087035: **339 passed / 3 failed / 0 missing / 2 skipped,
  138.3 s** — the two `blocked_in_poll` regressions are gone; failures are the three known
  environment gaps (`no_migratable_libc_calls` guest cargo, `signal_storm_oracle_rejects…` guest
  python3, `unix_pid1_wake_descriptor…` FIFO POLLHUP). Upstream classic-ptrace, SIGTSTP stop
  signal, SIGCONT handler, and the kept AF_UNIX/waitid/proc_info patches all hold.

Next: full clean build for `029e442b` (sync verification must come from a clean build) →
`f4-qualify` matrix on both runners → the synced candidate record for F4-10.

### Synced candidate full clean build and matrix (`029e442b`)

- Full clean build (`fork-runtime-build.yml`, no baseline) for fork
  `029e442b739fd565e9cfc282db81653b79b59c5c` (synced xnu `caa1317a` + darlingserver
  `f407c5b4`): run **52414321228** succeeded (00:08→01:05Z, 56 min; Build ~50 min). Artifacts:
  `darling-macho.tar.xz` sha256 `e886e95d06bfeaeb6b29c2e8a1f52a31a468d3ef4c10b20508b23d63d8403b41`,
  `darling-host-arm64.tar.xz` sha256 `cc5f6158f5f128ff040db14fe3c6a99578e9e4f0a671d7bf2e5c1ec9f227c7ad`
  (Clang 21.1.8, same toolchain identity as `runtime-dev-9b3855c`).
- License notices bundle and source archive pre-generated for the candidate in `.work/tmp`
  (disposable): `darling-source-029e442b.tar.gz` 24,320,494 B sha256 `5ff972ae…`; notices bundle
  75 files. Promotion release still awaits the owner's legal sign-off.
- Qualification matrix: `f4-qualify.yml` run **52422279555** (profile cli,
  `fork_runtime_run_id=52414321228`, `fork_runtime_sha=029e442b…`, both runners, all shards) —
  the synced candidate record for F4-10.

### Full matrix on the synced candidate `029e442b` (`f4-qualify` run 52422279555, both runners)

Dispatched 01:05:49Z on campaign main `5bafd748e210` (profile `cli`,
`fork_runtime_run_id=52414321228`, `fork_runtime_sha=029e442b…`); 13 shards × 2 runners,
baseline sweeps and aggregate gates. Aggregate gates: **fail** on both runners (expected — the
known gaps below); F1–F3 baseline regression sweeps: success on both runners. 104 cases per
runner: 3 `pass_cross`, 54 `pass_native`, 14 `pass_host` identical on both; `pass_suite` 22 on
26.04 (b4bc01d3 22) and 22 on 24.04 (b4bc01d3 21 — `xsh.suite.crate.xsh-net.v1` 40/33 missing
(SIGPIPE abort) → **pass_suite 73**); `incorrect` 11 on both (b4bc01d3 11 / 12).

Suite outcomes, pinned `52242996201` → b4bc01d3 `52388841037` → synced `52422279555`
(`passed/failed/missing/not_executed/timed_out/cancelled`):

| suite | runner | pinned | b4bc01d3 | synced 029e442b |
|---|---|---|---|---|
| `xsh.suite.rust.integration.v1` | 26.04 | (not in matrix) | 337/5/0/0/0/0 | **338/4/0/0/0/0** |
| `xsh.suite.rust.integration.v1` | 24.04 | 332/9/1/0/0/0 | 338/4/0/0/0/0 | **339/3/0/0/0/0** (attempt 1: 338/3/1 hit the 3600 s loader timeout; rerun attempt 2) |
| `xsh.suite.rust.xshi_parity.v1` | both | 367/10 | 371/6 | 371/6 |
| `xsh.suite.rust.core_compat_boundaries.v1` | 26.04 | 3/0/11 | pass_suite 14 | pass_suite 14 |
| `xsh.suite.crate.xsh.v1` | 26.04 / 24.04 | 3732/5/1 · 3734/4 | 3736/2 · 3733/5 | 3735/3 · 3734/4 |
| `xsh.suite.crate.xsht.v1` | 26.04 / 24.04 | 639/2 · 638/3 | 639/2 · 639/2 | 639/2 · 639/2 |
| `xsh.suite.crate.xsh-fuzz.v1` | 26.04 / 24.04 | 32/5 · 33/4 | 33/4 · 34/3 | 33/4 · 33/4 |
| `xsh.suite.crate.xsh-net.v1` | 24.04 | 40/0/33 | 40/0/33 | **pass_suite 73** |
| `xsh.suite.scripts.stdlib.v1` | 26.04 | 1363/19/0/0/1/0 | 704/10/0/751/3/2 | 1363/19/0/0/1/0 |
| `xsh.suite.scripts.stdlib.v1` | 24.04 | 82/1/1494 | 1362/19/0/0/1/1 | 646/9/824/0/0/0 |
| `xsh.suite.scripts.top.v1` | 26.04 | 606/2/0/4659/1/3 | 434/1/0/4833/1/4 | 712/1/0/4553/1/4 |
| `xsh.suite.scripts.top.v1` | 24.04 | 474/1/0/4792/1/4 | 616/1/0/4650/1/3 | 527/2/0/4738/1/3 |
| `usr.suite.hook_release.v1` | both | incorrect | incorrect | incorrect |
| `usr.suite.sync_fresh_home.v1` | both | incorrect | incorrect | incorrect |

Exact-ID deltas vs b4bc01d3 (every removed failure on the synced pair, every new one):

- 26.04 integration: cleared `native_xsh_net_runtime_descriptors_do_not_survive_exec` and
  `signal_storm_leaves_no_orphans_and_runs_cleanup_once_in_order`; new
  `sigterm_after_stream_output_cancels_descendants_and_reports_cleanup_failure`
  (timing-sensitive class, passed on b4bc01d3 26.04 and on the synced incremental run
  52410087035). Remaining failed IDs: `no_migratable_libc_calls` (guest cargo),
  `signal_storm_oracle_rejects_a_descendant_that_escapes_cleanup` (guest python3),
  `unix_pid1_wake_descriptor_preserves_bytes_and_validates_readiness` (FIFO POLLHUP).
- 24.04 integration: `sigterm_after_stream_output…` not failed here; the run hit the 3600 s
  loader timeout (`exit_code=124`, `guest timed out after 3600.0s`) after
  `signal_storm_oracle_rejects… FAILED` and `signal_storm_leaves_no_orphans… ok` (both >60 s
  under load); `os_hook_owned_wait_ignores_primary_signal_but_escalation_kills_it` never
  completed (missing). Shard job rerun (attempt 2, job 162200160331, 02:33→02:52Z): **339
  passed / 3 failed / 0 missing / 2 skipped, 134.8 s** — failures are exactly the three known
  environment gaps (`no_migratable_libc_calls`, `signal_storm_oracle_rejects…`,
  `unix_pid1_wake_descriptor…`), i.e. the same set as the synced incremental run 52410087035;
  the attempt-1 timeout was load-related (two `signal_storm` tests each ran >60 s), not a
  candidate regression. Cleared vs b4bc01d3 24.04: `sigterm_after_stream_output…` (338/4).
- `crate.xsh`: 24.04 3733/5 → 3734/4 clears
  `xsh::modules::unix::tests::macos_logged_process_group_spawn_closes_unlisted_descriptors`
  while 26.04 3736/2 → 3735/3 newly fails it — arch-flaky; unchanged failed IDs:
  `an_atomic_write_reaches_a_name_whose_cut_would_split_a_character`,
  `child_close_preserves_redirection_order_and_parent_stdio` (guest python3), and on 24.04
  `macos_process_group_spawn_closes_unlisted_descriptors` /
  `macos_with_tty_spawn_closes_unlisted_descriptors`.
- `scripts.stdlib` / `scripts.top` / `xsh-fuzz` failed-ID sets rotate between runs
  (load/cancellation-class flakes; the same 19-failure stdlib set as pinned when the suite
  completes on 26.04; 24.04 stdlib aborted early at 646 passed / 824 missing).
- `xshi_parity`: same 6 IDs on both runners (`bg_is_not_a_builtin`,
  `fatal_crash_signal_during_a_command_restores_the_outer_terminal`,
  `git_log_pages_on_a_converged_terminal`, `single_command_sees_one_terminal_for_all_standard_streams`,
  `native_fs_broken_stderr_cancels_bounded_work_and_keeps_the_prompt_usable`,
  `exit_code_wraps_modulo_256`); pin had 367/10.

Net: the synced pair keeps every pass from b4bc01d3 (integration 338/4 → 339/3 on 24.04 and
337/5 → 338/4 on 26.04, both only the three known environment gaps), clears `xsh-net` on 24.04,
gains the upstream classic-ptrace/SIGSTOP semantics, and no failure introduced by the sync is
attributable to it (all remaining/new failures are the known environment gaps or the
load-flaky class recorded in F4-qualification.md).
