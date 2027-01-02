# Workflow qualification — fleet CLI consumers on the emulated runtime

Date: 2027-01-02. Authority: principal steering of 2027-01-02 (stop requiring universal Darwin
fidelity before admitting individual production workloads; qualify actual fleet CLI consumers whose
macOS workflow does not touch APFS filename semantics or the six-process login session, using the
emulated runtime, and open the adoption path as independent tickets).

This record qualifies individual consumer workflows on the pinned emulated runtime release
`runtime-dev-c6606824` (`laputa-systems/darling` `c6606824b4a9e3a71f634e32f1a4edae47c3e7c2`, the
default of `action.yml` at main `c56ec6b`). The evidence base for the runtime is the default-action
matrix run 53138769285 on main `cfe142b`: 98/100 flake-free on `ubuntu-26.04-arm` (top-level scripts
5233/0/58, stdlib 1428/0/231, xshi parity 377/0/0, crate.xsh 3777/1/17, integration 358/0/2); the
only non-pass IDs are `usr.suite.hook_release.v1` and the known APFS name-length `crate.xsh` test.

Adoption does not wait on F4's 100-gate. F4 comprehensive qualification is not a prerequisite for
any consumer listed here: the emulated-runner qualification of that consumer's own workflow is the
evidence, and adoption proceeds independently of F4's remaining gaps (`usr.suite.hook_release.v1`
six-process login-session policy and the `crate.xsh` APFS name-length test).

## Selected consumers

Candidates came from `campaign/inventory/classifications.tsv` rows classified
`platform_dependency=headless_runtime` and `classification=headless_runtime`. Each consumer's
actual workflow, Makefile, Cargo manifest and test code were read at the pinned commit before
selection.

| consumer | pin | native macOS leg | workload |
|---|---|---|---|
| `laputa-systems/hi-lite` | `18336abf64ce2212681bfb38fbba616f0424b446` | `.github/workflows/ci.yml` job `test` (`make test` = `cargo test --locked`) | dependency-free syntax-highlighting library; fixture/golden tests |
| `laputa-systems/jaq` | `f3b3d9500f038bd0956d53a0dc110553c3acfd91` | `.github/workflows/release.yml` job `build` (`cargo test --workspace --locked`) | jq-compatible JSON CLI workspace tests |
| `laputa-systems/rustybench` | `84abc67f6d1acdf0298b6ab0d0e28c0f8a837613` | `.github/workflows/ci.yml` job `test` (`make test` = bench driver + `cargo test --locked`) | benchmark-runner CLI; unit tests plus collector acceptance harness |
| `laputa-systems/srv` | `940a8d84a8c9f9edaacb8ff84bcb20be39a5616a` | `.github/workflows/release.yml` job `build` (`make test-ci TARGET=aarch64-apple-darwin` = `cargo test --quiet --release`) | static HTTP file-browser CLI; unit and loopback CLI tests |

Rejected candidates (read at local checkouts before selection):

- `joshuarli/view` — `tests/ui_parity.rs` uses `objc2_app_kit`/`objc2_foundation` (Apple-only
  frameworks).
- `joshuarli/loc` — `tests/cli.rs` shells out to `git`, unavailable in the guest image without an
  extra staged Darwin tool tree.
- `joshuarli/lz` — `tests/parity` requires a staged fixture setup (`make parity-setup`) and
  `/proc` supervisor helpers; not a plain cargo test.
- `joshuarli/yt`, `laputa-systems/e`, `laputa-systems/fz` — PTY contract tests, e2e PTY harness, and
  `python3` child processes respectively; outside a plain cargo/make test.
- `joshuarli/shck` — the macOS leg is the release workflow (`make release`, tests only on Linux).
- `laputa-systems/fz`, `laputa-systems/expat-parity`, `laputa-systems/smolith` — external `python3`
  children, large differential suites with `sysctl`/proc probes, and async network suites
  respectively; higher-risk and unnecessary for the first qualification.
- `joshuarli/bt` — a substantial local-network torrent simulator suite; left for a later
  independent ticket.

## Runtime and runner mechanics

The reusable workflow is `.github/workflows/workflow-qualify.yml` (also dispatched by PR path
changes). It runs on GitHub-hosted `ubuntu-26.04-arm` and uses the composite action in this
repository, which installs the pinned runtime release and exposes `macos27 run`:

1. `qualification/workflow/run_consumer.xsh setup` (through pinned `tools/xsh-run`) runs
   `toolchain/setup_cross.sh` (Zig 0.17.1 and Rust `nightly-2026-11-09` with
   `aarch64-apple-darwin`).
2. `qualification/workflow/run_consumer_lib.xsh` copies the pinned checkout to
   `/tmp/wq/<consumer>/src` and cross-builds every test executable with:
   `cargo test <pinned args> --no-run --target aarch64-apple-darwin --message-format=json`,
   `RUSTC`/`PATH` from the consumer's pinned toolchain (`nightly-2026-11-09`),
   `CARGO_TARGET_AARCH64_APPLE_DARWIN_LINKER=toolchain/zigcc`,
   `CC_aarch64_apple_darwin=toolchain/zigcc`, `RUSTFLAGS="-C debuginfo=0"`,
   `MACOSX_DEPLOYMENT_TARGET=27.0`, and `--config 'env.SDKROOT.value='' 'env.SDKROOT.relative=false'`
   so the consumer's committed `rust-lld` darwin-sdk settings do not override the pinned Zig
   linker. Direct toolchain binaries avoid the rustup proxy selecting the default stable rustc.
3. The build tree stays at `/tmp/wq/<consumer>` on the host and the case directory is
   `/tmp/wq/case/<consumer>` (one prefix per consumer). A small compiled Mach-O runner shim
   (`bin/wq_run`, built with the pinned Zig) runs inside the guest under `macos27 run`, creates the
   guest symlink `/private/tmp/wq -> /Volumes/SystemRoot/tmp/wq` (the host `/Volumes/SystemRoot -> /`
   bridge makes this resolve to the host build tree), changes to the package manifest directory
   passed in `WQ_CWD`, and execs the staged test binary by its guest-visible absolute path. This
   keeps both the absolute paths Cargo bakes into `CARGO_MANIFEST_DIR`/`CARGO_BIN_EXE_*` and the
   cargo test working directory resolvable in the guest. (Staging files directly under
   `<prefix>/private/tmp` does not survive Darling's copy-mode prefix refresh; the F4 guest
   filesystem probe run 52102266519 recorded that path being cleared before every guest start.)
4. Every test executable runs from the case directory as
   `macos27 run --timeout 900 --env WQ_CWD=/Volumes/SystemRoot/tmp/wq/<consumer>/src/<package> -- ./bin/wq_run ./bin/<key> --test-threads=1`
   (one shared prefix per consumer); libtest output is parsed per test ID (`<key>::<test>`) and
   custom harnesses (`harness = false`, output with no libtest rows or summaries) are recorded in
   `custom_harnesses` by exit status: a nonzero exit or timeout adds `<key>::custom-harness` to
   `failed_ids` and fails the result. None of the qualified consumers has a custom-harness test
   target (`hi-lite`'s only `harness = false` is a `[[bench]]`; `jaq` and `srv` have none;
   `rustybench`'s collector harness belongs to the excluded consumer).
5. When the consumer row sets `doctests` (`CONSUMER_DOCTESTS` or the workflow_call `doctests`
   input), `qualify` also runs
   `cargo test <cargo_test_args> --doc --target aarch64-apple-darwin --no-fail-fast --config "env.SDKROOT.value=''" --config "env.SDKROOT.relative=false"`
   with `CARGO_TARGET_AARCH64_APPLE_DARWIN_RUNNER=/tmp/wq/case/<consumer>/bin/wq_target_runner`,
   the pinned cross-toolchain environment (`RUSTC`, `RUSTDOC`, `RUSTFLAGS=-C debuginfo=0`,
   `MACOSX_DEPLOYMENT_TARGET=27.0`, `CARGO_TARGET_DIR=/tmp/wq/<consumer>/target`, the zigcc
   linker), and a 2700 s timeout; stdout/stderr are saved as `logs/doctests.stdout` and
   `logs/doctests.stderr`. The pinned nightly (`cargo 1.102.0-nightly`) always enables doctest
   cross-compiling: rustdoc compiles each doctest as its own Mach-O ARM64 executable in a
   temporary directory and invokes the configured target runner with the crate's package directory
   as the working directory. The runner script stages the executable into the case directory
   (`bin/wq_doctest.<pid>`; `macos27 run` rejects guest arguments outside the case directory),
   maps the host package directory to the guest as `WQ_CWD=/Volumes/SystemRoot$(pwd -P)`, and
   execs `macos27 run --runtime-root ... --mode auto --timeout <timeout> --env WQ_CWD=... -- ./bin/wq_run ./bin/wq_doctest.<pid> "$@"`
   under the same pruned guest environment as step 4. Doctest output is ordinary libtest output
   (`test <path> - (line N) ... ok` with one `test result:` summary per crate); tests are stored
   in `tests` with the prefix `doctests::` and counted in `counts`, summaries are recorded in the
   `guest_runs` entry keyed `doctests`, and the `cargo test --doc` argv is recorded in that
   entry's `argv`. A nonzero `cargo test --doc` exit or timeout fails the result. Set `doctests`
   only for consumers that have library doctests: `cargo test --doc` on a binary-only package
   (`srv`) exits 101 with `error: no library targets found`, while a library with no doctests
   produces a clean `0 passed` summary.
6. Failure propagation: a build exit code other than 0 (or zero test executables produced), any
   libtest guest run with a nonzero exit/timeout or with **any** summary whose result is not `ok`
   or whose `failed` count is nonzero, any custom harness with a nonzero exit/timeout, and any
   test recorded in `failed_ids` (including `doctests::` and `<key>::custom-harness` IDs) make
   the result `fail`; `qualify` returns 1, `run_consumer.xsh qualify` exits 1, the workflow step
   `Run consumer tests under the emulated runtime` fails, and the `qualify`/`qualify_consumer`
   job concludes failure while `Upload qualification result` still uploads the result artifact
   (`if: always()`).
7. Per-consumer result JSON, raw logs (`build.jsonl`, `build.stderr`, `<key>.stdout/.stderr`,
   `doctests.stdout/.stderr`), build JSON and digests are uploaded as
   `workflow-qualify-<consumer>-<run_id>`.

Local validation without GitHub: `xsht check qualification/workflow/*.xsh`,
`xsht lint --only exact qualification/workflow/*.xsh`, `xsh qualification/workflow/test_run_consumer.xsh`,
the repository-pinned runtime
(`sh tools/xsh-run aarch64-apple-darwin tools/xsh-runtime.lock qualification/workflow/test_run_consumer.xsh`)
and the pinned musl runtime on the Linux runner
(`sh tools/xsh-run aarch64-unknown-linux-musl tools/xsh-runtime.lock qualification/workflow/test_run_consumer.xsh`).
The unit tests are run in the workflow's `Select consumers` job.

Native comparison: the suites were run natively on this Apple Silicon macOS 27.3.1 (26C91) host at
the same pinned commits with each repository's pinned nightly-2026-11-09 toolchain (`cargo test
--locked` / `cargo test --workspace --locked` / `cargo test --release --locked`; synthetic
`rust-lld` settings overridden by `CARGO_TARGET_AARCH64_APPLE_DARWIN_LINKER=cc RUSTFLAGS="-C
debuginfo=0"`). Consumer CI logs were not fetched; the native commands and profiles below come from
the consumers' workflows and Makefiles at the pinned commits.

| consumer | native macOS libtest/unit result | native custom harness | native doctests |
|---|---|---|---|
| `hi-lite` | 151 passed, 0 failed, 1 ignored (118 lib, 24 api, 8 diff, 1 golden, 1 ignored xsh_lang registry test) | none | 0 |
| `jaq` | 386 passed, 0 failed, 0 ignored across workspace test executables | none | 2 passed (`jaq-core/src/lib.rs` example and `jaq-core/src/load/mod.rs` `load::parse` example) |
| `rustybench` | 138 passed, 0 failed, 5 ignored (103 lib + 35 bin) | `collector`: passed | 84 passed |
| `srv` | 92 passed, 0 failed, 0 ignored (82 bin unit, 9 cli, 1 help; release profile) | none | 0 (bin-only crate) |

### Exact commands

Per consumer the workflow runs `qualification/workflow/run_consumer.xsh qualify` with
`CONSUMER=<name>`, `LAUNCHER=<action>/launcher/macos27`, `RUNTIME_ROOT=<action runtime root>`;
the build command recorded in each result JSON is:

```sh
RUSTC=<pinned-toolchain>/bin/rustc \
RUSTC_WRAPPER= CARGO_BUILD_RUSTC_WRAPPER= RUSTC_WORKSPACE_WRAPPER= \
RUSTFLAGS="-C debuginfo=0" MACOSX_DEPLOYMENT_TARGET=27.0 \
CARGO_TARGET_AARCH64_APPLE_DARWIN_LINKER=toolchain/zigcc \
CC_aarch64_apple_darwin=toolchain/zigcc AR_aarch64_apple_darwin=/usr/bin/ar \
CARGO_TARGET_DIR=/tmp/wq/<consumer>/target CARGO_INCREMENTAL=0 \
cargo test <cargo_test_args> --no-run --target aarch64-apple-darwin --message-format=json \
  --config "env.SDKROOT.value=''" --config "env.SDKROOT.relative=false"
```

(`cargo_test_args` is `--locked` for hi-lite, `--workspace --locked` for jaq and `--release --locked`
for srv; the rustybench attempt used `--locked`.) Every test executable then runs as:

```sh
macos27 run --runtime-root /opt/darling --mode auto --timeout 900 \
  --env WQ_CWD=/Volumes/SystemRoot/tmp/wq/<consumer>/src/<package> \
  -- ./bin/wq_run ./bin/<key> --test-threads=1
```

from `/tmp/wq/case/<consumer>`; the shim sets the test working directory to the package manifest
directory, matching `cargo test`. Consumers with `doctests: true` also run:

```sh
RUSTDOC=<pinned-toolchain>/bin/rustdoc \
CARGO_TARGET_AARCH64_APPLE_DARWIN_RUNNER=/tmp/wq/case/<consumer>/bin/wq_target_runner \
RUSTC=<pinned-toolchain>/bin/rustc \
RUSTFLAGS="-C debuginfo=0" MACOSX_DEPLOYMENT_TARGET=27.0 \
CARGO_TARGET_AARCH64_APPLE_DARWIN_LINKER=toolchain/zigcc \
CC_aarch64_apple_darwin=toolchain/zigcc AR_aarch64_apple_darwin=/usr/bin/ar \
CARGO_TARGET_DIR=/tmp/wq/<consumer>/target CARGO_INCREMENTAL=0 \
cargo test <cargo_test_args> --doc --target aarch64-apple-darwin --no-fail-fast \
  --config "env.SDKROOT.value=''" --config "env.SDKROOT.relative=false"
```

and each doctest executable is launched through the generated target runner script as:

```sh
cd /tmp/wq/case/<consumer>
env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
  HOME=/tmp/wq/case/<consumer>/.home TMPDIR=/tmp/wq/case/<consumer>/.tmp LANG=C.UTF-8 \
  <launcher> run --runtime-root <runtime_root> --mode auto --timeout 900 \
  --env WQ_CWD=/Volumes/SystemRoot<package-dir> -- ./bin/wq_run ./bin/wq_doctest.<pid> "$@"
```

The workflow itself is dispatched with
`gh workflow run workflow-qualify.yml -R laputa-systems/action-macos-27-emulated --ref <sha> -f consumers=all`,
or by any pull request touching `.github/workflows/workflow-qualify.yml` or `qualification/workflow/**`.
Local checks without GitHub:
`xsht check qualification/workflow/*.xsh`, `xsh qualification/workflow/test_run_consumer.xsh`,
and `sh tools/xsh-run aarch64-apple-darwin tools/xsh-runtime.lock qualification/workflow/test_run_consumer.xsh`.

## Exact consumer test contract

The reusable workflow reproduces each consumer's native macOS test contract: the same test
selection, cargo profile, doctests, custom-harness handling and failure propagation. Native
commands were read from the consumers' workflows and Makefiles at the pinned commits (the srv
native command is `make test-ci TARGET=aarch64-apple-darwin` = `cargo test --quiet --release`,
release profile; jaq's is `cargo test --workspace --locked` in `release.yml` job `build`, dev
profile, 2 doctests in `jaq-core`).

| consumer | pin | native command | profile | native doctests | native custom harness | emulated inputs | hosted exact-contract evidence |
|---|---|---|---|---|---|---|---|
| `hi-lite` | `18336abf64ce` | `.github/workflows/ci.yml` job `test`: `make test` = `cargo test --locked` | dev | 0 | none (`harness = false` is a `[[bench]]`, not a test target) | `cargo_test_args: '--locked'`, `doctests: false` | self-test run `53283397334` (artifact `workflow-qualify-hi-lite-53283397334`): 151 / 0 / 1 (152 total) == native |
| `jaq` | `f3b3d9500f03` | `.github/workflows/release.yml` job `build`: `cargo test --workspace --locked` | dev | 2 (`jaq-core/src/lib.rs` example, `jaq-core/src/load/mod.rs` `load::parse` example) | none | `cargo_test_args: '--workspace --locked'`, `doctests: true` | self-test run `53283397334` (artifact `workflow-qualify-jaq-53283397334`): **388 passed / 0 failed / 0 ignored** = 386 libtest + 2 doctests == native 386 + 2 |
| `srv` | `940a8d84a8c9` | `.github/workflows/release.yml` job `build`: `make test-ci TARGET=aarch64-apple-darwin` = `cargo test --quiet --release` | release | 0 (bin-only crate; `cargo test --doc` would fail `no library targets found`) | none | `cargo_test_args: '--release --locked'`, `doctests: false` | self-test run `53283397334` (artifact `workflow-qualify-srv-53283397334`): 92 passed / 0 failed / 0 ignored == native |
| `rustybench` | `84abc67f6d1a` | `.github/workflows/ci.yml` job `test` (`make test` = bench driver + `cargo test --locked`) | dev | 84 | `collector` | not run (excluded: collector aborts on guest TLS alignment; AMAC-76 does not re-qualify it) | n/a |

Failure propagation is proved at two levels: the runner unit tests cover failed libtest rows,
failed summaries across multiple summaries per run, custom-harness nonzero exit/timeout, and
doctest failure IDs; hosted negative run `53283397334` (job `Qualify jaq-negative` 165011084192)
calls the reusable workflow at branch commit `63b269a0` with
`cargo_test_args: '--workspace --locked -p no-such-package'` and its `Qualify jaq-negative` job
concludes **failure** with `result=fail`, `error=cross-build failed`, build rc 101 and the
artifact `workflow-qualify-jaq-negative-53283397334` still uploaded. The candidate-table jobs in
this repository (`Qualify hi-lite`, `Qualify jaq`, `Qualify srv`) now run these exact contract
rows from `qualification/workflow/consumers.tsv` (`srv` release profile, `jaq` doctests), so a
pull request touching the workflow exercises the exact contract too. Hosted result JSONs for run
53283397334 are committed under `campaign/preflight/workflow-qualification-runs/53283397334/`
(`hi-lite.json`, `jaq.json`, `srv.json`, `jaq-negative.json`); the result schema stays
`action-macos-27.workflow-qualification.v1` with additive top-level `doctests` and per-`guest_runs`
`argv` fields.

## Qualification results

Hosted qualification runs on GitHub-hosted `ubuntu-26.04-arm` for PR #128:

- **53235504528** (head `51cc9a8c`): first end-to-end pass for `hi-lite` (151 / 0 / 1) and `srv`
  (92 / 0 / 0). `jaq` passed 384 and failed 2 (`jaq-golden::mods`, `jaq-golden::rawfile`) because the
  guest working directory was not the package manifest directory (relative fixtures `tests/mods`,
  `tests/256.bin`). `rustybench` failed its collector harness on TLS alignment. Results are
  committed under `campaign/preflight/workflow-qualification-runs/53235504528/`.
- **53236176550** (head `0f4dbb0c`, with the `wq_run` shim setting the working directory to the
  package manifest directory via `WQ_CWD`): `jaq` passes 386 / 0 / 0 and `srv` passes 92 / 0 / 0
  (their artifacts were downloaded when the jobs completed; the workflow run was then cancelled when
  the PR head advanced to the documentation/ticket commit). `hi-lite` stayed queued on hosted runner
  capacity and its measured pass is the 53235504528 job (the cwd shim does not change its absolute
  `CARGO_MANIFEST_DIR` fixture resolution). Results are committed under
  `campaign/preflight/workflow-qualification-runs/53236176550/`.

Every consumer job installed the default pinned runtime (`runtime-dev-c6606824`, provenance marker
sha256 `16df02cdf648…`), installed the pinned cross toolchain through `run_consumer.xsh setup`,
cross-built its test executables and ran each through `macos27 run` via the `wq_run` shim, uploading
`workflow-qualify-<consumer>-<run_id>`.

| consumer | pin | result | libtest passed/failed/ignored | custom harness | build ms | guest ms | native macOS comparison | evidence |
|---|---|---|---|---|---|---|---|---|
| `laputa-systems/hi-lite` | `18336abf64ce` | **pass** | 151 / 0 / 1 (152 total; 118 lib, 24 api, 8 diff, 1 golden, 1 ignored xsh_lang) | none | 12109 | 30162 | identical: 151 / 0 / 1 | `workflow-qualify-hi-lite-53235504528` |
| `laputa-systems/srv` | `940a8d84a8c9` | **pass** | 92 / 0 / 0 (82 bin unit, 9 cli, 1 help) | none | 17461 | 22084 | identical: 92 / 0 / 0 | `workflow-qualify-srv-53236176550` |
| `laputa-systems/jaq` | `f3b3d9500f03` | **pass** | 386 / 0 / 0 (workspace across 20 test executables) | none | 19242 | 118419 | 386 libtest matched native; that run predates guest doctests (see the exact-contract runs below) | `workflow-qualify-jaq-53236176550` |
| `laputa-systems/rustybench` | `84abc67f6d1a` | **fail (not qualified)** | 138 / 0 / 5 (143 total) | `rustybench-collector`: rc 101 (aborted) | 19566 | 28283 | libtest identical: 138 / 0 / 5; native collector passed | `workflow-qualify-rustybench-53235504528` |

### Fixed failure: `jaq` golden tests needed the package working directory

The first hosted `jaq` run (53235504528) passed 384 of 386 tests. `jaq-golden::mods` and
`jaq-golden::rawfile` panicked at `jaq/tests/golden.rs:13` (`assertion failed:
output.status.success()`) because the binary ran with the guest working directory at the case
directory instead of `jaq/`; the fixtures are relative (`tests/mods`, `tests/256.bin`). `wq_run` now
chdirs to the package manifest directory passed in `WQ_CWD`, and run 53236176550 passes 386 / 0 / 0.

### Failure: `rustybench` collector harness aborts on guest TLS alignment

The three libtest executables match native macOS exactly (138 passed, 0 failed, 5 ignored). The
custom `rustybench-collector` acceptance harness fails with exit 101: its child
`rustybench --bench --format json --sample-count 1 --sample-size 1` aborts under Rust's
misaligned-pointer check:

```
thread 'main' panicked at src/alloc.rs:331:28:
misaligned pointer dereference: address must be a multiple of 0x10 but is 0x50b0040f8
```

`CURRENT_THREAD_INFO` is a `thread_local!` holding `UnsafeCell<Option<ThreadAllocInfo>>`, and
`ThreadAllocInfo` embeds `AllocTally`, declared `#[repr(C, align(16))]` in `src/alloc.rs:423`, so
the thread-local requires 16-byte alignment. Darling's guest TLS returns an 8-byte-aligned address
for it (`0x…0f8`). This is an emulated-runtime TLS alignment gap, not an APFS filename or
login-session dependency, and not a reason to block the other three consumers. `rustybench` is
therefore excluded from the qualified set and from the final consumer table; re-qualify it once the
runtime returns aligned TLS storage. Its qualification evidence is retained above.


## Adoption path

Each consumer's workflow change is an independent ticket; none waits on F4's 100-gate. The
reusable workflow surface is AMAC-74 (closed; see the hosted validation below). The shared
recipe is:

- Keep the Linux-native jobs unchanged.
- Replace the native macOS test execution leg with a caller job that calls
  `laputa-systems/action-macos-27-emulated/.github/workflows/workflow-qualify.yml@<action-sha>`,
  passing `consumer`, `repository`, `commit: ${{ github.sha }}` and the consumer's
  `cargo_test_args`. Pin `<action-sha>` to a commit SHA from this repository's history, never a
  branch.
- Keep any native macOS leg that builds or signs native-only artifacts (for example `srv` and `jaq`
  release binaries) as a native residual until that release path is separately qualified; native
  test execution is not required for either.

### Reusable workflow interface

`workflow-qualify.yml` keeps the `workflow_dispatch` and `pull_request` candidate-table path
(`prepare` + `qualify` over `qualification/workflow/consumers.tsv`) and adds `on.workflow_call`:

| input | type | required | default | meaning |
|---|---|---|---|---|
| `consumer` | string | yes | | artifact label: builds `results/<consumer>` and `workflow-qualify-<consumer>-<run_id>` |
| `repository` | string | yes | | consumer repository `OWNER/NAME` |
| `commit` | string | yes | | consumer commit (40-hex SHA or ref) to check out; consumer lanes pass `${{ github.sha }}` |
| `cargo_test_args` | string | no | `--locked` | arguments passed to `cargo test` for test executables and doctests (hi-lite `--locked`, jaq `--workspace --locked`, srv `--release --locked`) |
| `doctests` | boolean | no | `false` | run the consumer's library doctests in the guest; `true` only for consumers with library doctests (jaq) |
| `timeout_minutes` | number | no | `60` | `timeout-minutes` of the `qualify_consumer` job |

| output | meaning |
|---|---|
| `artifact` | uploaded per-test result artifact name, `workflow-qualify-<consumer>-<run_id>` |

Caller job:

```yaml
jobs:
  macos-emulated:
    permissions:
      contents: read
    uses: laputa-systems/action-macos-27-emulated/.github/workflows/workflow-qualify.yml@<action-sha>
    with:
      consumer: hi-lite
      repository: laputa-systems/hi-lite
      commit: ${{ github.sha }}
      cargo_test_args: '--locked'   # jaq: '--workspace --locked', doctests: true; srv: '--release --locked'
      doctests: false
```

The caller job needs `contents: read`: its default token permissions work unless the consumer
repository restricts them, and the called workflow can only downgrade that token. No secret is
required. The called job checks out the action repository (public) at the commit of the called
workflow file and the consumer repository at `commit`, both with the caller's `GITHUB_TOKEN`.

How the called job works:

- `qualify_consumer` checks out the action repository with
  `repository: ${{ job.workflow_repository }}` and `ref: ${{ job.workflow_sha }}`, the `job`
  context workflow-identity properties documented for reusable workflows. They name the
  repository and commit of the called workflow file, so the checked-out action code (`action.yml`,
  `tools/xsh-run`, `tools/xsh-runtime.lock`, `qualification/workflow/*`,
  `toolchain/setup_cross.sh`) is exactly the caller's pinned `uses:` commit. In a called workflow
  `github.workflow_sha` describes the caller's workflow, and `github.job_workflow_sha` is not a
  documented context property (reported unset in `actions/runner#2417`), so neither is used.
  `github.event_name` is the caller's event, not `workflow_call`, so the candidate-table jobs are
  gated on `if: ${{ !inputs.repository }}` and `qualify_consumer` on
  `if: ${{ !!inputs.repository }}`. Concurrency sits on the candidate-table jobs rather than the
  workflow so a called workflow never joins the caller's concurrency group.
- The composite action runs as a local `uses: ./` step after the action checkout, then
  `run_consumer.xsh setup`, `bridge` and `qualify` run from the checked-out action repository.
  `qualify` receives `CONSUMER_REPOSITORY`, `CONSUMER_COMMIT`, `CONSUMER_CARGO_TEST_ARGS` and
  `CONSUMER_DOCTESTS` from the inputs; `run_consumer_lib.resolve_consumer` synthesizes the
  consumer row from them and overrides any `consumers.tsv` entry with the same name, so
  `hi-lite`, `jaq` and `srv` test the caller's `commit`, arguments and doctest setting instead
  of the stale pin in this repository's table. Optional `CONSUMER_NATIVE_WORKFLOW` and
  `CONSUMER_NATIVE_JOB` fill the native reference; `native_command` is recorded as
  `cargo test <cargo_test_args>` and `default_branch` stays empty. `doctests` is parsed strictly
  (`true`/`false`, `1`/`0`, `yes`/`no`; empty defaults to false) and the `consumers.tsv`
  `doctests` column accepts the same tokens. A partial override (any input set without all of
  repository, commit and cargo test args), an invalid repository shape, an invalid `doctests`
  value, control characters in the arguments or an unsafe consumer label fails closed before any
  build or guest run. With no overrides set, `qualify` uses `consumers.tsv` unchanged.
- The per-test result artifact is uploaded from `results/<consumer>` as
  `workflow-qualify-<consumer>-<run_id>` (retention 30 days) and returned as the workflow_call
  output `artifact` (`jobs.qualify_consumer.outputs.artifact`); the artifact-name output and
  upload steps run `if: always()`.

Hosted validation (2027-01-02): run **53278067386** on branch commit
`bc5af204e42d3629c1453212501ac6f404fa5046` (F0 host probe `workflow_dispatch` with a temporary
same-repo caller appended to `.github/workflows/f0-host-probe.yml`; `workflow_dispatch` cannot
start a workflow file absent from the default branch) called `./.github/workflows/workflow-qualify.yml`
with `consumer: hi-lite`, `repository: laputa-systems/hi-lite`,
`commit: 18336abf64ce2212681bfb38fbba616f0424b446` and `cargo_test_args: '--locked'`. The called
job `Reusable workflow self-test / Qualify hi-lite` (job 164994144847) concluded **success**:
`Check out action repository`, `Set up macos27 launcher and pinned runtime`, `Install pinned cross
toolchain`, `Prepare guest host-root bridge`, `Check out pinned consumer`, `Run consumer tests
under the emulated runtime`, `Record result artifact name` and `Upload qualification result` all
succeeded, while the called workflow's candidate-table jobs `Select consumers` and
`Qualify ${{ matrix.consumer.name }}` were skipped. The uploaded artifact
`workflow-qualify-hi-lite-53278067386` (artifact 18458520284) carries `hi-lite-result.json` with
`consumer=hi-lite`, `repository=laputa-systems/hi-lite`,
`commit=18336abf64ce2212681bfb38fbba616f0424b446`, `result=pass`, counts **151 passed / 0 failed /
1 ignored** (152 total: lib 118, api 24, diff 8, golden 1, xsh_lang 1 ignored), build argv
`cargo test --locked --no-run --target aarch64-apple-darwin ...` and `native_reference.command`
`cargo test --locked` with empty `native_workflow`, `native_job` and `default_branch`. That empty
native reference with `cargo test --locked` marks the input-synthesized row (the `consumers.tsv`
hi-lite row records `make test` and `.github/workflows/ci.yml` job `test`), so the called job ran
the branch's runner code from the `job.workflow_sha` checkout, not `main`'s. The dependent job
`Report reusable workflow artifact output` concluded success asserting
`needs.hi-lite.outputs.artifact == workflow-qualify-hi-lite-53278067386`. The temporary caller was
removed before merge (final `f0-host-probe.yml` matches `main`). The existing candidate-table path
is exercised by the `Workflow qualification` pull-request run on this PR (`Select consumers` +
`Qualify hi-lite/jaq/srv`) and by the runner self-tests under both XSH runtimes.
Until merge, a consumer test can pin the branch ref
`laputa-systems/action-macos-27-emulated/.github/workflows/workflow-qualify.yml@lane/exact-contract`;
after merge pin the merge commit SHA.

### Exact-contract reusable validation (2027-01-02, AMAC-76)

Hosted run **53283397334** (workflow_dispatch of temporary caller jobs appended to
`.github/workflows/f0-host-probe.yml` on branch commit `63b269a0`; `workflow_dispatch` cannot
start a workflow file absent from the default branch, and the temporary caller was removed
before the final head so `f0-host-probe.yml` matches `main`; the run's `workflow-qualify.yml` and
runner files are identical to the final head except for an added self-test) called
`./.github/workflows/workflow-qualify.yml` through `workflow_call` for the exact contract:

| caller job | called job | job ID | conclusion | artifact | result |
|---|---|---|---|---|---|
| `Exact contract hi-lite` | `Qualify hi-lite` | 165011084114 | success | `workflow-qualify-hi-lite-53283397334` | pass, 151 / 0 / 1 (152 total) == native; `doctests: false`, `--locked` |
| `Exact contract jaq` | `Qualify jaq` | 165011084165 | success | `workflow-qualify-jaq-53283397334` | pass, **388 / 0 / 0** = 386 libtest + 2 doctests == native; `doctests: true`, `--workspace --locked` |
| `Exact contract srv` | `Qualify srv` | 165011084067 | success | `workflow-qualify-srv-53283397334` | pass, **92 / 0 / 0** with `--release --locked` == native; `doctests: false` |
| `Exact contract negative build failure` | `Qualify jaq-negative` | 165011084192 | **failure** (expected) | `workflow-qualify-jaq-negative-53283397334` | result=fail, error=`cross-build failed`, build rc 101, counts 0 / 0 / 0 |

The jaq artifact's `guest_runs` entry keyed `doctests` records `harness=libtest`, rc 0, six
`test result: ok` summaries (one per workspace library crate; `jaq_core` 2 passed), tests
`doctests::jaq-core/src/lib.rs - (line 9)` and
`doctests::jaq-core/src/load/mod.rs - load::parse (line 417)`, and the `cargo test --doc` argv;
the doctest guest runs are in `logs/doctests.stdout`/`logs/doctests.stderr`. The srv artifact's
build argv is `cargo test --release --locked --no-run --target aarch64-apple-darwin ...` and its
test binaries are under `target/aarch64-apple-darwin/release`. The negative artifact's
`build.stderr` ends with the missing-package error for `no-such-package` in
`/tmp/wq/jaq-negative/src`. Called workflow candidate-table jobs (`Select consumers`,
`Qualify ${{ matrix.consumer.name }}`) were skipped in the four called workflows, as required.
The result JSONs are committed under `campaign/preflight/workflow-qualification-runs/53283397334/`.

Consumer adoption tickets AMAC-71/72/73 call the surface with their row:

| consumer | `repository` | `cargo_test_args` | `doctests` |
|---|---|---|---|
| `hi-lite` (AMAC-71) | `laputa-systems/hi-lite` | `--locked` | `false` |
| `jaq` (AMAC-72) | `laputa-systems/jaq` | `--workspace --locked` | `true` |
| `srv` (AMAC-73) | `laputa-systems/srv` | `--release --locked` | `false` |

Each passes `commit: ${{ github.sha }}` and pins the action `uses:` SHA to the AMAC-74/AMAC-76
merge commit (or a later qualified commit).

| consumer | ticket | what the workflow changes | native leg replaced or kept |
|---|---|---|---|
| `hi-lite` | AMAC-71 | `ci.yml` adds the emulated `ubuntu-26.04-arm` job; the native macOS test leg stays in shadow on the same SHA until the removal condition holds | Keeps native macOS test leg in shadow (no release workflow exists) |
| `jaq` | AMAC-72 | `release.yml` adds an emulated `ubuntu-26.04-arm` job running `cargo test --workspace --locked` with `doctests: true`; the release artifact build stays native pending separate release qualification | Native macOS test leg stays in shadow on the same SHA; keeps native macOS release build for now |
| `srv` | AMAC-73 | `release.yml` separates tests from the macOS release build; `cargo test --release --locked` (matching `make test-ci TARGET=aarch64-apple-darwin`) runs on `ubuntu-26.04-arm` under the emulated runtime | Native macOS test leg stays in shadow on the same SHA; keeps the native aarch64-apple-darwin release build until separately qualified |
| reusable workflow | AMAC-74/AMAC-76 | `workflow-qualify.yml` exposes `workflow_call` (`consumer`, `repository`, `commit`, `cargo_test_args`, `doctests`, `timeout_minutes`; output `artifact`) and `run_consumer.xsh qualify` synthesizes the input consumer row | Shared adoption path; no consumer is blocked on another |

`rustybench` has no adoption ticket until its collector TLS alignment failure is resolved by the
runtime. Placeholder `AMAC-69` (per-consumer adoption placeholder) is closed once these tickets
exist; completion receipt is recorded on the ticket.

## Shadow runs and removal condition

Adopters keep the native macOS test leg running on the same SHA (the emulated caller job passes
`commit: ${{ github.sha }}`) alongside the emulated `ubuntu-26.04-arm` qualification job, so the
two results remain comparable per commit. Removing the native macOS test leg requires all of
(ROADMAP F7):

- at least 20 comparable successful shadow runs per workload on the same SHA (emulated and native
  both pass with identical test selection and counts),
- an intentional failure-path proof (a negative run or an injected failing test shows the
  emulated qualification job fails and records the failed IDs), and
- owner approval before switching required contexts.

Until all three hold, the native macOS test job stays in the consumer workflow in shadow; never
fall back to automatic green. The adoption PRs (AMAC-71/72/73) keep the native leg in shadow
accordingly.

## Open adoption PRs (2027-01-02)

The three consumer adoption PRs call the reusable workflow pinned to the action main commit
`805fc85c1b2b8b2ac6dcdcbf67f06dcfb9efadd3` (AMAC-76, PR #143). Each keeps its native macOS test
leg in shadow on the same SHA; the owner merges each PR.

| consumer | PR | head | emulated inputs | hosted evidence (emulated vs native shadow) |
|---|---|---|---|---|
| `hi-lite` (AMAC-71) | [laputa-systems/hi-lite#56](https://github.com/laputa-systems/hi-lite/pull/56) | `f0373d1830bdb9d1c39f1675ef9deee9763b3290` | `--locked`, doctests omitted (false) | PR run [53286460820](https://github.com/laputa-systems/hi-lite/actions/runs/53286460820): `CI / ubuntu-26.04-arm`, `CI / xcode-27` (native shadow), `CI / macOS emulated / Qualify hi-lite` (pin `805fc85c`), lint, fleet-policy all pass; artifact `workflow-qualify-hi-lite-53286460820` = pass 151 / 0 / 1 (152) == native |
| `jaq` (AMAC-72) | [laputa-systems/jaq#46](https://github.com/laputa-systems/jaq/pull/46) | `0b4ff5a7aa6b68810e02eb92c78897faf78bb95a` | `--workspace --locked`, `doctests: true` | dispatch [53287072965](https://github.com/laputa-systems/jaq/actions/runs/53287072965) all jobs success (Require green CI, Qualify jaq, Linux builds, native xcode-27 `Build (aarch64-apple-darwin)` with the native `Test workspace` shadow, Create pre-release); artifact `workflow-qualify-jaq-53287072965` = pass **388 / 0 / 0** = 386 libtest + 2 doctests == native |
| `srv` (AMAC-73) | [laputa-systems/srv#81](https://github.com/laputa-systems/srv/pull/81) | `bfc27a7b6b1ec6f69020ec4e2328507d804fccb6` | `--release --locked`, doctests omitted (false) | dispatch [53286501808](https://github.com/laputa-systems/srv/actions/runs/53286501808): `macOS tests emulated / Qualify srv` success and `macOS tests native (xcode-27, shadow)` success on the same SHA; artifact `workflow-qualify-srv-53286501808` = pass 92 / 0 / 0, build argv `cargo test --release --locked --no-run --target aarch64-apple-darwin`, binaries under `target/aarch64-apple-darwin/release` == native |

Failure-path proof: hi-lite probe branch `probe/fail-propagation` (`15dac887`) added one failing
test; run [53282458278](https://github.com/laputa-systems/hi-lite/actions/runs/53282458278)
concluded `CI / macOS emulated / Qualify hi-lite` **failure** and artifact
`workflow-qualify-hi-lite-53282458278` recorded `result=fail`, `failed=1`,
`failed_ids=[laputa-hi-lite-hi_lite::fail_propagation_probe::fail_propagation_probe]`; the probe
branch and draft PR were deleted. The action-repo negative proof (bad `cargo test` package making
the Qualify job fail) is run 53283397334 above.

Notes:
- Shadow state: hi-lite keeps its original `test` matrix `[ubuntu-26.04-arm, xcode-27]` (the PR
  earlier removed `xcode-27`; restored in `bbf08436`); jaq keeps the native `Test workspace` on
  `xcode-27` (`runner.os == 'macOS'`) alongside the emulated job; srv runs the native
  `make test-ci TARGET=aarch64-apple-darwin` (`cargo test --quiet --release`) in a dedicated
  `xcode-27` job `test-macos-native`, separate from the release `build` matrix (the fleet
  `compile-cache` policy requires kache in a job with a cargo step, which would route the release
  build through kache). srv's native shadow needed a `kache` bump to `release-ebc800d6`
  (joshuarli/kache#396) because `kache` `release-d7e00e2c` injected `-Wl,-oso_prefix` as a single
  `-Wl,` argument, which `rust-lld` rejects when rustc is the linker. The first jaq shadow run
  and the native `Build (aarch64-apple-darwin)` jobs queue on the `xcode-27` capacity for a while.
- Side-effect prerelease tags from jaq `workflow_dispatch` verification runs (the release
  workflow's `Create pre-release` job runs on dispatch): `release-8ad95bebe50e16fe653254555a5d7b301c948b23`
  (run 53278104680) and `release-0b4ff5a7aa6b68810e02eb92c78897faf78bb95a` (run 53287072965),
  both targets of the branch heads; neither was deleted (owner may remove them). srv and hi-lite
  dispatches created no prerelease: srv's `Validate release ref` fails on branch dispatches by
  design (and skipped `build`/`release`), hi-lite has no release workflow.
