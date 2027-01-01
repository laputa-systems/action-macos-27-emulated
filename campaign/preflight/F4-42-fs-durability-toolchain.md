# F4-42 — `fs_durability.xsh` guest toolchain (lane F4-42)

Role: close `xsh.suite.scripts.stdlib.v1::tests/xsh/stdlib/fs_durability.xsh::test_fs_durability_reaches_the_requested_macos_fcntl`
in the default-action matrix **53056824460** (`stdlib` 1425 / 4 / 230 on both runners). F4-20
triage row: "the test compiles a Darwin interposer dylib with guest `cc -dynamiclib`; the guest
shell probe shows `cc` is `clang` and fails rc=1 with `xcrun: developer path
'/Library/Developer/CommandLineTools/' is invalid; the guest image ships clang without an
SDK/CLT" (`F4-20-gap-triage.md`).

## 1. What the test runs (pinned XSH `df05e890`)

`tests/xsh/stdlib/fs_durability.xsh` (frozen at `df05e890`, unchanged) on `uname == Darwin`:

- writes `sync-trace.c` (`INTERPOSER`: an `__attribute__((section("__DATA,__interpose")))` table
  interposing `fcntl` and `fsync`, recording `full` for `F_FULLFSYNC`, `barrier` for
  `F_BARRIERFSYNC` and `fsync` for `fsync` into `$XSH_SYNC_TRACE`),
- runs **bare `cc`** via `process.command_argv(p"cc", [p"cc", p"-dynamiclib", p"-o", library,
  source], dir, {}, b"", out, err, timeout: 60s)` — no absolute path, resolved through the guest
  `PATH`,
- runs `ctx.xsh_bin` on `syncs.xsh` with `DYLD_INSERT_LIBRARIES=<dylib>` and compares the trace
  lines with the expected 15 durability events.

So the guest needs a `cc` that links a Darwin arm64 **dylib** (`-dynamiclib`) with `libSystem`
imports (`fcntl`, `fsync`, `open`, `write`, `close`, `getenv`, `strlen`) and an `__interpose`
section, whose output the guest dyld (`darling-dyld 426d5164`, which honours `__DATA,__interpose`)
loads into a second guest process.

## 2. Why it fails in the guest image

- The runtime image ships Darling's `xcselect` shims (`/usr/bin/clang`, `/usr/bin/cc ->
  clang`, see `src/xcselect/CMakeLists.txt` `add_shims(0 ... clang clang++ ...)` and
  `InstallSymlink(clang .../usr/bin/cc)`): `cc` is the xcrun shim, which asks `xcselect` for a
  developer directory. The image installs no compiler and no SDK; `valid_dev_path()` finds no
  `/Library/Developer/CommandLineTools` (the CMake SDK install is only for `DARLING_BUILD_MACHO`
  with the fork's component set, and even there contains SDK headers, not `usr/bin/xcrun`), so
  `xcselect_invoke_xcrun` falls through to `execv(<dev>/usr/bin/xcrun)` and prints `xcrun:
  developer path '/Library/Developer/CommandLineTools/' is invalid, failed to execute ...`.
  Music: same class as the `git`/`xshi_parity` CLT shim gap fixed for git by PR #90/#92 with the
  pinned `laputa-systems/git-build` distribution (`run_suite.py` `stage_guest_git`).
- Building a Darwin dylib inside the guest image itself would require a full Darwin-targeting
  clang + SDK inside the runtime image (a fork image component, not a lane change), and even the
  fork's CLT SDK install ships no compiler binary.

## 3. Fix: stage a guest `cc` wrapper over the runner's pinned Zig cross-compiler

The runner already owns the verified Darwin 27 cross-compiler (Zig 0.17.1, pinned in
`toolchain/zig.lock.tsv`, `toolchain/zigcc`): CI builds the XSH binaries, compat dylib and every
`aarch64-macos.27.0` fixture with it. The smallest Darwin-faithful fix is to put a `cc` on the
guest `PATH` for `xsh.suite.scripts.stdlib.v1` that runs that same cross-compiler on the host
(the Linux ELF `zig` executes as a host process through `/Volumes/SystemRoot/...`, like the
runner's staged `cargo`/`rustc` wrappers do in `stage_guest_tools`).

`qualification/xsh/scripts/run_suite.py` (only file changed):

- `stage_guest_cc(tools, repo, zig)` writes `<tools>/cc/bin/cc` (the guest-visible
  `/Volumes/SystemRoot/tmp/f4-01/tools/cc/bin/cc`), a `/bin/sh` wrapper that:
  - requires `DARLING_PREFIX` (Darling's own guest variable, set for every guest process) and
    points `HOME`/`TMPDIR`/`ZIG_*_CACHE_DIR` at `$DARLING_PREFIX/private/tmp` so Zig never
    depends on the guest `/Users/<name>` home;
  - maps guest paths in its arguments to host paths: `/Volumes/SystemRoot/...` → strip prefix,
    `/tmp/...` and `/private/tmp/...` → `$DARLING_PREFIX/private/tmp/...` (the guest `/tmp` is
    the prefix's private tmp link), other absolute paths → `$DARLING_PREFIX...`;
  - execs `/Volumes/SystemRoot<zig> cc -target aarch64-macos.27.0 -F
    <repo>/toolchain/darwin-stubs/System/Library/Frameworks -L <repo>/toolchain/darwin-stubs/usr/lib
    -Wl,-undefined,dynamic_lookup "$@"`, the same contract as `toolchain/zigcc`.
- `stage_guest_cc` also verifies the compiler binary is the Linux ELF (`\x7fELF`) so a macOS host
  run cannot stage a host `zig` as a guest `cc`.
- `suite_environment` for `xsh.suite.scripts.stdlib.v1` now prepends both `stage_guest_cc(...)`
  and the existing `stage_guest_git(tools)` bin dirs to the guest `PATH`; every other case keeps
  its previous environment (`GUEST_TOOLS_CASES` unchanged, no other case gets `cc`).
- `stage_guest_tools` (`--stage-guest-tools`, the integration/top tool staging) is unchanged;
  `stdlib` is not in `GUEST_TOOLS_CASES`, so its `cc` is staged per suite run from the same
  `/tmp/f4-01/tools` root (no tool download, no new asset, no runtime image change).

Nothing is installed into the product runtime, and no frozen corpus, case JSON, manifest,
oracle, fixture or evaluator file changes. The compat dylib and the runtime are unchanged.

## 4. Darwin behaviour preserved

- `cc -dynamiclib` produces a real `MH_DYLIB` arm64 Mach-O (`LC_BUILD_VERSION` 27.0,
  `LC_LOAD_DYLIB /usr/lib/libSystem.B.dylib`, `__DATA,__interpose` section with the two
  `{traced_fcntl, fcntl}` / `{traced_fsync, fsync}` pairs) — the same output shape as the
  host-oracle clang build (`campaign/cases/oracle/xsh.suite.scripts.stdlib.v1.json` has the ID
  `passed` on the macOS oracle).
- The interposer is loaded by the guest dyld (`DYLD_INSERT_LIBRARIES`) into the second `xsh`
  process; the test then checks the recorded trace list against `EXPECTED`, i.e. that
  `fs.fsync`/`fs.root_fsync`/`write_atomic` with `durability: .Barrier/.Full` reach Darwin's
  `fcntl(F_BARRIERFSYNC/F_FULLFSYNC)` through the guest libSystem (`darling-xnu`
  `fcntl.c` handles both as storage-control passthrough) — not merely that `cc` returned 0.
- Host check of the same wrapper output: a `cc -dynamiclib` of the test's `INTERPOSER` built with
  Zig 0.17.1 on macOS imports only libSystem symbols and interposes natively (`cc_probe` run,
  see §5).

## 5. Verification

Container `f442` (sentry `ctrs`, `ubuntu:26.04` arm64, kernel 7.3.7, user `ubuntu` uid 1000),
nonroot loader mode, runtime `runtime-dev-3d0876c7` release archives
(`darling-macho.tar.xz` sha256 `87bcef81…`, `darling-host-arm64.tar.xz` sha256 `857f9202…`) copied
to `/opt/darling-user` (no setuid bits), campaign compat `0119e420…`, pinned Linux Zig 0.17.1
(aarch64-linux sha256 `a1546d56…`), pinned Darwin git tree staged under `/tmp/f4-01/tools`, and the
pinned XSH `verification` products cross-built on the macOS host from
`campaign/cases/fixtures/buildxsh/xsh-src.tar.gz` (`xsh` sha256 `50cf8dae…`, `xsht` sha256
`0ab91127…`, toolchain nightly-2026-11-09, `toolchain/zigcc`).

Commands (in `/home/ubuntu/repo`, the lane checkout copied into the container):

```
PATH=/tmp/f4-01/zig/zig-aarch64-linux-0.17.1:$PATH MACOS27_RUNTIME_ROOT=/opt/darling-user \
XSH_SUITE_EXTRA_ARGS="--exact-id tests/xsh/stdlib/fs_durability.xsh::test_fs_durability_reaches_the_requested_macos_fcntl" \
  sh qualification/xsh/scripts/candidate_run.sh xsh.suite.scripts.stdlib.v1 /tmp/f4-01/out-fcntl
```

Result (`/tmp/f4-01/out-fcntl/xsh.suite.scripts.stdlib.v1.json`):

- `per_test`: `tests/xsh/stdlib/fs_durability.xsh::test_fs_durability_reaches_the_requested_macos_fcntl: "passed"`
  (1 selected, 1 passed, 0 failed, 0 skipped; `run_finished` `status: 0`, `duration_ns` 40.0 s;
  `passed: 1, failed: 0, skipped: 0, missing: 1658` — the 1658 "missing" are the unselected
  manifest IDs of the diagnostic selector; the evaluator passes no `XSH_SUITE_EXTRA_ARGS`).
- `environment.PATH` = `/Volumes/SystemRoot/tmp/f4-01/tools/cc/bin:/Volumes/SystemRoot/tmp/f4-01/tools/git/bin:/usr/bin:/bin:/usr/sbin:/sbin:/usr/local/bin`
  (the staged `cc` dir first, then the usual stdlib git dir and the default PATH).
- After the first in-container attempt exposed a wrapper bug (`set --` cleared `$@`; failure text
  `$1: unbound variable`), commit `b9b9ebc` rewrote the argument mapping to a newline-joined list
  and the run above is on `b9b9ebc`.

Nearby stdlib tests (same container/runtime, `XSH_SUITE_EXTRA_ARGS="tests/xsh/stdlib/fs_durability.xsh
tests/xsh/stdlib/fs_root_write_atomic.xsh tests/xsh/stdlib/fs_write_mode.xsh
tests/xsh/stdlib/fs_control.xsh tests/xsh/stdlib/fs_root_methods.xsh"`, result
`/tmp/f4-01/out-near/xsh.suite.scripts.stdlib.v1.json`): **45 passed / 0 failed / 4 skipped**
(49 selected): `fs_durability.xsh::test_fs_durability_reaches_the_requested_macos_fcntl` passed,
`test_fs_durability_is_fsync_on_linux` skipped on Darwin as before, and the other 3 skips are the
same platform-conditional skips in `fs_root_methods.xsh` (setgid privilege, `syncfs` on non-Linux)
and `fs_root_write_atomic.xsh` (bind-mount). No failure and no regression.

Hosted verification on the GitHub runner: `f4-xsh-debug.yml` run
[53067868994](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/53067868994) at
branch `lane/f4-42-fs-durability` (`ubuntu-26.04-arm`) with `cases=xsh.suite.scripts.stdlib.v1` and
`extra_args="--exact-id tests/xsh/stdlib/fs_durability.xsh::test_fs_durability_reaches_the_requested_macos_fcntl"`
(same `run_suite.py` path via `candidate_run.sh`; the runner's `setup_cross.sh` places zig 0.17.1 on
`PATH`, so `stage_guest_cc` uses it): job step `Run selected XSH cases` **success**, result JSON
`counts: passed 1 / failed 0 / skipped 0` (exact-id selected 1), `run scripts rc 0 timed_out False`
(duration 34.9 s). Earlier hosted dispatch 53065671340 (pre-fix wrapper) was cancelled.

## 6. Re-gate inputs

- Branch `lane/f4-42-fs-durability`, file `qualification/xsh/scripts/run_suite.py`.
- After merge to `main`: both-runner `f4-qualify.yml` default dispatch; expected fixed ID
  `xsh.suite.scripts.stdlib.v1::tests/xsh/stdlib/fs_durability.xsh::test_fs_durability_reaches_the_requested_macos_fcntl`
  (stdlib 1425/4/230 → 1426/3/230), other stdlib IDs unchanged (`fs_prims`,
  `process_command_env`, `unix_process` unsearchable cwd).
