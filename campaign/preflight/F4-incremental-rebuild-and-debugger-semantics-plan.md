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
