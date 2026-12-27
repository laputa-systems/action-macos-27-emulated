# Darling launchd patch — per-user launchd in non-root mode

Base: `darlinghq/darling` commit `4f16480bc4fa79c2dc51d000c416348980712863` (the recorded runtime
`darling-20261225-4f16480bc4`). The record was opened against an earlier reference note naming
`bc9200ec6d2d8fe9c729de9b9ce23bf02da032b0`; the files below are the exact sources of the runtime
that is executed, fetched from the commit above.

## Files

- `0001-launchd-per-user-launchd-in-non-root-mode.patch` — three hunks in
  `src/launchd/src/{core.c,launchd.c,runtime.c}`:
  1. `job_setup_attributes()` (child side, before `posix_spawn(..., environ)`): when
     `j->per_user`, `unsetenv("DARLING_NONROOT")` and `setenv("DARLING_PERUSER_LAUNCHD", "1", 1)`.
  2. `do_file_init()`: `pid1_magic = true` only when `getpid() == 1`, or when
     `DARLING_NONROOT == "1"` and the process is not a per-user launchd.
  3. `main()`: the "not meant to be run directly" guard accepts a per-user launchd
     (`DARLING_PERUSER_LAUNCHD`) in the non-root mode.

## Why

`darlingserver` starts the system launchd with `DARLING_NONROOT=1`; `job_start_child()` passes
launchd's `environ` to every job, so the per-user launchd (`com.apple.launchd.peruser.<uid>`,
uid 1000) inherits it, sets `pid1_magic = true`, runs `pid1_magic_init()` + its own `root_jobmgr`
instead of checking in on its bootstrap service, and re-runs the whole LaunchDaemons set
(recursively spawning more `/sbin/launchd`). The caller's retry through the per-user port then
blocks in `mach_msg` forever. See `../README.md` and `../dev-evidence.md`.

## Upstream issue text (proposed; not filed — Joshua's consent is required for posts outside
joshuarli/laputa-systems repositories)

Title: launchd: per-user launchd inherits DARLING_NONROOT=1 in non-root mode and never checks in

In Darling's non-root mode (`DARLING_NONROOT=1`, no PID namespace) the system launchd sets
`pid1_magic` from the environment (`do_file_init`). Its jobs inherit `environ`
(`job_start_child`), so the per-user launchd spawned for `com.apple.launchd.peruser.<uid>` also
sees `DARLING_NONROOT=1`, sets `pid1_magic`, skips `bootstrap_check_in()` of its service and
starts a second system launchd instead (spawning every LaunchDaemon again). Any non-root caller
then hangs in `bootstrap_look_up2()` on the unchecked-in service port: `vproc_mig_look_up2` on
the per-user context never receives a reply. Reproduced with nightly `20261225-4f16480bc4` as
uid 1000 under `DARLING_NONROOT=1`; probes and step-by-step evidence are in this repository's
`runtime/mach-bootstrap/dev-evidence.md`. Patch attached.

## Build evidence

Not built in the dev container: the recorded runtime image is fixed (coordinator-owned), and a
full Darling build tree/toolchain is not present here; only the three source hunks were prepared
from the recorded commit's files. Applying and building the patch is a coordinator/runtime-image
decision; the transitional compat shim in `runtime/compat/src/launchd.c` fixes the hang on the
recorded runtime without rebuilding launchd.
