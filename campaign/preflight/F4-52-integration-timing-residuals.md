# F4-52 — integration timing residuals (lane F4-52)

Owner request (2027-01-01, via macos27 captain): diagnose the residual
`xsh.suite.rust.integration.v1` timing class on the current default runtime
`runtime-dev-c6606824` (matrix 53124244748 at main `7dd6555`: 24.04 356/2/2 with
`sigterm_cancels_live_spawned_process_handles` and
`signal_storm_leaves_no_orphans_and_runs_cleanup_once_in_order`; 26.04 357/1/2
with `sigterm_cancels_live_spawned_process_handles`; candidate re-gate
53116439381… clean), fix a concrete local cause if found, otherwise leave a
crisp diagnosis. Base accepted main `73cfc9b`; branch
`lane/f4-52-signal-timing`.

## 1. Baseline reproduction (pre-fix compat `3c9938e3…`)

Sentry `ctrs` VM, container `f452` (Ubuntu 26.04 arm64, 4 vCPUs, kernel 7.3.7,
user `ubuntu` uid 1000; removed after the lane), runtime release
`runtime-dev-c6606824` (`darling-macho.tar.xz` sha256 `7bb72ec4…`,
`darling-host-arm64.tar.xz` sha256 `60396cd9…`, extracted to `/opt/darling`;
`/Volumes/SystemRoot -> /`), loader `runtime/loader/loader.py --mode nonroot`,
frozen source `df05e890` at `/tmp/f4-01/xsh-src`, and the frozen `integration`
test binary built on the macOS 27.3.1 host with Rust `nightly-2026-11-09`
(`cargo test --no-run --locked --profile verification --target
aarch64-apple-darwin -p xsh --test integration`; source at the baked
`CARGO_MANIFEST_DIR /tmp/f4-01/xsh-src`; products `xsh`, `xsht`,
`xsh-test-helper` from the same source).

Full integration binary selector (same as the matrix/test probe):
`--skip split:: --skip runtime::coverage:: --skip libc_hygiene:: --skip
signal_storm_oracle_rejects_a_descendant_that_escapes_cleanup` (default
libtest threads = 4), one guest process at a time, host `/proc` sampled every
~100 ms plus marker-file mtimes.

Five consecutive pre-fix attempts (20270101113402-1, 20270101113534-2, 20270101113710-3, 20270101113930-1, 20270101114106-2)
failed identically 5/5:

- `runtime::process::sigterm_cancels_live_spawned_process_handles` —
  `tests/runtime/process.rs:101: assertion failed: !leaked.exists()`;
- `runtime::process::sigterm_drains_process_net_job_and_parallel_workers_with_trace_parentage`
  — `tests/runtime/process.rs:647: spawned process survived cancellation`;
- `runtime::process::active_networking_does_not_block_process_spawn_boundaries`
  — container-only: `tests/runtime/common.rs:167: timed out waiting for
  cancellation marker` (the 3 s ready budget covers 32 sequential guest
  spawns; the slow container spawn rate exceeds it; not seen on hosted
  runners, not in this lane's scope).

All five had `350–351 passed`; the storm tests passed in all five container
attempts pre-fix (container-specific rate; hosted baseline below).

### Hosted baseline (`f4-flake-probe`, run 53131826942, branch ref, runtime-dev-c6606824, compat `3c9938e3…`)

`lib_integration_full` repeat=10, `load_sample=true`, artifacts
`f4-flake-probe-ubuntu-{24.04,26.04}-arm-53131826942` (downloaded locally):

| runner | clean attempts | `live_handles` `leaked` | storm seed 15 cleanup-order | other |
|---|---|---|---|---|
| ubuntu-24.04-arm | 6/10 (attempts 0,4,5,7,8,9) | 2/10 (attempts 1,3) | 2/10 (attempts 2,6) | — |
| ubuntu-26.04-arm | 3/10 (attempts 2,3,6) | 5/10 (attempts 0,1,7,8,9) | 2/10 (attempts 4,8) | `runtime::unix::unix_pid1_event_lists_ready_descriptors_beside_wakeups_and_children` 1/10 (attempt 5, `unix.wait_pid1_event(timeout: 0ms, ready_fds: [silent]) is Err(_)` false) |

`active_networking_does_not_block_process_spawn_boundaries` passed 20/20 on
the runners (container-only timeout, above). Every storm failure is the exact
matrix seed-15 scenario (`Plan { seed: 15, scenario: HandlesAndPipeline,
first: Some(Injection { signal: 15, after: 280.05ms }), second: Some(Injection
{ signal: 15, after: 53.591ms }) }`, `gated_signals acknowledged: true, sent:
2`, `exit status: 3`, `markers: ["outer"]`, stderr `signal TERM escalated
cleanup after TERM`): 24.04 attempts 2 (`elapsed 1.809 s`, `signaled_at 1.267
s`) and 6 (`1.616 s`, `1.292 s`); 26.04 attempts 4 (`2.138 s`, `1.423 s`) and 8
(`1.504 s`, `1.187 s`).

## 2. Root cause of the `leaked` class (fixed)

The failing tests spawn
`sh -c "trap '' TERM; (sleep 2; printf leaked > \"$2\") & printf ready > \"$1\"; wait"`
and cancel it 50 ms after `ready` with SIGTERM; xsh cancels the live child
handle with SIGTERM to its process group, then SIGKILL after the 150 ms
`CANCELLATION_GRACE`, and expects the background `sleep 2`/subshell pair to
ignore SIGTERM (inherited from `trap '' TERM`) until the SIGKILL.

That inheritance is XNU semantics: a native macOS 27.3.1 check
(`sh -c 'trap "" TERM; (sleep 5; ...) & ...'` and SIGTERM to the exec'd `sleep`
leaf) shows `sleep` surviving SIGTERM, i.e. `exec` preserves `SIG_IGN`.

Darling does not preserve guest ignored dispositions across `exec`: guest
signal actions live in the per-image `sig_handlers[]` table in
`darling/src/libsystem_kernel/…/signal/sigaction.c` and a new image starts
with every entry SIG_DFL (and before `sigexc` initializes, Linux default
dispositions). `sys_execve`/`sys_posix_spawn` carry neither dispositions nor
mask. The campaign compat layer compensates by passing
`DARLING_COMPAT_IGNORED_SIGNALS` through the environment and replaying
`sigaction(SIG_IGN)` in its constructor — but the constructor runs only after
the new image's mldr/dyld startup. A signal delivered in that startup window
takes its default action instead of being ignored.

Measured in container `f452`:

- **Starting child (early probe, pre-fix).** `xsh` script spawning the same
  `sh -c "trap '' TERM; (sleep 30; printf leaked …) & …"`; at `ready`+10 ms the
  `sleep` leaf (Linux mldr process) is still in startup: `SigCgt
  0000000000000000`, `SigBlk` only the internal `sigexc` bits, env
  `DARLING_COMPAT_IGNORED_SIGNALS=800c` (SIGINT/SIGQUIT/SIGTERM). Sending
  SIGTERM to that leaf kills it immediately; the bash subshell (which already
  ignores SIGTERM) then runs `printf leaked > "$2"` because the command is
  joined with `;`, before the 150 ms SIGKILL.
- **Running child (late probe, 1 s after ready).** The same leaf has
  `SigCgt 0000000e7ffafeff`, `SigBlk 0` and survives SIGTERM (compat replay
  happened; SIGKILL still kills it).
- **Full-binary attempt 4 trace (pre-fix).** Live-handles root markers:
  `ready` mtime 11:40:08.165199303, `leaked` mtime 11:40:08.265263387 —
  **100 ms apart, not 2 s**. In the attempt's /proc samples the `sh` child
  (pid 36872) is in `do_wait` with its subshell and `sleep 2` leaf (pid
  36883) still in `__skb_wait` with `SigBlk 000000007ffbfeff`; 100 ms later the
  shell is a zombie, the subshell and sleep are gone, and `leaked` was written
  in between. The group SIGTERM killed the still-default `sleep` during
  startup, and the SIG_IGN subshell wrote the marker before the grace SIGKILL.
- **Why it is intermittent.** In an isolated run the `sleep` leaf completes
  startup and replays SIG_IGN before xsh's group SIGTERM arrives (isolated
  `lib_live_handles` 10/10 both runners; smoke 1/1 in container; late probe
  leaf `SigBlk 0` already 50 ms after ready). Under the 4-thread full binary
  the child start is delayed by load so the group SIGTERM lands in the
  startup window. The `sigterm_drains…` `process_leaked` assertion is the same
  shell in the same window; the `active_networking` container timeout is
  unrelated spawn-count timing.

Ruled out: xsh cancellation delay (the leak is written ~50 ms after the test
SIGTERM, before the 150 ms SIGKILL grace can even expire), relay forwarding,
and a group-kill miss (the shell/subshell/sleep do die when SIGKILL lands).
This is a Darling exec semantics gap that compat's existing replay covered
only after startup.

## 3. Fix — compat `runtime/compat/src/execenv.c`

The compat layer already carries ignored dispositions and the signal mask
across `exec`/`spawn`; close the pre-replay window inside that mechanism:

- In `execve`/`execv`/`execvp` (and `posix_spawn`/`posix_spawnp` when the
  caller did not supply `POSIX_SPAWN_SETSIGMASK`, so the child inherits the
  calling thread's mask), compute `guard = ignored & ~blocked`: ignored
  signals the caller did not already block.
- When the new image will load compat and receive the replay markers, block
  the guard signals on the calling thread around the real exec/spawn (the
  mask survives `exec`), and always emit `DARLING_COMPAT_SIGNAL_MASK` (even
  `0`) when guarding so the constructor's existing `SIG_SETMASK` restores the
  caller's intended mask *after* it replays `SIG_IGN`; a pending guarded
  signal is then discarded as ignored, exactly as XNU would discard it at
  send time.
- Restore the caller's mask (and errno) if the real exec/spawn returns.
- `posix_spawn` with an explicit mask is left unguarded (the caller's attr is
  not rewritten); its ignored signals keep the old replay behavior. The guard
  assumes the new image is a Darling Mach-O that runs the compat constructor;
  a guest exec of a pass-through Linux ELF would inherit the blocked bits.

Rebuilt `libdarwin27compat.dylib` (`sh runtime/compat/build.sh`, host clang
`arm64-apple-macos27.0`, no warnings): sha256
`5f79ca4defca7bf1944301b0b1b26457ec1106f0cee190f3d082e0de39bfaea2`
(was `3c9938e37aa9f5ec548e1493ee41fb013bffaf139f911c44b47545106a54bbce`);
`runtime/compat/binary.sha256` updated; `runtime/compat/README.md` row
updated. Removal condition: when Darling's `exec` preserves ignored guest
dispositions natively (upstream fork change), the marker replay and this
guard can be retired.

## 4. Verification of the fix

Container `f452`, final compat (`5f79ca4d…`):

- Early probe: leaf `sleep 30` at `ready`+~12 ms shows `SigBlk` including the
  guard bits (`0x4006` = SIGINT/SIGQUIT/SIGTERM) and env
  `DARLING_COMPAT_IGNORED_SIGNALS=800c`, `DARLING_COMPAT_SIGNAL_MASK=0`;
  SIGTERM sent to the starting leaf **survives**, no `leaked` file appears.
- Late probe: after 1 s the leaf shows `SigBlk 0` (mask restored), `SigCgt
  0e7ffafeff`, survives SIGTERM (no leaked).
- Full integration binary, final compat: both attempts (20270101115527-1,
  20270101115719-2) passed 351/1/2 each with the only failure
  `active_networking_does_not_block_process_spawn_boundaries` (container
  spawn-speed timeout, §1); `live_handles`, `sigterm_drains` and both storm
  tests passed in both.
- Earlier 2 attempts with the fix builds (20270101115030-1,
  20270101115219-2): `live_handles` and `sigterm_drains` passed both; failures
  limited to `active_networking` (container-only) and one
  `signal_storm_scope_outcome_is_decided_once_before_cleanup` run
  (`TERM before cleanup: exit 0, markers ["outer"]` — the F4-50 storm class,
  see §5).

Hosted verification (`f4-flake-probe` on branch ref at commit `f27309d`,
runtime-dev-c6606824, compat `5f79ca4d…`):

- Run **53135092020** (`lib_live_handles,lib_integration_storm,lib_integration_term,lib_net_job,lib_pipeline_resume`
  repeat=10): all 5 probes **10/10 clean on both runners** (50/50 probe
  attempts; artifacts `f4-flake-probe-ubuntu-{24.04,26.04}-arm-53135092020`).
- Run **53135089815** (`lib_integration_full` repeat=10; artifacts
  `f4-flake-probe-ubuntu-{24.04,26.04}-arm-53135089815`):
  - **24.04: 5/10 clean** (attempts 1,2,4,7,8); failures are all the storm
    residual (§5): seed 15 cleanup-order 4/10 (attempts 0,3,6,9;
    `exit 3`, markers `["outer"]`, escalation stderr, elapsed 1.558–2.108 s)
    and `signal_storm_scope_outcome…` `INT before cleanup` 1/10 (attempt 5,
    exit 0, markers `["outer"]`, elapsed 249.9 ms).
  - **26.04: 6/10 clean** (attempts 0,1,3,4,5,6); failures are the same storm
    residual: seed 15 cleanup-order 2/10 (attempts 7,9; elapsed 2.043–2.266 s)
    and `scope_outcome…` `INT before cleanup` 1/10 (attempt 8, exit 0, markers
    `["outer"]`, 243.1 ms), plus
    `signal_storm_handled_signal_leaves_cleanup_and_hook_waits_running` 1/10
    (attempt 2: `INT in cancellation cleanup: left ["after"], right
    ["outer-err", "after"]`).
  - **`live_handles` and `sigterm_drains` leaked 0/20 attempts** on both
    runners (baseline was `live_handles` 7/20; container pre-fix 5/5); every
    other non-storm integration test passed in all 20 attempts (including
    `active_networking` 20/20). The full repeat is therefore not 10/10 clean
    only because of the pre-existing storm residual, which remains the matrix
    flip risk (mostly 24.04).

## 5. Storm residual (`signal_storm_scope_outcome…` / seed 15 / `os_hook…`)

The storm seed-15 failure is the same matrix failure on both hosted runners
(4/20 full-binary attempts above). The `load_sample=true` `/proc` samples show
the mechanism directly.

### Seed 15 (26.04 attempt 8, xsh 73350, integration 66869)

Sample times are the runner's monotonic ms in `attempt-8-proc-samples.txt`:

- `t=2114690`: xsh main 73350 in the 1 ms relay sleep (`hrtimer_nanosleep`,
  `SigBlk 7ffbfeff`); eval worker 73353 in `poll_schedule_timeout` (pipeline
  wait, `poll` on the kqueue exit fd); all children alive: 73354 `sleep 0.6`,
  73355 `sh -c "sleep 0.6 & wait"`, 73356 `sleep 0.6`, 73357/73358 `cat`,
  73359 sleep under 73355.
- `t=2115243`: pipeline children 73356/73357/73358 are gone (natural
  completion of `run sleep 0.6 | run cat | run cat`); 73355 is still waiting
  on 73359; the eval worker 73353 is in
  `__skb_wait_for_more_packets syscall=212` on fd 16381 (the darlingserver
  RPC socket); main `SigPnd 0`.
- `t=2115507`: main thread status `SigPnd: 0000000000004000` — **SIGTERM
  (signal 15) pending on the blocked main thread**; eval worker 73353 still
  in the same `__skb_wait` RPC (same syscall arguments across 264 ms); 73355
  is a zombie. The script's natural outcome and the outer `defer` have
  finished.

From `outcome` (`elapsed 1.50377275 s`, `signaled_at 1.186593667 s`) and the
last/first xsh samples, the spawn time `t0` is bounded to 2114004–2114270 ms,
so the first injection was sent at 2115191–2115457 ms: at the pipeline's
natural completion window, while the eval worker was blocked in the
darlingserver signal-handling RPC. The second TERM (53.6 ms later) was routed by F4-35's
`signal_thread_pending_target()` to the main thread because the worker had all
signals blocked inside `sigexc_handler` (`sigexc_interrupt_enter` /
`dserver_rpc_sigprocess` over the RPC socket; `SigBlk` of the worker is the
handler mask `ffffffffffff…` while it runs). Main's relay re-raise cannot
target the worker while it stays in that window either, so the signal waits on
main (`SigPnd 0x4000` observed) until the worker returns; by then main has
returned `Ok` and run `defer { mark "outer" }`, so the post-main checkpoint
only records escalation: status 3, `signal TERM escalated cleanup after TERM`,
markers `["outer"]` (no `errdefer`). Main `SigPnd 0x4000` alone is not fatal:
passing 26.04 attempt 6 shows it at `t=1723583` and cleared by the next
sample; the failure needs the handler RPC window to outlast the pipeline.

### Seed 15 (26.04 attempt 4, xsh 42235)

Pipeline children 42241/42242/42243 are alive at `t=1389815` and gone at
`t=1390079`; spawn bounds from `elapsed 2.137851583 s` are 1388746–1389010 ms
and `signaled_at 1.422788917 s` puts the first injection at 1390169–1390433
ms — **after** the pipeline completed naturally. The worker is in
`__skb_wait_for_more_packets` at 1390605/1390883 ms while xsh lingers in its
Darling exit path; both late TERMs are serviced post-main, giving the same
outer-only outcome.

On 24.04 the two seed-15 attempts are consistent: attempt 2's pipeline
children are alive at `t=745263` and gone at `t=745533`, while the first
injection bounds (from `elapsed 1.809 s`/`signaled_at 1.267 s`) are
745524–745786; attempt 6's children are alive at `t=1544923` and gone at
`t=1545189`, injection bounds 1545130–1545387.

Root cause chain (xsh race exposed by Darling signal-handling latency):

1. Under full-binary load, the guest signal handler cannot record SIGTERM
   until `sigexc_handler`'s darlingserver RPC returns (`sigexc_interrupt_enter`
   / `dserver_rpc_sigprocess`; worker blocked in
   `__skb_wait_for_more_packets` on RPC fd 16381 for ≥264 ms across two
   samples).
2. While the worker is in that delay, the 0.6 s pipeline completes naturally.
   xsh's `wait_children` reaps the finished stages and checks
   `if remaining == 0 { break; }` **before** `check_cancellation(...)`, so the
   pipeline returns `Ok(None)` without observing the now-recorded primary
   signal; `main` returns Ok and only the outer `defer` runs.
3. The second TERM arrives while the worker has the `sigexc_handler` mask (all
   signals blocked), so F4-35's `signal_thread_pending_target()` chooses the
   blocked main thread and leaves it in main's `SigPnd` (`0x4000` observed at
   `t=2115507`); the relay cannot retarget the worker until the handler window
   ends, and the top-level post-main checkpoint then records escalation:
   status 3, `signal TERM escalated cleanup after TERM`, markers `["outer"]`.

This is not the F4-50 relay `sigwait` stall (Fix A holds; no 10 s no-progress),
not ignored-disposition inheritance (no exec'd child participates in the
cleanup-order verdict), and not a harness send bug per se (the harness sends
the gated injection during the pipeline; the signal just cannot be recorded
until the darlingserver RPC returns; in attempt 4 the injection even landed
after natural completion). Failing layer is xsh's ordering on completion
(`remaining == 0` before the cancellation check) plus Darling's
RPC-per-signal-handler latency; `lib_integration_storm` isolated remains clean
(30/30 both runners, F4-50 §6.3).

Proposed upstream xsh change (not applied; pin `df05e890` is frozen): in
`wait_children` (`src/runtime/process.rs:4876-4882`), evaluate
`check_cancellation(group, children, &mut cancellation, policy)` once before
breaking on `remaining == 0` (or before `Ok(cancellation)`) so a signal
recorded while the last stage finished is not lost;
`run_pipeline_inherit_with_policy` then returns `Err(canceled)` and the outer
`errdefer` runs. Companion Darling change: keep ordinary guest signals from
paying a blocking darlingserver RPC in `sigexc_handler` (or make that path
non-blocking) so the handler runs promptly under load; that is a
`libsystem_kernel` fork change, not compat, and was not dispatched in this
lane.

### `signal_storm_scope_outcome_is_decided_once_before_cleanup`

Observed once in container full-binary attempt 20270101115030-1 (with the
compat fix; 0/5 in the pre-fix container attempts and no occurrence in the
20 hosted baseline attempts):

```
assertion `left == right` failed: TERM before cleanup:
Outcome { exit: ExitStatus(unix_wait_status(0, "exit status: 0")),
stdout: "body\n", ready: true, markers: ["outer"], elapsed: 599.390792ms,
signaled_at: None, gated_signals: None, stderr: "" }
left: Some(0)  right: Some(3)
```

The script (`SIGNAL_BEFORE_CLEANUP`: `ready`, `print "body"`,
`process.kill(process.current_pid()?, "TERM")`) ended 0 with only the outer
`defer`; the self-kill SIGTERM was not recorded before the success outcome was
decided (`outcome_decided`), so `errdefer` was skipped and the post-main
checkpoint had nothing to convert to status 3. The process samples for that
attempt were lost to a sampler `readlink` race at 25.9 s (fixed immediately
after); the following fixed-sampler attempts (20270101115527-1/-2 full binary,
and two `signal_storm --test-threads=4` focused runs 20270101115921-storm1/-2)
did not reproduce it. This is the xsh self-kill/outcome-timing residual on
Darling (same family as F4-50's note: a signal attached to the relayed main
thread can miss the short between `process.kill` and the outcome commit, or
the `sigexc`/darlingserver handler path delays it past the decision). It is not
the ignored-disposition startup window (the xsh process installs its SIGTERM
handler at startup, no exec'd child is involved, and compat only guards
inherited ignored signals). Next diagnostic: full-binary repeat with the
fixed sampler until it recurs and check the self-kill target thread/SigPnd.

### Post-fix recurrence

The post-fix `lib_integration_full` run 53135089815 reproduces the same storm
family in 9/20 full-binary attempts (24.04: seed 15 4/10, `scope_outcome` INT
1/10; 26.04: seed 15 2/10, `scope_outcome` INT 1/10,
`signal_storm_handled_signal_leaves_cleanup_and_hook_waits_running` 1/10),
compared with 4/20 seed-15 attempts and 0/20 scope attempts in the baseline
run 53131826942 (F4-50's fixed-runtime run 53107964828 had 1/10 scope on
24.04). The seed-15 outcome shape, elapsed/signaled ranges and the
`outer`-only escalation are identical; the 20-attempt rates are small-sample
load figures and the mechanism is unchanged (the compat change does not touch
xsh's signal handler or `wait_children`). `scope_outcome` now failed with
**INT** before cleanup twice (`elapsed 243–250 ms`, exit 0, markers
`["outer"]`) in addition to the earlier TERM case; both are the same
self-kill-not-recorded-before-outcome race. `os_hook…`/`handled_signal…` are
the same storm hook-cleanup assertions under the same load/timing. This
remains the open residual; `lib_live_handles`, `lib_integration_storm` and
other isolated probes are 10/10 clean on both runners (run 53135092020).

### Other residuals

`runtime::os::os_hook_owned_wait_ignores_primary_signal_but_escalation_kills_it`
failed once in container full-binary attempt 20270101115219-2 (fix build;
0/20 on the hosted baseline, 0/5 on the pre-fix container attempts, absent in
the final-build container attempts). No process samples survived that attempt
(same early sampler `readlink` crash); it is recorded as another
load/signal-timing rotation, not attributed further here.

`runtime::unix::unix_pid1_event_lists_ready_descriptors_beside_wakeups_and_children`
failed once in 10 on 26.04 baseline (attempt 5, `unix.wait_pid1_event(timeout:
0ms, ready_fds: [silent]) is Err(_)` evaluated to false). It is not in the
matrix failure set, passed the other 19 baseline attempts and all container
attempts; recorded as an unrelated load/timing observation.

## 6. Commands and artifacts

Frozen integration build on the macOS 27.3.1 host (source extracted from
`campaign/cases/fixtures/buildxsh/xsh-src.tar.gz` at `/tmp/f4-01/xsh-src` so
the baked `CARGO_MANIFEST_DIR` resolves under the guest shim's
`/tmp/f4-01/xsh-src -> /Volumes/SystemRoot/tmp/f4-01/xsh-src`):

```sh
cd /tmp/f4-01/xsh-src
T=/Users/josh/.rustup/toolchains/nightly-2026-11-09-aarch64-apple-darwin/bin
RUSTC_WRAPPER= RUSTC=$T/rustc $T/cargo test --no-run --locked --profile verification \
  --target aarch64-apple-darwin -p xsh --test integration
# product binaries xsh/xsht/xsh-test-helper were already built in the same
# target/aarch64-apple-darwin/verification directory from the same source
```

Hosted flake probes:

```sh
gh workflow run f4-flake-probe.yml -R laputa-systems/action-macos-27-emulated \
  --ref lane/f4-52-signal-timing -f probes=lib_integration_full -f repeat=10 \
  -f load_sample=true          # baseline run 53131826942 (compat 3c9938e3)
gh workflow run f4-flake-probe.yml -R laputa-systems/action-macos-27-emulated \
  --ref lane/f4-52-signal-timing -f probes=lib_integration_full -f repeat=10
# post-fix full run 53135089815 (compat 5f79ca4d)
gh workflow run f4-flake-probe.yml -R laputa-systems/action-macos-27-emulated \
  --ref lane/f4-52-signal-timing \
  -f probes=lib_live_handles,lib_integration_storm,lib_integration_term,lib_net_job,lib_pipeline_resume \
  -f repeat=10                 # post-fix probes run 53135092020
```

Container `f452` (`docker --context ctrs`, Ubuntu 26.04 arm64, 4 CPUs,
removed after the lane):

```sh
docker --context ctrs run -d --name f452 --platform linux/arm64 ubuntu:26.04 sleep infinity
docker --context ctrs update --cpus 4 f452
# runtime-dev-c6606824 darling-macho.tar.xz (7bb72ec4…) + darling-host-arm64.tar.xz
# (60396cd9…): extract to /, chown 1000, chmod -R a-s; /Volumes/SystemRoot -> /
# loader.py -> /work/loader/loader.py; runtime/compat/{bin/libdarwin27compat.dylib,binary.sha256}
# -> /work/compat/{bin/,}; frozen source tree -> /tmp/f4-01/xsh-src;
# target/aarch64-apple-darwin/verification/{xsh,xsht,xsh-test-helper} +
# integration -> /tmp/f4-01/xsh-src/target/aarch64-apple-darwin/verification/ and
# /work/case/bin/integration; host-compiled guest shim -> /work/case/bin/f401_shim.
docker --context ctrs exec -u ubuntu -e HOME=/work/case/.home -e TMPDIR=/work/case/.tmp \
  -e LANG=C.UTF-8 -w /work/case f452 python3 /work/loader/loader.py \
  --runtime-root /opt/darling --case-dir /work/case --timeout 360 --mode nonroot \
  --env XSH_CODEGEN=llvm --env XSH_DEV_LINKER=system --env SSL_CERT_FILE=/etc/ssl/cert.pem \
  -- ./bin/f401_shim /Volumes/SystemRoot/work/case/bin/integration \
  --skip split:: --skip runtime::coverage:: --skip libc_hygiene:: \
  --skip signal_storm_oracle_rejects_a_descendant_that_escapes_cleanup
```

Full-binary attempts (pre-fix compat `3c9938e3`): 20270101113402-1,
20270101113534-2, 20270101113710-3, 20270101113930-1, 20270101114106-2 (5/5
failed `live_handles`, `sigterm_drains`, `active_networking`). Fix builds:
20270101115030-1 (scope_outcome + active_networking), 20270101115219-2
(`os_hook_owned_wait_ignores_primary_signal_but_escalation_kills_it` +
active_networking), and final build 20270101115527-1, 20270101115719-2 (only
active_networking each; `live_handles`, `sigterm_drains`, storm clean).
Focused `signal_storm --test-threads=4`: 20270101115921-storm1,
20270101120009-storm2, 10/10 passed each. Early/late SIGTERM leaf probes and
sampler live in the lane's disposable container scratch.

Native macOS 27.3.1 oracle check (exec preserves SIG_IGN):

```sh
# run the trap shell in the background, take the subshell pid from the trap,
# find its child (pgrep -P $sub; the exec'd sleep 5), kill -TERM the leaf:
sh -c 'trap "" TERM; (sleep 5; printf leaked > "$1") & echo $! > "$2"; wait' sh ... &
kill -TERM $(pgrep -P $(cat sleeppid) | head -1)   # leaf survives
# NATIVE_LEAF_SURVIVED_TERM
```

Artifacts: baseline artifacts `f4-flake-probe-ubuntu-{24.04,26.04}-arm-53131826942`
(downloaded and parsed; `results.json` plus per-attempt stdout/stderr and
`attempt-N-proc-samples.txt`); post-fix artifacts from runs 53135089815 /
53135092020. Container evidence stayed in the removed container and the
disposable host scratch under `.work/tmp/f452`; all conclusions and commands
are recorded here.

## 7. Disposition

- **Fixed** (compat `runtime/compat/src/execenv.c`, rebuilt dylib sha256
  `5f79ca4d…`): the `live_handles`/`sigterm_drains` `leaked` class is the
  exec→compat-replay ignored-signal startup window. Verified: container
  pre-fix full-binary 5/5 failed those two tests vs 0/2 after the fix;
  hosted baseline `live_handles` 7/20 full-binary attempts → post-fix
  `live_handles` and `sigterm_drains` **0/20**; isolated `lib_live_handles`,
  `lib_integration_storm`, `lib_integration_term`, `lib_net_job`,
  `lib_pipeline_resume` all **10/10 both runners** post-fix. A proper
  upstream fix belongs in Darling exec (preserve SIG_IGN across exec); the
  compat guard is the workaround removable once that lands.
- **Residual (not compat)**: storm seed-15 cleanup-order and
  `scope_outcome`/`os_hook`/`handled_signal` signal-timing flakes — see §5;
  they still make `lib_integration_full` repeat=10 not fully clean post-fix
  (5/10 and 6/10 attempts clean on 24.04/26.04 due only to them) and remain
  the 24.04 matrix flip risk. Proposed upstream xsh `wait_children`
  cancellation check plus Darling's signal-handler RPC latency; no fork
  change dispatched here.
- No fork change, no pin/corpus/workflow edits; no change to
  `qualification/xsh/repro/flake_probe.xsh`.
