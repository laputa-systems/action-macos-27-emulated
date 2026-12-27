# F4 state at host winddown (2026-12-27T15:37Z)

Main SHA at winddown: `f469dba5764d` (`docs(f4): accept F4-05 and record remaining parity blockers`).
Everything is committed and pushed: main and all lane branches (`lane/f4-05` `0208392`,
`lane/f4-06` `e4b686a`, `lane/f4-07a` `29dbe0c`, `lane/f4-07b` `d38f8e9`, `lane/f4-08` `dd2096a`).

## Scope revision applied (owner decision adc08ab1, 2026-12-27)

`usr.suite.sync_fresh_home.v1` is now profile `host-provisioning`, gate `HP` (frozen manifest/oracle
unchanged) and is reported alongside the mandatory F4 gate instead of blocking it; the mandatory F4
set keeps `usr.suite.hook_release.v1`, `usr.suite.hook_notices.v1`, `usr.suite.library_bootstrap.v1`
and every `xsh.suite.*` / `xsh.release.*` / F1–F3 case. Evaluator `gate --phase F4` prints
`host_provisioning` alongside; baseline suite denominator `usr` = 3, `host-provisioning` = 1.
F4-08 continues as the host-provisioning lane. Details: `campaign/preflight/owner-decisions.md`,
`campaign/approved.tsv`.

## Accepted F4 lanes
- F4-03, F4-04, F4-05, F4-06 accepted (queue/claims state `accepted`).
- F4-01/F4-02 remain `claimed` until the aggregate F4 gate is green.

## Last full matrix run (main `2474e25c`, run 52122400665)
- baseline_sweep SUCCESS on both runners (F3 no regression).
- pass: xsh.release.{pipeline,native_hardware,parity}, usr hook_release / hook_notices / library,
  rust ambient_fs_policy / core_compat_boundaries / linux_priv / symbol_plateau, scripts.spec,
  crate.oxish-client, crate.xsh-root.
- fail: usr sync (F4-08), rust core_compat_extra / fs_transfer / xshi_cli (fixed by F4-05),
  xshi_parity (27 IDs Darling-side), crate.xsh-fs/xshi (fixed by F4-07a), crate.xsht (3 IDs),
  scripts.top (early abort), scripts.stdlib (40 IDs), rust-crates-xsh and rust-integration shards
  were still running when the host went down (90-minute cap).

## New matrix run at winddown
Run `52130676645` at `f469dba` (F4-05 integrated) was dispatched 15:31:46Z; hook_notices,
hook_release, library passed both runners before winddown; the rest was interrupted by the host
restart.

## Open lanes (pushed, verified as noted, not merged into main)
- F4-07a (`lane/f4-07a` `29dbe0c`): xsh-fs 61/61 pass_native and xshi 360/360 pass_native verified
  on run 52128365375 (at `66b30bb`); xsht 638/641 (3 `isolated_files` IDs), scripts.top 776
  passed / 8-11 failed / 4480 not executed. `29dbe0c` (env-cleared children compat re-injection,
  new `runtime/compat/src/spawn.c`) not yet validated on a hosted run.
- F4-07b (`lane/f4-07b` `d38f8e9`): new compat sources execenv.c, fileio.c, ownership.c,
  priority.c, sockets.c, vol.c for the scripts.stdlib clusters (git/xcrun, unix_listen,
  unix_process, process_prims, fs_prims, net_sockets, user); not yet validated on a hosted run.
- F4-08 (`lane/f4-08` `dd2096a`): root causes, blockers and F4-05 conflicts recorded; usr
  `sync_fresh_home.v1` still fails 6 tasks (host:mac-packages, agent-desktop, agy, claude,
  ghostty-custom, mactop) — see `F4-08-usr-sync-gaps.md` and the lane docs.

## Next steps after restart
1. Re-dispatch `f4-qualify.yml` at the integrated main (merge F4-07a/F4-07b lanes one at a time,
   resolving `runtime/compat/binary.sha256`, `build.sh` and `compat-convergence.md`).
2. Re-check the remaining xsht `isolated_files` / scripts.top / scripts.stdlib / xshi_parity 27
   / rust-integration `unix_connect_stream` backlog / usr sync tasks.
3. Write `F4-qualification.md`, accept F4-01/F4-02/F4-07/F4-08, notify the Chief of Staff.
