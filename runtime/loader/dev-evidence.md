# F1-02 loader development evidence

This record is development-only evidence collected on 2026-12-26 in local Docker context `ctrs`. It is not GitHub-hosted runner qualification, claims no `pass_native` status, and does not modify `campaign/baseline/**`. F1-04 owns hosted `ubuntu-26.04-arm` and `ubuntu-24.04-arm` qualification.

## Environment and artifacts

| item | observed |
|---|---|
| container engine | `docker context show` = `ctrs` (never `colima`) |
| base image | `ubuntu:26.04`, Ubuntu 26.04.1 LTS, arm64 |
| container kernel | `Linux ... 7.3.7 #1 SMP PREEMPT Mon Dec 21 03:45:33 UTC 2026 aarch64` |
| container Python | 3.14.4 |
| host test Python | 3.9.6 (macOS arm64) |
| Darling runtime | nightly `darling-20261225-4f16480bc4`, commit `4f16480bc4fa79c2dc51d000c416348980712863` (trial artifact, not the F1 source pin) |
| runtime archive URL | `https://objectstorage.eu-frankfurt-1.oraclecloud.com/n/frkl6trjljgg/b/darlinghq/o/nightly/20261225/` |

Archive checksums observed with `shasum -a 256`:

| archive | bytes | sha256 observed | cross-check |
|---|---|---|---|
| `darling-20261225-4f16480bc4-macho.tar.xz` | 325,100,712 | `abcfe146e93379919de35c95ac1eab3ae59fd0c6ee2e04de89668e2f8060d1d7` | matches `donors/README.md` and upstream `SHA256SUMS` |
| `darling-20261225-4f16480bc4-host-arm64.tar.xz` | 6,207,600 | `b2fef07bcfb8b4696ba9d69ea193527df7f059badabe8d7e1062e45b91dd4eb1` | matches upstream `SHA256SUMS`; `donors/README.md` line 35 records `...91dd7af1` (last four hex digits differ). Two downloads gave the same bytes and hash. Not edited here because `donors/` is outside F1-02 scope. |

Only open-source Darling archives from the recorded donor trial were downloaded. No Apple firmware, SDK, Xcode, or owngoal assets were fetched or used.

Extraction and install layout:

```sh
docker exec f1-02-dev sh -c 'tar -xJf /archives/darling-macho.tar.xz -C / && tar -xJf /archives/darling-host-arm64.tar.xz -C /'
```

Observed: `/opt/darling` is 1.8 GiB; `/opt/darling/bin/darling` is mode `4755`, owner root (setuid root); `/opt/darling/libexec/darling` is 1.8 GiB. For nonroot testing, a non-setuid user-owned copy was made:

```sh
docker exec f1-02-dev sh -c 'cp -a /opt/darling /opt/darling-user && chmod -R a-s /opt/darling-user && chown -R 1000:1000 /opt/darling-user'
```

Observed: copy took 7 seconds; `/opt/darling-user/bin/darling` is mode `755`, uid 1000.

Capability facts in the two dev containers:

| probe | default Docker (`f1-02-dev`) | privileged Docker (`f1-02-priv`, `--privileged`) |
|---|---|---|
| `CapEff` | `00000000a80425fb` | `000001ffffffffff` |
| root `unshare --user --map-root-user true` | rc 1, `Operation not permitted` | rc 0 |
| root `unshare --mount true` | rc 1, `Operation not permitted` | rc 0 |
| uid 1000 `unshare --user --map-root-user true` | rc 1, `Operation not permitted` | rc 0 |

## Unit tests

The stub suite requires no Darling, no network, and no container:

```sh
python3 -m unittest discover -s runtime/loader -p 'test_*.py'
```

Final runs after the last `loader.py` and `test_loader.py` edits (loader sha256 `645d0110f9039d0b2cd31a9366ce356fb1b21ee1188bde103476276aaf3df6db`, test sha256 `c41700620293cea40d637fd0946fa9cb5955af8cb4beef8de850703676c28d29`):

| host | command context | result |
|---|---|---|
| macOS arm64 | host Python 3.9.6 | `Ran 50 tests in 38.024s`, `OK (skipped=2)` (the two `/proc` sweep tests skip) |
| Ubuntu 26.04 arm64 container | Python 3.14.4, uid 1000, copied loader and test into `/tmp/unit` | `Ran 50 tests in 8.734s`, `OK` |
| Ubuntu 26.04 arm64 container | Python 3.14.4, root, copied loader and test into `/tmp/unitroot` | `Ran 50 tests in 8.831s`, `OK` |

## Development harness

The development harness is committed as `runtime/loader/dev_harness.py` and is not imported by `loader.py` or `test_loader.py`. It stages `campaign/cases/fixtures/bin` and `campaign/cases/fixtures/malformed` the same way `tools/eval/run.py:stage_case` does, invokes `runtime/loader/loader.py` with the ledger's `argv_json`, `env_json`, `stdin_b64`, and `timeout_sec`, maps the loader exit using the evaluator's `split_exit_signal` rule, and compares exit code, signal, SHA-256 of stdout and stderr, and fixture and auxiliary hashes against `campaign/cases/oracle/<case_id>.json`.

The loader process environment injected fake host secrets (`GITHUB_TOKEN=dev-fake-token-must-not-leak`, `ACTIONS_RUNTIME_TOKEN=dev-fake-runtime-token-must-not-leak`, `SSH_AUTH_SOCK=/nonexistent/dev.sock`) to verify they do not reach the guest.

### Nonroot run (default container, uid 1000, DARLING_NONROOT=1)

```sh
docker exec -u 1000:1000 f1-02-dev sh -c 'rm -rf /tmp/dev-cases; mkdir -p /tmp/dev-cases; python3 /work/dev_harness.py --runtime-root /opt/darling-user --keep-running'
```

Result: rc 0. The run used one shared staged case directory with a container kept running after each guest (`--keep-running`), so the prefix was initialized by the first case. 18 of 20 F1-gated runtime cases matched the oracle exactly (exit or normalized signal, stdout SHA-256, stderr SHA-256, fixture and aux hashes unchanged). Two mismatched by runtime behavior recorded below.

### Root run (privileged container, euid 0, `--allow-privileged`)

```sh
docker exec f1-02-priv sh -c 'rm -rf /tmp/dev-cases; mkdir -p /tmp/dev-cases; python3 /cache/dev_harness.py --loader /work/runtime/loader/loader.py --fixtures /cases/fixtures --runtime-tsv /cases/runtime.tsv --oracle-dir /cases/oracle --runtime-root /opt/darling --allow-privileged --keep-running'
```

Result: rc 0. Same shared-prefix and keep-running method. 18 of 20 cases matched exactly, with the same two mismatches.

### Per-case results

Columns: oracle expectation, nonroot loader rc, nonroot oracle comparison, nonroot duration ms, root loader rc, root oracle comparison, root duration ms. Signals are shown as loader rc 143 (SIGTERM) and 130 (SIGINT), normalized by the evaluator to signals 15 and 2.

| case_id | oracle | nonroot rc | nonroot | ms | root rc | root | ms |
|---|---|---:|---|---:|---:|---|---:|
| `cli.macho.hello.v1` | exit 0 | 0 | MISMATCH(stderr) | 7324.986 | 0 | MISMATCH(stderr) | 18304.457 |
| `cli.macho.exit_zero.v1` | exit 0 | 0 | match | 646.515 | 0 | match | 382.757 |
| `cli.macho.exit_nonzero.v1` | exit 42 | 42 | match | 667.932 | 42 | match | 351.063 |
| `cli.macho.exit_boundary.v1` | exit 250 | 250 | match | 238.352 | 250 | match | 242.203 |
| `cli.macho.argv_env.v1` | exit 0 | 0 | MISMATCH(stdout) | 258.617 | 0 | MISMATCH(stdout) | 303.328 |
| `cli.macho.cwd.v1` | exit 0 | 0 | match | 375.522 | 0 | match | 320.020 |
| `cli.macho.self_hash.v1` | exit 0 | 0 | match | 557.451 | 0 | match | 271.428 |
| `cli.macho.stdio_binary.v1` | exit 0 | 0 | match | 348.804 | 0 | match | 251.697 |
| `cli.macho.stdin_hash_empty.v1` | exit 0 | 0 | match | 552.773 | 0 | match | 246.486 |
| `cli.macho.stdin_hash_binary.v1` | exit 0 | 0 | match | 563.895 | 0 | match | 183.542 |
| `cli.macho.dylib_dlopen.v1` | exit 0 | 0 | match | 959.418 | 0 | match | 133.087 |
| `cli.macho.dylib_rpath.v1` | exit 0 | 0 | match | 412.721 | 0 | match | 135.470 |
| `cli.signal.sigterm.v1` | signal 15 | 143 | match | 496.342 | 143 | match | 128.369 |
| `cli.signal.sigint.v1` | signal 2 | 130 | match | 310.966 | 130 | match | 188.133 |
| `cli.signal.handler_usr1.v1` | exit 0 | 0 | match | 253.400 | 0 | match | 179.811 |
| `cli.signal.child_kill_wait.v1` | exit 0 | 0 | match | 497.879 | 0 | match | 234.791 |
| `cli.signal.sigpipe_ignored.v1` | exit 0 | 0 | match | 264.350 | 0 | match | 178.376 |
| `packaging.macho_validate_hello.v1` | exit 0 | 0 | match | 265.305 | 0 | match | 145.492 |
| `packaging.macho_validate_truncated.v1` | exit 0 | 0 | match | 259.979 | 0 | match | 124.989 |
| `packaging.macho_validate_elf.v1` | exit 0 | 0 | match | 130.242 | 0 | match | 125.905 |

Both mismatches in both modes:

1. `cli.macho.hello.v1` stdout and exit matched (hello output, argc=3, `one`, `two three`, empty), fixture hash unchanged. Stderr differed because the first command in a fresh prefix makes Darling print setup text. Nonroot stderr was exactly `Setting up a new Darling prefix at /tmp/dev-cases/dev-shared-uzryerng/.home/.darling\n` (85 bytes). Root stderr was 541 bytes beginning with the same setup line and continuing with `Cannot mount overlay: Invalid argument`, overlay fallback text, and `The Darling image has changed: updating the directories of the prefix` because the container's root is overlayfs. The loader does not filter child stderr. When the prefix was pre-created, nonroot fresh cases matched exactly (see below).
2. `cli.macho.argv_env.v1` exit and stderr matched, argv and `F0_*` environment matched, `GITHUB_TOKEN` and `ACTIONS_RUNTIME_TOKEN` were absent, but guest stdout had two extra lines because Darling's launchd sets its own `SSH_AUTH_SOCK`: `env.SSH_AUTH_SOCK.len=28` and `env.SSH_AUTH_SOCK.hex=2f746d702f6c61756e63682d58384c7277522f4c697374656e657273` (`/tmp/launch-X8LrwR/Listeners`) in nonroot, and the equivalent `/tmp/launch-rbjueV/Listeners` in root. The injected host sentinel `/nonexistent/dev.sock` was not present. Oracle `cli.macho.argv_env.v1` and `host.env.no_secret_passthrough.v1` expect `env.SSH_AUTH_SOCK=absent`.

### Malformed and missing fixture refusals

The same refusals were observed in nonroot and root modes; no runtime process started and stdout was empty. Durations include Python loader startup.

| guest path | rc | reason | stderr excerpt | nonroot ms | root ms |
|---|---:|---|---|---:|---:|
| `./bin/does_not_exist` | 3 | `fixture_missing` | `fixture does not exist: bin/does_not_exist` | 44.044 | 55.499 |
| `./malformed/elf_stub.bin` | 6 | `fixture_elf_rejected` | `Linux ELF binary rejected, not a Darwin Mach-O: malformed/elf_stub.bin` | 59.364 | 70.847 |
| `./malformed/truncated.macho` | 7 | `fixture_macho_truncated` | `Mach-O fixture shorter than a 64-bit header (16 bytes): malformed/truncated.macho` | 85.962 | 55.305 |

### Timeout on `bin/hang_probe`

`--timeout 1` on a running shared container:

| mode | loader rc | duration ms | stderr | lingering process (ps for case path or `bin/hang_probe`) |
|---|---:|---:|---|---|
| nonroot | 124 | 6119.356 | `loader: error=timeout detail=guest timed out after 1.0s` | false |
| root | 124 | 6084.576 | `loader: error=timeout detail=guest timed out after 1.0s` | false |

The 6.1 seconds are the 1-second guest timeout plus Darling's 5.03-second `shutdown` grace (measured directly at 5.026 seconds). The evaluator bound is `timeout + 6` = 7 seconds.

### Environment allowlist probe

`./bin/argv_env` with `--env F0_ALPHA=one --env F0_EMPTY=` and fake host secrets in the loader process environment:

```text
env.F0_ALPHA.len=3
env.F0_ALPHA.hex=6f6e65
env.F0_BETA=absent
env.F0_EMPTY.len=0
env.F0_EMPTY.hex=
env.F0_ABSENT=absent
env.GITHUB_TOKEN=absent
env.ACTIONS_RUNTIME_TOKEN=absent
env.SSH_AUTH_SOCK.len=28
env.SSH_AUTH_SOCK.hex=2f746d702f6c61756e63682d58384c7277522f4c697374656e657273
```

rc 0, empty stdout from the loader, duration 7.29 seconds including container start and shutdown. All expected host-env isolation substrings were present except `env.SSH_AUTH_SOCK=absent`, because Darling injected its own listener path. The loader process host sentinel values were not present.

### Repeated invocation with default shutdown

A fresh case directory, three default-shutdown loader invocations (`--keep-running` not passed):

| mode | run | rc | stderr bytes | duration ms |
|---|---|---:|---:|---:|
| nonroot | `./bin/hello one` | 0 | 85 | 14611.103 |
| nonroot | `./bin/exitcode 42` | 42 | 0 | 8090.639 |
| nonroot | `./bin/exitcode 0` | 0 | 0 | 5719.215 |
| root | `./bin/hello one` | 0 | 541 | 24367.689 |
| root | `./bin/exitcode 42` | 42 | 0 | 6930.833 |
| root | `./bin/exitcode 0` | 0 | 0 | 9884.667 |

The first run in each series includes prefix initialization, its stderr setup text, and the 5-second shutdown. Later runs keep independent exit status and stderr empty.

### Fresh per-case nonroot run with caller-precreated prefix

To test the F1-04 fresh-case shape, three cases were staged into separate fresh case directories and `darling prefix create` was run by the harness with captured output before invoking the loader (`--fresh --precreate-prefix --skip-extras`), still passing `--keep-running` not set so each loader invocation shut down its container:

```sh
docker exec -u 1000:1000 f1-02-dev sh -c 'rm -rf /tmp/dev-cases; mkdir -p /tmp/dev-cases; python3 /work/dev_harness.py --runtime-root /opt/darling-user --fresh --precreate-prefix --skip-extras --only cli.macho.hello.v1 --only cli.macho.dylib_dlopen.v1 --only cli.signal.handler_usr1.v1'
```

`prefix create` took 4.4 to 9.5 ms each and exited 0 with the setup banner in its captured stderr. All three loader runs matched the oracle exactly, including empty stderr:

| case_id | loader rc | match | duration ms |
|---|---:|---|---:|
| `cli.macho.hello.v1` | 0 | all match | 12442.881 |
| `cli.macho.dylib_dlopen.v1` | 0 | all match | 15709.611 |
| `cli.signal.handler_usr1.v1` | 0 | all match | 12862.879 |

These durations include the 1.8 GiB copy prefix initialization and the 5-second shutdown. They are inside the 20-second oracle timeout with limited margin.

## Execution mode probes

### Nonroot status (default container, uid 1000)

```sh
docker exec -u 1000:1000 f1-02-dev sh -c 'HOME=/tmp/nr-home DARLING_NONROOT=1 /opt/darling-user/bin/darling status --json'
```

Observed fields: `darling.install_prefix=/opt/darling-user`, `darling.setuid=false`, `mode.selected=nonroot`, `mode.reason=DARLING_NONROOT`, `mode.privilege=unprivileged`, `host.userns_allowed=true` (sysctl defaults only), `prefix.fs_mode.selected=copy`, `prefix.fs_mode.source=nonroot`, `image.exists=true`, `image.owned_by_user=true`, `image.writable=true`.

### Root status (default container, euid 0)

```sh
docker exec f1-02-dev sh -c 'HOME=/tmp/root-home /opt/darling/bin/darling status --json'
```

Observed: `darling.install_prefix=/opt/darling`, `darling.setuid=true`, `mode.selected=root`, `mode.reason=setuid-install`, `mode.privilege=privileged`, `host.userns_allowed=true` from sysctl defaults despite the kernel's `unshare` failing with `Operation not permitted`.

### Privileged mode refusals and failures in default Docker

Root without the explicit flag:

```sh
docker exec f1-02-dev bash -c 'cd /tmp/dr; python3 /work/loader.py --runtime-root /opt/darling --case-dir /tmp/dr --timeout 15 -- ./bin/hello one'
```

Observed: rc 9, 0 stdout bytes, stderr `loader: error=privileged_mode_refused detail=runtime launcher is privileged (euid 0 or setuid root) and unprivileged modes are not selectable; pass --allow-privileged for an explicit reviewed exception`.

Root with `--allow-privileged`:

```sh
docker exec f1-02-dev bash -c 'cd /tmp/dr; python3 /work/loader.py --runtime-root /opt/darling --case-dir /tmp/dr --timeout 15 --allow-privileged --keep-running -- ./bin/hello one'
```

Observed: rc 1 in 72 ms, 0 stdout bytes, stderr:

```text
Setting up a new Darling prefix at /tmp/dr/.home/.darling
Cannot unshare the UTS namespace to create darling-init: Operation not permitted
```

Docker's default capability set cannot run Darling root mode. The loader propagated Darling's exit code and stderr unchanged. A privileged (`--privileged`) container ran root mode successfully (root run above).

Explicit rootless in default Docker (uid 1000, non-setuid install):

```sh
docker exec -u 1000:1000 f1-02-dev bash -c 'cd /tmp/dl; python3 /work/loader.py --runtime-root /opt/darling-user --case-dir /tmp/dl --timeout 15 --mode rootless -- ./bin/hello one'
```

Observed: rc 9, 0 stdout bytes, stderr `loader: error=user_namespaces_unavailable detail=DARLING_ROOTLESS requires working unprivileged user namespaces; probe failed`.

### Setuid-root runtime from an unprivileged caller (privileged container, uid 1000)

```sh
docker exec -u 1000:1000 f1-02-priv bash -c 'cd /tmp/suid; python3 /work/runtime/loader/loader.py --runtime-root /opt/darling --case-dir /tmp/suid --timeout 15 -- ./bin/hello one'
docker exec -u 1000:1000 f1-02-priv bash -c 'cd /tmp/suid; python3 /work/runtime/loader/loader.py --runtime-root /opt/darling --case-dir /tmp/suid --timeout 25 --allow-privileged --keep-running -- ./bin/hello one'
```

Observed: without `--allow-privileged`, rc 9, 0 stdout bytes, stderr `loader: error=privileged_mode_refused detail=runtime launcher is privileged (euid 0 or setuid root) and unprivileged modes are not selectable; pass --allow-privileged for an explicit reviewed exception`. With `--allow-privileged`, rc 0 in 5594 ms, stdout `hello.darwin.arm64`, `argc=1`, `arg1.len=3`, `arg1=one`; stderr was 441 bytes of first-run setup and overlay-fallback text. The launcher's setuid bit was detected by the loader from `stat`, not from `euid 0`.

### Rootless in privileged container

```sh
docker exec -u 1000:1000 f1-02-priv sh -c 'unshare --user --map-root-user true; echo userns_rc=$?'
docker exec -u 1000:1000 f1-02-priv sh -c 'HOME=/tmp/rl/.home TMPDIR=/tmp/rl/.tmp DARLING_ROOTLESS=1 /opt/darling-user/bin/darling status --json'
docker exec -u 1000:1000 f1-02-priv bash -c 'cd /tmp/rl; python3 /work/runtime/loader/loader.py --runtime-root /opt/darling-user --case-dir /tmp/rl --timeout 20 --mode rootless --keep-running -- ./bin/hello one'
```

Observed: `userns_rc=0`; status `mode.selected=rootless`, `mode.reason=DARLING_ROOTLESS`, `mode.privilege=unprivileged`, `prefix.fs_mode.selected=overlayfs`; loader rc 0 in 7531 ms with correct `hello.darwin.arm64` output. Stderr contained `Setting up a new Darling prefix at /tmp/rl/.home/.darling` plus `Cannot mount overlay: Invalid argument` and the fallback-to-copy message because the container root filesystem is overlayfs.

### Direct `darling exec --` check

```sh
docker exec -u 1000:1000 f1-02-dev bash -c 'cd /tmp/dl; HOME=/tmp/dl/.home TMPDIR=/tmp/dl/.tmp DARLING_NONROOT=1 /opt/darling-user/bin/darling exec -- ./bin/hello one; echo rc=$?'
```

Observed: stdout `-- is not a supported command or a file.` (shown as `'--' is not a supported command or a file.`), rc 1, stderr setup line. The launcher treats `argv[2]` as the program for `exec`; the loader therefore invokes `darling exec <guest path> ARG...` without `--`.

### Prefix pre-creation observations

Nonroot fresh prefix:

```sh
docker exec -u 1000:1000 f1-02-dev bash -c 'cd /tmp/t2; HOME=/tmp/t2/.home TMPDIR=/tmp/t2/.tmp DARLING_NONROOT=1 /opt/darling-user/bin/darling prefix create'
```

Observed: rc 0 in 14 ms; stdout `/tmp/t2/.home/.darling: a Darling prefix, ready to use`; stderr `Setting up a new Darling prefix at /tmp/t2/.home/.darling`. A following loader `hello one --keep-running` run returned rc 0 in 10957 ms with empty loader stderr and correct stdout.

Root fresh prefix in privileged container:

```sh
docker exec f1-02-priv bash -c 'cd /tmp/troot; HOME=/tmp/troot/.home TMPDIR=/tmp/troot/.tmp /opt/darling/bin/darling prefix create'
```

Observed: rc 0 in 22 ms; a following loader `hello one --keep-running` run returned rc 0 in 15249 ms, stdout correct, stderr 454 bytes: `The Darling image has changed: updating the directories of the prefix`, `Cannot mount overlay: Invalid argument`, and the fallback-to-copy message. On the container's overlayfs, prefix creation alone does not suppress the first-exec image and overlay messages in root mode.

## Limitations

- These runs are local Docker development evidence, not GitHub-hosted qualification. Hosted runners expose passwordless sudo and an ext4 root filesystem, and F0-03 recorded AppArmor blocking unprivileged `uid_map`; the loader's live rootless probe would refuse rootless there by design. Hosted root-mode qualification is F1-04 work.
- The 20-case corpus was measured with a shared initialized prefix (`--keep-running`). Fresh per-case mode was measured for three nonroot cases with caller-precreated prefixes (3/3 match) and for one root fresh prefix without pre-creation (banner and overlay messages in stderr). Fresh per-case mode for all 20 cases, and fresh root mode on a non-overlay filesystem, were not run in this dev container.
- Fresh nonroot prefixes cost about 7 to 10 seconds to copy the 1.8 GiB image plus about 5 seconds of shutdown. Root mode on the Docker overlay root filesystem failed overlayfs mount and fell back to copy, costing about 15 to 18 seconds on first use. These timings constrain F1-04's 20-second per-case budget.
- Darling launchd injects its own `SSH_AUTH_SOCK` listener path into the guest environment in both nonroot and root dev runs. This makes `cli.macho.argv_env.v1` and `host.env.no_secret_passthrough.v1` mismatch oracle expectations (`absent`). The host sentinel value does not leak.
- The raw JSON captures were written to disposable scratch `/Users/josh/repos/laputa-systems/action-macos-27-emulated/.work/tmp/f1-02-cache/dev-{nonroot,root,nonroot-fresh-precreated}.json`. This document records the conclusions, per-case results, outputs, and reproduction commands without depending on that scratch directory.

## Reproduce

```sh
# unit tests (no Darling needed)
python3 -m unittest discover -s runtime/loader -p 'test_*.py'

# dev container setup (development only)
docker run -d --name f1-02-dev --platform linux/arm64 ubuntu:26.04 sleep infinity
docker exec f1-02-dev sh -c 'apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends python3 xz-utils ca-certificates file procps'
# download the two recorded nightly archives and verify the sha256 values above, then:
docker exec f1-02-dev mkdir -p /archives /work
docker cp darling-20261225-4f16480bc4-macho.tar.xz f1-02-dev:/archives/darling-macho.tar.xz
docker cp darling-20261225-4f16480bc4-host-arm64.tar.xz f1-02-dev:/archives/darling-host-arm64.tar.xz
docker cp runtime/loader/loader.py f1-02-dev:/work/loader.py
docker cp runtime/loader/test_loader.py f1-02-dev:/work/test_loader.py
docker cp campaign/cases/fixtures f1-02-dev:/work/fixtures
docker cp campaign/cases/oracle f1-02-dev:/work/oracle
docker cp campaign/cases/runtime.tsv f1-02-dev:/work/runtime.tsv
docker cp runtime/loader/dev_harness.py f1-02-dev:/work/dev_harness.py
docker exec f1-02-dev sh -c 'chmod -R a+rX /work && tar -xJf /archives/darling-macho.tar.xz -C / && tar -xJf /archives/darling-host-arm64.tar.xz -C /'
docker exec f1-02-dev sh -c 'cp -a /opt/darling /opt/darling-user && chmod -R a-s /opt/darling-user && chown -R 1000:1000 /opt/darling-user'

# nonroot F1-gated corpus
docker exec -u 1000:1000 f1-02-dev sh -c 'rm -rf /tmp/dev-cases; mkdir -p /tmp/dev-cases; python3 /work/dev_harness.py --runtime-root /opt/darling-user --keep-running'
```

For the root run, create a privileged container with the archives and case data mounted or copied, install `python3 xz-utils`, extract `/opt/darling`, and run:

```sh
# development only
docker run -d --name f1-02-priv --privileged --platform linux/arm64 \
  -v <scratch-cache>:/cache:ro -v <worktree>:/work:ro ubuntu:26.04 sleep infinity
docker exec f1-02-priv sh -c 'apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends python3 xz-utils ca-certificates file procps && tar -xJf /cache/darling-macho.tar.xz -C / && tar -xJf /cache/darling-host-arm64.tar.xz -C /'
docker exec f1-02-priv mkdir -p /cases
docker cp campaign/cases/fixtures f1-02-priv:/cases/fixtures
docker cp campaign/cases/oracle f1-02-priv:/cases/oracle
docker cp campaign/cases/runtime.tsv f1-02-priv:/cases/runtime.tsv
docker exec f1-02-priv chmod -R a+rX /cases
docker exec f1-02-priv sh -c 'rm -rf /tmp/dev-cases; mkdir -p /tmp/dev-cases; python3 /cache/dev_harness.py --loader /work/runtime/loader/loader.py --fixtures /cases/fixtures --runtime-tsv /cases/runtime.tsv --oracle-dir /cases/oracle --runtime-root /opt/darling --allow-privileged --keep-running'
```
