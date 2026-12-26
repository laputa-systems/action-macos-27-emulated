# F1-04 launcher/action development evidence

**Development-only evidence.** These runs happened in a local Docker container (`ctrs` context, Ubuntu
26.04 arm64) and on the macOS development host, not on GitHub-hosted `ubuntu-26.04-arm` /
`ubuntu-24.04-arm` runners. Nothing here is hosted qualification, no accepted `pass_native` claim is
made, and `campaign/baseline/**`, the corpus, fixtures, evaluator and ledger were not modified.
The evaluator's candidate status labels in the raw results below are the evaluator's own output for
these dev runs, not accepted campaign passes. Hosted qualification is the coordinator-run
`.github/workflows/f1-qualify.yml`.

## Environment and artifacts

| item | observed |
|---|---|
| date | 2026-12-26 (local) |
| container engine | `docker context show` = `ctrs` (never colima) |
| base image | `ubuntu:26.04`, Ubuntu 26.04 arm64, kernel `7.3.7` aarch64, Python `3.14.4` |
| dev container | `f1-04-dev`, run as uid 1000 (`ubuntu`), no `RUNNER_*`/`ImageOS` context |
| host test host | macOS 27.3 `/ Darwin 27.3.0 arm64`, Python `3.9.6` |
| runtime | Darling nightly `darling-20261225-4f16480bc4`, commit `4f16480bc4fa79c2dc51d000c416348980712863` (recorded trial artifact, not source-pinned) |
| archive URL base | `https://objectstorage.eu-frankfurt-1.oraclecloud.com/n/frkl6trjljgg/b/darlinghq/o/nightly/20261225/` |

Archive verification in the container (same bytes as `donors/README.md` and
`runtime/manifest/manifest.json` `runtime.trial_reference`):

| archive | bytes | sha256 |
|---|---|---|
| `darling-20261225-4f16480bc4-macho.tar.xz` | 325,100,712 | `abcfe146e93379919de35c95ac1eab3ae59fd0c6ee2e04de89668e2f8060d1d7` |
| `darling-20261225-4f16480bc4-host-arm64.tar.xz` | 6,207,600 | `b2fef07bcfb8b4696ba9d69ea193527df7f059badabe8d7e1062e45b91dd4eb1` |

Install layout for the default least-privilege path (mirrors `action.yml` with `allow-privileged:
false`): extract both archives as root with `tar -xJf ... -C /` (upstream archive preserves the
setuid bit on `/opt/darling/bin/darling`), then `chown -R 1000:1000 /opt/darling` and
`chmod -R a-s /opt/darling`, leaving `/opt/darling/bin/darling` mode `755` owned by uid 1000,
1.8 GiB extracted. The archives contain component license files under
`/opt/darling/share/licenses/` and the guest image's `usr/share/darling/licenses/` (for example
`AssetKit`); they do not contain the top-level Darling `LICENSE` / `THIRD-PARTY-NOTICES.md`, so no
license-closure claim is made and the manifest's `darling-license-notices` artifact stays pending.

The worktree was copied to `/work` (owned by uid 1000) in the container. The container has no
`sudo`, no `unshare`, no `RUNNER_OS`/`RUNNER_ARCH`/`ImageOS` environment and no action facts cache;
those facts explain the hosted-only differences below.

## Unit tests

```sh
python3 -m unittest discover -s launcher -p 'test_*.py'
```

| host | result |
|---|---|
| macOS 27.3 arm64, Python 3.9.6 | `Ran 17 tests in 23.473s`, `OK`, exit 0 (measured while shared-host load averages were ~38-44; the suite runs most launcher checks in-process and keeps real subprocesses for wrapper, exit/signal, timeout and action helper scripts) |
| Ubuntu 26.04 arm64 container, Python 3.14.4, uid 1000 | `Ran 17 tests in 2.208s`, `OK`, exit 0 |

The suite is offline stdlib `unittest`, uses a shell stub `bin/darling` under a temporary runtime
root and copies the read-only `campaign/cases/fixtures/{bin,malformed}` files for fixture checks.
It covers `--help` (all subcommands via the Python module and the executable wrapper),
`capabilities` (arm64 + page + profiles), `receipt` (five required keys + `fallback_count: 0` +
provenance marker), `doctor` fail-closed on unqualified facts and the action-recorded runner-facts
overlay, exit-code pass-through 0/42, signal mapping 143 for SIGTERM, malformed/ELF/missing
refusals without runtime execution (exit 7/6/3, stub never called), host-path argument rejection
before execution, environment allowlist (`GITHUB_TOKEN`, `ACTIONS_RUNTIME_TOKEN`,
`SSH_AUTH_SOCK` absent; `--env K=V` forwarded; `DARLING_NONROOT=1` selected), privileged-mode
refusal without an explicit policy and on an unprivileged runtime, bounded timeout cleanup with no
lingering process, repeated invocations, `shell`, and the action/workflow text contract. The
action helper scripts are exercised too: host check fail-closed, provenance marker, output writing,
facts recording/cache copy, doctor wrapper and archive size/SHA-256 verification.

Untouched runtime suites rerun for this worktree:

```sh
python3 -m unittest discover -s runtime/manifest -p 'test_*.py'   # Ran 27 tests in 8.905s, OK
python3 -m unittest discover -s runtime/loader -p 'test_*.py'     # Ran 50 tests in 31.887s, OK (skipped=2)
python3 -m unittest discover -s runtime/sandbox -p 'test_*.py'    # Ran 37 tests in 11.257s, OK
```

## Runtime evaluator subset (dev-only)

Fresh per-case staged directories, default runtime root `/opt/darling` (non-setuid, uid 1000),
uid 1000, real Darling, real evaluator:

```sh
python3 tools/eval/run.py check --target candidate --suite runtime \
  --cases 'cli.macho.hello.v1,cli.macho.exit_zero.v1,cli.macho.exit_nonzero.v1,cli.macho.dylib_dlopen.v1,cli.signal.sigterm.v1' \
  --launcher /work/launcher/macos27 \
  --candidate-sha 0123456789abcdef0123456789abcdef01234567 \
  --out /tmp/results-runtime.json
```

Evaluator output: `check_rc=0`, `{"counts": {"pass_native": 5}, "target": "candidate"}`, elapsed 48 s
for the five cases (fresh prefix copy plus Darling shutdown per case).

| case | evaluator status (dev only) | exit/signal | launcher wall ms |
|---|---|---|---:|
| `cli.macho.hello.v1` | `pass_native` | exit 0 | 10937.6 |
| `cli.macho.exit_zero.v1` | `pass_native` | exit 0 | 9978.0 |
| `cli.macho.exit_nonzero.v1` | `pass_native` | exit 42 | 8283.0 |
| `cli.signal.sigterm.v1` | `pass_native` | signal 15 (launcher exit 143) | 8027.7 |
| `cli.macho.dylib_dlopen.v1` | `pass_native` | exit 0 | 8308.0 |

All durations are inside the 20-second oracle timeout and the launcher's 14-second internal
default; the pre-created nonroot prefix suppressed the first-run banner so stderr matched the
oracle receipts byte-for-byte on these fresh cases. This is dev container evidence only, not
hosted qualification and not an accepted baseline pass.

## Host-contract evaluator subsets (dev-only)

Fast subset (7 cases, 1 s):

```sh
python3 tools/eval/run.py check --target candidate --suite host \
  --cases 'host.cli.help_surface.v1,host.cli.capabilities_report.v1,host.receipt.fields.v1,host.run.malformed_truncated.v1,host.run.linux_elf_rejected.v1,host.run.missing_fixture.v1,host.sandbox.no_host_path.v1' \
  --launcher /work/launcher/macos27 \
  --candidate-sha 0123456789abcdef0123456789abcdef01234567 \
  --out /tmp/results-host-quick.json
```

Result: 7/7 `pass_host` (help surface, capabilities, receipt fields, malformed, ELF rejected,
missing fixture, host-path isolation).

Remaining 7 host cases (`host.cli.doctor_ok.v1`, `host.run.exit_status.v1`,
`host.run.signal_status.v1`, `host.run.timeout_cleanup.v1`, `host.env.no_secret_passthrough.v1`,
`host.workspace.cwd_files.v1`, `host.cleanup.repeated_invocation.v1`): 4 `pass_host`
(`exit_status`, `signal_status`, `workspace.cwd_files`, `cleanup.repeated_invocation`), 3
`incorrect` for the reasons below.

1. **`host.run.timeout_cleanup.v1`: frozen host-driver self-match defect (not a launcher
   failure).** The driver `tools/eval/host_cases.py:driver_fixture_timeout` checks
   `lingering = fixture in ps.stdout or case_dir in ps.stdout` after running `ps -eo pid,command`.
   The host driver process's own argv contains `--spec {"fixture":"bin/hang_probe","timeout":1}`
   (both under `run.py` and direct CLI), so `bin/hang_probe` is always present in `ps.stdout` and
   `no_lingering_process` is always false. Proof with a fake launcher that spawns nothing and exits
   124:

   ```sh
   sh -c 'printf "#!/bin/sh\nexit 124\n" > /tmp/fake-launcher && chmod +x /tmp/fake-launcher'
   python3 tools/eval/host_cases.py --driver fixture_timeout \
     --spec '{"fixture":"bin/hang_probe","timeout":1}' \
     --expect '{"launcher_exited":true,"no_lingering_process":true,"returned_within_bound":true}' \
     --launcher /tmp/fake-launcher
   ```

   Observed: `{"status":"incorrect", "checks":{"exit_nonzero":true,"launcher_exited":true,
   "no_lingering_process":false,"returned_within_bound":true}, "error":"rc=124 elapsed=0.00
   lingering=True"}`. The launcher itself returned 124 in 1.06 s with `returned_within_bound`
   true, and a direct check after the run showed no process matching `hang_probe` or the case
   directory; the only matching `ps` line was the host-driver invocation itself. `tools/eval/**`
   is outside F1-04 scope and was not edited; the coordinator needs to disposition or fix this
   driver check (for example exclude the driver/runner argv or match process start markers).

2. **`host.cli.doctor_ok.v1`: container lacks hosted runner context.** The dev container has no
   `RUNNER_OS`/`RUNNER_ARCH`/`ImageOS` and no action-recorded facts cache, so `manifest_tool` facts
   fail `runner_label` closed and `doctor` exits 1 with non-empty output. On a hosted runner the
   composite action records real facts to `<runtime-root>/.macos27/host-facts.json` and exports
   nonroot runtime mode; the launcher merges only the cached `runner` block when its own env lacks
   `RUNNER_*`. That overlay is covered by `test_action_facts_cache_runner_overlay`; hosted execution
   is still required for `host.cli.doctor_ok.v1`.

3. **`host.env.no_secret_passthrough.v1`: known Darling `SSH_AUTH_SOCK` injection gap.** Exit 0;
   `env.F0_ALPHA.hex=6f6e65` and `env.F0_EMPTY.len=0` matched; `env.GITHUB_TOKEN=absent` and
   `env.ACTIONS_RUNTIME_TOKEN=absent` matched; the host sentinel `/nonexistent/f0.sock` never
   reached the guest; but Darling's launchd injected its own listener
   (observed `env.SSH_AUTH_SOCK.len=28`, hex
   `2f746d702f6c61756e63682d6d69757457362f4c697374656e657273` = `/tmp/launch-miuW6/Listeners`),
   while the oracle expects `env.SSH_AUTH_SOCK=absent`. The launcher does not filter guest output;
   this stays a visible runtime gap (also affects `cli.macho.argv_env.v1`).

## Direct launcher checks in the dev container (dev-only)

- **Malformed / ELF / missing refusal** in a fresh directory (no prefix created,
  `malformed_prefix_created=no`, runtime never invoked):
  - `./malformed/truncated.macho` → exit 7, `macos27: error=fixture_macho_truncated ...`
  - `./malformed/elf_stub.bin` → exit 6, `macos27: error=fixture_elf_rejected ...`
  - `./bin/does_not_exist` → exit 3, `macos27: error=fixture_missing ...`
- **Timeout** `run --timeout 1 -- ./bin/hang_probe` → exit 124 in 1 s (direct) / 1.06 s (driver),
  stderr `macos27: error=timeout detail=guest timed out after 1.0s`, prefix present, no matching
  process immediately after or 0.3 s later. (The host driver's `no_lingering_process` still reports
  false because of its self-match, see above.)
- **Environment allowlist** `run --env F0_ALPHA=one --env F0_EMPTY= -- ./bin/argv_env` with host
  sentinels `GITHUB_TOKEN`, `ACTIONS_RUNTIME_TOKEN`, `SSH_AUTH_SOCK`: exit 0, empty stderr;
  `env.F0_ALPHA.len=3`, `env.F0_ALPHA.hex=6f6e65`, `env.F0_EMPTY.len=0`, `env.F0_BETA=absent`,
  `env.F0_ABSENT=absent`, `env.GITHUB_TOKEN=absent`, `env.ACTIONS_RUNTIME_TOKEN=absent`,
  `env.SSH_AUTH_SOCK.len=28` (Darling-injected listener, not the host sentinel).
- **Privilege policy** on the unprivileged install: `run --mode privileged` → exit 9
  `mode_unavailable`; `run --mode privileged --allow-privileged` → exit 9 (the loader never
  escalates an unprivileged runtime and never calls sudo); `run --mode rootless` → exit 9
  `user_namespaces_unavailable` (live probe failed); no prefix created for any refusal.
- **Receipt** (`MACOS27_ACTION_SHA=0123...` and `--runtime-root /opt/darling`): exit 0;
  `action_sha=0123456789abcdef0123456789abcdef01234567`, `backend_sha=bc9200ec...`,
  `runtime_digest=null` (`pending_build`), `fallback_count=0`, `runtime_usable=true`,
  `host_qualified=false` (no runner facts in the container), `receipt_status="unqualified_host"`,
  `target.oracle_epoch="darwin27.3-26C62"`, `eval_marker="trial_runtime_not_source_pinned"`,
  `runtime_provenance.marker="trial_runtime_not_source_pinned"`, `source_pinned=false`,
  `installed_commit="4f16480bc"`, `provenance_source="darling_version_probe"`; all required keys
  present. This shows the real Darling `--version --json` probe detecting the recorded nightly
  commit, not the source pin.
- **Capabilities**: exit 0; `host.arch="arm64"`, `host.page_size_bytes=4096`, `host.qualified=false`
  (no runner facts), profiles all `unqualified_host` with `supported=false`,
  `launcher.runtime.present=true`, `usable=true`, provenance marker
  `trial_runtime_not_source_pinned`.

Raw evaluator result JSON copies (disposable scratch, evidence coordinates only):

- `.work/tmp/f1-04-cache/dev-results/results-runtime.json` sha256
  `5f91cf26a60dfb75cc679e3c7e651b8b3d04c1dfbea07b9a6cd55f6fccf5ad2f`
- `.work/tmp/f1-04-cache/dev-results/results-host-quick.json` sha256
  `b9c688ba2d6124af2664b7a0a36694ca0e671ef66e2f6422d125bf356278ff6a`
- `.work/tmp/f1-04-cache/dev-results/results-host-rest.json` sha256
  `6da129a01f8c0841ffcefbeb9db1f799210012bd3cac0d33ece9300cadd3e8de`

## Limitations and what the coordinator must run

- Not GitHub-hosted runner qualification; no `make ratchet`, no baseline changes, no accepted
  passes. Hosted `ubuntu-26.04-arm` and `ubuntu-24.04-arm` runs of `.github/workflows/f1-qualify.yml`
  are required for the 14 host cases (especially `host.cli.doctor_ok.v1` with real runner facts and
  the action's nonroot install), the 20 F1-gated runtime cases, facts/doctor receipts and launcher
  receipt.
- `host.run.timeout_cleanup.v1` cannot pass through the frozen `tools/eval/host_cases.py` driver as
  written because of the driver's own-argv `ps` match (proved above); coordinator disposition is
  needed (driver fix is outside F1-04's owned paths).
- `host.env.no_secret_passthrough.v1` and `cli.macho.argv_env.v1` remain incorrect due to Darling's
  launchd `SSH_AUTH_SOCK` injection (runtime gap, kept visible).
- The dev container is default Docker (no user namespaces, no sudo): privileged root mode and
  rootless success were not exercised here; F1-02's development evidence records those modes, and
  this container verified the launch/refusal behavior of the unprivileged default.
- The composite `action.yml` itself was not executed end-to-end on GitHub-hosted runners here; the
  offline tests cover its helper scripts and contract text, and the container setup manually
  mirrored the default nonroot install and launcher steps. Hosted qualification of the composite
  action remains the coordinator's `f1-qualify.yml` run.
- The container's PID 1 is `sleep infinity`, so exited `darlingserver` children remain defunct
  zombies; they are not live processes, do not match the fixture/case command-line check, and real
  runner init reaps them.

## Reproduce

```sh
# macOS host unit tests
python3 -m unittest discover -s launcher -p 'test_*.py'

# dev container (development only)
docker run -d --name f1-04-dev --platform linux/arm64 ubuntu:26.04 sleep infinity
docker exec f1-04-dev sh -c 'apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends python3 xz-utils procps ca-certificates tar coreutils'
# copy verified archives into the container, then:
docker exec f1-04-dev sh -c 'tar -xJf /archives/darling-macho.tar.xz -C / && tar -xJf /archives/darling-host-arm64.tar.xz -C / && chown -R 1000:1000 /opt/darling && chmod -R a-s /opt/darling'
docker cp <worktree>/. f1-04-dev:/work/
docker exec f1-04-dev sh -c 'chown -R 1000:1000 /work && chmod +x /work/launcher/macos27 && mkdir -p /tmp/devhome && chown 1000:1000 /tmp/devhome'
docker exec -u 1000:1000 -e HOME=/tmp/devhome -e PYTHONDONTWRITEBYTECODE=1 -w /work f1-04-dev \
  python3 -m unittest discover -s launcher -p 'test_*.py'
docker exec -u 1000:1000 -e HOME=/tmp/devhome -e PYTHONDONTWRITEBYTECODE=1 -w /work f1-04-dev \
  python3 tools/eval/run.py check --target candidate --suite runtime \
  --cases 'cli.macho.hello.v1,cli.macho.exit_zero.v1,cli.macho.exit_nonzero.v1,cli.macho.dylib_dlopen.v1,cli.signal.sigterm.v1' \
  --launcher /work/launcher/macos27 --candidate-sha 0123456789abcdef0123456789abcdef01234567 \
  --out /tmp/results-runtime.json
```
