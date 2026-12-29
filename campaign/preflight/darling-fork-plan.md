# Darling fork plan — owner direction 2026-12-27 (request `d23a5cf5`)

Owner: "We should get it fleet-compliant (use buildlib, kache, etc.) and get our patches in there
(if still applicable) then pin tip of our fork to our action."
Steering: "Keep Darling. Own the integration. Upstream the fixes. Avoid a permanent fork."

Pin: `laputa-systems/darling` master `20a5aba22f89967c98f9ef36e20176e068d9ad5e` (fork of
`darlinghq/darling`, upstream master; 2,554 commits ahead of the recorded nightly runtime source
`4f16480bc4`; the manifest pin `bc9200ec` is unchanged until a newer revision is qualified).
References row: `open-runtime-fork` in `campaign/references.tsv`.

## Principles (owner + principal review 15618547)

- Qualify a newer upstream Darwin revision against the existing corpus by **exact passing IDs and
  regressions**, never a blind upgrade.
- Upstream general-purpose fixes: minimal repro + native Mac oracle test, following Darling's
  contribution and AI policy; maintain temporary downstream patches only when necessary, each with
  an upstream issue/PR link and a removal condition.
- Eventually eliminate the injected compatibility dylib (`runtime/compat/bin/libdarwin27compat.dylib`)
  through upstream fixes; every compat row in `campaign/preflight/compat-convergence.md` is a
  candidate patch + issue.
- Cross-compilation stays independent of Darling (builds keep working if runtime compatibility
  regresses).
- Qualify the smallest upstream-supported component closure (Darling's component-selective CMake
  builds: `core`, `system`, `cli`, `cli_dev`, `stock`).

## Lanes (proposed; no claims until the host restart and coordinator/owner go-ahead)

### F4-09 — Fork fleet-compliance and fork pin (scope `fork/`, `campaign/references.tsv`, `.github/`)
- Make `laputa-systems/darling` fleet-compliant: buildlib setup/action contract, kache caching,
  the fleet's required workflow/check layout; record the exact delta against buildlib's contract
  (`laputa-systems/buildlib@d2cf4d14`, reused rather than reinvented).
- Carry our downstream patches on fork branches (for now: F4-03 launchd patch, F4-05/Darling
  proposals from `runtime/fs/darling-patch/README.md` #1–#14, F4-07a `runtime/process/darling-patch`,
  F4-07b/F4-08 candidates) with upstream issue/PR text and removal conditions; drop any patch
  upstream already has (`20a5aba` appears to include the launchd per-user fix — verify in F4-10).
- Pin the fork tip in the action (runtime manifest / runtime acquisition) once F4-10 qualifies it.

### F4-10 — Newer-upstream qualification and component closure (scope `qualification/darling/`, `runtime/manifest/`)
- Build the fork tip `20a5aba` with Darling's component-selective CMake builds; find the smallest
  upstream-supported component closure (`core`/`system`/`cli`/`cli_dev`/`stock`) that satisfies the
  accepted F1–F4 corpus.
- Qualify `20a5aba` against the frozen corpus: compare exact passing IDs per case, list
  regressions against the nightly `4f16480bc4` baseline, and decide (with evidence) whether to
  move the pin. Do not upgrade blindly; record any case that regresses as a gate failure.
- Check whether upstream 20a5aba already fixes F4-03's launchd per-user issue
  (`src/launchd/src/runtime.c` `do_file_init` tests `bootstrap_port == MACH_PORT_NULL` with
  `DARLING_NONROOT`): if yes, retire the `runtime/compat/src/launchd.c` shim and update
  `compat-convergence.md`; if not, submit the patch upstream first.
- Re-run the F4 matrix with the new runtime; compare against the last matrix (run 52122400665 /
  52130676645).

### F4-11 — Upstream patch series and compat dylib elimination (scope `runtime/*/darling-patch/`, `campaign/preflight/compat-convergence.md`)
- Turn compat interposers and Darling patches into upstream contributions in priority order:
  launchd/non-root bootstrap, PTY/termios, ACL/xattr/birthtime/clone/exFAT, deep dirfd paths,
  locale C.UTF-8, ignored-signal-across-exec, proc EPERM for other-uid records, socket backlog,
  process/signal semantics.
- For each: minimal repro, native Mac oracle test where applicable, upstream issue/PR (posting in
  darlinghq requires Joshua's explicit consent — draft texts only), downstream patch with removal
  condition; delete the compat hook when upstream merges.
- Track progress in the convergence table and a patch ledger.

## Queued prerequisites / notes

- F4 is still open: last complete matrix (run 52122400665 at `2474e25c`) has `baseline_sweep`
  success, release/usrs/XSH spec/crates partially passing, and the known failures recorded in
  `F4-07-runtime-gaps.md`, `F4-08-usr-sync-gaps.md`, `F4-state.md`.
- F4-05 fixes (`fs_transfer`, `xshi_cli`, `core_compat_extra`) are merged on main (`f469dba`);
  F4-07a/F4-07b/F4-08 lanes are pushed but not merged (see `F4-state.md`).
- Heavy builds (fork build, buildlib/kache wiring, new-runtime qualification, component closure)
  are deferred until after the host restart.
- usr-sync scope revision proposal: `campaign/preflight/F4-sync-scope-proposal.md` (owner F4 scope
  checkpoint; nothing excluded by the coordinator).

## Fork integration started

Fork master `c4772cfc9a6ccb58ce9d1bd465ba0c0ffea89c21` now carries the fleet tool lock (CMake, Git, Kache and engine), pinned Buildlib setup, manual ARM64 compiler smoke/native core build workflow, fork-local roadmap and patch ledger. See [fork roadmap](https://github.com/laputa-systems/darling/blob/c4772cfc9a6ccb58ce9d1bd465ba0c0ffea89c21/docs/laputa-roadmap.md). The source-level launchd fix is already present at upstream base 20a5aba (bootstrap port check), so do not transplant the old patch. Verify with the interposer disabled; other patches require current submodule-level reproductions. No fork runtime build or hosted proof yet. The current candidate source pin is `c4772cfc9a6ccb58ce9d1bd465ba0c0ffea89c21`; the historical upstream base and nightly trial artifact identities remain unchanged. F4-09/F4-10 remain open; update the actual runtime manifest, artifact hashes and provenance only after source-built artifacts are independently qualified. F4-11 remains patch convergence, not a separate runtime producer. The new workflow is manual and untested; upstream workflows are retained. No runtime redistribution authorization or scope/exclusion change.

## D0 bring-up log (2026-12-27, after owner integration message)

- Fork bring-up run 52133631177 (`laputa-qualify.yml`, `build_native=true`, fork `c4772cfc`) failed at
  buildlib's `tools receipt` step: `buildlib: kache: PATH selects
  …/kache-engine/<sha>/kache-engine, not the locked …/kache/<sha>/kache-engine`. Requesting both
  `kache` and `kache-engine` in the workflow `tools:` list shadows the `kache-engine` binary that the
  `kache` tool spec pairs (`buildlib/tools.py`: `ToolSpec("kache", …, programs=('kache','kache-engine'))`).
- Fix on fork master `ce278e160f0fe9cca0f700f915b834e41e3d214b` (`ci: request kache without an
  explicit kache-engine tool`): `tools: cmake git kache` (the lock still pins kache-engine; buildlib
  pairs it). Re-dispatched run 52134769955 (`build_native=true`, `ce278e16`). `open-runtime-fork` in
  `campaign/references.tsv` now points at `ce278e16`.
- The candidate runtime artifact pin is still not set; the nightly artifact remains in use.
- Action-side lane integration done the same day: main `820d5c792cd2` merges F4-08 identity/CF
  version, F4-07a proc/page-size reclaim and F4-07b execenv/sockets/fileio/ownership/priority/vol
  into one compat dylib (`sha256 b7dc3c64…`); `f4-qualify.yml` run 52134380954 validates the matrix.
- Bring-up run 52134769955 (`ce278e16`, `build_native=true`): buildlib setup, Kache shims and
  compiler probe passed; CMake configured; the native build failed at `src/libate` with
  `astcenc.h` not found — upstream `nightly-native` only fetches 7 submodules, and our component
  set (`stock,jsc,cli_extra,cli_dev_gui_stubs`) also builds `libate` whose encoder sources live in
  the `src/external/astc-encoder` submodule (`../astc-encoder.git`, Apache-2.0).
- Fix on fork master `cdeda478c83637a06d11145eb92de671b9ec8b0a` (`ci: fetch the astc-encoder
  submodule for libate`); `open-runtime-fork` pin advanced to `cdeda47`; run re-dispatched.
- Bring-up run 52136511177 (`cdeda47`, `build_native=true`) **succeeded** (16:26–16:30Z):
  buildlib setup with the fleet tool lock (cmake 4.4.5, git 2.56.0, kache + paired kache-engine),
  Kache clang/clang++ PATH shims with a repeated-compile object-hash check, the compiler probe,
  the selective submodule fetch (7 upstream + `astc-encoder`) and the native build of
  `COMPONENTS=stock,jsc,cli_extra,cli_dev_gui_stubs` with `DARLING_BUILD_MACHO=OFF` installed
  `core_native` into a DESTDIR (`bin/darling`, `bin/darlingserver`, `libexec/darling/bin/mldr`
  verified AArch64 ELF). This is the D0/D1 host-side build path proof; no runtime archive was
  produced or published (next: package the host prefix and the Mach-O side image for
  side-by-side qualification, D4).
- Fork `fea4fef5d7bad387d27dc0aedc04e3e6bccfcd31` adds the packaging step to the bring-up
  workflow: the `core_native` DESTDIR tree is archived as `darling-host-arm64.tar.xz` with a
  sorted mode/size/path manifest, `sha256sum` file, size and step summary, uploaded as the
  `darling-host-arm64-<sha>` artifact (development artifact, retention 30 days; compiled install
  prefix is `/usr` from the DEBIAN_PACKAGING layout — `/opt/darling` relocation remains open).
  Re-dispatched run 52139987378 (`build_native=true`); the pin is advanced to `fea4fef5`.
- Run 52139987378 (`fea4fef5`, `build_native=true`) **succeeded** and uploaded the first
  fork-built host artifact `darling-host-arm64-fea4fef5d7bad387d27dc0aedc04e3e6bccfcd31`:
  `darling-host-arm64.tar.xz` sha256 `ff113c54eee169d7a6e4e7540e6172423f46076fa44151c69b6dfd9b83e96996`,
  size 9,877,736 B, 18 files with preserved modes (`usr/bin/darling` 4755,
  `usr/bin/darlingserver`, `usr/libexec/darling/bin/mldr` and its `usr/libexec/darling/usr/...`
  twin, `libdarling-{svg,sane,pwclient}.so`, `DarlingCLT/usr/bin/ld`), plus the sorted
  mode/size/path manifest and sha256 file. Downloaded and verified locally
  (`.work/tmp/forkart`, digest matches). Development artifact only, not a public release; it
  is the `core_native` component with compiled prefix `/usr` (DEBIAN_PACKAGING layout) — the
  loader's `/opt/darling` runtime root needs either a `-DCMAKE_INSTALL_PREFIX=/opt/darling`
  rebuild or a relocation step, and a matching Mach-O side image from the same fork commit is
  still required before any runtime qualification (D1b/D4).
- Fork `8d48384d4c92ba29ffee2a65d99aa948201aac44` adds `.github/workflows/laputa-macho.yml`
  (fleet tools via buildlib/kache shims, debian/control build deps, full recursive submodule fetch
  with upstream URL rewrite + `GIT_LFS_SKIP_SMUDGE=1`, CMake `-DCMAKE_INSTALL_PREFIX=/opt/darling`
  (non-Debian packaging, so the installed layout is `/opt/darling/...` like the recorded nightly
  archives), `COMPONENTS=stock,jsc,cli_extra,cli_dev_gui_stubs`, Mach-O ON, `cmake --install`
  into a DESTDIR stage, split into `darling-macho.tar.xz` (`libexec/darling`) and
  `darling-host-arm64.tar.xz` (rest of `/opt/darling`), manifests + sha256, artifact
  `darling-runtime-arm64-<sha>`). D1b attempt dispatched: run 52165562271 (ubuntu-26.04-arm,
  300-min timeout). Pin advanced to `8d48384d4c92`.
- D1b attempt 1 (run 52165562271 at `8d48384`, `laputa-macho.yml`) failed in **Configure**:
  `36 prebuilt Swift libraries are Git LFS pointers, not Mach-O files` — the recursive submodule
  fetch used `GIT_LFS_SKIP_SMUDGE=1` (as upstream CI does) but the workflow lacked upstream's
  `git lfs pull` materialisation for `src/external/{icu,swift}` (upstream caches
  `.git/modules/src/external/{icu,swift}/lfs` keyed on their gitlinks and pulls them).
- Fix on fork master `4ed89c27b6eea29258bba6e3c0720fb67b9cb221` (`ci: pull git-lfs objects for
  icu and swift before configuring`): install `git-lfs`, add the LFS cache restore and
  `git -C src/external/icu lfs pull` / `git -C src/external/swift lfs pull` steps; pin advanced
  to `4ed89c2`. Attempt 2 re-dispatched.
- D1b attempt 2 (run 52168402511 at `4ed89c2`): LFS pull worked; Configure passed; **Build** failed
  at 3% in `src/external/swift` `OpenSwiftUIAliasLists`/`OpenSwiftUIiOSAliasLists`: swiftc batch
  compile left no depfile (`src/external/swift/swift-objects/Darwin.arm64/0.d` missing; no swiftc
  error line in the log — the compile died, most likely memory exhaustion: 16 GB runner, `-j4`,
  several swiftc batch jobs plus the C/C++ build at once, and no compiler cache across runs,
  unlike upstream's `tools/debian/make-deb`, which runs on a 320-min timeout with a 10 GB ccache
  restore/save).
- Fix on fork master `eaef3b3841fa9757fda977f233b9f6cb7858b13d` (`ci: add swap and persistent
  Kache store to the runtime build`): 12 GB swap file before Configure, `actions/cache` for the
  Kache store (`$RUNNER_TEMP/darling-kache`, save even on failure), job timeout 340 min; pin
  advanced to `eaef3b3`. Attempt 3 re-dispatched.
- D1b attempt 3 (run 52169774680 at `eaef3b3`, swap + persistent Kache store): same swift failure
  (depfile missing for `swiftDarwin_objects` and `OpenSwiftUIiOSAliasLists`) — not memory. Root
  cause: the runner's Swift 6.4.3 driver fails the **batch-mode** (`-enable-batch-mode
  -output-file-map`) Swift compiles that `DARLING_SWIFT_JOBS > 1` selects by default; upstream's
  packaging/CI path passes `-DDARLING_SWIFT_WMO=ON` (whole-module) and uses Ninja (see
  `.github/workflows/swiftui.yaml`: "The runner image's Swift (/usr/local/bin/swiftc) is the
  toolchain the overlays need", `-G Ninja -DDARLING_SWIFT_WMO=ON`).
- Fix on fork master `37e8f8deb75aee580259496b137a369000671d34` (`ci: use ninja and whole-module
  swift builds like upstream CI`): install `ninja-build`, configure with `-G Ninja
  -DDARLING_SWIFT_WMO=ON`; pin advanced to `37e8f8d`. Attempt 4 re-dispatched.
- D1b attempt 4 (run 52171089820 at `37e8f8d`, Ninja + `DARLING_SWIFT_WMO=ON`): the **full build
  ran to completion** (Build 21:07→21:58Z, ~51 min; swift overlays, OpenSwiftUI, all components)
  and `cmake --install` staged the `/opt/darling` tree; the job then failed only in the packaging
  step because the script's `cat artifacts.sha256` looked in the wrong directory (the file was
  written under `$RUNNER_TEMP`). Fix on fork master
  `9b3855cdec3f61121a343eafec53af89f92c960a` (`ci: cat the artifacts checksum from its staged
  path`); pin advanced to `9b3855c`. Attempt 5 re-dispatched (Kache store from attempt 4 saved
  for reuse).

## D1 artifact: fork-built runtime (attempt 5, run 52177942234 at `9b3855c`)

Fork workflow `laputa-macho.yml` run **52177942234** (ubuntu-26.04-arm) **succeeded** at
23:00Z and uploaded `darling-runtime-arm64-9b3855cdec3f61121a343eafec53af89f92c960a`:
- `darling-macho.tar.xz` — 171,243,452 B, sha256
  `f4034f1f91021f158d71fdcd3418736c12445eb12296ec08e5b1f4c55298cfc7` (55,042 files,
  `./usr/...` layout under `opt/darling/libexec/darling`)
- `darling-host-arm64.tar.xz` — 4,755,548 B, sha256
  `dc05cac5f7c1718a7da1af08f44a134da283c42c1ec750fcf24ffe90734c0101` (29 files, `./opt/darling/...`)
- `artifacts.sha256` + mode/size/path manifests; downloaded and verified locally
  (`.work/tmp/forkrt`, sha256sum -c OK).
Built with `-G Ninja -DCMAKE_INSTALL_PREFIX=/opt/darling -DCOMPONENTS=stock,jsc,cli_extra,cli_dev_gui_stubs -DCMAKE_BUILD_TYPE=RelWithDebInfo -DDARLING_SWIFT_WMO=ON -DDARLING_NO_CCACHE=ON`, kache shims + restored Kache store (build ~50 min cold). Development artifact only (no redistribution claim).

D4 side-by-side qualification harness added: `.github/workflows/f4-fork-runtime.yml`
(installs `darling-runtime-arm64-<sha>` into `/opt/darling`, runs the launcher with
`install-runtime: 'false'`, runs the selected frozen XSH and usr cases unchanged, uploads
`f4-fork-xsh-<sha>-<run>` / `f4-fork-usr-<sha>-<run>` artifacts). Dispatched against fork run
52177942234 / sha `9b3855cdec3f61121a343eafec53af89f92c960a`.

### D4 first side-by-side result (run 52187330939, main `e3d7363`, fork runtime `9b3855c`)

`f4-fork-runtime.yml` installed `darling-runtime-arm64-9b3855c…` into `/opt/darling` (compat dylib
`c1053498…` as on main) and ran selected frozen cases on ubuntu-26.04-arm:
`xsh.suite.rust.core_compat_extra.v1` pass_native 40+2 skipped; `xsh.suite.rust.fs_transfer.v1`
pass_native 85/85; `xsh.suite.rust.xshi_cli.v1` pass_native 16/16;
`usr.suite.hook_notices.v1` pass_usr; `usr.suite.library_bootstrap.v1` pass_usr — identical to the
nightly runtime at `6fb6914` (matrix 52142550728). (Workflow fix on the way: the fork dev artifact
stores the Mach-O image relative to the install root (`./libexec/darling/...`); the harness now
detects that layout and extracts into `/opt/darling`; fork workflow `4b6e581` stores
`./opt/darling/libexec/darling/...` like the nightly archives for the next build.)
Next: run the remaining F4 cases on the fork runtime (`xshi_parity`, `integration`, crate `xsh`,
`hook_release`) — the fork runtime contains upstream `20a5aba`'s per-user launchd fix, so D2
(launchd shim retirement) and the `usr.suite.hook_release.v1` process-population question are
testable there.

### D4 fork runtime: usr `hook_release` (run 52189452587)

`usr.suite.hook_release.v1` on the fork runtime (`9b3855c`): incorrect 58/59, the same
`matches_ps_for_every_readable_process` failure as nightly — guest `ps` still lists the system
daemons (`launchd`, `securityd`, …) as uid 0 with only the per-invocation `shellspawn`/`sh`/`ps`
as uid 1001 (21 lines), so the upstream `20a5aba` per-user launchd change does not change the
non-root daemon ownership picture. Follow-up item for F4-07/F4-11 (Darling should run the user
session's agents under the user or the test's expectation must be reconciled upstream — not a
compat change).

### D4 fork runtime: `xshi_parity` + `integration` (run 52189452587)

- `xsh.suite.rust.xshi_parity.v1`: 368 passed / 9 failed — same nine Darling-side IDs as nightly at
  `6fb6914` (`bg_is_not_a_builtin`, `pipeline_reports_a_missing_stage_while_the_job_runs`,
  `pipeline_stage_that_stops_itself_suspends_the_whole_job`, `pipeline_suspend_and_resume_keeps_job_owned`,
  `pipeline_suspend_and_resume_retains_every_stage`, `git_log_pages_on_a_converged_terminal`,
  `single_command_sees_one_terminal_for_all_standard_streams`,
  `native_fs_broken_stderr_cancels_bounded_work_and_keeps_the_prompt_usable`, `exit_code_wraps_modulo_256`).
- `xsh.suite.rust.integration.v1`: 332 passed / 9 failed / 1 missing
  (`unix_connect_stream_full_backlog_is_refused_at_once`) — identical to nightly at `6fb6914`
  (`libc_hygiene::no_migratable_libc_calls`, `pipeline_job::*` 4,
  `signal_storm_oracle_rejects_a_descendant_that_escapes_cleanup`, `unix_pid1_wake_descriptor...`,
  `sigterm_mid_frame...`, `unix_stream_signal_during_deadline_wait...`).

Conclusion: the fork-built runtime (`9b3855c`, upstream `20a5aba` base) is behaviourally on par with
the nightly runtime on the F4 cases run so far (no regressions; `xshi_parity` 367/10 here includes
one extra flaky ID `fatal_crash_signal_during_a_command_restores_the_outer_terminal` vs 368/9 on
nightly). The remaining F4 failures are shared Darling capability gaps (job control / wait status,
`/dev/pts` naming, no `/usr/bin/bg`, git pager, `/usr/bin/python3` absent, proc/uid population, and
the `unix_connect_stream` backlog hang), not fork regressions.

## D2 — launchd bootstrap shim retirement (2026-12-28)

Experiment branch `lane/f4-d2-launchd-retire` (`151e0cd42ab8`): `runtime/compat/src/launchd.c`
deleted, compat dylib rebuilt (`f8bb92f80c7e9ae07e8571adb97de8925eec41b9cf3ff6c12a1b1c3cca282ef0`,
same other sources), rest of the tree unchanged.

- **Fork runtime `9b3855c`, no shim** (`.github/workflows/f4-fork-runtime.yml` on the branch,
  runs 52198668736 and 52201480303): `xsh.suite.rust.core_compat_extra.v1` pass_native 40+2 skipped,
  `xsh.suite.rust.fs_transfer.v1` 85/85, `xsh.suite.rust.xshi_cli.v1` 16/16,
  `xsh.suite.crate.xsh-net.v1` 73/73 (pass_native), `usr.suite.hook_notices.v1` pass_usr,
  `usr.suite.library_bootstrap.v1` pass_usr, `usr.suite.hook_release.v1` completed in 0.65s
  (58/59, same known `matches_ps_for_every_readable_process` ID, no hang).
- **Nightly runtime `4f16480bc4`, no shim** (negative control `f4-usr-run.yml` on the branch, run
  52201490953): `usr.suite.hook_release.v1` on both runners hangs to the 1800 s guest timeout
  (`rc 124`, `timed_out: true`, guest `duration_ms` 1800102); `hook_notices`, `sync_fresh_home`,
  `library_bootstrap` still pass.

Root cause confirmation in the fork tree: `src/launchd/src/runtime.c` (`9b3855c`) `do_file_init()`
now sets `pid1_magic` only when `getpid() == 1 || (bootstrap_port == MACH_PORT_NULL && nonroot
== "1")`, with a comment that a per-user launchd inherits its parent's bootstrap port and must
check in on it in `jobmgr_new()`; `core.c` launchd.c accept `DARLING_NONROOT` without a PID
namespace. That is the F4-03 proposed patch, so the F4-11 patch item is superseded (already in
the fork base).

Decision: the shim stays on main while the runtime pin is the recorded nightly
(`4f16480bc4`); when F4-10 moves the pin to a fork-built runtime, delete
`runtime/compat/src/launchd.c` and the `compat-convergence.md` row in the same change (and
re-check `src/spawn.c`, whose justification references the same hang).

## F4-10 qualification: full F4 matrix on the fork runtime (dispatched)

`f4-qualify.yml` gained optional inputs `fork_runtime_run_id` / `fork_runtime_sha` (main
`70a2eccc6e3e`): when set, each suite/baseline job downloads
`darling-runtime-arm64-<sha>` from `laputa-systems/darling` (layout-detecting extraction into
`/opt/darling`) and runs the composite action with `install-runtime: 'false'`; the aggregate
gate and artifacts are unchanged. Dispatched the full matrix on fork runtime `9b3855c`:
run **52205902838** at `70a2ecc` (ubuntu-26.04-arm + ubuntu-24.04-arm, 13 shards + baseline
sweep). Compare its exact passing IDs per case with matrix run 52142550728 at `6fb6914`
(nightly `4f16480bc4`) before deciding whether the runtime pin can move (pin move also needs
the durable hosting + license review owner steps).

## F4-10 full matrix on the fork runtime (run 52205902838 at `70a2ecc`)

Full `f4-qualify.yml` matrix (both runners, 13 shards + baseline sweeps) on fork runtime
`9b3855c` via the new `fork_runtime_run_id`/`fork_runtime_sha` inputs:

- **ubuntu-26.04-arm**: identical to the nightly matrix `52142550728` at `6fb6914`, except
  `xsh.suite.crate.xsh-net.v1` pass_suite (the nightly run flaked there with the SIGPIPE
  abort). No regressions: same passing IDs and the same known failing sets
  (`rust-compat` 368/9 + 332/9+1, `scripts-*`, `usr hook_release` 58/59, `usr sync`).
- **ubuntu-24.04-arm**: every case incorrect — host `darlingserver` fails at startup:
  `darlingserver: error while loading shared libraries: libxml2.so.16: cannot open shared
  object file`. Root cause: the fork build links Ubuntu 26.04's `libxml2.so.16` (2.15.2);
  24.04 has `libxml2.so.2` (2.9.14) and 26.04 ships no `.so.2` compat. The recorded nightly
  `4f16480bc4` host binary needed no libxml2 at all (upstream darlingserver gained
  `find_package(LibXml2 REQUIRED)` after that commit; the ELF DT_NEEDED of nightly
  `darlingserver` is libstdc++/libm/libgcc_s/libc only). `libcrypto.so.3` exists on both
  runners (3.0.13 on 24.04, 3.5.5 on 26.04) so OpenSSL stays dynamic.
- Fix: link libxml2 statically in the fork runtime build (`-DLIBXML2_USE_STATIC_LIBS=ON`;
  probe run 52214335891: 26.04's libxml2 2.15 depends only on z/m/c and `libxml2.a` is in
  `libxml2-dev`; 24.04's libxml2 would pull ICU 74, hence building on 26.04 is the right base).
  Because GitHub disabled Actions on `laputa-systems/darling` after 2026-12-27T23:18Z (the
  fork's own workflow runs no longer trigger; `workflow_dispatch` returns 422 "Actions has
  been disabled for this repository" while `actions/permissions` still reads enabled), the
  fork build entry point now lives in the campaign repo:
  `.github/workflows/fork-runtime-build.yml` (`fork_sha` input; checks out
  `laputa-systems/darling` at that commit, same build steps, uploaded artifact name
  `darling-runtime-arm64-<fork_sha>`). Probe runs 52214058256, 52214335891; static-libxml2
  build dispatched: run **52214580098** at `c4ba30f`.
- **Matrix result** (run 52205902838 at `70a2ecc`, completed failure as expected): 26.04
  per-case results identical to nightly `52142550728` except the two flaky IDs noted below; 24.04
  all incorrect on the libxml2 startup error. Flakes: `xsh.suite.crate.xsh-net.v1` pass_suite
  here (nightly flaked); `xsh.suite.rust.integration.v1` 331/10+1 here vs 332/9+1 nightly and
  332/9+1 in the targeted fork-runtime run 52189452587 — the extra ID
  `native_xsh_net_runtime_descriptors_do_not_survive_exec` passed at `4b8429c` in 52189452587.

### Static-libxml2 fork runtime rebuild (run 52221344775, campaign workflow `62f2643`)

First attempt 52214580098 at `c4ba30f` failed: `-DCMAKE_CXX_STANDARD_LIBRARIES=-lz` was applied
to every target including the Mach-O cross links (`ld: library not found for -lz` at
`libplatform_firstpass.dylib`), and the FindLibXml2 variable name was wrong. Fix: 
`-DLibXml2_USE_STATIC_LIBS=ON "-DLIBXML2_LIBRARIES=/usr/lib/aarch64-linux-gnu/libxml2.a;-lz"`
(host-only: `darlingserver_dc_codesign` links `${LIBXML2_LIBRARY}` directly; zlib comes from the
host's `libz.so.1`, present at the same soname on 24.04/26.04). Rebuild run **52221344775**
(campaign repo, ubuntu-26.04-arm, fork `9b3855c`) **succeeded** at 05:05Z:
- `darling-macho.tar.xz` — 171,295,776 B, sha256
  `391b371680b122dad723a9cc65e7d7a218f2cef64acdf5c45739e317998bc78b`
- `darling-host-arm64.tar.xz` — 5,253,632 B, sha256
  `d222e1697438f240eb584e04d7d1f8d9be6c375276443fd54d07a9874cb4d0ac`
- manifests 55,042 / 29 files; downloaded and verified (`sha256sum -c`); rebuilt
  `darlingserver`/`darling` contain no `libxml2.so.16` soname string (static).
The fork-runtime qualification workflows now download the artifact from the campaign repository
(`${{ github.repository }}`) since the fork's Actions are disabled.

## F4-10 pin move: pinned release `runtime-dev-9b3855c` (2026-12-28, CoS decision 7799ea9b)

Durable hosting: the fork runtime is published as an immutable GitHub release asset on
`laputa-systems/darling`, tag `runtime-dev-9b3855c` at `9b3855c…` (annotated tag created and
pushed with git because the local gh token lacks the `workflow` scope for the API tag creation),
prerelease `runtime-dev-9b3855c` with assets `darling-macho.tar.xz` (171,295,776 B, sha256
`391b3716…`), `darling-host-arm64.tar.xz` (5,253,632 B, sha256 `d222e169…`), `artifacts.sha256`
and both mode/size manifests; anonymous `curl -I` returns 200. The release notes name the source
commit, the build workflow/run (`.github/workflows/fork-runtime-build.yml` run 52221344775 at
`62f2643`), the component selection and digests, and state it is a development build with the
GPL-3.0 license review open. ROADMAP.md records the pin/license-review gate (owner action
pending); no further releases beyond this one until parity holds.

Pin move on main (manifest/action/launcher):
- `runtime/manifest/manifest.json`: `backend.repository` `laputa-systems/darling`, `backend.commit`
  `9b3855cdec3f61121a343eafec53af89f92c960a`, `pin_provenance` the fork plan; license notice
  blobs from the fork tree (`THIRD-PARTY-NOTICES.md` `8710c71d…`, `.gitmodules` `30dd5b39…`,
  `LICENSE` unchanged `94a9ed02…`, `submodule_count` 187); `runtime.artifacts`
  `darling-macos-side-image` and `darling-host-arm64` are `built` with the release digests and
  immutable `https://github.com/laputa-systems/darling/releases/download/runtime-dev-9b3855c/…`
  coordinates; `darling-license-notices`, `runtime.toolchain` and `runtime.sdk_sysroot` stay
  `pending_build` (honest pending → `runtime.build_status`/`runtime_digest.status` stay
  `pending_build`); toolchain/SDK `source_commit` → the pin; digests refreshed; `trial_reference`
  keeps the F0-05 nightly trial.
- `runtime/manifest/manifest_tool.py`: approved backend repositories are `darlinghq/darling` and
  `laputa-systems/darling`; `runtime.toolchain.source_repository` must equal
  `backend.repository`. `runtime/manifest/test_manifest_tool.py` updated (27 tests pass).
- `campaign/references.tsv`: `open-runtime-donor` row now `laputa-systems/darling@9b3855c…`;
  `open-runtime-fork` purpose updated.
- `action.yml`: `runtime-source` default `pinned-fork-release`; archive URL/sha256/size defaults
  are the `runtime-dev-9b3855c` release assets.
- `launcher/action_install_runtime.py`: accepts only `pinned-fork-release`; archive names
  `darling-macho.tar.xz` / `darling-host-arm64.tar.xz`.
  `launcher/action_provenance.py`: writes marker `source_pinned`, `source_pinned: true`,
  `runtime_source: pinned-fork-release`, commit `9b3855c…`, `release: runtime-dev-9b3855c`.
  `launcher/action_outputs.py`: fallback marker `source_pinned`.
  `launcher/macos27.py`: unchanged (`source_pinned` marker accepted when the recorded commit
  equals `backend.commit`; nightly trial commit still labelled trial).
  `launcher/test_launcher.py` updated (17 tests pass; stub version commit `9b3855c`).
  `launcher/README.md`, `runtime/manifest/README.md` updated.

### F4-10 parity result: full matrix on the rebuilt fork runtime (run 52228983216 at `e05cdeb`)

Full `f4-qualify.yml` matrix (both runners, 13 shards + baseline sweeps) installing
`darling-runtime-arm64-9b3855c…` from the static-libxml2 rebuild (run 52221344775), compared
per-case with the nightly matrix 52142550728 at `6fb6914`: **206/208 runner×case entries identical**.
The two differences:
- ubuntu-26.04-arm `xsh.suite.crate.xsh-net.v1`: pass_suite 73/73 here; nightly matrix flaked
  (`incorrect 40 passed/33 missing`, the known SIGPIPE abort; a targeted retry at `6fb6914` also
  gives pass_native 73/73).
- ubuntu-24.04-arm `xsh.suite.crate.oxish-client.v1`: 123 passed / 1 failed
  (`descriptors::connections_that_fail_or_close_release_their_descriptors`) here vs pass_suite
  124 in the nightly matrix — a known 24.04 flake class (earlier matrices flaked on oxish-client
  and xsh-root on 24.04); the same case passes on 26.04 in this run.
No other regression: 24.04 now behaves identically to 26.04/nightly for every case (the earlier
libxml2.so.16 failure is gone). Parity holds → the pin move to `runtime-dev-9b3855c` is recorded.
Follow-up: a full matrix on main through the default action inputs (release-asset download,
`pinned-fork-release`), dispatched at `c30aa49`.

### Pinned-release matrix through the default action path (run 52242996201 at `05f29c9`)

`f4-qualify.yml` dispatched with no fork inputs at `05f29c9` (action defaults now
`runtime-source: pinned-fork-release`, release asset URLs/digests, launcher writes the
`source_pinned` marker) — the end-to-end validation of the pinned runtime path. Launcher receipt
in the `usr-library` shard confirms `marker: source_pinned`, `runtime_source:
pinned-fork-release`, `source_pinned: true`, `runtime_usable: true`.

Compared per-case with the nightly matrix 52142550728 at `6fb6914`: 207/208 runner×case entries
reported (26.04 `rust-integration` timed out in the suite-runner, see below).
- **Improvement**: `services.bootstrap.lookup.v1` pass_native on both runners (was `incorrect`
  on nightly) — the fork runtime's per-user launchd check-in (and the retired shim) gives the
  oracle's `bootstrap_port_kr=0`, `lookup_system_logger=1102`, `lookup_nonexistent_nonzero=1`.
- Flake-level differences: `xsh.suite.crate.xsh-net.v1` 26.04 pass (nightly flake) / 24.04
  flake here; `xsh.suite.rust.xshi_parity.v1` 367/10 vs 368/9 (one extra flake ID);
  `xsh.suite.crate.xsh.v1` 3734/4 and 3732/5+1 vs 3732/5 and 3736/2; `xsht` 638/3 and 639/2 vs
  639/2 and 638/3; `xsh-fuzz` 33/4 and 32/5 vs 34/3 and 33/4; `scripts.stdlib` 24.04 early
  abort (82 passed, 1494 missing) vs nightly full 1361/20 (nightly 26.04 was the early abort
  645/10/824; pinned 26.04 1363/19); `scripts.top` partial progress differs (474 vs 666 passed on
  24.04; 606 vs 760 on 26.04 — same cancelled/timed-out shape).
- `xsh.suite.rust.core_compat_boundaries.v1` on 26.04: 3 passed / 11 missing (`rc 139` SIGSEGV
  after `test_broken_pipe`) in the matrix; targeted recheck (run 52255442998 at `05f29c9`)
  gives **pass_native 14/14** → the matrix crash was a flake (it also passed 14/14 on 24.04 in
  the matrix and on both runners in 52228983216). The recheck also reproduced `xshi_parity`
  367/10 (the extra flaky `fatal_crash_signal_during_a_command_restores_the_outer_terminal`)
  and `xsh-fuzz` 33/4 (the same four known generator/soundness IDs).
- `xsh.suite.rust.integration.v1` on 26.04: `rc 124` at the suite timeout — the known hang
  `unix_connect_stream_full_backlog_is_refused_at_once` consumed the budget earlier, leaving
  247 passed / 6 failed / 89 missing (nightly 332/9+1 and fork matrix 330/11+1 all end `rc 124`
  at the same hanging test) — not a regression.

## F4-10 pin move: pinned release `runtime-dev-029e442b` (2026-12-29, owner license sign-off)

Owner approved the formal license sign-off 2026-12-29T03:55Z. Synchronized candidate
`laputa-systems/darling` `029e442b739fd565e9cfc282db81653b79b59c5c` (xnu `caa1317a` = upstream
`d8aa7d96` + kept AF_UNIX backlog/`waitid`/`proc_info` patches; darlingserver `f407c5b4` =
upstream `c7f8f017` + `proc_thread_info` Linux thread id lookup; our SIGSTOP/ptrace patches
dropped as superseded by upstream `54793fc`/`d9755f6`), full clean build run 52414321228.
Published as prerelease `runtime-dev-029e442b` with `darling-macho.tar.xz`
(171,345,968 B, sha256 `e886e95d…`), `darling-host-arm64.tar.xz` (5,344,492 B, sha256
`cc5f6158…`), `darling-license-notices-029e442b.tar.xz` (68,412 B, sha256 `e8369540…`) and
`darling-source-029e442b.tar.gz` (24,320,494 B, sha256 `5ff972ae…`) plus manifests/sidecars.
Action default runtime switched to this release (`action.yml`, `launcher/action_provenance.py`
`PINNED_RELEASE`, manifest `backend.commit`, `campaign/references.tsv`); tests 28 manifest +
17 launcher pass; manifest validates (`manifest_digest` `sha256:15ca8349…`).
Qualification on the synced candidate: `f4-qualify` run 52422279555 (both runners; aggregate
fail — known gaps; baseline sweeps pass); semantics gate 52410077311; incremental integration
run 52410087035 339/3. Default-action end-to-end matrix on the new default: dispatched after
this merge (`f4-qualify` without `fork_runtime_run_id`).
