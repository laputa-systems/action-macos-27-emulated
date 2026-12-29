# F1-03 sandbox contract (`runtime/sandbox/`)

Scope: `runtime/sandbox/**` only. This unit supplies the workspace staging, environment allowlist,
host-path argument policy, bounded execution/cancellation, cleanup and fixture-integrity primitives
that the F1 host-contract cases require. It does not implement a launcher, a Darling runtime, a
loader, the evaluator, the action or a rival plan; `ROADMAP.md`, `campaign/queue.tsv` and the F0
closing set stay canonical.

Owner constraints applied here:

- Host cases are `pass_host` evidence only. Nothing in this unit is a `pass_native` claim, changes
  the corpus/baseline/fixtures or edits another lane's paths.
- Execution mode stays least-privilege per the F1-01 manifest: `DARLING_NONROOT` →
  `DARLING_ROOTLESS` → a narrow, explicit, reviewed sudo exception only if neither passes the
  corpus. No silent privilege escalation, no host toolchain deletion.
- No Apple firmware/IPSW, Xcode, SDK/sysroot, proprietary libraries or owngoal assets are used or
  referenced; Darling is the owner-approved default redistributable candidate (GPL-3.0, dev
  trials under source/notice compliance, no redistribution claim until legal review closes).
- Oracle epoch is `darwin27.3.1-26C91` (advanced 2026-12-29 from `darwin27.3-26C62`); the 4K host page versus 16K oracle page comparison is
  never normalized.
- The qualified runners (`ubuntu-26.04-arm`, `ubuntu-24.04-arm`) block unprivileged `uid_map`
  and unprivileged mount/PID/net namespaces through AppArmor and have no `/dev/kvm`; this module
  therefore uses no kernel namespaces, mounts, setuid or sudo.

## What a sandbox must guarantee for the F1 host cases

| case | sandbox guarantee |
|---|---|
| `host.workspace.cwd_files.v1` | `stage_case` copies the `bin/` and `malformed/` fixture trees into a fresh per-invocation `case-*` directory under the work directory and creates `HOME=<case_dir>/.home`, `TMPDIR=<case_dir>/.tmp`. The launcher runs the guest with `cwd=<case_dir>`; relative paths, `mkdir`/`chdir` inside that directory and `chdir("/")` then losing the relative file behave as normal workspace semantics. Each invocation gets a new case directory. |
| `host.env.no_secret_passthrough.v1` | `build_env` emits only `PATH`, `HOME=<case_dir>/.home`, `TMPDIR=<case_dir>/.tmp`, `LANG=C.UTF-8` plus explicit, validated `extra_env` entries. It reads only `PATH` from the host/base environment; `GITHUB_TOKEN`, `ACTIONS_RUNTIME_TOKEN`, `SSH_AUTH_SOCK` and every other host variable are absent even when present in `os.environ`. `extra_env` cannot override the reserved core keys. |
| `host.sandbox.no_host_path.v1` | Every non-empty guest argv token is checked by `check_host_path_arg` (using `resolve_guest_path`) before execution. Absolute paths outside the case directory, any `..` component, and symlinks resolving outside (including a bare symlink name inside the case directory) are rejected with `PathEscapeError`. The launcher must fail closed: exit non-zero and not signaled without executing the guest, so a host sentinel file is never read. This is an argument policy, not a VM or kernel namespace claim (see non-scope). |
| `host.run.timeout_cleanup.v1` | `run_bounded` starts the child in a new session/process group. On timeout or cancellation it sends `SIGTERM` to the whole group, waits `grace` seconds, then sends `SIGKILL` to the group; it closes pipes, reaps the child and drains bounded output before returning. On a normal leader exit, any remaining process-group members are terminated the same way. `timed_out=true` with a non-zero signal-derived `rc` is returned within the bound, and no process in the group remains after return. |
| `host.cleanup.repeated_invocation.v1` | Repeated invocations in the same work directory use independent fresh case directories, fresh environment dicts and independent process groups/exit statuses. `cleanup` removes a case tree (idempotent) so no state survives between invocations. |
| fixture/aux integrity | `stage_case` records SHA-256 for every staged main and aux fixture file. `verify_integrity(case_dir, expected_hashes)` re-hashes them after a run and reports modified, missing or symlink-substituted paths. `host.*`/`cli.macho.*` fixtures are copied, never mutated in place, and `bin/libprobe.dylib` is covered as an aux file when present in `hashes`. |

The host drivers in `tools/eval/host_cases.py` remain the authority for invocation shape:
`<launcher> run [--env K=V]... [--timeout <sec>] -- ./<fixture> argv...`. The launcher passes parsed
`--env` entries as `extra_env` to `build_env`; the evaluator's sentinel host environment is never
forwarded. The launcher, not this module, maps a guest exit code through unchanged, maps a
signal-killed guest to `128+signal` (`host.run.signal_status.v1`), maps timeout to a non-zero exit
within the bound, and rejects malformed/ELF/missing fixtures through the loader path.

## API contract

Import from `runtime/sandbox/sandbox.py` (stdlib only; add `runtime/sandbox` to `sys.path` or load
the file). Exceptions: `SandboxError` for invalid/unsafe input; `PathEscapeError(SandboxError)` for
guest path escapes.

### `stage_case(source_fixtures_dir, work_dir) -> dict`

- Copies only the `bin/` and `malformed/` subdirectories of `source_fixtures_dir` into a new
  `tempfile.mkdtemp(prefix="case-", dir=work_dir)` directory, preserving regular file modes.
  Other top-level fixture-tree entries (`src/`, `buildproj/`, `build.sh`) are ignored.
- Rejects (with `SandboxError`) a symlinked source or work path, a symlinked `bin`/`malformed`
  entry, any symlink anywhere inside the copied trees, unsupported file types (FIFO/device/socket),
  unsafe entry names and a source with neither `bin/` nor `malformed/`. A partial copy is removed
  on failure.
- Creates `HOME=<case_dir>/.home` and `TMPDIR=<case_dir>/.tmp` with mode `0700`.
- Returns `{"case_dir", "home", "tmp", "source", "staged", "hashes"}` where all paths are
  absolute, `staged` is the sorted list of staged relative paths, and `hashes` maps each staged
  relative path to its SHA-256 hex digest. Offline, deterministic, safe to call repeatedly.

### `build_env(case_dir, extra_env=None, base=None) -> dict`

- Pure (no filesystem side effects; `stage_case` creates `.home`/`.tmp`). Always returns exactly:
  `PATH` (from `base["PATH"]` if valid, else `/usr/local/bin:/usr/bin:/bin`), `HOME=<case_dir>/.home`,
  `TMPDIR=<case_dir>/.tmp`, `LANG=C.UTF-8`, plus sorted explicit `extra_env` keys. `base` defaults
  to `os.environ`; no key other than `PATH` is ever copied from it.
- Rejects non-mapping `extra_env`/`base`, invalid keys (must match `[A-Za-z_][A-Za-z0-9_]*`),
  non-string values and values containing NUL, LF or CR. Reserved keys (`PATH`, `HOME`, `TMPDIR`,
  `LANG`) cannot be overridden through `extra_env`. A mutated returned dict never affects a later
  call.

### `run_bounded(argv, cwd, env, stdin_bytes=b"", timeout=20.0, capture_limit=None, grace=1.0, cancel_event=None, cancel_callback=None, catch_signals=True, poll_interval=0.02) -> dict`

Return dict keys, stable for every outcome (including spawn errors):

| key | meaning |
|---|---|
| `rc` | child exit code (`0..255`) or negative signal number (`-signum`); `None` on spawn error or if the child could not be reaped |
| `stdout`, `stderr` | captured bytes (up to `capture_limit` per stream when set); never `str` |
| `timed_out` | `True` when the timeout deadline triggered group termination |
| `signaled` | `True` when `rc` is negative (child terminated by a signal) |
| `duration_ms` | rounded monotonic wall duration from before spawn through cleanup and reap |
| `cancelled` | `True` when cancellation (`SIGTERM`/`SIGINT` to the runner, `cancel_event`, or `cancel_callback`) triggered group termination |
| `cancelled_by_signal` | integer signal number received by the runner when cancellation came from a signal, else `None` |
| `stdout_truncated`, `stderr_truncated`, `truncated` | capture-cap flags (`truncated` is the OR) |
| `capture_limit` | the effective per-stream cap (`None` = unbounded) |
| `error` | empty normally; non-empty spawn error text for `OSError` (missing executable, bad cwd, permission denied) |

- Spawns `argv` with `cwd` and the supplied `env` only, `stdin=PIPE`, `stdout=PIPE`, `stderr=PIPE`,
  `start_new_session=True`, `close_fds=True`. `argv` must be a non-empty sequence of non-NUL
  strings; `env` must be a valid string mapping; `stdin_bytes` must be bytes-like and is written
  with backpressure (a child exiting without reading stdin is handled without hanging or EPIPE).
- Reads stdout/stderr with non-blocking selectors and drains pipes continuously, so large child
  output cannot deadlock and cannot grow memory beyond the chosen `capture_limit`.
- On timeout or cancellation: closes stdin, sends `SIGTERM` to the process group, drains while
  waiting up to `grace` seconds for the leader to exit and the group to vanish, then sends
  `SIGKILL` to the group; drains remaining buffered output to EOF with a bounded deadline, closes
  all pipes and reaps the child. `timed_out` is `True` with a negative-signal or non-zero `rc`.
- On normal leader exit: closes pipes and reaps the leader; if any process remains in the group it
  receives `SIGTERM`, then after `grace` `SIGKILL`. If descendants keep pipes open after the leader
  exits, the invocation is still bounded by `timeout` and reports `timed_out=true` when the
  deadline expires.
- Cancellation inputs: `SIGTERM` and `SIGINT` handlers are installed only when `catch_signals=True`
  and the call runs on the main thread (restored in `finally`); they set a flag and return a
  structured `cancelled=true` result instead of raising. `cancel_event` is polled via `is_set()`
  and `cancel_callback()` is polled each loop with no arguments; either truthy value cancels.
  Cancellation is checked at least every `poll_interval` (default 20 ms).
- `timeout=None` disables the deadline; `capture_limit=None` (default) is unbounded per stream.
  `grace` must be finite and non-negative; `capture_limit` must be `None` or a non-negative int.
- Not safe for concurrent signal capture from multiple threads; callers in worker threads should
  pass `catch_signals=False` and use `cancel_event`/`cancel_callback`.

### `cleanup(case_dir) -> bool`

Removes a staged case directory tree (`shutil.rmtree`, with a one-time chmod retry for read-only
entries). Returns `True` when removed and `False` when already absent. Refuses (`SandboxError`)
symlinks, non-directories, directories whose basename does not start with `case-` (only
`stage_case` directories are cleaned), `"/"`, `$HOME` and paths with fewer than two path
components. It never follows symlinks during removal.

### `verify_integrity(case_dir, expected_hashes) -> list`

`expected_hashes` maps safe relative POSIX paths (`bin/<fixture>`, aux files such as
`bin/libprobe.dylib`, `malformed/<file>`) to non-empty SHA-256 strings. Re-hashes each path after a
run and returns sorted problem records `{"path", "status", "expected", "actual"}` where `status`
is `"modified"` (including symlink/non-regular/unreadable substitutions; `actual` is the new SHA-256
or `"symlink"`/`"not_regular"`/`"unreadable"`) or `"missing"` (`actual` is `None`). Extra files
created by the guest inside the workspace are ignored. An empty list means intact. Invalid paths
or hashes raise `SandboxError`.

### `resolve_guest_path(case_dir, guest_arg) -> str`

Resolves a guest path argument to an absolute real path inside `case_dir`. Rejects with
`PathEscapeError`: absolute paths outside `case_dir`, any `..` path component (even if it would
resolve back inside), and existing symlinks (or symlinked parents) resolving outside `case_dir`.
Rejects empty/NUL/non-string arguments and a missing or symlinked `case_dir` with `SandboxError`.
Nonexistent targets inside `case_dir` are allowed (needed for missing-fixture handling by the
loader).

### `check_host_path_arg(case_dir, arg) -> str`

The launcher-side host-path isolation gate. The empty token passes through unchanged. Every
non-empty token is resolved against `case_dir` with `resolve_guest_path`: ordinary tokens that do
not name an escaping path (`macho`, `42`, `one`, `c\nd`, `two value`, `bin/hello`, ...) pass through
unchanged, while absolute paths outside `case_dir`, any `..` component and symlinks resolving
outside (including a bare symlink name such as `escape-file`) raise `PathEscapeError`. Returns the
original token on success. Launchers must call it for every non-empty guest argv token before
invoking the guest and fail closed (non-zero, non-signaled exit) on `SandboxError`.

### `isolation_report(case_dir) -> dict`

Offline report (schema `action-macos-27.sandbox-isolation.v1`) with `case_dir`, `checks`
(`case_dir_absolute`, `case_dir_exists`, `case_dir_is_dir`, `case_dir_not_symlink`,
`env_keys_allowlisted`, `home_inside_case_dir`, `tmpdir_inside_case_dir`, `no_secret_env_keys`,
`no_escaping_symlinks`), `env_keys`, `symlinks`, `escaping_symlinks`,
`host_path_isolation_contract` and `ok`. It verifies that the allowlisted environment exposes only
`PATH`/`HOME`/`TMPDIR`/`LANG` (with `HOME`/`TMPDIR` confined to the case directory), that no host
secret variable appears, and that no symlink escapes the case directory. It performs no
filesystem writes. The contract record names `host.sandbox.no_host_path.v1`, the
`host_path_isolation` driver, the enforcing `check_host_path_arg` gate and
`kernel_isolation: false` — it documents the argument-policy test contract without claiming VM or
namespace isolation.

## CLI

```sh
python3 runtime/sandbox/sandbox.py selftest
python3 runtime/sandbox/sandbox.py probe-timeout [--timeout SEC] [--grace SEC] \
  [--capture-limit N] [--cwd DIR] -- CMD [ARG...]
```

- `selftest`: offline self-contained check (synthetic fixtures under a temporary directory; no
  network, Darling or repository files needed). Prints deterministic JSON
  `{"schema":"action-macos-27.sandbox-selftest.v1","ok":bool,"checks":{name:bool,...}}` with sorted
  keys and no paths/timings; exit `0` when all checks pass, `1` otherwise.
- `probe-timeout`: runs `CMD...` with the child's working directory set to `--cwd DIR` (default:
  the current directory) and with a temporary isolated `HOME`/`TMPDIR` created under a
  per-probe `sandbox-probe-*` directory (removed before exit; the caller's `--cwd` is not given a
  `.home`/`.tmp` and sandbox itself writes nothing there). Prints JSON
  `{"schema":"action-macos-27.sandbox-probe.v1", "rc", "stdout_b64", "stderr_b64",
  "stdout_len", "stderr_len", "stdout_sha256", "stderr_sha256", "timed_out", "signaled",
  "duration_ms", "cancelled", "cancelled_by_signal", "stdout_truncated", "stderr_truncated",
  "truncated", "capture_limit", "error"}` with sorted keys and ASCII-escaped JSON. Exit codes:
  `0` command exited `0`; `1` non-zero exit or signal; `124` timeout; `130` cancelled; `125` spawn
  error; `2` usage/validation error. Duration is inherently host-dependent; all other structure
  is deterministic. This subcommand is for integration smoke tests and does not claim any case
  pass status.

## Limits, defaults and truncation deviations

- `timeout` default `20.0` s (matching the frozen host-case `timeout_sec=20` ceiling); `grace`
  default `1.0` s; cancellation/poll interval default `20 ms`; I/O chunk size 64 KiB with at most
  four chunks per wake so timeout/cancellation checks cannot be starved by a fast pipe writer.
- `capture_limit` is `None` by default: stdout and stderr are captured **unbounded** per stream to
  preserve exact bytes for hash comparison. The F1 host-contract fixtures are small (their binaries
  are ~33 KiB and their expected stdout/stderr are tiny), so the contract path must keep the
  default unbounded capture. An explicit `capture_limit=N` caps **each** stream at its first `N`
  bytes, drains and discards the remainder without blocking the child, and sets
  `stdout_truncated`/`stderr_truncated`/`truncated`. Truncated bytes change stdout/stderr SHA-256,
  so any `stdout_sha256`/`stderr_sha256` over a truncated stream must never be compared against
  oracle receipt hashes; use a cap only for diagnostic/opt-in runs where exact hash comparison is
  not performed. `capture_limit=0` retains no bytes and flags any output.
- `stdin_bytes` is supplied in caller memory; there is no streaming stdin API and no stdin size
  cap. No output-size-based kill, CPU/memory rlimit or cgroup is implemented.

## Interface for F1-02 loader and F1-04 launcher

F1-02 (`runtime/loader/**`) and F1-04 (`action.yml`, launcher) import this module; no files outside
`runtime/sandbox/**` are edited here. A launcher flow that satisfies the host cases:

```python
import sandbox

staged = sandbox.stage_case(fixtures_dir, work_dir)
try:
    for token in guest_argv:
        sandbox.check_host_path_arg(staged["case_dir"], token)
    env = sandbox.build_env(staged["case_dir"], extra_env=parsed_env)
    result = sandbox.run_bounded(
        [loader, loader_args...], cwd=staged["case_dir"], env=env,
        stdin_bytes=stdin_bytes, timeout=timeout_sec, cancel_event=cancel_event,
    )
    problems = sandbox.verify_integrity(staged["case_dir"], staged["hashes"])
finally:
    sandbox.cleanup(staged["case_dir"])
```

- The launcher chooses the fixture bytes/main+aux hashes from the staged tree (or the ledger) and
  must fail on modified/missing fixtures (`verify_integrity` non-empty) rather than pass.
- The launcher maps guest exit status: `result["rc"] >= 0` → pass through; `result["rc"] < 0` →
  exit `128 + (-rc)` for signal cases; `result["timed_out"]` → non-zero exit within the bound;
  `result["cancelled"]` → non-zero cleanup exit; `result["rc"] is None` (spawn error) → non-zero,
  non-signaled exit.
- Do not call `check_host_path_arg` on loader-internal paths such as the loader binary or runtime
  root; call it on guest argv tokens. Ordinary non-path tokens that do not escape the case
  directory are returned unchanged; the empty token is returned unchanged.
- `isolation_report` is available for `doctor`/diagnostic output; `host.sandbox.no_host_path.v1`
  passes only if the launcher's argument gate rejects the host sentinel and exits non-zero without
  signaling.
- F1-02's loader must not implement its own timeout/kill loop for host cases: use `run_bounded` so
  process-group SIGTERM→grace→SIGKILL cleanup and reaping are consistent.

## Execution-mode policy and privilege boundary

This unit follows `runtime/manifest/manifest.json` (`runtime.execution_modes.selection_order`:
`DARLING_NONROOT`, `DARLING_ROOTLESS`, `narrow_reviewed_sudo_exception`;
`silent_privilege_escalation: false`; `host_toolchain_deletion: false`). The sandbox itself:

- never calls `sudo`, `setuid`, `setgid`, `unshare`, `mount`, `bwrap`, `chroot`, `nsenter` or
  `capsh`, and never changes file ownership or host toolchains;
- runs all child processes as the invoking runner user in a new session/process group, using only
  the staged case directory and the allowlisted environment;
- performs no kernel namespace/mount/VM isolation, because F0-03 receipts show AppArmor
  (`kernel.apparmor_restrict_unprivileged_userns=1`) blocks unprivileged `uid_map` and unprivileged
  mount/PID/net namespaces on both qualified runner images and `/dev/kvm` is absent; the least
  privilege path is `DARLING_NONROOT` first, with `DARLING_ROOTLESS` only if user namespaces are
  made usable within policy and a narrow reviewed sudo exception only if neither passes the
  corpus;
- leaves selection/recording of the Darling execution mode to F1-02/F1-04 and the manifest; if a
  reviewed narrow sudo exception is ever used by the launcher, these primitive guarantees (case
  directory staging, env allowlist, process-group bounds, cleanup) still hold, but no claim is made
  here that sudo is approved or selected. This module never escalates privilege by itself.

## Explicit non-scope

- **Not a security boundary against hostile guest code.** A guest process still runs with the
  runner user's OS permissions. There is no filesystem sandbox beyond staging the case directory
  and rejecting path *arguments* via `check_host_path_arg`; guest code that opens a host path
  internally is outside this module's enforcement. Kernel namespace/mount/PID/net isolation and
  VMs are not implemented because the qualified runners block unprivileged namespaces and `/dev/kvm`
  is absent. Any future kernel-backed confinement requires an explicit reviewed design and does not
  change the fixture contract.
- **No secret filtering beyond the environment allowlist.** `build_env` never copies host
  variables except `PATH`; explicitly passed `extra_env` values are forwarded by caller choice.
  There is no content scanning of files, argv values, stdout/stderr or stdin for secrets.
- **No network egress policy implementation.** The sandbox opens no network itself and neither
  grants nor restricts guest networking; no egress/allowlist/proxy policy is implemented here.
  Network policy belongs in F1-04's launcher/runtime provisioning (and later network-profile
  qualification), not in this staging/execution primitive; `host.net.*`/F2 network probes stay
  explicit future cases. The offline tests here perform no network calls.
- **No resource confinement beyond time and capture bounds.** No CPU/memory/disk/PID rlimits,
  cgroups, quota, file-size limits or output-size kills; `capture_limit` bounds retained bytes, not
  child behavior. `/dev/kvm`, GUI, APFS, keychain/TCC and other native residuals stay native.
- **No Darling, loader, Mach-O validation, signal-to-exit mapping, receipt, doctor/capabilities CLI
  or action.** Those belong to F1-02/F1-04/F1-01; host fixtures are not executed by this unit.
- **No corpus, baseline, fixture, evaluator, queue, ledger or manifest edits.**

## Design note: Python 3 stdlib only (consistent with F1-01)

This module uses only the Python 3 standard library (`argparse`, `base64`, `collections.abc`,
`hashlib`, `json`, `math`, `os`, `re`, `selectors`, `shutil`, `signal`, `stat`, `subprocess`,
`sys`, `tempfile`, `threading`, `time`) and `unittest` for tests. No third-party package, Python
framework, package manager or new Rust crate is introduced. Rationale matches F1-01:

- the qualified runners ship `python3` (3.12 on `ubuntu-24.04-arm`, 3.14 on `ubuntu-26.04-arm`)
  and the local development host runs Python 3.9.6; the module stays compatible with 3.9+ and
  works on macOS and Linux without Linux-only imports or `/proc` reads (process liveness uses
  `os.kill(pid, 0)`/`os.killpg`; tests use `/dev/fd` or `/proc/self/fd` only as an optional FD-count
  probe when present);
- process-group control (`start_new_session`, `killpg`), selectors, pipes and SHA-256 are standard
  primitives with no build/bootstrap or dependency-lock step, keeping the primitive offline,
  auditable and immediately runnable on a fresh runner;
- XSH/buildlib remain the preferred tools for later orchestration/packaging; replacing this module
  with an XSH/buildlib implementation is a reviewed change that must preserve the same API,
  failure modes and tests. No Python framework is introduced.

## Observed evidence (dev-only, not a pass claim)

These observations are local development evidence for `runtime/sandbox/**` only. They are not a
`pass_native` or `pass_host` claim, do not qualify F1-04 on GitHub-hosted runners, launch no Darling
or guest Mach-O, and leave `campaign/baseline/`, the case ledger, fixtures and evaluator untouched.
Exact commands and outputs are in [`dev-evidence.md`](dev-evidence.md).

- **macOS host** (`macOS 27.3` build `26C62`, `Darwin 27.3.0 arm64`, `Python 3.9.6`):
  `python3 -m unittest discover -s runtime/sandbox -p 'test_*.py'` → `Ran 37 tests in 13.113s`,
  `OK`, exit 0;
  `python3 runtime/sandbox/sandbox.py selftest` → all 13 checks true, `ok: true`, exit 0;
  `git diff --check` exit 0; changed paths limited to `runtime/sandbox/**`.
- **Docker `ctrs` Linux arm64 (dev-only)**: `python:3.12-alpine` (digest
  `sha256:3ed2b2d6f92e4b4fce1ae0ea0e6759f05799626387ec288962e947565ab7d3dc`), `Linux 7.3.7
  aarch64`, `Python 3.12.16`, mounting only `runtime/sandbox` read-only and passing no host
  secrets: `Ran 37 tests in 5.396s`, `OK (skipped=1)` (the one skip is the repository-fixture
  test because `campaign/cases/fixtures` was not mounted), exit 0; container `selftest` also
  `ok: true`, exit 0. The container used `--init` (init reaps orphaned grandchildren as on real
  runners) and the test liveness helper treats Linux zombie state as dead via a guarded
  `/proc/<pid>/stat` read. This proves Linux/aarch64 stdlib portability only; Alpine musl differs
  from the qualified Ubuntu glibc runners, and hosted-runner qualification remains F1-04.
- No network, Darling, loader, launcher, `pass_native` case or baseline change was involved.

## Recorded decisions and ambiguities

1. `build_env` is pure and does not create `.home`/`.tmp`; `stage_case` creates them with mode
   `0700`. A caller must stage before running; `isolation_report` never writes.
2. `isolation_report` cannot attest kernel/VM isolation (none exists unprivileged on the target
   runners); it reports staging/environment/argument-policy checks and explicitly records
   `kernel_isolation: false`.
3. `capture_limit` is per stream (stdout and stderr separately), opt-in only; default is
   unbounded to preserve exact evaluator hash comparison. Truncation flags document the deviation.
4. `check_host_path_arg` resolves every non-empty token against `case_dir` and returns ordinary
   tokens unchanged when they stay inside (including empty, whitespace-containing and
   newline-containing non-path argv values required by `cli.macho.argv_env.v1`); the empty token is
   skipped because it cannot name a path. Bare symlink names resolving outside are rejected.
5. Fixtures containing any symlink are refused outright (stricter than resolving only escaping
   symlinks), since campaign fixtures are regular files and symlinks are not needed for staging.
6. After a normal leader exit, leftover members of the spawned process group are terminated so a
   guest invocation cannot leave background processes behind; if descendants keep stdout/stderr
   pipes open, the invocation remains bounded by `timeout` and reports `timed_out=true` at the
   deadline.
7. `cleanup` refuses filesystem root, `$HOME`, symlinks, non-directories and any directory not
   created by `stage_case` (basename must start with `case-`); a missing case directory returns
   `False` (idempotent repeated cleanup).
8. `probe-timeout` uses its own temporary `HOME`/`TMPDIR` rather than `<cwd>/.home`, because a
   child process on macOS can create state under `HOME` (observed CoreFoundation `Library/`), and
   a diagnostic probe run from a repository checkout must not write `.home`/`.tmp` into it.
9. Observed macOS detail: a child Python process may add `__CF_USER_TEXT_ENCODING` to its own
   environment through CoreFoundation after exec; `build_env` never copies it from the host, and
   the unit test tolerates only that OS-injected key on Darwin while still asserting all sentinel
   host variables and values are absent.
10. No ambiguity in the frozen host expectations required escalation; network egress policy and
    kernel confinement are explicitly deferred/out of scope above.
