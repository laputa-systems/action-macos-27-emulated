# F4-01 XSH upstream Darwin suite — development evidence

Development-only evidence collected 2026-12-27 on the macOS 27.3 (26C62) arm64
oracle host (load average 85–180 during the runs) and in the shared dev
container `f2-dev` (Ubuntu 26.04 arm64, CPU-starved by concurrent lanes). It is
not hosted qualification and changes no fixture, oracle, evaluator, baseline or
`runtime/compat/bin` digest. The coordinator records the final oracle receipts
and candidate results.

The F2-07 prebuilt-XSH bring-up evidence follows below in its own section.

## What was frozen

- Source archive `campaign/cases/fixtures/buildxsh/xsh-src.tar.gz`
  (23,344,760 B, sha256 `48f548139f1f8f88fa2d644e48a629afeecabb4680f77608eb8e6251891cc7b2`),
  extracted unchanged (`tar_rc=0`, 12,917 files).
- 24 cases (`scripts/cases.py`), 24 manifests under `manifests/` and
  `manifests/index.tsv` (see `README.md`). Manifests were listed from the
  native Mac `verification`-profile build of the pinned source
  (`cargo test --no-run --locked --profile verification -p xsh -p xsh-allocator
  -p xsh-archive -p xsh-fs -p xsh-fuzz -p xsh-net -p graviola-cpu -p xsh-registry
  -p oxish-client -p xsh-root -p xshi -p xsht --lib --bins --tests
  --message-format=json`), with `cargo metadata --locked --no-deps` at the pin
  for the member list.

## Native Mac oracle procedure and the three environmental requirements found

The upstream suites run with cwd inside the XSH checkout and assume the
build's stamped paths resolve at run time. Three procedure requirements were
discovered by failing runs and fixed in `scripts/oracle_run.sh` and
`run_suite.py` without touching any test:

1. **Checkout path short and canonical, cwd equal to it.** Test fixtures bind
   unix sockets under relative `.work/tmp/...`; with a long cwd
   (`.../action-macos-27-emulated/.work/wt/f4-01/.work/xsh-src`, 86 chars) the
   `unix_connect_stream` tests panic with `path must be shorter than SUN_LEN`.
   `runtime::eval...::lean_raw_ir_modules_are_generated_from_the_rust_schema_and_export`
   also compares generated Lean modules against `CARGO_MANIFEST_DIR`, relabeling
   the canonical checkout root; running with cwd outside the checkout (a copy)
   left an unrelabeled path in the document and reported
   `ExportedFeatures.lean` stale, and running the ignored writer produced
   byte-identical output. With source and cwd at `/private/tmp/xsh-oracle/src`
   the test passes.
2. **`TMPDIR` on a filesystem whose group is one the user belongs to, spelled
   canonically.** `xsh-archive`'s
   `special_permission_bits_are_stripped_unless_exact_modes_are_requested`
   needs a directory's setgid bit to survive `chmod`: under `/private/tmp`
   (group `wheel`, not in the user's groups) macOS strips S_ISGID (observed
   0o775 vs expected 0o2775); under `$HOME` (group `staff`) it is kept and the
   test passes. A `/private/tmp` spelling through the `/tmp` symlink also made
   `xsht::...::lint_reports_a_module_of_another_repository_only_when_it_is_selected`
   compare `/tmp/...` against `/private/tmp/...` and fail; a canonical
   `$HOME/xsh-ot` avoids both.
3. **Native build uses the checkout's own `target/` directory.** The
   `xshi_parity` PTY scenarios start the `xshi` symlink that
   `crates/xshi/tests/program.rs` creates under `$CARGO_TARGET_TMPDIR/xshi/...`;
   `xshi` finds `core/fdu.xsh` by walking ancestors of the executable
   (`crates/xshi/src/interactive/builtin.rs`). With `CARGO_TARGET_DIR` outside
   the checkout the ancestor walk never reaches the checkout's `core/`, and the
   21 `fdu` parity scenarios fail with
   `xshi: fdu: cannot find the core scripts; unpack the release's core archive in PREFIX/lib/xsh`.
   Upstream builds in the checkout (`target/`), which is what
   `oracle_run.sh` does.

Upstream test environment applied on both sides (`dev/codegen.xsh`
`test_environment()`): `XSH_CODEGEN=llvm`, `XSH_DEV_LINKER=system`. The `xsh`
`libc_hygiene` test shells out to `cargo metadata`; the runner adds the
toolchain's cargo directory to `PATH` when `cargo` is not on it.

## Native Mac oracle observations

Run environment: macOS 27.3 (26C62) arm64 (APFS, 18 CPUs, host load 85-180
from other lanes), pinned source extracted at `/private/tmp/xsh-oracle/src`,
`TMPDIR=$HOME/xsh-ot`, verification profile. `scripts/run_suite.py --mode host`
produced one `<case_id>.json` per case; the per-case `per_test` maps are the
receipt material the coordinator records through `make oracle` with
`scripts/oracle_run.sh` (which builds and runs the clean procedure below).

Development runs made while establishing the procedure (later runs supersede
earlier ones):

- run 1: long checkout cwd (`.work/.../xsh-src`), `TMPDIR=/tmp/xsh-native-tmp`;
  all 24 cases ran. Failures: 10 `unix_connect_stream` SUN_LEN panics,
  `libc_hygiene` (cargo not on PATH), `tooling-test.xsh::test_runner_cov_*`
  timeouts (2 m per-test limit under load), `stdlib/fs.xsh::test_fs_tree_metadata_install_and_locking`
  ("not a git repository": no checkout ancestor at cwd), `xsh-fuzz`
  signed-zero assertion, `xshi_parity` 22 fdu PTY timeouts (30 s step limit
  under load).
- run 2: short copy cwd (`/private/tmp/xsh-o`), `TMPDIR=/private/tmp/xsh-native-tmp`,
  all 24 cases: integration 339+3 failed+2 skipped, xshi_parity 355+22 failed
  (fdu), crate.xsh 3737+1 failed, xsht 640+2 failed+3 skipped, archive 106+1
  failed, fuzz 36+1 failed, scripts.top 5213+3 failed+4 timed_out+58 skipped,
  stdlib 1380+1 failed+215 skipped, spec 79, all other cases passed. Causes:
  cwd outside checkout (`lean_raw_ir` stale), `/private/tmp` TMPDIR (archive
  setgid, xsht lint `/tmp` vs `/private/tmp`), target dir outside checkout
  (fdu "cannot find the core scripts"), load timeouts.
- in-tree parity check (after the in-tree native build at `/private/tmp/xsh-oracle/src/target`): `xshi_parity` 375 passed + 2 failed, down from 21 fdu failures; `editor::repeated_stop_resume_preserves_command_boundaries` passes standalone, `fs::native_fs_ctrl_z_is_ignored_during_copy_and_external_job_control_still_works` fails because xshi's staged `cp -r --jobs 1` of the 4793-file fixture reaches 4534 files at the 30 s PTY step timeout on the loaded host (`xshi: no new prompt within 30s`). Both are load-induced.
- run 3: source at `/private/tmp/xsh-oracle/src` (canonical short checkout;
  `.work/xsh-src` is a symlink to it), `TMPDIR=$HOME/xsh-ot`, binaries from the
  out-of-tree build (baked paths resolve through the symlink). Results
  recorded before this report: integration 341 passed + 1 failed
  (`runtime::process::active_networking_does_not_block_process_spawn_boundaries`,
  "timed out waiting for cancellation marker"; passes standalone), 2 skipped
  (`runtime::coverage::xsh_native_tests` upstream selector skip,
  `grammar::write_lean_grammar_corpus` upstream `#[ignore]`); ambient_fs_policy
  2; symbol_plateau 1; core_compat_boundaries 14; core_compat_extra 40 + 2
  upstream `split::` skips; xshi_cli 16; xshi_parity 356 passed + 21 fdu
  failed ("cannot find the core scripts" - out-of-tree target dir; fixed by
  `oracle_run.sh`'s in-tree build); fs_transfer 85; linux_priv 0 IDs;
  crate.xsh 3737 passed + 15 ignored + 1 failed
  (`capture_reaper_admission_failure_does_not_launch_child` timeout under
  load, passes standalone); xsh-allocator 46; xsh-archive 107 (TMPDIR fix
  confirmed); xsh-fs 61; xsh-fuzz 36 passed + 1 failed (the signed-zero test
  above); xsh-net 73; graviola-cpu 2; xsh-registry 29; oxish-client 124
  passed + 5 upstream skips; xsh-root 31; xshi 360; xsht 641 passed + 3
  upstream skips; scripts.spec 79 passed; scripts.stdlib 1381 passed + 214
  upstream skips + 1 failed (`tests/xsh/stdlib/bytes_files.xsh::test_bytes_regular_file_guards_reject_special_files_without_mutation`,
  "process timed out"; passes standalone in 640 ms); scripts.top 5216 passed
  + 58 upstream skips + 4 failed, all timing-bounded: `binding-publication-readers.xsh::test_deadline_unwind_cancels_a_started_producer_after_append`
  (200 ms budget for two `sh -c` cold starts; prints `cleanup 2` instead of
  `cleanup 3`, still fails standalone while the host load is ~90),
  `process-regrouped-cancel.xsh::test_pipeline_cancellation_stops_a_regrouped_last_stage`
  (4 s block limit; passes standalone in 1.8 s), `tooling-edit-cancellation.xsh::test_fmt_cancellation_during_one_large_file_is_prompt_and_writes_no_file`
  and `...::test_lint_fix_cancellation_writes_no_file` (`done.status.exited_with(expected)`;
  both pass standalone in 1.2-1.7 s).

Per-test outcomes pinned down by these runs:

| test | native macOS 27.3 outcome | cause | action |
|---|---|---|---|
| `xsh-fuzz` `generator::tests::signed_zero_equality_witnesses_are_filled_into_generated_assertions` | fails deterministically (standalone too): `assertion failed: generated.source.contains("assert 0.0 == -0.0 == true")` | pinned-source platform difference: on Darwin the XSH float formatter prints negative zero as `-0` (verified: `print f"{-0.0}"` gives `-0`; Linux prints `-0.0`), so the generated assertion text differs | recorded as an upstream/pinned-source macOS failure; the coordinator decides admission/exclusion with upstream evidence; no test edit |
| `xsh` `runtime::process::tests::capture_reaper_admission_failure_does_not_launch_child` | passes standalone; times out only when the host is loaded | load-induced (spawn deadline) | re-run on a quiet host for the oracle receipt |
| `integration::runtime::process::active_networking_does_not_block_process_spawn_boundaries` | passes standalone; "timed out waiting for cancellation marker" in run 3 (load ~90) | load-induced | re-run on a quiet host for the oracle receipt |
| `xshi_parity::fdu::*` (21 scenarios) | fail with out-of-tree `CARGO_TARGET_DIR` ("xshi: fdu: cannot find the core scripts"); pass with the in-tree `target/` build (375/377 parity pass) | procedure (cause 3) | `oracle_run.sh` builds in-tree |
| `xshi_parity::editor::repeated_stop_resume_preserves_command_boundaries`, `xshi_parity::fs::native_fs_ctrl_z_is_ignored_during_copy_and_external_job_control_still_works` | editor passes standalone; fs times out at 30 s while `cp -r --jobs 1` of the 4793-file fixture is at 4534 files | load-induced (30 s PTY step timeout on the loaded host) | re-run on a quiet host for the oracle receipt |
| `xsh-archive` `extract::special_permission_bits_are_stripped_unless_exact_modes_are_requested` | fails under `/private/tmp` TMPDIR, passes under `$HOME` TMPDIR | macOS clears S_ISGID on a dir whose group (`wheel`) is not in the user's groups | `TMPDIR=$HOME/xsh-ot` |
| `xsh` `lean_raw_ir_modules_are_generated_from_the_rust_schema_and_export` | fails when cwd is outside the checkout, passes with cwd = checkout | test relabels the canonical checkout root | cwd = source checkout (cause 1) |
| `xsht` `lint_reports_a_module_of_another_repository_only_when_it_is_selected` | passes with canonical `TMPDIR`; fails when TMPDIR is spelled through the `/tmp` symlink | `/tmp` vs `/private/tmp` spelling | canonical `TMPDIR` |
| `tests/xsh/stdlib/fs.xsh::test_fs_tree_metadata_install_and_locking` | fails when no checkout ancestor has `.git`/`docs/SPEC.md` | runner provides the ancestor marker and `SPEC.md` at the case root | runner fix |
| `tests/xsh/binding-publication-readers.xsh::test_deadline_unwind_cancels_a_started_producer_after_append`, `tests/xsh/process-regrouped-cancel.xsh::test_pipeline_cancellation_stops_a_regrouped_last_stage`, `tests/xsh/tooling-edit-cancellation.xsh::test_fmt_cancellation_*` / `test_lint_fix_cancellation_writes_no_file`, `tests/xsh/stdlib/bytes_files.xsh::test_bytes_regular_file_guards_reject_special_files_without_mutation` | pass standalone (except the 200 ms deadline-unwind test under load); failed only in the loaded suite run (host load ~90-150) | load-induced timing (200 ms / 4 s budgets, per-test 2 m limit) | re-run on a quiet host for the oracle receipt |
| `xsht` `profile_parity::one_case_set_behaves_identically_across_supported_builds` | requires `target/release/xsh` (`cargo build --release -p xsh --bin xsh`) | not part of the verification-profile contract | removed from `xsh.suite.crate.xsht.v1` targets |

## Timing (oracle host, under load)

Measured wall clock of `run_suite.py` per case (ms from the result's
`duration_ms`), host load 85–180:

| case | native duration |
|---|---|
| `xsh.suite.rust.integration.v1` | ~255–415 s |
| `xsh.suite.rust.xshi_parity.v1` | ~338–346 s |
| `xsh.suite.crate.xsht.v1` | ~352 s |
| `xsh.suite.scripts.top.v1` | ~475 s |
| `xsh.suite.crate.xsh.v1` | ~30–73 s |
| `xsh.suite.crate.xsh-fs.v1` | ~61–119 s |
| `xsh.suite.crate.xsh-root.v1` | ~117 s |
| `xsh.suite.crate.xsh-fuzz.v1` | ~192 s |
| `xsh.suite.crate.oxish-client.v1` | ~51 s |
| `xsh.suite.scripts.stdlib.v1` | ~72 s |
| all other cases | < 30 s each |

## Guest (candidate) execution in the dev container

Container `f2-dev` (`docker --context ctrs`, ubuntu 26.04 arm64, uid 1000,
`/opt/darling-user`, loader `/work/runtime/loader/loader.py`,
`/work/runtime/compat/binary.sha256` `26f2d40f…` after the coordinator's F4-03
compat rebuild). The container is shared with the other F4 lanes and ran at
load 40–55 with two-hour `rustc` compiles of the `xsh` crate holding ~60 % CPU
each. Findings:

- Darling guest filesystem model (C probes through the loader): guest cwd is
  `/Volumes/SystemRoot/<host path>`; guest `/tmp` is the prefix's
  `private/tmp` (guest `/tmp` → `private/tmp`); a prefix `private/tmp` file is
  visible in the guest; `/Volumes/SystemRoot/...` is visible; host `/tmp/...`
  is not visible as `/tmp/...`. A first guest run after a fresh prefix costs
  ~120–300 s under this load; a second exec in the same prefix ~1 s.
- Cross-build status: `sh /tmp/f4-01/build.sh` (the `qualification/xsh/scripts/build_host.sh`
  recipe: pinned archive → `/tmp/f4-01/xsh-src`, `toolchain/zigcc`,
  `cargo +nightly-2026-11-09 build --profile verification --target
  aarch64-apple-darwin -p xsh --bins`) did not finish the `xsh` crate
  compilation within the container budget; only the F3 `release` `xsh`
  binary exists (`/tmp/xsh-src/target/aarch64-apple-darwin/release/xsh`,
  51,946,960 B). Therefore **no `xsh.suite.*` case has a guest result yet**;
  all 24 are blocked on the verification-profile cross-build in this
  container.
- Candidate argv and scripts are committed (`scripts/build_host.sh`,
  `scripts/candidate_run.sh`, `scripts/run_suite.py --mode guest`) and ready
  for the hosted ARM runners, where the build has the full runner CPU budget.

## Integration notes for the coordinator

- `campaign/cases/suite.tsv` rows (`xsh_suite` runner): one row per case with
  `oracle_argv_json` = `["sh","qualification/xsh/scripts/oracle_run.sh","<case_id>","<outdir>"]`
  and `candidate_argv_json` = `["sh","qualification/xsh/scripts/candidate_run.sh","<case_id>","<outdir>"]`
  (the evaluator renders `{outdir}` and reads `<case_id>.json` from it; the
  scripts accept `<outdir>` as the second argument).
- Shards for the 90-minute per-job cap: `rust-integration` (`xsh.suite.rust.integration.v1`,
  ~7 min native + ~5–8 min cross-build per job if uncached); `rust-compat`
  (`ambient_fs_policy`, `symbol_plateau`, `core_compat_boundaries`,
  `core_compat_extra`, `xshi_cli`, `xshi_parity`, `fs_transfer`, `linux_priv`);
  `rust-crates` (the 12 `xsh.suite.crate.*` cases); `scripts-spec`
  (`xsh.suite.scripts.spec.v1`); `scripts-top` (`xsh.suite.scripts.top.v1`);
  `scripts-stdlib` (`xsh.suite.scripts.stdlib.v1`). Heaviest single cases:
  `scripts.top` (~8 min native), `crate.xsht` (~6 min), `rust.xshi_parity`
  (~6 min), `rust.integration` (~5 min); none is near 90 min natively; guest
  times are unmeasured (F4-03 guest slowness on this container).

---

# F2-07 XSH development evidence (retained)

Development-only evidence collected on 2026-12-26 in local Docker context `ctrs` on an
arm64 macOS host (load average 40-70 during the runs). It is not hosted qualification and
changes no fixture, oracle, loader, baseline or `runtime/compat/bin` digest. The
coordinator rebuilds and commits `runtime/compat/bin/libdarwin27compat.dylib` and
`binary.sha256` on integration.

## Artifacts

| item | observed |
|---|---|
| container | `docker --context ctrs`, `f2-07-dev`, `ubuntu:26.04` arm64 |
| runtime | `/opt/darling-user` nonroot copy of nightly `darling-20261225-4f16480bc4` (cached archives from `.work/tmp/f1-02-cache`) |
| worktree base | `origin/main` `77475fc` merged into `lane/f2-07` before building |
| dylib build | `sh runtime/compat/build.sh` from this worktree, clang target `arm64-apple-macos27.0` |
| dylib sha256 | `1de6a54b41a86e05845b0f2b8ca8c13d464676c75c8d375e112ffcaa050dbf35` |
| case timeout | `--timeout 90` for the first pass, `--timeout 20` for the second pass (ledger bound) |

## Diagnosis before the fix

Both failures reproduce with the compat dylib absent, so neither is caused by
`identity.c`, `pagesize.c`, `dns.c` or `termios.c`.

1. Hanging startup (`xsh_prebuilt -V` and `xsh_prebuilt bin/xsh_smoke.xsh`, fresh or warm
   prefix): the guest `mldr` sleeps in `recvmsg` (no CPU). Frame-pointer walk with gdb
   (`/work/tests/walk3.py`, libs copied from the prefix and symbolized against their
   symbols) gave one stack: `libsystem_kernel mach_msg_trap` ← `liblaunch bootstrap_look_up2`
   ← `libsystem_notify notify_lib_init` ← `libsystem_info _si_module_static_ds` ←
   `_getpwuid_r` ← `CoreFoundation`. A minimal `CFStringCreateWithCString` probe (`cf_probe`)
   hangs the same way; `notify_register_check` (`notify_probe`) hangs on its own.
   `darlingserver` started with `DSERVER_LOG_LEVEL=debug` shows the probe's 164-byte
   `look_up2` request forwarded from the per-user launchd to the system launchd with no
   reply ever delivered to the caller's reply port; SIGUSR1 state dumps list the probe
   thread in `activeCall=dserver_callnum_mach_msg_overwrite` for tens of seconds. A step
   probe (`step_probe`) shows `vproc_mig_lookup_per_user_context` returning 0 and a per-user
   launchd port, then `vproc_mig_look_up2` on that port never returning.
2. `spawn: Not a directory (os error 20)` for `process.run`, `run.capture` and `spawn run`
   in `xsh_subprocess.xsh` and `xsh_concurrency.xsh`. A trace interposer on
   `posix_spawn`/`posix_spawn_file_actions_*` showed no `posix_spawn` call: the error comes
   from XSH's inherited-descriptor scan, `rustix::fs::open("/dev/fd", O_RDONLY|O_DIRECTORY|
   O_CLOEXEC|O_NOFOLLOW)`. A probe (`devfd_probe`) shows guest `/dev/fd` is a symlink to
   `/proc/self/fd` in Darling, `lstat` mode 120777, and the `O_NOFOLLOW` open fails with
   errno 20 while the same open without `O_NOFOLLOW` succeeds.

## Case commands

Each case runs in its own fresh case directory under `/tmp/case-<case-id>-<pid>` with a
pre-created prefix, driven by `verify_cases.py` (`LOADER_TIMEOUT` selects `--timeout`):

```sh
docker --context ctrs cp runtime/compat/bin/libdarwin27compat.dylib \
  f2-07-dev:/work/runtime/compat/bin/libdarwin27compat.dylib
docker --context ctrs cp runtime/loader/loader.py f2-07-dev:/work/runtime/loader/loader.py
docker --context ctrs exec -u 1000:1000 f2-07-dev \
  env LOADER_TIMEOUT=90 python3 /work/verify_cases.py
```

The script creates `$case_dir/.home` and `$case_dir/.tmp`, copies `/work/fixtures/bin`
(and `malformed`), runs `darling prefix create` with `DARLING_NONROOT=1`, then

```sh
env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin LANG=C.UTF-8 \
  HOME=$case_dir/.home TMPDIR=$case_dir/.tmp \
  python3 /work/runtime/loader/loader.py --runtime-root /opt/darling-user \
    --case-dir $case_dir --timeout 90 --mode nonroot -- ./bin/xsh_prebuilt bin/xsh_smoke.xsh
```

and compares exit code, stdout and stderr byte-for-byte with
`campaign/cases/oracle/<case>.json`.

## Results (observed vs oracle, `--timeout 90`)

Wall time is the loader invocation (`darling exec` + `darling shutdown`), after prefix
creation.

| case | loader rc | elapsed | observed stdout sha256 | oracle stdout sha256 | stderr | match |
|---|---|---|---|---|---|---|
| `cli.xsh.prebuilt_smoke.v1` | 0 | 13.00 s | `81abdbaf1dbf0a66b3a6edc803f7a653f84414e6b9e5fda1893c6b20ad1ed481` | `81abdbaf1dbf0a66b3a6edc803f7a653f84414e6b9e5fda1893c6b20ad1ed481` | empty (`e3b0c442…`) | yes |
| `cli.xsh.fs_workload.v1` | 0 | 12.63 s | `6a39b667df3b57d6678e34a16922c4d48e419f88bbcb06e1b0c2470411fae82b` | `6a39b667df3b57d6678e34a16922c4d48e419f88bbcb06e1b0c2470411fae82b` | empty | yes |
| `cli.xsh.subprocess.v1` | 0 | 12.49 s | `df87b54248595b9257f7b2ce65da86cd2efc4c936749a045dbaae8323deb33f8` | `df87b54248595b9257f7b2ce65da86cd2efc4c936749a045dbaae8323deb33f8` | empty | yes |
| `cli.xsh.concurrency.v1` | 0 | 12.85 s | `25d3387639f7a9b225dc6cfd8beeb832760edcff821113506a77ae3b51f093e3` | `25d3387639f7a9b225dc6cfd8beeb832760edcff821113506a77ae3b51f093e3` | empty | yes |
| `cli.xsh.network.v1` | 0 | 14.19 s | `5348f3c687838c24b32f75531b301b4b2550e39a5b7922b80d39b3a2aaf37bcd` | `5348f3c687838c24b32f75531b301b4b2550e39a5b7922b80d39b3a2aaf37bcd` | empty | yes |
| `cli.macho.hello.v1` (accepted F1) | 0 | 11.57 s | `26a4759ec4ba0104c99fb85f99cf69be761aaa5a019bfc4dd717cc184b30d439` | `26a4759ec4ba0104c99fb85f99cf69be761aaa5a019bfc4dd717cc184b30d439` | empty | yes |
| `cli.fs.mmap.v1` (accepted F2) | 0 | 10.50 s | `5979d69c5d75c61b773bf5bcff4f2e47bc2a4113af3caf4fc30466e988523d33` | `5979d69c5d75c61b773bf5bcff4f2e47bc2a4113af3caf4fc30466e988523d33` | empty | yes |

The two accepted cases replay with argv `one`, `two three`, `` (hello) and no arguments
(mmap) from the merged compat dylib that adds `xsh.c`.

## Ledger timeout (`--timeout 20`)

Second pass at the ledger bound of 20 s, same fresh-case command with
`LOADER_TIMEOUT=20`:

| case | loader rc | elapsed | match |
|---|---|---|---|
| `cli.xsh.prebuilt_smoke.v1` | 0 | 14.48 s | yes |
| `cli.xsh.fs_workload.v1` | 0 | 14.68 s | yes |
| `cli.xsh.subprocess.v1` | 0 | 12.10 s | yes |
| `cli.xsh.concurrency.v1` | 0 | 11.45 s | yes |
| `cli.xsh.network.v1` | 0 | 17.55 s | yes |

The elapsed column includes Darling's ~5 s shutdown after the guest exits, so the guest wait
itself is ~6-13 s on this loaded host and inside the 20 s ledger bound. `cli.xsh.network.v1`
is the slowest and leaves the least margin on a loaded host; hosted runners are expected to
be faster, but the coordinator should weigh this when fixing the ledger timeout.

Two cases that exercise the other compat sources in the merged dylib were replayed with the
same `--timeout 20` build of `libdarwin27compat.dylib`:

| case | loader rc | elapsed | match |
|---|---|---|---|
| `cli.identity.alias_policy.v1` | 0 | 12.06 s | yes |
| `cli.process.pty.v1` | 0 | 9.82 s | yes |

## Notes for integration

- `runtime/compat/src/xsh.c` is the only source change. It interposes `getpwuid_r`,
  `getpwuid`, `getpwnam_r`, `getpwnam`, `open` and `openat` in the flat namespace.
- The dev container ran non-root only (`unshare --user --map-root-user` is refused by
  Docker's seccomp profile), so rootless mode was not exercised.
- Probe sources used for diagnosis lived in the scratch directory, not the repo; the
  observations above are reproducible with the commands described in each item.

---

# F4-18 XSH revision advance (2026-12-29/30, epoch darwin27.3.1-26C91)

Re-pin of the frozen XSH corpus from `cbfcff17` to `df05e890cc1d518343944e3108c311a11b852ac7` (the
first `laputa-systems/xsh` `origin/master` commit containing PR #1815 `edb2fe3e1`), together with
the oracle epoch advance `darwin27.3-26C62` → `darwin27.3.1-26C91`. Full old-vs-new comparison:
`campaign/preflight/xsh-revision-cbfcff17-to-df05e890.md` and
`campaign/preflight/oracle-epoch-darwin27.3-26C91.md`; provenance:
`campaign/provenance/repin-delta-xsh-rev.md`.

## Freeze at the new revision

- Source archive `campaign/cases/fixtures/buildxsh/xsh-src.tar.gz`: 23,730,669 B, sha256
  `8786d24b3b0d3221812372c4093e9c28d6e6aa33ef24c9bb3b2a24b26ecea89a`, generated with
  `git -C ~/repos/laputa-systems/xsh archive --format=tar df05e890cc1d518343944e3108c311a11b852ac7 | gzip -n`.
- Native macOS verification-profile build at `/private/tmp/xsh-oracle/src` (same three procedure
  requirements as above) and `collect_manifests.py` produced the 24 manifests (test IDs 13,106 →
  13,263). `xsht` 656, `scripts.top` 5291, `scripts.stdlib` 1659, `crate.xsh` 3795,
  `rust.integration` 360; see the comparison doc for every added/removed ID.
- Release fixture `campaign/cases/fixtures/release/xsh-release-df05e890cc1d518343944e3108c311a11b852ac7-aarch64-apple-darwin`
  (24,125,232 B, sha256 `a29bebb59a5aa36ec421da1237a5b415a64cf18faafe3b0979cbeae4cd6709c5`), built
  in the Linux arm64 dev container with `qualification/release/build-release.sh` +
  `package-release.py` from the exact `df05e890` tree; strict closure audit clean (xsh 364 imports,
  xsht 343 imports, 0 dynamic-lookup, allowlists unchanged 14/23/0).

## F4-18 procedure finding: in-tree `.work/tmp` group

`xsht::test::tests::native_test_root_clears_inherited_setgid_without_changing_access` (new in the
new revision) creates its scratch directory under `CARGO_MANIFEST_DIR/../../.work/tmp`, i.e. the
checkout's in-tree `.work/tmp`, and chmods a directory to `0o2755` expecting `S_ISGID` to survive.
The canonical checkout `/private/tmp/xsh-oracle/src` lives under `/private/tmp` whose group is
`wheel`, not in the oracle user's groups, so macOS stripped `S_ISGID` (observed `0o755` vs expected
`0o2755`; standalone run confirms). This is the same macOS property as requirement 2 above (`TMPDIR`
in a directory whose group the user belongs to), now surfaced on the in-tree scratch.
`oracle_run.sh` now sets the group of `<checkout>/.work/tmp` to the user's primary group (and
`chmod g+s`) before running, which makes the test pass on the oracle host (re-recorded receipt:
653 passed / 3 skipped / 0 failed). No source or test is edited.

## XSH-781/XSH-782 revision advance — procedure findings (2027-01-02, oracle host sentry)

The `df05e890` → `c7b600606` revision re-freeze re-ran the native procedure on `sentry` (macOS
27.3.1 26C91; the oracle host `oracle` was unreachable and the owner approved the re-pin,
`campaign/preflight/oracle-epoch-repin-sentry.md`). The 24 manifests were listed from the native
`verification`-profile build of `campaign/cases/fixtures/buildxsh/xsh-src.tar.gz` (24,142,661 B
sha256 `43a97c37…`) at `/private/tmp/xsh-oracle/src`, `XSH_CODEGEN=llvm` `XSH_DEV_LINKER=system`,
`TMPDIR=$HOME/xsh-ot`, `CARGO_BUILD_JOBS=6`. Two procedure findings:

1. **mtime-stale rebuild after re-extracting a `git archive` tree.** `git archive` stamps every
   file with the commit time. Extracting the new tree over the existing
   `/private/tmp/xsh-oracle/src` checkout (whose `target/` was built later, 18:06 PST) left the
   13 files changed between `941d713b5` and `c7b600606` older than the cargo fingerprints, and
   `cargo build` reported the old `xsh`/`xsht` products fresh in 0.2 s. `git archive` has no
   `tar --touch`; touch the changed files (or extract into a clean directory) before rebuilding.
   After touching the 13 paths the rebuild compiled `xsh` and the test binaries and the
   manifests/listing came from the new tree (test IDs 13270 → 13414).
2. The `c7b600606` revision links `-framework Hypervisor` (the `darwin.hv` module): the strict
   dist link on the Linux container first failed with `error: unable to find system framework
   "Hypervisor"`. `toolchain/relink/symbols/Hypervisor.txt` (21 `hv_*` symbols), its generated
   stub and the `check-closure.py` / `EXPECTED_ALLOWLIST` entries were added; the rebuilt
   `xsh` dist binary imports exactly those 21 Hypervisor symbols with 0 dynamic-lookup imports.
   See `campaign/preflight/xsh-revision-df05e890-to-c7b60060.md`.
