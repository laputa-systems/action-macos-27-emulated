# F4-41 — `run` on a text file without `#!` reports `exec-format` (lane F4-41, opened 2026-12-31)

Role: close the single remaining failure in `xsh.suite.scripts.top.v1` on the switched
default runtime `runtime-dev-3d0876c7` (5237 passed / 1 failed / 53 skipped on both runners,
matrix 53056824460):
`xsh.suite.scripts.top.v1::tests/xsh/run.xsh::test_run_targets_that_cannot_execute_fail_with_distinct_kinds`.
F4-15 §4.1 had left this as an owner/upstream policy choice between keeping Darling's
shebang-less text fallback and matching the macOS `exec-format` error. The fix keeps the
fallback for direct `execve()` (the fork's own host regression test and any Darling script
that relies on it) and stops applying it in `posix_spawn()`, the path xsh's `run` uses, so
macOS semantics hold for `run <path>` and the frozen ID passes.

## 1. Failure and frozen expectations

`tests/xsh/run.xsh` (pinned xsh `df05e890cc1d518343944e3108c311a11b852ac7`, lines 222–246)
writes `<root>/garbage` = `not a native executable\n` mode 0755 and runs
`run (Path(args[0]))`. It expects `status: 3` and `stderr` containing `exec-format`.
xsh maps the child's spawn/exec errno `ENOEXEC` to `RunError` kind `exec-format`
(`src/runtime/process.rs` `map_spawn_error`). In the guest, `stderr` instead contained the
shell's `line 1: not: command not found` and exit status 3 (filtered run 52519777075).

## 2. macOS semantics (host oracle)

Host C probe (scratch `exec_probe.c`, `clang -O1`, macOS 27.3 arm64; forks `execve` and
`posix_spawn` on a scratch directory) prints:

```
execve_returned errno=8 (Exec format error)
execve_garbage child_status=108
posix_spawn_garbage rc=8 (Exec format error)
execve_good child_status=7
posix_spawn_good rc=0 child_status=7
sh_script_fallback child_status=127
hostrun/garbage: line 1: not: command not found
```

`execve()` and `posix_spawn()` of a non-Mach-O file without `#!` both fail with `ENOEXEC`
(errno 8); a real `#!` script runs under both. Only the shell's own `ENOEXEC` → `/bin/sh`
fallback runs the text file, and only when invoked through the shell.

## 3. Darling's shebang-less text fallback

`darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/impl/process/execve.c`
(`laputa-systems/darling-xnu` pin `aebe92702a0a848144a3d9f3bf800490f640b5ae`):

- `istext(c)` = `c >= 0x20 && c < 0x7F` (lines 53–56);
- lines 303–314: when the file is not `#!` and the first four bytes are all `istext`, the
  shebang buffer is replaced with `#!/bin/sh\n` and `is_script = true`; the rest of the
  script path runs `/bin/sh` on the file;
- `sys_execve_with_spawn_options(...)` is the single entry point for both the `execve`
  syscall (`sys_execve()` wrapper at the bottom) and Darling's `posix_spawn()`
  (`posix_spawn.c` line 722).

Origin: the fallback is not upstream Apple behaviour; it was added by Darling commit
`1bbb18130b` "Reintroduce shebang support in sys_execve (resolves #655)" (2020-02-11) and
fixed the same day by `82347e69f2`. Upstream issue #655 only reports "Shebangs are broken
in vchroot" (`The kernel does not consider vchroot when you execve() a script.`); the
fallback for text files without `#!` was a convenience extension. It is in upstream
`darlinghq/darling-xnu` master and in the fork.

Host regression test: `darling/tests/execve-script-interpreter-host.c` line 157
`started("echo text without the two characters\n", NULL, prefix, "/bin/sh", "/bin/sh");`
added with the rest of that fixture in Dec 2026 (`44ec5794`,
`fix(execve): fail when a script's interpreter cannot be run`) to assert the existing text
branch, next to the `#!` interpreter checks. The guest test
`darling/tests/execve-script-interpreter.c` exercises only `#!` scripts and interpreter
errors; it has no shebang-less text case.

Runtime image scan (`darling-macho.tar.xz` + `darling-host-arm64.tar.xz` of
`runtime-dev-3d0876c7`, 55,073 regular files): 602 Mach-O, 8 ELF, 92 `#!` scripts, 73
other executables (SDK headers starting `/*` or `//` with mode 0755) and 10 files whose
first four bytes are printable ASCII — all ten are SDK headers or Ruby rubygems `.rb`
files with mode 0755, not executable scripts. No runtime program, library tool or script
under `bin`, `libexec`, `sbin` or `lib` depends on the shebang-less text fallback.

## 4. Fix (fork branches)

`laputa-systems/darling-xnu` branch `fix/f4-41-run-exec-kind` =
`e297c1d5b3ba6e773d403749ded1bc3f5bb544f8` (parent `aebe9270`, fork pin in the accepted
base):

- `execve.h` / `execve.c`: `sys_execve_with_spawn_options()` gains
  `bool allow_text_script`. The shebang-less text fallback (`!is_script && allow_text_script`)
  still runs `/bin/sh` when true. `sys_execve()` passes `true`, keeping the Darling
  extension for direct `execve()` (and the host regression test, which pins
  `allow_text_script = true` in `execve-script-interpreter-host.c`).
- `posix_spawn.c`: passes `false`, with a comment stating that `posix_spawn()` returns
  `ENOEXEC` for a file that is neither Mach-O nor a `#!` script like macOS, and the
  shebang-less fallback is a Darling extension of direct `execve()` only.
- `darling/tests/execve-script-interpreter-host.c`: defines
  `const bool allow_text_script = true;` for the extracted script branch; the line 157
  assertion is unchanged and still passes.

xsh's `run` on macOS spawns through `libc::posix_spawn()` (`src/runtime/spawn.rs`:
`spawns_directly()` → `direct::spawn` → `spawn_modes(use_helper=false)` →
`libc::posix_spawn`) for a plain `run <path>` with default options, so it now receives
`ENOEXEC` and maps it to `exec-format`.

`laputa-systems/darling` branch `fix/f4-41-run-exec-kind` =
`aa590ee8bc43003623862b86b672af9fdaf064e7` (parent `3d0876c7`, the accepted default
runtime): updates the `src/external/xnu` gitlink to `e297c1d5`; no other change.

No change to the frozen corpus, manifests, oracles, fixtures, evaluator, `ROADMAP.md`,
workflow files or the compatibility dylib. The host probe is scratch (`exec_probe.c` in
`.work/tmp/f441/probe`), not a committed file.

## 5. Build and artifact

Campaign `fork-runtime-build.yml` run **53066144411** (ubuntu-26.04-arm; head `a1a43fa`),
inputs `fork_sha=aa590ee8bc43003623862b86b672af9fdaf064e7`,
`baseline_sha=3d0876c7d39b21c4dddc606da53d2497766c4e0b`, `baseline_run_id=53041312259`,
`build_targets='src/external/xnu/darling/src/libsystem_kernel/all'`. Artifact
`darling-runtime-arm64-aa590ee8bc43003623862b86b672af9fdaf064e7`:

- `incremental.json`: `incremental: true`, 21 changed files = 20 `xtrace-mig` libraries and
  `libexec/darling/usr/lib/system/libsystem_kernel.dylib`;
- `darling-macho.tar.xz` 171,445,516 B sha256
  `cccf07441b6d73d5377a8a23b9dd9b927d2614fc039ab7448d64e457f80c5208`;
  `darling-host-arm64.tar.xz` 5,367,716 B sha256
  `f4035134f3db42f536ca181ad052b6c40ba6720460f8f2e50ff3bfbfff7e0f76`;
  `sha256sum -c artifacts.sha256` OK.

## 6. Verification (container `f441`, Ubuntu 26.04.1 arm64)

Container `f441` (`ctrs`, Ubuntu 26.04.1 LTS arm64, kernel 7.3.7, glibc 2.43, user
`ubuntu` uid 1000), loader `runtime/loader/loader.py --mode nonroot`, compat dylib
`0119e42087eabd8d3146976cd611ca576e7f6308df71a2258985514fa5638edd`, XSH
`verification`-profile `xsh` (`f0c8fcf3…`) and `xsht` (`346ca570…`) built on the macOS
27.3 host from the frozen `xsh-src.tar.gz` (pin `df05e890`) with nightly-2026-11-09.
Runtime `/opt/base-rt` = `runtime-dev-3d0876c7` release extracted from the manifest
archives (`libsystem_kernel.dylib` sha256
`0be949baa316efd28a61943cb31907ab10fae76a8809fe11505d4b039486bf0e`); `/opt/fix-rt` =
the incremental artifact of §5 (`libsystem_kernel.dylib` sha256
`2ae1a69d0e43d9e1c0e263d6ee64e11b7aaab46708e92692496e1e0c01fe4c25`); both 55,076 files.

Exact frozen test in the guest
(`f401_shim /Volumes/SystemRoot<case>/bin/xsht test --exact-id tests/xsh/run.xsh::test_run_targets_that_cannot_execute_fail_with_distinct_kinds --jobs 1`,
`XSH_CODEGEN=llvm`, `XSH_DEV_LINKER=system`, `SSL_CERT_FILE=/etc/ssl/cert.pem`):

| runtime | result | detail |
|---|---|---|
| baseline `3d0876c7` | **FAILED** 679ms, 0 passed / 1 failed / 0 skipped | `stderr does not contain "exec-format"`; `garbage` ran `line 1: not: command not found`, exited 127 |
| fixed artifact `aa590ee8` | **ok** 6.9s, 1 passed / 0 failed / 0 skipped | run twice on a fresh prefix; both pass |

Full `tests/xsh/run.xsh` file (`xsht test tests/xsh/run.xsh --jobs 4`) in the same
container:

| runtime | result | failures |
|---|---|---|
| baseline `3d0876c7` | 68 passed / 1 failed / 0 skipped | only `test_run_targets_that_cannot_execute_fail_with_distinct_kinds` |
| fixed artifact `aa590ee8` | **69 passed / 0 failed / 0 skipped** | — |

Guest `exec_probe` (`./bin/exec_probe work`, same probe as the macOS oracle above):

| line | baseline `3d0876c7` | fixed `aa590ee8` |
|---|---|---|
| `execve_garbage` | `child_status=127` (ran as shell script) | `child_status=127` (extension kept for `execve`) |
| `posix_spawn_garbage` | `rc=0 child_status=127` (ran as shell script) | **`rc=8 (Exec format error)`** |
| `execve_good` / `posix_spawn_good` | `7` / `rc=0 7` | `7` / `rc=0 7` |
| `sh_script_fallback` | `127` | `127` |

Host fixture `sh darling/tests/run-execve-script-interpreter-host.sh` on the patched
`darling-xnu` source tree in the container: **PASS script interpreter check**, 19 PASS
lines including `PASS: echo text without the two characters (returned 0)`.
Guest `darling/tests/execve-script-interpreter` (compiled arm64 Darwin): **PASS script
interpreter errors** on both runtimes.

Host oracle checks on the macOS 27.3 host: the exact `xsht` test is `ok 668ms` (1 passed /
0 failed / 0 skipped); `exec_probe` output is §2.

The container was removed after the runs.

## 7. Re-gate inputs and residual scope

- Fork branches: `laputa-systems/darling-xnu` `fix/f4-41-run-exec-kind` =
  `e297c1d5b3ba6e773d403749ded1bc3f5bb544f8`; `laputa-systems/darling`
  `fix/f4-41-run-exec-kind` = `aa590ee8bc43003623862b86b672af9fdaf064e7`.
- Incremental artifact for iteration: campaign `fork-runtime-build.yml` run 53066144411;
  promotion still needs a clean full build on merged fork heads.
- Expected fixed ID:
  `xsh.suite.scripts.top.v1::tests/xsh/run.xsh::test_run_targets_that_cannot_execute_fail_with_distinct_kinds`
  (exact-id, full `run.xsh`, and the guest probe verified in §6). The both-runner matrix
  for `xsh.suite.scripts.top.v1` remains the coordinator's re-gate.
- Residual: direct `execve()` of a file that is neither Mach-O nor `#!` still runs it
  through `/bin/sh` (Darling extension kept for the host regression test and scripts that
  call `execve()` directly); only `posix_spawn()` now returns `ENOEXEC` as macOS does.
  xsh's spawn helper path (used when a spawn needs `ignore_hup`, a controlling tty or a
  child umask) calls `execve()` and therefore still runs such a file as a shell script.
