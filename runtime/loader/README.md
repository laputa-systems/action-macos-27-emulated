# runtime/loader

Status: F1-02 component. `loader.py` executes one ARM64 Darwin Mach-O fixture inside a staged case directory through a Darling runtime and fails closed on invalid inputs, runtime unavailability, policy violations, timeouts, modified fixtures, and cleanup failures. `test_loader.py` is an offline stdlib `unittest` suite using a stub runtime. `dev-evidence.md` records development-only container runs. GitHub-hosted runner qualification belongs to F1-04 and has not been run for this unit.

## Inputs

CLI:

```sh
python3 runtime/loader/loader.py \
  --runtime-root /opt/darling --case-dir DIR --timeout SECONDS \
  [--env K=V]... [--allow-privileged] \
  [--mode auto|nonroot|rootless|privileged] [--keep-running] \
  -- ./bin/hello ARG...
```

| option | meaning |
|---|---|
| `--runtime-root` | Darling install root, default `/opt/darling`. `<root>/bin/darling` must be a regular executable file. |
| `--case-dir` | Staged case directory. The loader rejects a missing directory. |
| `--timeout` | Guest timeout in seconds, positive finite number, default `15`. |
| `--env K=V` | Explicit guest environment entry. Repeatable. |
| `--allow-privileged` | Explicitly permits the privileged root mode when unprivileged modes are unavailable. Default off. |
| `--mode` | `auto` (default), `nonroot`, `rootless`, or `privileged`. |
| `--keep-running` | Skip `darling shutdown` after the guest exits. Default off. |
| `--` | Separator; everything after it is the guest executable and its arguments. |

Importable API in `loader.py`:

```python
result = run_guest(
    runtime_root, case_dir, guest_argv, timeout=15.0,
    env_overrides=None, allow_privileged=False, mode="auto",
    keep_running=False, userns_probe=None,
    stdin=None, stdout=None, stderr=None,
)
```

`guest_argv[0]` is the guest executable. The remaining entries are its arguments. `stdin`, `stdout`, and `stderr` are passed to `Popen`; `None` inherits the loader process streams. Failures raise `LoaderError(reason, exit_code, message)`. A successful call returns a dict with `exit_code`, `child_returncode`, `child_signal`, `timed_out`, `mode`, `reason`, `duration_ms`, `runtime_command`, `fixture_sha256_before`, and `cleanup_performed`.

## Fixture validation

The loader validates `guest_argv[0]` before it looks at the runtime or executes anything.

- A relative path is resolved from the real case directory with a segment walk that rejects any `..` that climbs above the case root, including paths that would re-enter it.
- An absolute path is normalized and must remain inside the real case directory.
- The fixture must not be under the loader workspace directories `.home` or `.tmp`.
- The path must exist, must be a regular file, must not be a symlink, and must not traverse a symlink.
- The first four bytes must be the Mach-O 64-bit little-endian magic `cf fa ed fe` (little-endian uint32 `0xfeedfacf`; the big-endian view called `0xcffaedfe` in the brief).
- ELF input (`7f 45 4c 46`) is rejected with reason `fixture_elf_rejected` and exit 6.
- Files shorter than the 32-byte 64-bit header are rejected as `fixture_macho_truncated`. All fixtures must satisfy the header checks: `cputype` is ARM64 `0x0100000c`, `filetype` is `MH_EXECUTE` (2), `ncmds >= 1`, `sizeofcmds >= 8`, and `32 + sizeofcmds` fits within the file size.
- Other bad magic is `fixture_not_macho`. Header field violations are `fixture_invalid_macho_header`. Truncated headers and load-command overruns are `fixture_macho_truncated`.

All validation failures return a structured non-zero exit with one `loader: error=... detail=...` line on stderr and empty stdout. They never invoke the runtime, never substitute a Linux binary, and never exit by signal.

## Environment

The guest environment is built from scratch. The loader copies nothing from its own environment except the allowlisted values `PATH` and `LANG` (with deterministic defaults when absent).

| variable | value |
|---|---|
| `PATH` | host `PATH` or `/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin` |
| `HOME` | `<case real path>/.home`, created with mode 0700 |
| `TMPDIR` | `<case real path>/.tmp`, created with mode 0700 |
| `LANG` | host `LANG` or `C.UTF-8` |
| explicit `--env K=V` | added verbatim |

`--env` rejects invalid names, values containing NUL, `HOME` and `TMPDIR`, and names starting with `DARLING_`, `DPREFIX`, `LD_`, or `BASH_FUNC_`. The loader never reads or passes `GITHUB_TOKEN`, `ACTIONS_RUNTIME_TOKEN`, `SSH_AUTH_SOCK`, or any other host variable. Darling's launcher also unsets `DARLING_NONROOT`, `DARLING_ROOTLESS`, `DPREFIX`, and `DARLING_PROFILE` before the guest runs; they are launcher control variables, not guest variables.

The launcher process environment carries `PATH`, `HOME`, `TMPDIR`, `LANG`, the selected mode control variable (`DARLING_NONROOT` or `DARLING_ROOTLESS`), and `DARLING_CLEAN_ENV=1`. `--env K=V` entries are not put in the launcher process environment. `DARLING_CLEAN_ENV=1` makes Darling's shellspawn clear the environment it inherited from launchd and keep only its clean set (locale, terminal, user, display/sound/GPU and `DARLING_*`), which removes the `SSH_AUTH_SOCK=/tmp/launch-.../Listeners` listener variable that launchd otherwise injects into every guest job (observed in the hosted F1 run: `env.SSH_AUTH_SOCK.len=28`, while oracle receipts expect `env.SSH_AUTH_SOCK=absent`). Darling's own runtime baseline still applies (`PATH=/usr/bin:/bin:/usr/sbin:/sbin:/usr/local/bin`, `TMPDIR=/private/tmp`, `HOME=/Users/<login>`, `DARLING_PREFIX`, `__darling_binfmt_guest`); the loader's `HOME`/`TMPDIR`/`PATH` are used by the launcher process for the per-case prefix and case files, not by the guest program, because Darling overrides those three names.

## Runtime invocation and mapping

The loader stages `runtime/compat/bin/libdarwin27compat.dylib` into `<case real path>/.compat/libdarwin27compat.dylib` and runs the guest image's own env utility as the Darling program, so the compatibility layer entries `DYLD_FORCE_FLAT_NAMESPACE=1` and `DYLD_INSERT_LIBRARIES` are applied inside the guest before the fixture is executed (Darling's clean environment drops unrelated launcher variables, and the guest image `/usr/bin/env` is the program that can add them):

```sh
<runtime_root>/bin/darling exec <runtime_root>/libexec/darling/usr/bin/env \
  DYLD_FORCE_FLAT_NAMESPACE=1 \
  DYLD_INSERT_LIBRARIES=/Volumes/SystemRoot<case real path>/.compat/libdarwin27compat.dylib \
  [K=V...] ./relative/guest/path ARG...
```

The inserted-library path is the guest-visible absolute path of the staged library: the guest sees the host filesystem under `/Volumes/SystemRoot`, so a guest child that changes directory and execs still loads the compatibility library. `--env K=V` entries follow the compatibility entries in the same form.

`<runtime_root>/libexec/darling/usr/bin/env` must exist as a regular executable file; otherwise the loader fails closed with `runtime_unavailable` (exit 8) before running anything. The host `/usr/bin/env` is not a substitute: `darling exec /usr/bin/env` resolves to the Linux host binary, not the Darling image's guest env.

The invocation runs with `cwd` set to the real case directory, directly through `execve` (no shell). The guest path is normalized to `./<path relative to case_dir>`.

The brief suggested `darling exec -- <guest>`, but this Darling launcher does not accept `--` as a separator: `resolveProgramArgument` treats `argv[2]` as the program path for `exec`, so a literal `--` would be resolved as a program. The invocation omits `--`.

Exit and signal mapping:

| child result | loader result |
|---|---|
| exits with code 0 to 255 | same exit code |
| killed by signal N (raw `Popen.returncode < 0`) | exit `128 + N` |
| timeout | exit `124` (loader error) |
| loader or runtime policy failure | distinct code from the table below |

The evaluator normalizes shell-style `128 + N` exits for the `cli.signal.*` cases. Darling itself was observed to exit `143` for SIGTERM and `130` for SIGINT, which the loader passes through unchanged.

## Exit codes and error reasons

| code | reason examples | meaning |
|---|---|---|
| 2 | `usage`, `case_dir_missing` | bad CLI input, missing case directory, empty guest argv |
| 3 | `fixture_missing` | guest executable does not exist |
| 4 | `fixture_path_escape` | path escapes the case directory or points into `.home` or `.tmp` |
| 5 | `fixture_not_regular`, `fixture_unreadable` | not a regular non-symlink file, or unreadable |
| 6 | `fixture_elf_rejected` | Linux ELF binary rejected before execution |
| 7 | `fixture_macho_truncated`, `fixture_not_macho`, `fixture_invalid_macho_header` | invalid or malformed Mach-O |
| 8 | `runtime_unavailable`, `workspace_unwritable` | runtime root or launcher missing, unusable, or workspace not writable |
| 9 | `privileged_mode_refused`, `mode_unavailable`, `user_namespaces_unavailable` | execution mode policy refusal |
| 10 | `fixture_modified` | fixture or an auxiliary file changed or disappeared during the run |
| 11 | `cleanup_failed` | `darling shutdown` failed or timed out on a normal run |
| 124 | `timeout` | guest exceeded `--timeout`; cleanup attempted |

Error output format is one line on stderr: `loader: error=<reason> detail=<message>`. Successful runs print nothing from the loader and leave the guest's stdout and stderr bytes untouched.

## Fixture and auxiliary file integrity

Before spawning the runtime the loader snapshots every pre-existing entry under the case directory, excluding the top-level `.home` and `.tmp` directories. Regular files are hashed with SHA-256; symlinks record their target; other entry types record their mode type. After the guest ends or is killed, including after a timeout, the loader re-snapshots and compares all snapshotted entries.

- A changed, replaced, or missing fixture or auxiliary file (for example `bin/libprobe.dylib`) raises `fixture_modified` with exit 10, even if the guest exited 0.
- New files created by the guest (for example `sub/here.txt` from the `cwd` probe) are allowed.
- Because the snapshot covers all pre-existing case files, auxiliary files do not need a separate manifest.

## Execution mode policy

Darling's launcher selects its mode as follows (inspected in the launcher source and confirmed empirically with nightly `20261225-4f16480bc4`):

- A privileged process (`euid 0` or setuid-root) always runs in root mode. `DARLING_NONROOT` and `DARLING_ROOTLESS` are ignored for a privileged process.
- An unprivileged process with `DARLING_NONROOT=1` runs in nonroot mode: no namespaces and no mounts, with a plain copy prefix.
- An unprivileged process with `DARLING_ROOTLESS=1` creates a user namespace, mount namespace, and UTS namespace. This requires working unprivileged user namespaces.
- A launcher with setgid or file capabilities but without `euid 0` is refused by Darling (`privileged-not-root`).

The loader classifies the runtime launcher from its mode bits, file capabilities, process capabilities, and effective uid, then selects one mode:

| launcher facts | `auto` | `--mode nonroot` | `--mode rootless` | `--mode privileged` |
|---|---|---|---|---|
| unprivileged | `nonroot` | `nonroot` | `rootless` only if the user-namespace probe succeeds | refused, no sudo escalation |
| privileged (euid 0 or setuid root) | `root` only with `--allow-privileged`; else exit 9 `privileged_mode_refused` | refused | refused | `root` only with `--allow-privileged` |
| privileged-not-root | refused | refused | refused | refused |

Rules:

- `auto` prefers `nonroot` for every unprivileged launcher, with or without `--allow-privileged`. Nonroot mode needs no namespaces or mounts, so it is the least-privilege choice; the loader does not select `rootless` in `auto`.
- `--mode rootless` runs a live user-namespace probe (`unshare --user --map-root-user true`, preceded by the conservative sysctl checks when present). Missing `unshare` or a failed probe is refused with exit 9 `user_namespaces_unavailable`.
- A privileged launcher is never used silently. `--allow-privileged` is required and never escalates an unprivileged runtime: the loader never runs `sudo`, never changes ids, and never sets setuid bits. A caller using the narrow privileged exception must run as root or provide a setuid-root install and pass `--allow-privileged`.
- Root mode makes Darling use its compiled install prefix (`/opt/darling` for the official build), not the executable's own location. `--runtime-root` must therefore be that compiled install for privileged mode. Unprivileged modes derive the install prefix from the launcher path, so a non-setuid user-owned copy at another path works.

Observed in the development containers (details in `dev-evidence.md`):

- Default Docker container, root `euid 0`, setuid-root `/opt/darling`: `auto` without `--allow-privileged` refused with exit 9. With `--allow-privileged` Darling failed at `Cannot unshare the UTS namespace to create darling-init: Operation not permitted` (exit 1); Docker's default capability set cannot run root mode.
- Default Docker container, uid 1000, non-setuid user-owned `/opt/darling-user`: `DARLING_NONROOT=1` selected nonroot with `fs_mode=copy` and ran the fixtures. `unshare --user --map-root-user true` failed (`Operation not permitted`), so `--mode rootless` refused with exit 9 even though Darling's `status --json` reported `userns_allowed: true` from sysctls alone. The live probe is intentionally conservative.
- Privileged Docker container, uid 1000 with the setuid-root `/opt/darling`: `auto` refused with exit 9 `privileged_mode_refused`; with `--allow-privileged` the setuid launcher ran root mode and returned the correct hello output (stderr carried first-run setup and overlay fallback text). With a non-setuid user-owned `/opt/darling-user` in the same container, uid 1000 could create user namespaces and `--mode rootless` ran a guest fixture successfully. The container filesystem is overlayfs, so Darling's overlayfs prefix attempt failed and fell back to copy mode in both privileged root and rootless runs.

## Timeout and cleanup

The launcher runs in a new session (`start_new_session=True`). On timeout the loader:

1. sends `SIGKILL` to the launcher process group and reaps the launcher;
2. runs `<launcher> shutdown` with the same launcher environment and a 6-second timeout if the prefix `<case>/.home/.darling` exists. The shutdown process runs in its own session; on timeout its group is killed and its pipes are closed so pipe-holding descendants cannot block the loader;
3. scans `/proc` for processes owned by the effective uid whose command line contains the prefix path or the case real path, excluding the loader and its ancestors, and sends `SIGKILL` in up to five passes;
4. returns exit 124 with reason `timeout`. If the process sweep cannot confirm removal, the detail says `cleanup incomplete`.

Observed with real Darling in the dev containers: `bin/hang_probe` with `--timeout 1` returned exit 124 after about 6.1 seconds (1 second guest timeout plus Darling's 5-second shutdown grace), with no lingering `hang_probe` or case path process. The evaluator's `host.run.timeout_cleanup.v1` bound is `timeout + 6` seconds.

On a normal run the loader runs `darling shutdown` after the guest exits unless `--keep-running` is set. Shutdown output is captured and never forwarded to guest streams. Exit status 0, or stderr containing `not running`, succeeds. Any other result fails closed with exit 11 `cleanup_failed` and does not report the guest exit code. Observed `darling shutdown` duration was about 5.0 seconds per container run.

## Tests

Run offline from the repository root:

```sh
python3 -m unittest discover -s runtime/loader -p 'test_*.py'
```

`test_loader.py` writes a Python stub `bin/darling` into a temporary runtime root. The stub records its argv, cwd, raw environment, and guest-simulated environment, simulates exit codes, self-signals, shell-style signal exits, stdio and stdin bytes, detached hanging children, fixture modification, deletion, new file creation, shutdown success, shutdown failure, shutdown hang, and shutdown `not running`. No Darling install, network, or container is needed.

The 53 tests cover fixture refusals with a proof the stub never ran, exact exit and signal mapping, binary stdio and stdin passthrough, environment allowlisting with injected host secrets, fixture and auxiliary modification detection, allowed new files, timeout cleanup of launcher group plus detached child, fallback `/proc` sweep when shutdown fails, shutdown timeout without pipe hangs, `--keep-running`, shutdown failure and `not running`, the importable API, and pure execution-mode selection, classification, environment parser, and control environment tables.

Verified runs:

- macOS host, Python 3.9.6: `Ran 50 tests in 38.024s`, `OK (skipped=2)`; the two `/proc` sweep tests skip on macOS.
- Ubuntu 26.04 arm64 dev container, Python 3.14.4, uid 1000: `Ran 50 tests in 8.734s`, `OK`.
- Ubuntu 26.04 arm64 dev container, Python 3.14.4, root: `Ran 50 tests in 8.831s`, `OK`.

`dev_harness.py` is the development-only oracle-comparison harness used for the container evidence. It is not imported by `loader.py` or `test_loader.py`.

## Development evidence and qualification boundary

`dev-evidence.md` records development-only runs in local Docker context `ctrs` on Ubuntu 26.04.1 arm64 with Darling nightly `20261225-4f16480bc4` for 20 F1-gated runtime fixtures, malformed refusals, timeout cleanup, environment allowlisting, repeated invocation, and mode probes.

This is development evidence only:

- It is not GitHub-hosted runner qualification. `ubuntu-26.04-arm` and `ubuntu-24.04-arm` hosted qualification, the composite action, and the `macos27` wrapper belong to F1-04.
- No `pass_native` status is claimed. `campaign/baseline/**` was not modified.
- The local Docker engine's capability and namespace behavior differs from the hosted runners' sudo and AppArmor environment.

## Known gaps and caller requirements

- First-run prefix output: on a fresh prefix, Darling prints setup text to stderr (`Setting up a new Darling prefix at ...`; in root mode on Docker overlayfs it also prints overlay fallback and `The Darling image has changed` text). The loader does not filter child stderr because that would alter guest output. In nonroot mode, running `darling prefix create` before the guest (captured by the caller) suppressed the banner and produced exact oracle stderr in three fresh-case runs. F1-03 and F1-04 must decide how prefixes are initialized or reused so fresh per-case directories do not add these lines to oracle stderr comparisons.
- Fresh nonroot prefix cost: nonroot mode copies the 1.8 GiB Darling image into `<case>/.home/.darling` on first use, taking about 7 to 10 seconds in the dev container, plus about 5 seconds for `darling shutdown`. Fresh-case nonroot runs observed 12.4 to 15.7 seconds total, inside the 20-second oracle timeout but with limited margin. Root mode on the Docker overlay filesystem fell back to copy after a failed overlay mount and took about 15 to 18 seconds on first use.
- `SSH_AUTH_SOCK`: the loader passes no host `SSH_AUTH_SOCK`, and the host sentinel value was absent from guest output. Darling's launchd sets the guest's `SSH_AUTH_SOCK` to its own listener (`/tmp/launch-.../Listeners`) through shellspawn's inherited environment. The F1 fix sets `DARLING_CLEAN_ENV=1` so shellspawn clears that inherited environment; `--env` assignments are applied by the guest image `/usr/bin/env` as described above. Development-only verification in Docker `ctrs` (Ubuntu 26.04 arm64, Darling nightly `20261225-4f16480bc4`) showed `env.SSH_AUTH_SOCK=absent` with `F0_ALPHA` and `F0_EMPTY` applied. Hosted qualification is recorded in `campaign/preflight/`.
- Privileged mode requires `--allow-privileged`, root or setuid-root execution, and a runtime installed at Darling's compiled prefix. Docker's default capability set cannot run it; a hosted runner with passwordless sudo can.
- The `/proc` sweep is Linux-only. On other hosts timeout cleanup relies on the process-group kill and `darling shutdown`.
- The loader is not a sandbox or a security boundary. Workspace and host-path isolation belong to F1-03.
- No F2 ABI behavior is claimed. Known identity, page-size, and Swift divergences remain open.
