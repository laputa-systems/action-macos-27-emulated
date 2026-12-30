# macos27 composite action and launcher contract

Status: F1-04 implementation (development and contract tests). Hosted `ubuntu-26.04-arm` and
`ubuntu-24.04-arm` qualification is run by the coordinator through `.github/workflows/f1-qualify.yml`;
nothing in this directory claims `pass_native` or a qualified release.

The host GitHub runner stays Linux. `launcher/macos27` is an explicit guest execution wrapper; it
never fakes `uname`, `runner.os` or any macOS host context, and it never installs or downloads
anything itself. `action.yml` provisions the recorded redistributable Darling trial runtime on a
Linux ARM64 host and exposes the launcher path.

## Files

| path | purpose |
|---|---|
| `launcher/macos27` | executable POSIX `sh` entry point; execs `python3 launcher/macos27.py` |
| `launcher/macos27.py` | stdlib-only CLI implementing `run`, `shell`, `doctor`, `capabilities`, `receipt` |
| `launcher/test_launcher.py` | offline stdlib `unittest` suite with a stub runtime |
| `launcher/action_host_check.py` | composite action: verify Linux aarch64 `uname` and `runner.os`/`runner.arch` |
| `launcher/action_install_runtime.py` | composite action: download, exact size/SHA-256 verify, `sudo -n tar -xJf ... -C /`, nonroot/privileged layout |
| `launcher/action_provenance.py` | composite action: write `<runtime-root>/.macos27/runtime-provenance.json` |
| `launcher/action_record_facts.py` | composite action: record `RUNNER_TEMP/macos27/host-facts.json` and the runtime facts cache |
| `launcher/action_doctor.py` | composite action: run `macos27 doctor --json` and save `$RUNNER_TEMP/macos27/doctor.json` |
| `launcher/action_outputs.py` | composite action: write `launcher`, `runtime_root`, `backend_sha`, `runtime_digest`, `action_sha`, `runtime_provenance`, `profile` to `GITHUB_OUTPUT` |
| `launcher/dev-evidence.md` | development-only container evidence (not hosted qualification) |
| `action.yml` | composite setup action at the repository root |

`launcher/macos27.py` locates `runtime/manifest`, `runtime/sandbox` and `runtime/loader` relative to
its own real path (`<repo>/launcher/macos27.py` -> `<repo>/runtime/...`), so it works from any
working directory and never needs network access.

## CLI contract

```sh
macos27 --help
macos27 run [--env K=V]... [--timeout N] [--mode auto|nonroot|rootless|privileged] \
  [--allow-privileged] [--runtime-root PATH] -- <guest path relative to cwd> [argv...]
macos27 shell [--env K=V]... [--timeout N] [--mode ...] [--allow-privileged] \
  [--runtime-root PATH] -- <cmd> [args...]
macos27 doctor [--runtime-root PATH] [--json]
macos27 capabilities [--runtime-root PATH]
macos27 receipt [--runtime-root PATH]
```

Default runtime root: `--runtime-root`, else `MACOS27_RUNTIME_ROOT`, else `/opt/darling`.

Default timeout: `14` seconds. The evaluator's outer timeout is 20 seconds and an observed
timeout cleanup adds about 5 seconds of Darling shutdown grace, so `14` keeps a timeout return
inside the evaluator bound; callers may pass `--timeout N` explicitly (for example `--timeout 1`
for `host.run.timeout_cleanup.v1`, which returns in about 6 seconds).

### `run`

`run` executes one guest Mach-O fixture from the current directory (`cwd`, the staged case
directory supplied by the evaluator or host driver). Before any runtime invocation it:

1. validates `--env` entries with the loader parser (invalid names, reserved `HOME`/`TMPDIR`, and
   `DARLING_`/`DPREFIX`/`LD_`/`BASH_FUNC_` prefixes are refused exit 2);
2. checks every non-empty guest argv token with `runtime/sandbox.sandbox.check_host_path_arg`
   against the case directory (absolute paths outside, `..`, and escaping symlinks are rejected
   with exit 4 before anything runs);
3. validates the fixture with `runtime/loader.loader.resolve_fixture`, which rejects missing paths
   (exit 3), path escapes (exit 4), non-regular/symlink/unreadable fixtures (exit 5), Linux ELF
   binaries (exit 6) and malformed or truncated Mach-O input (exit 7), without invoking the runtime
   or substituting a Linux binary.

Only for a valid fixture does it pre-create the Darling prefix with `<runtime>/bin/darling prefix
create` (captured stdout/stderr, discarded, 5 s cap, best effort). This suppresses the first-run
`Setting up a new Darling prefix at ...` banner on a fresh nonroot prefix so guest stdout/stderr
stay byte-exact; malformed/ELF/missing inputs never touch the runtime. `run` then calls
`loader.run_guest`, which:

- requires `<runtime-root>/bin/darling` to be a regular executable file (exit 8 otherwise);
- selects the execution mode from the launcher's privilege facts (see below);
- builds the guest environment from scratch: `PATH`, `HOME=<case>/.home`, `TMPDIR=<case>/.tmp`,
  `LANG`, plus explicit `--env K=V` entries only. Host variables such as `GITHUB_TOKEN`,
  `ACTIONS_RUNTIME_TOKEN` and `SSH_AUTH_SOCK` are never copied;
- runs `<runtime>/bin/darling exec ./<fixture> ARGV...` with no `--` separator (this Darling
  launcher treats `argv[2]` as the program path);
- maps a normal child exit code through unchanged, maps a child killed by signal N to `128 + N`,
  enforces the timeout with process-group kill, shutdown and cleanup (exit 124), verifies fixture
  and auxiliary files are unmodified (exit 10), and runs `darling shutdown` after a normal exit
  (exit 11 on cleanup failure).

The launcher prints nothing on a successful run and emits one diagnostic line
`macos27: error=<reason> detail=<message>` on stderr for refusals and failures.

### `shell`

`shell` is the explicit escape hatch for a guest command through the runtime: it runs
`<runtime>/bin/darling shell <cmd> [args...]` in the current directory with the same allowlisted
environment, mode policy and prefix pre-creation as `run`, forwards stdin/stdout/stderr, returns
Darling's exit status with the same `128 + N` signal mapping, enforces `--timeout` (exit 124) and
runs `darling shutdown` (captured; exit 11 if cleanup fails). It does not apply the `run`
fixture-path argument policy to the command tokens because it is not a case fixture execution; it
is also not a host-path isolation boundary. Use `sh -c '...'` after `--` for shell syntax, for
example `macos27 shell -- sh -c 'uname -s'`.

### `doctor`

`doctor` collects live host facts with `runtime/manifest/manifest_tool.collect_facts`, evaluates
them against the manifest host policy (`evaluate_host`) and adds runtime presence/usable-mode
checks:

- host qualification requires Linux aarch64, 4,096-byte page size, a qualified runner label
  (`ubuntu-26.04-arm` or `ubuntu-24.04-arm` with `RUNNER_OS=Linux`, `RUNNER_ARCH=ARM64`), the
  16 GB memory class, at least 20,000,000,000 free bytes and CPU LSE/atomics;
- runtime usability requires `<runtime-root>/bin/darling` to be a regular executable file and the
  default `auto` mode to select a permitted mode under the least-privilege policy.

Exit `0` only when both the host is qualified and the runtime is usable; exit `1` otherwise; exit
`2` for manifest/input errors. Without `--json` it prints a non-empty human summary; with `--json`
it prints one `action-macos-27.launcher-doctor.v1` JSON report. On a macOS development host it
intentionally fails closed (`host_os`, `architecture`, `page_size`, `runner_label`, `cpu_lse`
fail); on the hosted runners it passes only after the action installed a usable runtime.

When the launcher's own environment has no `RUNNER_OS`/`RUNNER_ARCH`/`ImageOS` facts (the
evaluator and host drivers pass a stripped allowlist environment), `doctor`/`capabilities`/
`receipt` read the action-recorded facts file `<runtime-root>/.macos27/host-facts.json` and merge
only its `runner` block after checking the cached `uname` system, machine and release equal the
live values. Live uname, CPU, memory, disk and page-size facts are always collected in the current
process; nothing is fabricated.

### `capabilities`

Prints one JSON `action-macos-27.capabilities.v1` document from
`manifest_tool.build_capabilities`, augmented with a `launcher` block (runtime presence, mode
policy, provenance, facts source). It always exits `0` for a valid manifest. It reports host arch,
host page size, doctor checks and profiles; every profile stays `supported: false` (`unqualified_host`
when the host fails doctor, `unproven` otherwise) because no profile qualification receipt exists.
On the hosted ARM runner the output contains `arm64`, `page_size_bytes` and the five profiles.

### `receipt`

Prints exactly one JSON object on stdout and exits `0`. It carries the five
`host.receipt.fields.v1` keys (`action_sha`, `backend_sha`, `runtime_digest`, `target`,
`fallback_count`) plus `host_facts`, `sdk_sysroot_identity`, `toolchain_digests`,
`artifact_hashes`, `artifacts`, `test_ids_results`, `timings`, `execution_mode`, and
`runtime_provenance`/`launcher_provenance`/`eval_marker`. `fallback_count` is always `0`.

- `action_sha` comes from `MACOS27_ACTION_SHA` (40 lowercase hex), else `git rev-parse HEAD` in the
  repository root, else `null`.
- `backend_sha` is the manifest `backend.commit` (`bfa7cf04eb24b46e9a603fe009f35db06f95da0b`, the pinned fork release `runtime-dev-bfa7cf04`).
- `runtime_digest` follows the manifest receipt rules: `null` while
  `runtime_digest.status == "pending_build"` (with `runtime_digest_status`,
  `runtime_definition_digest` and `receipt_status: "pending_runtime_build"`), and the built digest
  once the pinned build exists.
- On a qualified host with a usable runtime and 40-hex `action_sha`, the receipt is built with
  `manifest_tool.build_receipt` and validated with `validate_receipt_doc` after adding the
  provenance fields and refreshing `receipt_digest`. On an unqualified host (for example macOS
  development) it still emits the same keys with `host_qualified: false` and
  `receipt_status: "unqualified_host"` (or `runtime_unusable`), clearly not qualification evidence.
- `runtime_provenance.marker` and `eval_marker` are `source_pinned` (`source_pinned: true`) when
  the installed runtime is the pinned release runtime `runtime-dev-bfa7cf04` (detected from the
  action-installed `<runtime-root>/.macos27/runtime-provenance.json` marker, or from
  `<runtime>/bin/darling --version --json` reporting commit `bfa7cf04` when no marker exists). A
  runtime matching the recorded nightly trial commit `4f16480bc` is labelled
  `trial_runtime_not_source_pinned` (`source_pinned: false`); `runtime_not_installed`/
  `unrecognized_runtime` are reported honestly otherwise.

## Composite action contract (`action.yml`)

Inputs:

| input | default | meaning |
|---|---|---|
| `profile` | `cli` | profile echoed to outputs/receipts |
| `runtime-root` | `/opt/darling` | Darling install root; the runtime archives extract to `/opt/darling` |
| `runtime-source` | `pinned-fork-release` | only accepted source: the immutable release asset of the pinned fork-built runtime; no mutable refs |
| `macho-archive-url` | `runtime-dev-bfa7cf04` `darling-macho.tar.xz` release asset URL | archive retrieval coordinate |
| `macho-archive-sha256` | `729c33c71c459c83968ed588b308fdca2ab97bbfea470b3a3d4bb04402398366` | exact digest, verified |
| `macho-archive-size` | `171408256` | exact byte size, verified |
| `host-arm64-archive-url` | `runtime-dev-bfa7cf04` `darling-host-arm64.tar.xz` release asset URL | archive retrieval coordinate |
| `host-arm64-archive-sha256` | `2c30a6b206177f9b3a083486db8594279215a546e73d41f1fc3512039f434601` | exact digest, verified |
| `host-arm64-archive-size` | `5348596` | exact byte size, verified |
| `allow-privileged` | `false` | `true` keeps the setuid-root install and exports `MACOS27_ALLOW_PRIVILEGED=1`; the default installs a least-privilege nonroot layout |
| `install-runtime` | `true` | download, verify and install the pinned release archives |

Outputs: `launcher` (absolute path to `<action>/launcher/macos27`), `runtime_root`, `backend_sha`,
`runtime_digest` (empty while `pending_build`), `action_sha`, `runtime_provenance`
(`source_pinned` for the pinned release runtime) and `profile`.

Steps (each a single `python3 "$GITHUB_ACTION_PATH/launcher/action_*.py"` command; no inline Python
or workflow shell logic): verify Linux aarch64 (`os.uname()` plus `runner.os=Linux` and
`runner.arch=ARM64`, fail closed, never faked); if `install-runtime`, download both archives into
`$RUNNER_TEMP/macos27` with `curl --retry 3`, verify the exact byte size (`os.path.getsize`) and
SHA-256 (`hashlib.sha256`), fail closed, extract with `sudo -n tar -xJf ... -C /`, verify the
runtime launcher exists; record the runtime provenance marker; record host facts to
`$RUNNER_TEMP/macos27/host-facts.json` and `<runtime-root>/.macos27/host-facts.json`; run
`macos27 doctor --json`; write outputs. The action contains no `uses:` steps and no
third-party/Apple/owngoal content.

### Least-privilege execution mode policy

The launcher never calls `sudo`, `setuid`, `setgid`, `unshare`, `mount` or `chroot`. Mode is
selected by `runtime/loader` from the launcher facts and explicit caller input:

- unprivileged runtime: `auto` selects `nonroot` (`DARLING_NONROOT=1`; no namespaces or mounts,
  copy prefix). `--mode rootless` is selectable only with an explicit flag and a live
  `unshare --user --map-root-user true` probe (blocked by AppArmor on the qualified hosted images).
- privileged runtime (`euid 0` or setuid-root): `auto` refuses with exit 9 unless
  `--allow-privileged` or `MACOS27_ALLOW_PRIVILEGED=1` is explicitly set. That explicit input then
  selects Darling root mode; the launcher never escalates an unprivileged runtime and never runs
  `sudo`.

The composite action's only privileged operation is the documented, narrow archive extraction
`sudo -n tar -xJf ... -C /` (the upstream archives contain root-owned `/opt/darling` paths and the
setuid bit, so a root extraction is required; no host toolchain, cache or unrelated path is deleted
or modified). With the default `allow-privileged: false`, the action then runs
`sudo -n chown -R <runner>` and `sudo -n chmod -R a-s` on `/opt/darling` only, producing a
runner-owned non-setuid install so `DARLING_NONROOT=1` is the effective default mode. With
`allow-privileged: true`, the setuid-root install is left in place, `/opt/darling/.macos27` is made
runner-owned for facts/provenance, and `MACOS27_ALLOW_PRIVILEGED=1` is exported to later workflow
steps; that is the explicit reviewed privileged path. Note that `tools/eval/run.py` and
`tools/eval/host_cases.py` pass a stripped environment to the launcher, so evaluator-driven runs
always see the default nonroot layout unless the launcher is invoked with `--allow-privileged`
directly.

## Runtime provenance, license and distribution boundary

- The installed runtime is the pinned fork build `runtime-dev-bfa7cf04`:
  `laputa-systems/darling` `bfa7cf04eb24b46e9a603fe009f35db06f95da0b` (upstream base
  `20a5aba22f89`), published as GitHub release assets
  `https://github.com/laputa-systems/darling/releases/download/runtime-dev-bfa7cf04/` (built by
  `.github/workflows/fork-runtime-build.yml` run 52736997937). Receipts label it `source_pinned`
  with `runtime_provenance.source_pinned: true`. The manifest keeps `runtime_digest.status:
  "pending_build"` while the `darling-license-notices` artifact and the toolchain/SDK identities
  are recorded as `built` in the manifest (toolchain identity/digest, SDK/sysroot identity =
  macho archive digest, `runtime_digest` = computed definition digest). The earlier recorded
  F0-05 nightly trial (`20261225-4f16480bc4`) stays only in `runtime.trial_reference`.
- Darling is the owner-approved redistributable candidate under GPL-3.0. F1 dev trials proceed
  under GPL-3.0 corresponding-source and notice obligations (ship `LICENSE` and
  `THIRD-PARTY-NOTICES`, source offer for Darling and its submodules). The recorded archives carry
  component license files under `/opt/darling/share/licenses/` and the guest image's
  `usr/share/darling/licenses/`, but they do not contain the top-level Darling `LICENSE` and
  `THIRD-PARTY-NOTICES.md`; that notice bundle is the manifest's pending `darling-license-notices`
  artifact and must come from the pinned source tree. Legal review of APSL/GPL compatibility is
  open; **no redistribution claim and no license-closure claim** is made.
- No Apple firmware/IPSW, Xcode, SDK/sysroot, proprietary system library or owngoal code/asset is
  downloaded, cached, referenced or distributed by the action or launcher. The iDroid/Apple path
  remains blocked. Oracle epoch is `darwin27.3.1-26C91` (advanced 2026-12-29 from
  `darwin27.3-26C62`; `campaign/preflight/oracle-epoch-darwin27.3-26C91.md`); Darling identity
  divergences (`26.4`/`25E246`/`4K`/Swift 26 vs oracle `27.3.1`/`26C91`/`16K`/27) stay visible
  failures, never normalized.

## Known gaps and observed behavior

1. **Darling `SSH_AUTH_SOCK` injection (F1-02 evidence).** Darling's launchd injects its own
   listener path (`/tmp/launch-.../Listeners`) into the guest environment even though the host
   `SSH_AUTH_SOCK` sentinel is absent. `host.env.no_secret_passthrough.v1` and
   `cli.macho.argv_env.v1` expect `env.SSH_AUTH_SOCK=absent`, so they remain visible failures until
   the runtime or launcher configuration suppresses it; the launcher does not filter guest output.
2. **First-run prefix stderr.** On a fresh nonroot prefix Darling prints
   `Setting up a new Darling prefix at ...` on stderr. The launcher pre-creates the prefix with
   captured output (best effort, valid fixtures only), which suppressed the banner in F1-02's
   fresh-case nonroot runs and in the F1-04 dev evidence. Root mode on overlay filesystems may
   still print image/overlay messages.
3. **Fresh-prefix timing budget.** Nonroot mode copies the 1.8 GiB Darling image into
   `<case>/.home/.darling` on first use and `darling shutdown` costs about 5 seconds. F1-02
   measured fresh-case nonroot runs at 12.4-15.7 seconds against the 20-second oracle timeout; the
   launcher default timeout is 14 seconds so a hang returns (with cleanup) inside the evaluator's
   20-second outer bound. F1-04's dev container measured five fresh F1-gated cases at 8.0-10.9
   seconds total (including shutdown) on a nonroot install. Repeated invocations in the same
   directory reuse the existing prefix and are faster. Hosted runners may be faster or slower; see
   `dev-evidence.md` for F1-04 observations and `.github/workflows/f1-qualify.yml` for the hosted
   results.
4. **Evaluator environment stripping.** Host drivers and `tools/eval/run.py` invoke the launcher
   with only `PATH`, `HOME`, `TMPDIR`, `LANG` (plus fake secret sentinels). `MACOS27_RUNTIME_ROOT`,
   `MACOS27_ALLOW_PRIVILEGED` and `MACOS27_ACTION_SHA` are therefore not visible to
   evaluator-spawned calls; the default runtime root `/opt/darling` must be the install root (the
   action's default), and the default nonroot layout is the evaluator-driven path. Runner facts for
   `doctor`/`receipt` come from the action-recorded facts file as described above.
5. **Dev vs hosted qualification.** `dev-evidence.md` records local Docker `ctrs` (Ubuntu 26.04
   arm64) development runs only; it is not GitHub-hosted runner qualification and never counts as
   `pass_native`. Hosted `ubuntu-26.04-arm` and `ubuntu-24.04-arm` qualification, including the
   `host.cli.doctor_ok.v1` runner-context case and the 20 F1-gated runtime cases, is the
   coordinator-run `.github/workflows/f1-qualify.yml`. In the dev container the evaluator reported
   5/5 F1-gated runtime cases and 11/14 host cases passing; the three non-passing host cases were
   the expected container-doctor runner-facts gap, the expected `SSH_AUTH_SOCK` runtime gap, and
   the timeout-driver defect below.
6. **`host.run.timeout_cleanup.v1` driver self-match (F1-04 dev finding).**
   `tools/eval/host_cases.py:driver_fixture_timeout` computes `lingering = fixture in ps.stdout or
   case_dir in ps.stdout`; the driver's own command line includes the spec JSON
   `{"fixture":"bin/hang_probe","timeout":1}`, so `no_lingering_process` is false even for a fake
   launcher that exits 124 immediately. The launcher itself returns 124 in about 1 second with no
   real lingering process (verified). `tools/eval/**` is outside F1-04 scope and was not changed;
   the coordinator needs to disposition or fix the driver check.
7. **Not a security boundary.** `run`'s host-path gate is an argument policy; the guest still runs
   with the runner user's OS permissions and no kernel namespace/VM isolation (the qualified images
   block unprivileged namespaces and have no `/dev/kvm`). Network egress policy is not implemented
   here. Unsupported/F2+ runtime cases remain visible failures until their gates.

## How to run

```sh
python3 -m unittest discover -s launcher -p 'test_*.py'
python3 launcher/macos27.py --help
python3 launcher/macos27.py capabilities
python3 launcher/macos27.py receipt
python3 -m unittest discover -s runtime/manifest -p 'test_*.py'
python3 -m unittest discover -s runtime/loader -p 'test_*.py'
```

On a developer Mac (no Darling runtime), `doctor` exits `1` because the host is Darwin, not Linux
aarch64; `capabilities` and `receipt` still print honest JSON (`host_qualified: false`,
`runtime_not_installed`). On the hosted runner, `.github/workflows/f1-qualify.yml` runs the action,
records facts/doctor, runs the evaluator over all suites with `--candidate-sha ${{ github.sha }}`,
writes the launcher receipt and uploads `results-<runner>.json`, `facts.json` and
`launcher-receipt-<runner>.json` as artifact `f1-qualify-<runner>-<run_id>-<attempt>`.
