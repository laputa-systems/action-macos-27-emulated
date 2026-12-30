# F4-19 xsh spawn-descriptor race (lane F4-19)

Owner steering (via Chief of Staff, 2026-12-30T13:11Z): go after the remaining F4
aggregate-gate gaps, starting with the flake sources that pollute the default matrix: the
pre-existing xsh spawn-descriptor race documented in `F4-16-descriptor-isolation.md` §9
(`integration::runtime::modules::native_xsh_net_runtime_descriptors_do_not_survive_exec`
→ `tests/xsh/stdlib/net.xsh::test_net_runtime_descriptors_do_not_survive_exec`). Hosts must
be used (no quiet windows).

## 1. Root cause — darling-xnu `libsystem_kernel` POSIX_SPAWN_CLOEXEC_DEFAULT sweep

The race is a single bug in the `darling-xnu` fork's spawn emulation, not in the compat
library or in xsh:

`darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/impl/process/posix_spawn.c`
(`sys_posix_spawn`, base `accc18a5b5b74d6b793d80959d9568b13a17950e`), the
`POSIX_SPAWN_CLOEXEC_DEFAULT` sweep, matched each descriptor against the file actions as:

```c
int maybe_fd = act->psfaa_filedes;
switch (act->psfaa_type) {
    case PSFA_DUP2:
    case PSFA_FILEPORT_DUP2:
        maybe_fd = act->psfaa_dup2args.psfad_newfiledes;
        // fall through
    case PSFA_OPEN:
    case PSFA_INHERIT:
        if (fd == maybe_fd) maybe_fd = -1;
        break;
    default:
        break;
}
if (maybe_fd == -1) { fd = -1; break; }   /* skip FD_CLOEXEC for this fd */
```

`psfaa_filedes` is the first union member of `_psfa_action_t` (`bsd/sys/spawn_internal.h`).
It is only defined for action types that carry a descriptor; `PSFA_CHDIR` carries a path.
Darwin libc's `posix_spawn_file_actions_addchdir` (`libsyscall/wrappers/spawn/posix_spawn.c`)
sets only `psfaa_type` and the path and leaves the `psfaa_filedes` union slot with
uninitialized heap memory (the file-actions structure is `malloc`ed and not zeroed). When
that stale word is `-1`, it equals the loop's `maybe_fd == -1` sentinel and the sweep skips
setting `FD_CLOEXEC` on **every** descriptor.

xsh adds a chdir action to every spawn (`Command::current_dir` in `src/runtime/spawn.rs`,
`posix_spawn_file_actions_addchdir_np`). Its ~2 KB file-actions allocation is reused across
spawns and churned by the xsh runtime (`net.start` and the test interpreter allocate/free
between the two helper spawns), so its stale `psfaa_filedes` is occasionally `-1`. Whenever
the sweep is disabled that way, any transient non-CLOEXEC descriptor open in the parent at
fork survives exec into the spawned program (the child's own compat constructor only closes
the descriptor numbers named by the env/actions; it does not know about a stray one):

- an AF_UNIX `SOCK_DGRAM` socket at a low number — the darlingserver per-thread RPC socket
  that another parent thread creates with `__mldr_create_rpc_socket` (`socket()` at the
  lowest free fd before `socket_bitmap_place` moves it into the internal range), the v7
  failure dump's `8 cloexec=0 ... socktype=2 family=1`;
- a pipe at a low number — a transient non-CLOEXEC pipe open in the parent at fork that no
  action names: `__dserver_rpc_hooks_push_reply`'s `sys_pipe` (created without CLOEXEC while a
  thread waits for the server's byte) or another concurrent spawn's compat
  `DARLING_COMPAT_SYNC_FD` write end (`runtime/compat/src/execenv.c`); the failed spawn's own
  sync pipe is named by its INHERIT action and closed by the target's compat constructor.
  The baseline failure dump shows `4 cloexec=0 ... pipe:[...]` / `6 pipe`.

Both signatures from F4-16 §9 are therefore the same bug: the sweep occasionally fails to
close the child's inherited descriptors, and which transient descriptor happens to be open
then decides whether the child prints a socket or a pipe. The probability is load-dependent
because the stale heap word and the transient fd windows both depend on other threads'
timing; it is not attributable to the F4-16 descriptor split (transient descriptors are at
low numbers, not in the internal range).

The same function also compared `act->psfaa_filedes` with the spawn status pipe number
before the actions ran:

```c
if (act->psfaa_filedes == pipe[1] || ((act->psfaa_type == PSFA_DUP2 || act->psfaa_type == PSFA_FILEPORT_DUP2) && act->psfaa_dup2args.psfad_newfiledes == pipe[1]))
```

`psfaa_filedes` is undefined for `PSFA_CHDIR` and is a fileport (not a descriptor) for
`PSFA_FILEPORT_DUP2`. A stale `-1` never equals a valid `pipe[1]`, but a stale small value
could remap the status pipe; a fileport value could too. Fixed in the same change.

## 2. Deterministic reproducer

`qualification/repro/spawn_cloexec_chdir.c` (this lane; documented in
`qualification/repro/README.md`): the parent holds an unlisted non-CLOEXEC fd 9, an fd 8
named by an INHERIT action, adds `addchdir "/"` and spawns itself with
`POSIX_SPAWN_CLOEXEC_DEFAULT` twice — once with the chdir action's stale `psfaa_filedes`
untouched, once with it set to `-1` (the value stale heap memory held in the field). The
child reports its cwd, fd 8 and fd 9.

Pinned runtime (`bfa7cf04`, container `f419`, `runtime/loader/loader.py --mode nonroot`):

```
control: actions=7 chdir-action=4 stale-filedes=0 forced=-2
control: spawn rc=0 exit=0 out=child cwd=/ fd8=open,fd9=closed,cloexec9=-1
PASS: control: CHDIR action (untouched) still closes unlisted fd 9 and keeps fd 8 and cwd
stale-minus-one: actions=7 chdir-action=4 stale-filedes=0 forced=-1
stale-minus-one: spawn rc=0 exit=1 out=child cwd=/ fd8=open,fd9=open,cloexec9=0
FAIL: stale-minus-one: CHDIR action with stale filedes -1 still closes unlisted fd 9 and keeps fd 8 and cwd
failures=1
```

On the fixed runtime both rounds pass (`failures=0`). The reproducer is registered for
`f4-repro.yml` (`repro=spawn_cloexec_chdir`).

## 3. Fix

Fork commit:

- `laputa-systems/darling-xnu` branch `fix/f4-19-spawn-cloexec`
  `ac2f55c4ced24e7a73819d01ab1fff5fc7a3d724` (parent `accc18a5b5b74d6b793d80959d9568b13a17950e`):
  `fix(posix_spawn): never read psfaa_filedes for CHDIR actions`.
  - The CLOEXEC sweep compares a descriptor only for the action types that define one:
    `PSFA_DUP2`/`PSFA_FILEPORT_DUP2` (`psfad_newfiledes`) and `PSFA_OPEN`/`PSFA_INHERIT`
    (`psfaa_filedes`); `PSFA_CHDIR` and the other types never read the union. A local
    `bool matched` replaces the `maybe_fd == -1` sentinel.
  - The spawn status pipe remap precedes the actions only when an action type that
    references a descriptor names `pipe[1]` (`DUP2` source/target, `FILEPORT_DUP2` target,
    `OPEN`/`CLOSE`/`INHERIT`/`FCHDIR` target).
- `laputa-systems/darling` branch `fix/f4-19-spawn-cloexec`
  `a09399c003c276e4cef3319720072fe39f7d7622` (parent
  `bfa7cf04eb24b46e9a603fe009f35db06f95da0b`): pins `src/external/xnu` to `ac2f55c4`;
  no other change.

No compat change is needed: the compat sync pipe is only a victim descriptor (the sweep
must close it in every spawn's child; its own INHERIT/c-constructor protocol is unchanged
and works once the sweep is correct). No xsh change is needed or proposed (pinned corpus
untouched).

## 4. Build and verification

Build: campaign `fork-runtime-build.yml` run
[52761372920](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/52761372920)
(`fork_sha=a09399c003c276e4cef3319720072fe39f7d7622`, `baseline_sha=bfa7cf04eb24b46e9a603fe009f35db06f95da0b`,
`baseline_run_id=52736997937`, `build_targets='src/external/xnu/darling/src/libsystem_kernel/all
src/external/dyld/all'`) → success; artifact
`darling-runtime-arm64-a09399c003c276e4cef3319720072fe39f7d7622`:

- `darling-macho.tar.xz` 171,399,652 B sha256 `eaa2e0f715778bb3bbe5c32a1626a5121b5cb5f55b36d91c0a44bd1a066de04a`
- `darling-host-arm64.tar.xz` 5,345,848 B sha256 `132e4cde4696c94284ed9601fad82bca2a8a5a047f30b4a41f699f122369658d`
- incremental overlay (23 files, `incremental.json`): `libsystem_kernel.dylib`, `dyld`,
  `libdyld.dylib` and the 20 `xtrace-mig` dylibs. Installed `libsystem_kernel.dylib` sha256
  `eeb8a408c5db0ef9783c6b876cf11d86f43a0a0cfd39574a1ab8fe82ac3396cc` (baseline
  `3966baa656b1874652d8384768017ee70d35d61ff2ca154627db494980ad0443`).

Verification in the private container `f419` (`ctrs`, ubuntu:24.04; pinned xsh verification
products built from the frozen source archive). Run at the lane's base (`6135aac`) with the
campaign compat `libdarwin27compat.dylib` sha256
`66efc5934725a8f61fcc3b6a610b86113acdd704c74bcc6a64fcf96da2f9372d`; after rebasing onto
`main` `9db3787` (PR #77 compat changes, `238326fc…`) the deterministic reproducer was
rechecked (pinned `failures=1`, fixed artifact `failures=0`), `fd_isolation` on the fixed
artifact stayed 90 PASS / 0 FAIL, and the 6-way fixed-artifact stress was 60/60 pass (0
failed). Table (compat `66efc593`):

| check | pinned runtime `bfa7cf04` (`/opt/v7`) | fixed artifact `a09399c0` (`/opt/darling`) |
|---|---|---|
| `spawn_cloexec_chdir` (deterministic reproducer) | control PASS; stale `-1` round FAIL: `child cwd=/ fd8=open,fd9=open,cloexec9=0`, `failures=1` | control PASS; stale `-1` round PASS: `child cwd=/ fd8=open,fd9=closed,cloexec9=-1`, `failures=0` |
| `fd_isolation` probe | 90 PASS / 0 FAIL, rc 0 | 90 PASS / 0 FAIL, rc 0 |
| loader `/bin/sh -c 'echo fixed-sh-ok'` | — | rc 0, `fixed-sh-ok` (11 s incl. prefix setup) |
| 6-way stress, `integration runtime::modules::native_xsh_net_runtime_descriptors_do_not_survive_exec --exact`, 6 × 20 = 120 runs | 1/120 failed (W5 I6: first helper `right: "4 pipe rdev=0 path=/Volumes/SystemRootpipe:[43872752]"`, the F4-16 §9 signature) | 0/120 failed (every worker pass=20, fail=0) |
| `integration native_xsh_net` (all 14 net integration tests) | — | 14 passed / 0 failed (includes `native_xsh_net_runtime_descriptors_do_not_survive_exec`) |

Earlier F4-16 §9 container stress on the same test (6-way): v7 1/60, 1/36, 2/96, 1/84,
0/72; baseline 1/72, 1/36. The deterministic reproducer turns the race into a guaranteed
failure on the pinned runtime and a guaranteed pass on the fixed artifact; the stress run
(120 runs) confirms the original xsh path no longer leaks under load, and `fd_isolation`
(90 PASS) confirms the descriptor-isolation contract the fix sits next to still holds.

Both-runner deterministic reproducer (`f4-repro.yml -f repro=spawn_cloexec_chdir` at branch
commit `a6e8abe`, both `ubuntu-24.04-arm` and `ubuntu-26.04-arm`):

- pinned default runtime (run
  [52763449017](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/52763449017)):
  control PASS; stale `-1` round `child cwd=/ fd8=open,fd9=open,cloexec9=0`, `failures=1`,
  loader rc 1 on both runners;
- fixed artifact `a09399c0` built by run 52761372920 (run
  [52763439616](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/52763439616)):
  both rounds PASS (`child cwd=/ fd8=open,fd9=closed,cloexec9=-1`), `failures=0`, loader rc 0
  on both runners.

## 5. Gate inputs for the captain

- Fork branches ready: `laputa-systems/darling-xnu` `fix/f4-19-spawn-cloexec` =
  `ac2f55c4ced24e7a73819d01ab1fff5fc7a3d724`; `laputa-systems/darling` `fix/f4-19-spawn-cloexec`
  =
  `a09399c003c276e4cef3319720072fe39f7d7622`.
- Incremental artifact: build run `52761372920`, artifact
  `darling-runtime-arm64-a09399c003c276e4cef3319720072fe39f7d7622` (incremental candidate for
  iteration; a promotion to a 5th runtime-dev still needs a clean full build on the approved
  fork heads).
- Suggested both-runner dispatch:
  `gh workflow run f4-qualify.yml -R laputa-systems/action-macos-27-emulated --ref main -f
  fork_runtime_run_id=52761372920 -f
  fork_runtime_sha=a09399c003c276e4cef3319720072fe39f7d7622` (both runners, key shards
  `rust-integration`, `rust-crates-xsh`, `scripts-stdlib`), optionally preceded by the
  deterministic both-runner check `gh workflow run f4-repro.yml -R
  laputa-systems/action-macos-27-emulated --ref lane/f4-19-xsh-spawn-race -f
  repro=spawn_cloexec_chdir -f fork_runtime_run_id=52761372920 -f
  fork_runtime_sha=a09399c003c276e4cef3319720072fe39f7d7622` and the same without the two
  `fork_runtime_*` inputs (pinned runtime, expected failure) for the before/after pair.
- Campaign branch `lane/f4-19-xsh-spawn-race` / PR #78: this document and
  `qualification/repro/spawn_cloexec_chdir.c` (with its README row and the F4-16 §9 pointer).
  Campaign pin changes (promotion) are the captain's decision and are not in this branch.
- Both-runner deterministic reproducer evidence is already in hand: pinned runtime run
  `52763449017` (fails on both runners) vs fixed artifact run `52763439616` (passes on both
  runners); the remaining both-runner check is the frozen `f4-qualify.yml` matrix on
  `fork_runtime_run_id=52761372920` / `fork_runtime_sha=a09399c003c276e4cef3319720072fe39f7d7622`.
