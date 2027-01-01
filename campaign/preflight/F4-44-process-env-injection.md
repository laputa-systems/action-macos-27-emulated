# F4-44 — compat injection variables leak into cleared-environment children (lane F4-44)

Role: close the F4 aggregate-gate failure
`xsh.suite.scripts.stdlib.v1::tests/xsh/stdlib/process_command_env.xsh::test_command_argv_can_replace_or_empty_the_environment`
(default matrix **53056824460**, `xsh.suite.scripts.stdlib.v1` 1425 passed / 4 failed / 230
skipped on both runners; F4-20 triage row "`scripts.stdlib` — `process_command_env.xsh::…`").
The expected stdout is `["ONLY=value","PATH=/usr/bin:/bin","parent|new"]`; instead
`/usr/bin/env` on an `env_clear: true` child printed the compat injection variables.
Fixed in `runtime/compat/src/execenv.c` (compat dylib only; no fork runtime change).

## 1. Evidence and mechanism

The frozen test (`campaign/cases/fixtures/buildxsh/xsh-src.tar.gz` sha256 `8786d24b…`,
`tests/xsh/stdlib/process_command_env.xsh`) runs, inside the pinned `xsh`:

- `process.command_argv(p"/usr/bin/env", ["env"], env_clear: true)` — empty child envp;
- `process.command_argv("env", ["env"], env: {PATH: "/usr/bin:/bin", ONLY: "value"}, env_clear: true)`
  — child envp with exactly those two entries;
- a `/bin/sh` child with `env: {REPLACED: "new"}, env_clear: false` overlaying the script
  environment.

It expects `/usr/bin/env` to print only the caller-provided entries.

The campaign injects the compat layer at the top level through the loader
(`runtime/loader/loader.py`): it stages `.compat/libdarwin27compat.dylib` into the case
directory and runs the guest `/usr/bin/env` with `DYLD_FORCE_FLAT_NAMESPACE=1` and
`DYLD_INSERT_LIBRARIES=/Volumes/SystemRoot<case>/.compat/libdarwin27compat.dylib`. Darling
has no loader-side preload hook, so compat's `execve`/`execv`/`execvp`/`posix_spawn`/
`posix_spawnp` wrappers (`runtime/compat/src/execenv.c`, F4-07a/b) re-inject the same two
variables into any child `envp` that lacks them — including cleared/replaced environments —
so that env-less children keep the compat hooks (without them the guest hung in the
Directory Services launchd bootstrap path; F4-07a `dev-evidence.md` §3). `/usr/bin/env`
prints `environ`, so those entries appeared in the cleared child's output.

### What Darwin does (macOS 27.3.1 26C91 host, measured)

`/usr/bin/env` is a restricted platform binary (`codesign -dv /usr/bin/env`:
`Identifier=com.apple.env`, platform 27). Darwin's dyld prunes `DYLD_*` and
`LD_LIBRARY_PATH` from the environment of restricted binaries before `main`
(`darlinghq/darling-dyld@426d5164` `src/dyld2.cpp` `pruneEnvironmentVariables`, called at
line 7341 when `allowEnvVarsPrint/Path/SharedCache` are all false):

```
$ DYLD_INSERT_LIBRARIES=<valid>/libdummy.dylib DYLD_FORCE_FLAT_NAMESPACE=1 ./envdump | grep DYLD
DYLD_INSERT_LIBRARIES=<valid>/libdummy.dylib
DYLD_FORCE_FLAT_NAMESPACE=1
$ DYLD_INSERT_LIBRARIES=<valid>/libdummy.dylib /usr/bin/env | grep DYLD
(no output, rc 1)
```

So the oracle's `/usr/bin/env` does not show `DYLD_*` variables (and does not load inserted
libraries). Darling's dyld (`darlinghq/darling-dyld` pin `426d5164` in
`runtime-dev-3d0876c7`) keeps `allowEnvVarsPrint/Path` true for every binary through its
AMFI stub, so no pruning happens there.

### Why this is a compat-side fix (no fork/dyld change)

- `src/external/dyld` is upstream `darlinghq/darling-dyld`; `tools/runtime/fetch_submodules.xsh`
  maps `laputa-systems` URLs to `darlinghq` except the three forks (`darling-xnu`,
  `darlingserver`, `darling-libkqueue`). dyld reads `DYLD_INSERT_LIBRARIES` and
  `DYLD_FORCE_FLAT_NAMESPACE` only from the process `envp` (`checkEnvironmentVariables` →
  `processDyldEnvironmentVariable` in `dyld2.cpp`); it has no config-file or other
  preload channel. Changing dyld's restricted-binary pruning or adding an insertion channel
  would require a dyld fork, which the fork build does not carry.
- In the fork, `mldr` (`darling` `src/startup/mldr/mldr.c`) strips its internal host-side
  `__mldr_*` variables from the guest envp before building the stack, and
  `libsystem_kernel` `execve.c` builds those (`__mldr_sockpath`, `__mldr_lifetime_pipe`,
  `__mldr_nofile`, `__mldr_rlimit_data`, `__mldr_bprefs`, `__mldr_execpath`). A
  `__mldr_*` insertion variable would still have to reach dyld; dyld's only insertion
  input is the envp it exposes as `environ`, and its apple-vector keys do not include
  inserted libraries. `darlingserver` does not manipulate the guest envp beyond
  `__mldr_*`.
- Rejected: checking the child path (for example treating `/usr/bin/env` specially). That
  is test-specific and would leave every other environment-dumping program with the
  emulator's plumbing.

### Fix

The compat constructor runs before the guest program's `main` (dyld loads inserted images
and runs their initializers first) and already strips its own internal markers
(`DARLING_COMPAT_IGNORED_SIGNALS`, `DARLING_COMPAT_SIGNAL_MASK`, `DARLING_COMPAT_SYNC_FD`)
after replaying them. `runtime/compat/src/execenv.c` gains
`compat_hide_injection_variables()`, called from `compat_execenv_initialize` right after
`compat_library_path` is captured: when `DYLD_INSERT_LIBRARIES` is a single component that
is this library (equal to `compat_library_path`, or basename `libdarwin27compat.dylib`),
it `unsetenv`s `DYLD_INSERT_LIBRARIES` and a `DYLD_FORCE_FLAT_NAMESPACE=1` entry. The
exec/spawn wrappers below still re-inject both variables into every child `envp` (cleared
or inherited), and each child's constructor hides them again. A caller's own
`DYLD_INSERT_LIBRARIES` list (different dylib, or a multi-entry list) is left untouched.

- `runtime/compat/bin/libdarwin27compat.dylib`: built with `sh runtime/compat/build.sh`
  on the macOS 27.3 host (`clang`, `arm64-apple-macos27.0`) from `execenv.c` alone it was
  `7e8c949d70c163e0ec33ab2b5c0f2d0dae896d7cd981c7a9e2e15fc0754cbffd` (was
  `0119e42087eabd8d3146976cd611ca576e7f6308df71a2258985514fa5638edd`). Main advanced with
  F4-39/F4-40 (`b255519`: `fsmeta.c`/`vol.c`/`termios.c`/`tty.c`/`xsh.c`) and F4-43
  (`ea7cf83`: `clone.c`/`exfat.c`); after merging both, the dylib was rebuilt from all
  merged sources: sha256
  `53d1fe30fd49ed3bf6a9b40708dc4fad54d5695ade58bfecab52013543cd7be7`. The container
  verification below was rerun with the combined `a894f340…` dylib (same sources as
  `53d1fe30…` except F4-43's `clone.c`/`exfat.c`) for the exact/nearby tests and probe:
  same results (`env_clear_probe` matches the native oracle; exact + `unix_exec_env`
  `2 passed; 0 failed`); the host probe with `53d1fe30…` prints `insert=0 flat=0` and
  `spawn_env_empty out=[]`.
- `runtime/compat/binary.sha256` updated.
- `runtime/compat/README.md` and `campaign/preflight/compat-convergence.md` `src/execenv.c`
  rows are not in this lane's owned paths; the coordinator should add: the constructor
  removes the compat-injected `DYLD_INSERT_LIBRARIES`/`DYLD_FORCE_FLAT_NAMESPACE` entries
  from the guest environment before `main` so `/usr/bin/env` and environment dumps see
  only the caller's environment.

## 2. Verification

Container `f444` (`docker --context ctrs`, `ubuntu:26.04` arm64, python3, user `ubuntu` uid
1000, nonroot mode; the published runtime `runtime-dev-3d0876c7` extracted from
`darling-macho.tar.xz` sha256
`87bcef819ececeae9a3cd25146fdd51e81d7ff1b5a432c27cb0263992211f8ae` and
`darling-host-arm64.tar.xz` sha256
`857f9202685874ca931c1a771ad2eed7c7ba6dde1146b7e07850259503f875bd` at `/opt/darling`;
the host-built `verification`-profile `xsh` sha256 `a62eb6fb…` and `xsht` sha256
`d8e0096c…` from `campaign/cases/fixtures/buildxsh/xsh-src.tar.gz` sha256 `8786d24b…`;
the loader `runtime/loader/loader.py`; guest `xsht` run through the campaign's `f401_shim`
with `XSH_CODEGEN=llvm`, `XSH_DEV_LINKER=system`, `SSL_CERT_FILE=/etc/ssl/cert.pem`).
Baseline compat = the committed `0119e420…` dylib, fixed = `7e8c949d…`.

Guest probe `env_clear_probe` (`fork`/`posix_spawn` with cleared and supplied envp, nested
env-less child reporting `getpagesize()`/`kern.osproductversion`, `execve` and `posix_spawn`
paths). Native macOS 27.3.1 26C91 oracle output:

```
spawn_env_empty rc=0 out=[]
spawn_env_supplied rc=0 out=[PATH=/usr/bin:/bin\nONLY=value\n]
leaf: pagesize=16384 osproductversion=27.3.1
leaf: insert=0 flat=0 ignored_marker=0 mask_marker=0 sync_marker=0
```

| check in `f444` | baseline `0119e420…` | fixed `7e8c949d…` |
|---|---|---|
| `env_clear_probe` | parent/children `insert=1 flat=1`; `spawn_env_empty` out lists `DYLD_INSERT_LIBRARIES=…/.compat/libdarwin27compat.dylib` + `DYLD_FORCE_FLAT_NAMESPACE=1`; nested leaf `pagesize=16384 osproductversion=27.3.1` (compat hooks active) | parent/children `insert=0 flat=0`; `spawn_env_empty` out `[]`; `spawn_env_supplied` out `PATH=/usr/bin:/bin` + `ONLY=value`; nested leaf `pagesize=16384 osproductversion=27.3.1`, `insert=0 flat=0` — matches the native oracle line for line, env-less grandchildren keep compat hooks |
| `xsht test --exact-id tests/xsh/stdlib/process_command_env.xsh::test_command_argv_can_replace_or_empty_the_environment` | **FAILED** (`left: ["DYLD_FORCE_FLAT_NAMESPACE=1", "DYLD_FORCE_FLAT_NAMESPACE=1", "DYLD_INSERT_LIBRARIES=…", "DYLD_INSERT_LIBRARIES=…", "ONLY=value", "PATH=/usr/bin:/bin", "parent|new"]`) | **ok** (`1 passed; 0 failed; 0 skipped`) |
| `xsht test tests/xsh/stdlib/process_command_env.xsh` (3 IDs) | 2 passed / 1 failed (the target) | **3 passed; 0 failed** |
| `xsht test --exact-id tests/xsh/stdlib/unix_process.xsh::test_unix_exec_env_replaces_inherited_and_command_environment` | (not run) | **ok** (`1 passed`) |

The frozen 3-ID file's other two IDs (`test_command_argv_byte_environment_overlays_inherited_entries`,
`test_command_argv_byte_environment_rejects_invalid_names_and_nul`) pass on both. The fixed
probe output in the guest equals the native macOS oracle output. A second `f444` container
(removed after the run) reran the probe and the two exact IDs with the merged-source dylib
`a894f340…`: probe output matches the native oracle, `env_clear` child `out=[]`, and
`xsht test --exact-id` for the target and `unix_exec_env` = `2 passed; 0 failed; 0 skipped`.
The container was removed after the runs (`docker --context ctrs rm -f f444`). Host-side native check:
`xsht test --exact-id …process_command_env.xsh::test_command_argv_can_replace_or_empty_the_environment`
= `1 passed`; host `/usr/bin/env` with `DYLD_INSERT_LIBRARIES=<new dylib> DYLD_FORCE_FLAT_NAMESPACE=1`
prints no `DYLD_*` entries (the dylib hides them at load), while an unrelated inserted dylib
is still visible in `envdump`.
## 3. Not needed / residual scope

- No fork runtime artifact or `fork-runtime-build.yml` run is needed; the change is the
  compat dylib only. Re-gate with the merged compat dylib (`7e8c949d…`): both-runner
  `f4-qualify.yml`, expected fixed ID
  `xsh.suite.scripts.stdlib.v1::tests/xsh/stdlib/process_command_env.xsh::test_command_argv_can_replace_or_empty_the_environment`.
- A caller that appends to the inherited `DYLD_INSERT_LIBRARIES` value
  (`DYLD_INSERT_LIBRARIES=$DYLD_INSERT_LIBRARIES:test.dylib`) no longer finds the compat
  library named in that variable (the entry is hidden before `main`); a child spawned with
  that value alone is not recognised as a compat load by `compat_build_environment` and
  misses the compat layer. No frozen test does this; a caller should keep its own
  insertion list separate from the compat layer's.
- Raw exec syscalls that bypass the compat libc wrappers with a cleared envp still start
  without the compat layer, as before this change (F4-07a/b limitation).
