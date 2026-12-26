# F1 qualification record — composite action + launcher on hosted ARM64 runners

Milestone: F1 (launcher and runtime closure). Closing set approved by the owner via Chief of Staff
request `b72924c2-c0b4-4c2e-a324-5f02fd83301f` ("Approve F1 closing set and start F1-01"): 14 host
cases + 20 F1-gated runtime cases = 34 exact IDs listed in `F0-closing-set.md` question 7. Oracle epoch
`darwin27.3-26C62`; corpus `sha256 b53e8d8dbe189b239f484469df16f3519cb2de53782d4e2778f4d90e3db307a5`;
evaluator `sha256 c7410954ca8597f0f7786784caf9a7192d6db789bd7214e4d6f8e72b40b234a1`; references
darling `bc9200ec6d2d8fe9c729de9b9ce23bf02da032b0`, usr `abf3d35947ab1684b2afec56a88bfd7db380d4fc`
(owner re-pin). Candidate commit: `3c54a07ee9bc0d714a38ee6f69b2abab32b876f8` (main).

## Hosted qualification run

- Workflow: `.github/workflows/f1-qualify.yml` (workflow_dispatch; contents: read; checkout pinned
  `actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1` v7.0.1; `uses: ./` composite action;
  `actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9` v7.0.2).
- Run: https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/52003805154
  at head `3c54a07ee9bc0d714a38ee6f69b2abab32b876f8`, 2026-12-26T20:24:39Z.
  Jobs: `F1 qualify (ubuntu-26.04-arm)` success, `F1 qualify (ubuntu-24.04-arm)` success, each ~8 min.
  Prior run 52000768041 at `0cd55a5` surfaced the two environment defects fixed in `3c54a07` (below).
- Runner facts recorded by the action and manifest tool on each runner: `facts-<runner>.json`.
- Artifacts copied unmodified into `campaign/preflight/f1-runs/52003805154/`:

| file | bytes | sha256 |
|---|---|---|
| `results-ubuntu-26.04-arm.json` | 39955 | `c5efa1f3f5c1a6b2f3301af3c775534b6a68bca1168ba26b9443d6463ed29d8d` |
| `results-ubuntu-24.04-arm.json` | 39956 | `2c4f36cce1eb22917abac46232cb4736adf9316a728d28b8d6937271fe22f368` |
| `facts-ubuntu-26.04-arm.json` | 11086 | `1eb030406291472f0ccc42a5bef6e909238bdf884534fb9b03e3ad2afc463fbe` |
| `facts-ubuntu-24.04-arm.json` | 11046 | `3a3e50a40dcbff9b81c2000ec8ceab4c7579b0f95a2a1f69c2b14914fed8e9e5` |
| `launcher-receipt-ubuntu-26.04-arm.json` | 20458 | `c050fa20356b1b6dc4b2701c2cbabb536952d61258e8ebb58acdb9ded3427612` |
| `launcher-receipt-ubuntu-24.04-arm.json` | 20416 | `7c2c3e4842bb3c611134b4f73dbcc35d4b4ed1107fb06c1e25dbe9597a599235` |

## Results (identical pass set on both runners)

`python3 tools/eval/run.py ratchet --results <file> --candidate-sha 3c54a07...` → `{"ratchet":"ok",
"executed":56,"accepted":{"cross":0,"host":14,"runtime":35}}`, exit 0, on each runner's results file.

| suite | pass | incorrect | blocked |
|---|---:|---:|---:|
| runtime (42 required) | 35 `pass_native` | 7 `incorrect` | 0 |
| host (14 required) | 14 `pass_host` | 0 | 0 |
| cross (1 required) | 0 | 0 | 1 (`cross_toolchain_not_qualified`, gated F3) |

**F1 closing set: 34/34 pass on both `ubuntu-26.04-arm` and `ubuntu-24.04-arm`** — all 20 F1-gated
runtime cases (12 `cli.macho.*`, 5 `cli.signal.*`, 3 `packaging.macho_validate_*`) and all 14
`host.*` cases (including `host.run.timeout_cleanup.v1`, `host.env.no_secret_passthrough.v1`,
`host.sandbox.no_host_path.v1`, `host.cleanup.repeated_invocation.v1`, `host.cli.doctor_ok.v1`).

Extra genuine `pass_native` results outside the F1 gate (15, identical on both runners, accepted into the
baseline by `make ratchet --update` after this full sweep; denominators unchanged): `cli.macho.arm64e_pac.v1`,
`cli.macho.abi_calls.v1`, `cli.fs.basic.v1`, `cli.fs.dir_iter.v1`, `cli.fs.mmap.v1`, `cli.fs.locks_shm.v1`,
`cli.fs.errno.v1`, `cli.process.fork_exec_spawn_fd.v1`, `cli.process.poll_kqueue.v1`,
`cli.concurrency.threads_tls_atomics.v1`, `cli.concurrency.workqueue_gcd.v1`, `cli.mach.vm_ports_messages.v1`,
`cli.net.unix_socket.v1`, `cli.net.tcp_loopback.v1`, `cli.time.clocks.v1`.

Baseline updated by the command (`make ratchet --results ... --candidate-sha 3c54a07... --update`):
`accepted.runtime = 35`, `accepted.host = 14`, `accepted.cross = 0`, `candidate_sha = 3c54a07...`; all
42 runtime denominators unchanged.

## Failing cases recorded (outside the F1 closing set; visible gaps, not normalized)

| case | gate | observed |
|---|---|---|
| `cli.process.pty.v1` | F2 | stdout hash differs from oracle (`1d457b1ffa80 != 0e674f24ca67`) — terminal/termios behavior gap |
| `cli.net.dns_localhost.v1` | F2 | timed out at 20 s (exit 124) on both runners — getaddrinfo/localhost resolution gap |
| `cli.identity.uname_sysctl.v1` | F2 | stdout differs — Darling reports 26.4/25E246/25.4.0/4096 vs oracle 27.3/26C62/27.3.0/16384 (known epoch divergence) |
| `packaging.tar_roundtrip.v1` | F3 | stdout hash differs (`ec075b0b74d5`/`c0128db6560b` != `29c5033b29c1`) — timestamp/uid fields or tar format difference, not yet triaged |
| `services.bootstrap.lookup.v1` | F5 | timed out at 20 s (exit 124) |
| `swift.hello.v1` | F5 | timed out at 20 s (exit 124); earlier F1-02 dev run showed Swift major 26 vs 27 divergence |
| `swift.foundation.v1` | F5 | timed out at 20 s (exit 124) |
| `build.c_project.hello.v1` | F3 | blocked `cross_toolchain_not_qualified` (cross build not implemented until F3) |

## Defects found and fixed in F1 (each with executable guard)

1. **Frozen timeout driver self-match (`9cc4fb5`).** `tools/eval/host_cases.py::driver_fixture_timeout`
   scanned `ps` for the fixture name, which also matched its own `host_cases.py --spec ... "fixture":
   "bin/hang_probe"` argv, so `no_lingering_process` was false even for a correct launcher (a fake
   `exit 124` launcher also "passed"). Replaced with process-group liveness + case-dir/fixture markers
   excluding ancestor PIDs and a `waited_for_timeout >= 0.9 * timeout` requirement; negative control
   `fake_timeout_exit` added (18/18 controls reject). Baseline regenerated for the evaluator digest.
2. **Darling launchd injects `SSH_AUTH_SOCK` into guests (`3c54a07`).** First hosted run (52000768041)
   failed `cli.macho.argv_env.v1` and `host.env.no_secret_passthrough.v1` with
   `env.SSH_AUTH_SOCK.len=28` (`/tmp/launch-.../Listeners`) while the oracle expects
   `env.SSH_AUTH_SOCK=absent`. Root cause traced in Darling source: shellspawn inherits the launcher/
   launchd environment; `DARLING_CLEAN_ENV=1` makes it clear inherited variables except its clean set.
   Fix in `runtime/loader/loader.py`: set `DARLING_CLEAN_ENV=1` in the launcher process env and pass
   `--env K=V` through the guest image's own env utility (`darling exec <runtime>/libexec/darling/usr/bin/env
   K=V... ./fixture`; the host `/usr/bin/env` is the wrong binary; missing guest env utility fails closed
   with exit 8). Loader tests updated (53 tests OK, 2 macOS skips) with new tests for clean-env,
   `--env` via guest env utility, and command construction; launcher tests 17 OK; README updated.
   Docker `ctrs` dev check confirmed `cli.macho.hello.v1` and `cli.macho.argv_env.v1` `pass_native` and
   `host.env.no_secret_passthrough.v1` `pass_host` before the hosted re-run.
3. **Host-arm64 trial digest typo (`b52e624`).** `donors/README.md` and `runtime/manifest/manifest.json`
   recorded `...dd7af1` instead of the upstream `SHA256SUMS` value `...dd4eb1` for
   `darling-20261225-4f16480bc4-host-arm64.tar.xz`; corrected and manifest `manifest_digest` /
   `runtime_digest.definition_digest` refreshed (`ed514688...` / `07b70bfa...`).

## Verdict and next

F1's approved closing set (34 cases) passes on both qualified hosted ARM64 runners at exact candidate
`3c54a07e` with receipts, and `make ratchet` accepted the full sweep (`runtime 35/42`, `host 14/14`,
`cross 0/1`). F1 stands implemented and qualified. Remaining failures are the recorded F2/F3/F5 gaps
above; no exclusion or normalization was added. Next milestone is F2, which requires an owner checkpoint
(draft F2 closing set and tickets from `campaign/queue.tsv` and stop for approval); F2 is not started.

## Reproduce

```sh
gh workflow run f1-qualify.yml -R laputa-systems/action-macos-27-emulated --ref main
gh run download <run-id> -R laputa-systems/action-macos-27-emulated -D <dir>
python3 tools/eval/run.py ratchet --results <dir>/f1-qualify-ubuntu-26.04-arm-<run-id>-1/results-ubuntu-26.04-arm.json \
  --candidate-sha <head-sha>
```
