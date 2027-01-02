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
| `laputa-systems/srv` | `940a8d84a8c9f9edaacb8ff84bcb20be39a5616a` | `.github/workflows/release.yml` job `build` (`make release TARGET=aarch64-apple-darwin`; runs `cargo test --release --locked --quiet`) | static HTTP file-browser CLI; unit and loopback CLI tests |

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
   (one shared prefix per consumer); libtest output is parsed per test ID and custom harnesses are
   recorded by exit status. Doctests are excluded from the guest run (rustdoc is not run in the
   guest) and are noted in the native comparison.
5. Per-consumer result JSON, raw logs, build JSON and digests are uploaded as
   `workflow-qualify-<consumer>-<run_id>`.

Local validation without GitHub: `xsht check` and `xsht lint --fix --only exact` on the XSH files;
`qualification/workflow/test_run_consumer.xsh` self-tests under both the local XSH and the
repository-pinned runtime (`sh tools/xsh-run aarch64-apple-darwin tools/xsh-runtime.lock ...`).
The unit tests are run in the workflow's `Select consumers` job.

Native comparison: the four suites were run natively on this Apple Silicon macOS 27.3.1 (26C91)
host at the same pinned commits with each repository's pinned nightly-2026-11-09 toolchain
(`cargo test --locked` / `cargo test --workspace --locked`, synthetic `rust-lld` settings
overridden by `CARGO_TARGET_AARCH64_APPLE_DARWIN_LINKER=cc RUSTFLAGS="-C debuginfo=0"`). Consumer CI
logs were not fetched.

| consumer | native macOS libtest/unit result | native custom harness | native doctests (not run in guest) |
|---|---|---|---|
| `hi-lite` | 151 passed, 0 failed, 1 ignored (118 lib, 24 api, 8 diff, 1 golden, 1 ignored xsh_lang registry test) | none | 0 |
| `jaq` | 386 passed, 0 failed, 0 ignored across workspace test executables | none | 2 passed |
| `rustybench` | 138 passed, 0 failed, 5 ignored (103 lib + 35 bin) | `collector`: passed | 84 passed |
| `srv` | 92 passed, 0 failed, 0 ignored (82 bin unit, 9 cli, 1 help) | none | 0 |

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

(`cargo_test_args` is `--locked` for hi-lite and srv and `--workspace --locked` for jaq; the
rustybench attempt used `--locked`.) Every test executable then runs as:

```sh
macos27 run --runtime-root /opt/darling --mode auto --timeout 900 \
  --env WQ_CWD=/Volumes/SystemRoot/tmp/wq/<consumer>/src/<package> \
  -- ./bin/wq_run ./bin/<key> --test-threads=1
```

from `/tmp/wq/case/<consumer>`; the shim sets the test working directory to the package manifest
directory, matching `cargo test`.

The workflow itself is dispatched with
`gh workflow run workflow-qualify.yml -R laputa-systems/action-macos-27-emulated --ref <sha> -f consumers=all`,
or by any pull request touching `.github/workflows/workflow-qualify.yml` or `qualification/workflow/**`.
Local checks without GitHub:
`xsht check qualification/workflow/*.xsh`, `xsh qualification/workflow/test_run_consumer.xsh`,
and `sh tools/xsh-run aarch64-apple-darwin tools/xsh-runtime.lock qualification/workflow/test_run_consumer.xsh`.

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
| `laputa-systems/jaq` | `f3b3d9500f03` | **pass** | 386 / 0 / 0 (workspace across 20 test executables) | none | 19242 | 118419 | identical: 386 / 0 / 0 (2 doctests pass natively, not run in guest) | `workflow-qualify-jaq-53236176550` |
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
reusable workflow itself is an independent ticket (AMAC-74). The shared recipe is:

- Keep the Linux-native jobs unchanged.
- Replace the native macOS test execution leg with an `ubuntu-26.04-arm` job that checks out the
  consumer at a pinned commit, uses `laputa-systems/action-macos-27-emulated@<release-sha>`,
  installs `toolchain/setup_cross.sh`, cross-builds the test executables as above, runs them under
  `macos27 run`, and uploads the per-test result artifact. Until a consumer-specific reusable
  workflow input exists, the job runs `qualification/workflow/run_consumer_lib.xsh` from the
  action repository at the qualified SHA.
- Keep any native macOS leg that builds or signs native-only artifacts (for example `srv` and `jaq`
  release binaries) as a native residual until that release path is separately qualified; native
  test execution is not required for either.

| consumer | ticket | what the workflow changes | native leg replaced or kept |
|---|---|---|---|
| `hi-lite` | AMAC-71 | `ci.yml` matrix drops `xcode-27` and runs the emulated job on `ubuntu-26.04-arm` | Replaces the native macOS test leg; no release workflow exists |
| `jaq` | AMAC-72 | `release.yml` macOS test step moves to an emulated `ubuntu-26.04-arm` job; the release artifact build stays native pending separate release qualification | Replaces native test execution; keeps native macOS release build for now |
| `srv` | AMAC-73 | `release.yml` separates tests from the macOS release build; `cargo test --locked` runs on `ubuntu-26.04-arm` under the emulated runtime | Replaces native test execution; keeps the native aarch64-apple-darwin release build until separately qualified |
| reusable workflow | AMAC-74 | Promote `workflow-qualify.yml` to a reusable `workflow_call` surface (or ship the runner in the action release), with pinned consumer inputs | Shared adoption path; no consumer is blocked on another |

`rustybench` has no adoption ticket until its collector TLS alignment failure is resolved by the
runtime. Placeholder `AMAC-69` (per-consumer adoption placeholder) is closed once these tickets
exist; completion receipt is recorded on the ticket.
