# F1-03 dev-only evidence (`runtime/sandbox/`)

This file records local development evidence for the sandbox primitives only. It is **dev-only**:
it is not a `pass_native` or `pass_host` claim, it does not qualify F1-04 on GitHub-hosted runners,
it never launches Darling or a guest Mach-O, and it does not touch `campaign/baseline/`, the case
ledger, fixtures, evaluator or queue. All commands ran from the F1-03 worktree at the committed
candidate; scratch logs stayed outside Git under `.work/tmp/f1-03-cache/`.

## macOS host

Host: macOS 27.3 (build 26C62), `Darwin 27.3.0 arm64`, `Python 3.9.6` (the same macOS oracle
machine class is merely the local dev host here; none of this is oracle or native runtime
evidence).

```sh
python3 -m unittest discover -s runtime/sandbox -p 'test_*.py'
# Ran 37 tests in 13.113s
# OK
# exit 0

python3 runtime/sandbox/sandbox.py selftest
# {
#   "checks": {
#     "capture_limit": true,
#     "cleanup": true,
#     "env_allowlist": true,
#     "guest_path_allowed": true,
#     "host_path_rejected": true,
#     "integrity_detects_change": true,
#     "isolation_report": true,
#     "run_bounded": true,
#     "spawn_error": true,
#     "stage_case": true,
#     "stdin_passthrough": true,
#     "timeout_cleanup": true,
#     "traversal_rejected": true
#   },
#   "ok": true,
#   "schema": "action-macos-27.sandbox-selftest.v1"
# }
# exit 0

python3 runtime/sandbox/sandbox.py probe-timeout --timeout 0.3 --grace 0.2 -- python3 -c 'print("hi")'
# timed out during Python cold start on this loaded host; JSON timed_out=true, rc=-15, exit 124
# (verified earlier with --timeout 2: rc=0, stdout_b64="aGkK", exit 0)
```

Observed macOS detail: a child Python process may inject `__CF_USER_TEXT_ENCODING` into its own
environment via CoreFoundation after exec; `build_env` never copies it from the host and the test
allows only that OS-injected key on Darwin while asserting that `GITHUB_TOKEN`,
`ACTIONS_RUNTIME_TOKEN`, `SSH_AUTH_SOCK` and arbitrary host sentinels never reach the child.

## Docker `ctrs` Linux arm64 (dev-only)

Local Docker context `ctrs` (Linux arm64 engine); image `python:3.12-alpine` pulled at digest
`sha256:3ed2b2d6f92e4b4fce1ae0ea0e6759f05799626387ec288962e947565ab7d3dc`. Only the
`runtime/sandbox` directory was mounted read-only at `/sandbox`; no host repository, home or
secrets were mounted or passed in environment. Tests performed no network calls (only the image
pull used the network). No Darling, loader or runtime was present.

```sh
docker --context ctrs run --rm --init --platform linux/arm64 \
  -v "$PWD/runtime/sandbox:/sandbox:ro" -w /sandbox \
  -e PYTHONDONTWRITEBYTECODE=1 python:3.12-alpine \
  sh -c 'uname -srm; python3 --version; python3 -m unittest discover -s /sandbox -p "test_*.py" -v'
# Linux 7.3.7 aarch64
# Python 3.12.16
# ... 36 tests ok ...
# test_stage_case_repo_fixtures_if_present (test_sandbox.StageCaseTests...) ... skipped 'campaign/cases/fixtures not present'
# ----------------------------------------------------------------------
# Ran 37 tests in 5.396s
#
# OK (skipped=1)
# exit 0

docker --context ctrs run --rm --init --platform linux/arm64 \
  -v "$PWD/runtime/sandbox:/sandbox:ro" -w /sandbox \
  -e PYTHONDONTWRITEBYTECODE=1 python:3.12-alpine \
  sh -c 'uname -srm; python3 --version; python3 sandbox.py selftest; echo selftest_rc=$?'
# Linux 7.3.7 aarch64
# Python 3.12.16
# { ... "ok": true, "schema": "action-macos-27.sandbox-selftest.v1" ... }
# selftest_rc=0
```

Notes and limitations of this dev-only run:

- 36/37 tests passed and 1 test was skipped only because `campaign/cases/fixtures` was not mounted
  into the container (`test_stage_case_repo_fixtures_if_present` checks the real repository
  fixture tree on the macOS host run, where it passed).
- The container ran with `--init` so an init process reaps orphaned grandchildren, mirroring
  systemd/launchd reaping on real runners; the unit-test `pid_alive` helper also treats a Linux
  zombie state (`Z` in guarded `/proc/<pid>/stat`) as dead so a container PID 1 that does not reap
  orphans cannot produce a false lingering-process result.
- The image is Alpine (musl, Python 3.12.16), not the qualified `ubuntu-26.04-arm` /
  `ubuntu-24.04-arm` glibc runner images (Python 3.14 / 3.12); this run proves Linux/aarch64
  portability of the stdlib-only sandbox tests, not hosted-runner or F1-04 qualification.
- No Windows, x86_64, kernel namespace, mount, VM, Darling, loader, launcher or Apple asset was
  exercised. `host.*` case statuses in the evaluator remain unchanged (not re-run here).
