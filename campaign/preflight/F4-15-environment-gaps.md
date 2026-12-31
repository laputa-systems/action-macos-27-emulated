# F4-15 — guest environment gaps (lane F4-15, opened 2026-12-29)

Scope: the guest-environment failures that keep the F4 aggregate gate red. Starting evidence is
the default-action matrix run **52506803414** at main `792eb44645b4` (default runtime
`runtime-dev-d2607f7e`), aggregate JSON in the captain worktree `.work/tmp/mxd2607`.

| gap | frozen IDs | kind |
|---|---|---|
| guest `cargo` (Darwin Rust toolchain) | `xsh.suite.rust.integration.v1::integration::libc_hygiene::no_migratable_libc_calls` | suite runner environment (fixable) |
| guest `python3` | `xsh.suite.rust.integration.v1::integration::runtime::signal_storm::signal_storm_oracle_rejects_a_descendant_that_escapes_cleanup` | suite runner environment + Darling dyld (in scope) |
| FIFO `POLLHUP` | `xsh.suite.rust.integration.v1::integration::runtime::unix::unix_pid1_wake_descriptor_preserves_bytes_and_validates_readiness` | fork source fix |
| guest `pgrep` | `xsh.suite.scripts.top.v1::tests/xsh/process-failure-ownership.xsh::test_{early_consumer_exit,partial_input_and_output,repeated_failed_spawns}_leave_no_children_or_descriptors` | suite runner environment (fixable) |
| guest `git` | `xsh.suite.scripts.top.v1::tests/xsh/checker-modules.xsh::test_imported_process_body_facts_reach_compact_lowering` | suite runner environment (fixable) |
| exec-format error | `xsh.suite.scripts.top.v1::tests/xsh/run.xsh::test_run_targets_that_cannot_execute_fail_with_distinct_kinds` | upstream Darling `execve` extension (policy) |
| small main stack | `xsh.suite.scripts.top.v1::tests/xsh/small-eval-stack.xsh::test_a_script_is_prepared_under_a_small_main_stack_limit` | fork fix F4-36 (`c02c1536`, build 53029180679); awaiting both-runner matrix |
| per-user process population | `usr.suite.hook_release.v1::mail::session::platform::tests::matches_ps_for_every_readable_process` | image/session policy |
| host provisioning | `usr.suite.sync_fresh_home.v1` (5 failed tasks) | owner/policy (F4-08) |

Frozen manifests, oracles, the evaluator argv and the XSH test sources are unchanged; nothing in
this lane installs anything into the product runtime. Branch: `feat/f4-15-env-gaps`.

## 1. FIFO poll semantics (fork fix 0010)

Darwin's `poll()` reports a named FIFO's readiness from its shared buffer, identically on
either end: `POLLIN` while data is buffered, `POLLOUT` while the buffer has room, and never
`POLLHUP` or `POLLERR`; anonymous pipes keep `POLLHUP`. Verified on the macOS 27.3 host with
`poll()`/`select()` probes — `qualification/repro/fifo_poll.c` (21 checks, all pass on macOS):
empty both ends open `IN=0x0 OUT=0x4 BOTH=0x4`; one byte buffered `IN=0x1 OUT=0x4 BOTH=0x5`;
buffer full `IN=0x1 OUT=0x0 BOTH=0x1` (on both ends; no `POLLERR`/`POLLHUP`); reader after
writer closed (empty) `IN=0x0 OUT=0x4 BOTH=0x4`; writer after readers closed (empty)
`IN=0x0 OUT=0x4 BOTH=0x4`, (full) `IN=0x1 OUT=0x0 BOTH=0x1`; `O_RDWR` empty `BOTH=0x4`, full
`BOTH=0x1`; pipe reader after writer closed `0x11`. Linux reports `POLLHUP` on the reader,
`POLLERR` on a writer without readers, `POLLOUT` only on the write end while it has room and
`POLLIN` only on the read end, and Darling passed those through, so
`unix.wait_pid1_event(wake_fd: reader)` failed with `wake descriptor is closed or has a
terminal condition`.

- **Final fix (v2/v3, the same `poll.c` change)**: `laputa-systems/darling-xnu` branch
  `fix/fifo-poll-hangup-v2` `977c034bec9b6db2a1496165a7315d0ac1efaf57` (on `4be89a63`, the
  F4-16 internal-fd pin), pinned in `laputa-systems/darling` `fix/fifo-poll-hangup-v2`
  `a61117845bf501dd9bd9ad5b3b98e5621def7049` (parent `5714532e`); and the **promotion
  candidate** `fix/fifo-poll-hangup-v3` `8cbf1be3b039807a0deb3b9eda2984d8d3c056a0` (same
  `poll.c` on `2d072333633ff0621a63e0ce43f4dc88f07fcbd0`, the healthy combined-v3 base without
  F4-16's fd isolation), pinned in `laputa-systems/darling` `fix/fifo-poll-hangup-v3`
  `1d11e30663db9759d31e03bb5a6778a13a9ba4df` (parent `6bbcd64440069c75fcbb48fb8492733755bd6fe1`;
  dyld `426d5164` and darlingserver `f407c5b4` unchanged). `poll.c` clears `POLLERR`/`POLLHUP`
  for named FIFOs, keeps the kernel's bits for the descriptor's own direction (write end
  `POLLOUT` only while Linux reports room — a full write end is NOT writable), adds a read
  end's `POLLOUT` while the shared buffer has room (`FIONREAD` < `F_GETPIPE_SZ`), adds a write
  end's `POLLIN`/`POLLRDNORM` while data is buffered (`FIONREAD` > 0), and recomputes the ready
  count. Ledger entry 0010 in `runtime/process/darling-patch/README.md`.
- **Candidate build and dyld-relink attribution (v3 base)**: build `52601113614` (fork
  `1d11e306` as an incremental overlay on the matched baseline artifact of `52556349166` with
  `build_targets=".../libsystem_kernel/all src/external/dyld/all"`) relinked `usr/lib/dyld` and
  `usr/lib/system/libdyld.dylib`; on it the combined case loop hung in `integration` after
  `oxish-client` (run 52608034551: oxish-client 123/1 written, no integration result before
  cancel), while each case run alone passed (`oxish-client` 123/1/5 in 117 s, run 52615662058;
  `integration` **pass_native 342/0/2** in 132 s, run 52615665882) — the same
  dyld-relink/bootstrap timing race F4-16 recorded (`F4-16-descriptor-isolation.md`), not the
  poll change. Discriminator build **52615621831** (same fork `1d11e306`, baseline
  `52556349166`/`6bbcd644` with `build_targets="src/external/xnu/darling/src/libsystem_kernel/all"`:
  overlay = `libsystem_kernel.dylib` + `xtrace-mig` libs only, dyld untouched) is the promotion
  candidate and verified clean on 26.04 (`f4-fork-runtime` run **52617466575**): `oxish-client`
  123 passed / 1 failed / 5 skipped (the 3 hostile output-file tests pass; the failure is the
  known F4-14 `descriptors::connections_that_fail_or_close_release_their_descriptors` flake),
  `integration` 341 passed / 1 failed / 2 skipped (all three F4-15 env IDs pass; the failure is
  the F4-14 `signal_storm_handled_signal_leaves_cleanup_and_hook_waits_running` timing flake),
  `xsht` pass_native 641/0/3, `usr.suite.hook_notices.v1` pass_usr; `f4-repro` run
  **52617470158** (both runners) `fifo_poll` PASS 21/21, loader rc 0.
- **First version (superseded)**: `fix/fifo-poll-hangup`
  `7cfcd718b02ed6b3687ae4f547c5071d078adca4` (pinned at fork `160e90384c`, later
  `ccab82973e`/`9ca854f33c`; builds 52518482390, 52532457213, 52543847579, 52556349166)
  cleared `POLLHUP`/`POLLERR` correctly but also forced `POLLOUT` on any named FIFO whenever
  `POLLOUT` was requested. That made a full FIFO write end look writable and regressed
  `xsh.suite.crate.oxish-client.v1::hostile::{an_output_file_that_stops_draining_does_not_defeat_the_command_deadline,data_past_the_two_mib_window_is_refused_and_a_held_window_is_not_returned,server_requests_are_answered_while_an_output_file_is_not_draining}`
  (3 failures on both arches in matrices 52545416787 and 52562302086; `pass_suite` on the
  default runtime `d2607f7e`, matrix 52506803414) with `WouldBlock`/`Broken pipe` from the
  client writing into a full FIFO. The reproducer was extended with the full-buffer cases
  (writer full `POLLOUT`=0, read end full `POLLOUT`=0, write end full with readers closed) to
  cover it.
- **Earlier evidence (v1)**: default runtime `d2607f7e` run **52517985600** (both runners):
  `FAILED fifo poll check: failures=3`, loader rc 1; fork runtime `160e90384c` run
  **52520521936** (both runners): `PASS fifo poll check: failures=0`, loader rc 0.
  `f4-fork-runtime` run **52520525784** (26.04): `unix_pid1_wake_descriptor…` passes;
  run **52534184849** (fork `ccab82973e`): integration 341/1/2; run **52535487259** (fork
  `d91fda7dfd` + dyld `426d5164`): `signal_storm_oracle_rejects_a_descendant_that_escapes_cleanup`
  passes (341/1/2, the failure the signal_storm timing flake).

## 2. Guest tool staging in the XSH suite runner

`run_suite.py --stage-guest-tools` (called by `candidate_run.sh`) stages pinned tools in the case-visible host
tree `/tmp/f4-01/tools` (guest `/Volumes/SystemRoot/tmp/f4-01/tools`); `run_suite.py` adds
`/Volumes/SystemRoot/tmp/f4-01/tools/bin` in front of the guest's default PATH
(`/usr/bin:/bin:/usr/sbin:/sbin:/usr/local/bin`) only for `xsh.suite.rust.integration.v1` and
`xsh.suite.scripts.top.v1`. Nothing is installed into the runtime; every other case keeps the
plain guest environment.

| tool | pinned source | used by |
|---|---|---|
| `cargo`/`rustc` | `qualification/usr/fetch-darwin-cargo.sh` (Rust `1.100.1-aarch64-apple-darwin`) with the runner's `CARGO_HOME`/`RUSTUP_HOME` exposed under `/Volumes/SystemRoot` and `CARGO_NET_OFFLINE=true`; the registry is warmed with `cargo metadata --locked` before the guest run | `integration::libc_hygiene::no_migratable_libc_calls` (spawns `cargo metadata --format-version=1`) |
| `python3` | `laputa-systems/python-build` release `release-eba18a204a0a33a6470be0469390eb7ff3583eeb`, asset `cpython-3.15.1-aarch64-apple-darwin.tar.xz` sha256 `1afacadb…` (the same pinned asset as usr's `tools/sync/tools.lock.json`) | `integration::runtime::signal_storm::…escapes_cleanup` (`python3 -c 'import os,sys; os.setsid(); …'`) |
| `git` | `laputa-systems/git-build` release `release-ce37e7876c0f365862c09b57805363e41acd6560`, asset `git-2.56.0-aarch64-apple-darwin.tar.xz` sha256 `05f072a8…` (usr's pinned asset) | `checker-modules.xsh::test_imported_process_body_facts_reach_compact_lowering` (`git --version`) |
| `pgrep` | a `/bin/sh` wrapper over the guest's `ps -axo pid=,ppid=` and `awk` (the image ships no `pgrep`; it excludes its own shell from the listing) | `process-failure-ownership.xsh` (`pgrep -P <pid>`) |

Evidence:

- `git-2.56.0` works in the guest: `git --version` rc 0 (smoke run **52530544783**; filtered
  `scripts.top` run **52519777075** shows `checker-modules…compact_lowering ... ok`).
- `pgrep` wrapper: filtered run **52519777075** exposed the wrapper's own shell as a child of the
  script; the exclusion in the wrapper fixes it; smoke run **52530544783** lists only
  the `sleep` child.
- `cargo --version` rc 0 in the guest (smoke **52530544783**). The first guest
  `cargo metadata` failed offline on `adler2 v2.0.1` because the cross build had only fetched
  the crates the cross target needs; the `cargo metadata --locked` warm-up in
  the warm-up fetches the whole lockfile. `cargo metadata` with the warm cache and
  `CARGO_NET_OFFLINE=true` resolves on the macOS host with both cargoes (1.100.1 Linux and
  Darwin; 279 crates extracted).
- fork runtime integration at run **52520525784** (before the warm-up and smoke fixes) showed
  the offline `adler2` error; the next run on the branch with the warm-up is recorded below.

Folded implementation: fleet policy rejects new script files under `qualification/`
(sh or Python), so the staging and the diagnostic are modes of the existing `run_suite.py`
(`--stage-guest-tools`, `--guest-tools-smoke`), called by `candidate_run.sh`. Smoke run
**52539777865** at branch `ac6d642` (default runtime `d2607f7e`, 26.04) confirms the folded
path: `staged guest tools in /tmp/f4-01/tools: cargo git pgrep python3 rustc`, `git_rc=0`,
`cargo_version_rc=0`, `pgrep_child=... listed=[child awk]`, `ulimit_xsh_script_rc=0`,
`ulimit_nested_rc=139` (see 4.4), and `python_version_rc=139` on the default runtime (the dyld
fix is only in the fork pin, §3).

## 3. Guest `python3` — CPython 3.15.1 segfaults in the guest

Smoke diagnostics through `runtime/loader/loader.py` (run **52527030755** at `4e834cb`, run
**52530544783** at `f7c0987`, default runtime `d2607f7e`, 26.04):

- `python3.15 --version` → `Segmentation fault: 11 (core dumped)`, rc 139.
- `python3.15 -c 'print(1+1)'` → rc 139 (so not an argument-parsing issue).
- Without the compat dylib (`env -u DYLD_INSERT_LIBRARIES -u DYLD_FORCE_FLAT_NAMESPACE`) → rc 139
  (not a compat interposer issue).
- The binary is a chained-fixups Mach-O (`LC_DYLD_CHAINED_FIXUPS`, 1 import,
  `DYLD_CHAINED_IMPORT`) linking `@rpath/libpython3.15.dylib` with `LC_RPATH
  @loader_path/../lib`; `libpython3.15.dylib` (the large image that contains the interpreter)
  uses `LC_DYLD_INFO_ONLY` (bind opcodes, weak imports) and loads (no "Library not loaded"
  error).
- Zig-built minimal `@loader_path`/`@executable_path` rpath fixtures run as `./bin/<probe>`
  report `Library not loaded: /tmp/f4-01/smoke/lib/libprobe.dylib` — the loader expands
  `@loader_path` to the host path without the `/Volumes/SystemRoot` prefix, so the guest cannot
  open it; the pinned CPython, started by absolute `/Volumes/SystemRoot/...` path, resolves its
  rpath and loads libpython.

Upstream `darlinghq/darling-dyld` has commits after the fork's previous pin `839d13cd` that
touch exactly this area: `13fbd93` + `2672844` (PR #145 weakBind: unsorted tables and an image's
own definitions; bind nothing for an unstarted iterator) and `2fb6e46` (PR #146 rewrite
`TPIDRRO_EL0` reads in arm64 images loaded from disk). The fork pinned `839d13cd`; branch
`fix/dyld-pin-20261229` (`d91fda7dfd735267fe0cdb280d61b830e70325d2`, based on `ccab82973e`)
pins `src/external/dyld` to `426d51644844fee6bdb429be5992e897e9e32b0f` (upstream HEAD).

Result: on fork `d91fda7dfd` (with `darling-dyld 426d5164`) the guest CPython 3.15.1 runs: the
frozen `signal_storm_oracle_rejects_a_descendant_that_escapes_cleanup` passes (integration suite
run **52535487259**; the test's `python3` descendant detached and wrote its marker). The fork's
`fix/dyld-pin-20261229` branch (`d91fda7dfd`, based on `ccab82973e`) pins `src/external/dyld`
to `426d51644844fee6bdb429be5992e897e9e32b0f` (upstream HEAD); the incremental build (target
`src/external/dyld/all`, run **52534045067**) replaces only `libexec/darling/usr/lib/dyld` and
`libexec/darling/usr/lib/system/libdyld.dylib`.

### Integration suite on the fixed runtimes (26.04)

- Fork `160e90384c` (before the cargo warm-up), `f4-fork-runtime` run **52520525784**: 339 passed
  / 3 failed — `unix_pid1_wake_descriptor…` passes (FIFO fix); `libc_hygiene` fails offline on
  `adler2 v2.0.1`; both `signal_storm` IDs fail (`python3` segfault).
- Fork `ccab82973e` (FIFO fix + F4-14 RLIMIT_DATA pin, warm cargo cache), `f4-fork-runtime` run
  **52534184849** at branch `c7b8154`: **341 passed / 1 failed / 2 skipped** —
  `libc_hygiene::no_migratable_libc_calls` passes (`cargo metadata` in the guest with the warmed
  registry), `unix_pid1_wake_descriptor_preserves_bytes_and_validates_readiness` passes (FIFO),
  `signal_storm_leaves_no_orphans_and_runs_cleanup_once_in_order` passes; the only remaining
  failure is `signal_storm_oracle_rejects_a_descendant_that_escapes_cleanup` (guest python3).

- Dyld-pinned fork `d91fda7dfd` (`ccab82973e` + `darling-dyld` `426d5164`), `f4-fork-runtime`
  run **52535487259** (26.04, branch `c7b8154`, build run **52534045067**, artifact
  `darling-runtime-arm64-d91fda7dfd735267fe0cdb280d61b830e70325d2`): **341 passed / 1 failed /
  2 skipped**. `signal_storm_oracle_rejects_a_descendant_that_escapes_cleanup` **passes** (the
  guest `python3 -c 'import os,sys; os.setsid(); ...'` detached a `sleep` descendant: the dyld
  pin fixes the CPython segfault); `libc_hygiene` and `unix_pid1_wake_descriptor...` pass; the
  single failure is `signal_storm_leaves_no_orphans_and_runs_cleanup_once_in_order`
  (`cleanup order ["outer"] is not a prefix of ["outer-err", "outer"]`, seed 15, `stderr:
  signal TERM escalated cleanup after TERM`) - the timing-sensitive signal_storm flake class
  recorded in F4-14 (`F4-14-flaky-class.md`); it passed in the predecessor run 52534184849.

## 4. Policy and owner decisions (not hackable in the runner/compat)

Per the captain's steering (13:50Z), each of these is recorded as an owner/policy decision with
its evidence; no hack-around was applied.

### 4.1 `scripts.top` — `run.xsh::test_run_targets_that_cannot_execute_fail_with_distinct_kinds`

The test writes an executable text file `garbage` (`not a native executable\n`, mode 0755) and
expects `run <path>` to fail with the `exec-format` kind (Darwin `ENOEXEC`, status 3). On macOS
27.3 host (C probe, `qualification` `exectest`): `execv` returns `ENOEXEC` ("Exec format error").
Darling's `execve` emulation has an **upstream, deliberate Darwin extension**
(`darling/src/libsystem_kernel/emulation/src/xnu_syscall/bsd/impl/process/execve.c`, the
`istext(shebang[0..3])` heuristic: a file that is not Mach-O, not `#!` and whose first bytes are
printable ASCII is run through `/bin/sh` instead). Filtered run **52519777075** (branch
`9a68cb8`): the test fails with `stderr does not contain "exec-format"`; `garbage` ran as a
shell script (`line 1: not: command not found`, exit 127, status 3). The same extension is in
upstream `darlinghq/darling-xnu` master and is asserted by the fork's own host regression test
`darling/tests/execve-script-interpreter-host.c` (`started("echo text without the two
characters\n", …, "/bin/sh")`). **Decision needed (owner/upstream):** either keep the extension
(the frozen ID is then a known oracle divergence for `scripts.top`: the candidate cannot match
the macOS `exec-format` kind for a text file) or drop the text-file heuristic in the fork (it
would break the fork's own regression test and any Darling script that relies on it). Not an
environment gap; left as recorded.

### 4.2 `usr.suite.hook_release.v1` — `matches_ps_for_every_readable_process` (4 < 6)

Run **52516920043** (branch `e77e46c`, both runners): 58/59, the failing test panics `only 4
processes were comparable` (`src/mail/session.rs:178`). The test lists processes with `ps -axo
pid=,ppid=,lstart=,comm=`, calls `proc_pidinfo(PROC_PIDTBSDINFO)` on each and counts those
whose full record is readable and whose parent/lstart/comm match. On Darwin an unprivileged
caller gets `EPERM` for another user's full record (verified on the macOS 27.3 host with
`proc_pidinfo`: uid-0 processes return got=0 errno=1), so only the caller's own (uid 1001)
processes count. The guest process list (`guest_ps` in the run JSON) has per-user launchd
`/sbin/launchd` (uid 1001, started by the fork runtime), per-session `shellspawn`, `/bin/sh`
and the test binary itself = **4 steady uid-1001 processes**; `ps` is transient (not in both
listings) and the remaining ~17 processes (`launchd` PID 1, `launchctl`, `securityd`,
`eventmonitor`, `usernoted`, `launchservicesd`, `iokitd`, `configd`, `mediaremoted`,
`locationd`, `opendirectoryd`, `memberd`, `diskarbitrationd`, `settingsd`, `syslogd`,
`notifyd`, `aslmanager`) run as uid 0. The runtime image's four LaunchAgents (`com.apple.secd`,
`com.apple.trustd.agent`, `com.apple.systemuiserver.screencapture`, `com.openssh.ssh-agent`;
binaries shipped: `/usr/libexec/secd`, `/usr/libexec/trustd`, `/usr/libexec/screenshotserviced`,
`/usr/bin/ssh-agent`) are demand-only (MachServices / Sockets keys; no `RunAtLoad`) and do not
start at session init; a normal macOS login runs dozens of user agents. A compat change that
returned other users' full records would contradict Darwin and regress
`xsh.suite.crate.xshi.v1::…ancestry_passes_through_a_process_of_another_user` (360/360).
**Decision needed (image/session policy):** either ship a user-session startup population in
the runtime (start the user LaunchAgents as the session user at container boot, e.g. the
per-user launchd running the demand agents at login the way a macOS login does) or record the
frozen `hook_release` ID as an environment difference of the non-GUI Darling session.

### 4.3 `usr.suite.sync_fresh_home.v1` (host provisioning, gate HP)

Run **52516924153** (both runners, default runtime): `✗ 5 failed · 49 applied · 2 tolerated · 1
up to date` against the oracle's `✓ 54 applied · 1 tolerated · 2 up to date`. Failing tasks:
`host:mac-packages` (Homebrew install: no CLT git usable by Homebrew; image has no Homebrew),
`tool:claude` (Bun `dlopen`/dlopen dependency order, F4-08 §loader), `tool:ctrs` (new vs F4-08:
`ctrs-guest-aarch64.tar.xz does not hold Image, initramfs.cpio, data.img`, stderr `data.img:
Write failed: No space left on device` — the ~10 GiB `data.img` cannot be written in the
guest's tmp/pipefs, an image/disk-space policy or sync-tool environment gap), `tool:ghostty-custom`
(darling-dmg UDIF/APFS attach), `tool:mactop` (`launchctl bootstrap gui/<uid>` missing in
Darling's 2011 launchctl); tolerated: `kache` (failed prerequisites `host:mac-packages`) and
`tool:python3` (CPython smoke segfault, §3). This remains the F4-08 host-provisioning lane's
owner/policy list (`F4-08-usr-sync-gaps.md`); not fixable in the F4-15 suite runner.

### 4.4 `scripts.top` — `small-eval-stack.xsh::test_a_script_is_prepared_under_a_small_main_stack_limit`

Filtered run **52519777075**: fails `assertion failed: out.status.ok` with empty stderr: the
test runs `/bin/sh -c 'ulimit -S -s 256 || exit 99; exec "$@"' small-stack <xsh> <script>` with
a 40-deep `1 + (...)`) nested script and a cold `XDG_CACHE_HOME`.
Smoke run **52534180011** (default runtime, branch `c7b8154`) shows `ulimit -S -s 256` works in
the guest and `xsh --version` and a trivial script run under it (rc 0). Smoke run **52537881431**
(branch `46c9f09`) runs the frozen script shape (40 nested parens, cold `XDG_CACHE_HOME`) under
`ulimit -S -s 256`: **`Segmentation fault: 11 (core dumped)`, rc 139** — the guest stack overflow
is the failure (`out.status.ok` false with empty stderr because the shell reports the signal on
stderr but the xsh run captures it). On the macOS oracle the same script prepares inside the
256 KiB inherited limit.

[Run 52907304182](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/52907304182)
at `7ddd312` isolated this on Ubuntu 26.04 ARM with `af248d07`.
The verification XSH SHA-256 was
`571fee998ba59586baea43932c87ea2b78fe205683ec6a84ce79b5abd203ff0b`.
Its Mach-O header at 0x800 contains a 24-byte `LC_MAIN` with stack size
0x1000000. The same nested script still exited 139. The header dump is
preserved in the run log. To replay the behavioral control, use

```sh
gh workflow run f4-xsh-debug.yml --ref main \
  -f cases=xsh.suite.scripts.top.v1 -f extra_args=diag:stack
```

Both versions of `stack_probe.c` touched 128 offsets in a 512 KiB frame
under the normal 16 MiB soft limit. With the inherited soft limit set to
262144, both exited 139, including the copy linked with
`-Wl,-stack_size,0x1000000`. This reproduces the fault without XSH.

Darling's `src/startup/mldr/loader.c` calls `setup_space` before reading
the requested stack size. The later assignment to `lr->stack_size` does
not resize the mapping. In public XNU,
[mach_loader.c](https://github.com/apple-oss-distributions/xnu/blob/f6217f891ac0bb64f3d375211650a4c1ff8ca1ea/bsd/kern/mach_loader.c#L2621-L2635)
records the explicit size and
[kern_exec.c](https://github.com/apple-oss-distributions/xnu/blob/f6217f891ac0bb64f3d375211650a4c1ff8ca1ea/bsd/kern/kern_exec.c#L6733-L6744)
uses the inherited limit for the default stack. When diagnosing a loader
fix, check that the default limit and guard page remain effective and
the explicit probe touches all 128 offsets. The qualification case remains
the frozen nested script on both runners.

**Fixed in F4-36** (`F4-36-mldr-stack-size.md`): `laputa-systems/darling` branch
`fix/f4-36-mldr-stack-size` `c02c15360cc61908db8b8146690294d6aa12135b` (parent `af248d07`) reads
the `LC_MAIN` stack size from the image before `setup_space()`, maps the explicit size (rounded
up to the host page) with one `PROT_NONE` guard page below it, and keeps the inherited
`RLIMIT_STACK` default mapping when no explicit size is present. Incremental artifact build run
**53029180679** (`darling-runtime-arm64-c02c15360cc61908db8b8146690294d6aa12135b`, baseline
`af248d07`/`52849102149`, target `src/startup/mldr/all`) verified in container `f436`: the
explicit-stack probe touches all 128 offsets and exits 0 under a 256 KiB soft limit (was 139),
the default probe still exits 139 under 256 KiB and 128 offsets / rc 0 under 16 MiB, the nested
script prints 42 rc 0 under 256 KiB, and the focused `xsht`
`tests/xsh/small-eval-stack.xsh::test_a_script_is_prepared_under_a_small_main_stack_limit`
passes (`ok 109ms`; baseline `FAILED`). Both-runner gate pending.


## 5. Both-runner acceptance matrices (main `20f77ded`, PR #48)

### Matrix run 52545416787 (`f4-qualify`, dispatched 14:50Z)

Main `20f77ded518e7494a35f3428aa5b8686ab2139ce`; fork inputs `fork_runtime_run_id=52543847579`,
`fork_runtime_sha=9ca854f33c100d7e3a96add8ef47fca5c10663a5` (combined-v2 = F4-17's reworked
RLIMIT_DATA on xnu 039e0176 + mldr, the FIFO poll fix 7cfcd718 and `darling-dyld 426d5164`).
The v2 artifact carries F4-17's later-fixed `/proc/self/maps` hex-parse bug, so its 24.04
`xsh.suite.crate.xsh.v1` hung to the 3600 s loader timeout (2463 passed / 1280 missing, exit
124); 26.04 `xsh.v1` 3736/2, `xsh-fuzz` 36/1 pass_suite on both arches.

F4-15 exact-ID results (from the shard artifacts):

- `xsh.suite.rust.integration.v1` (24.04): **341 passed / 1 failed / 2 skipped** — the single
  failure is the F4-14 timing flake `signal_storm_leaves_no_orphans_and_runs_cleanup_once_in_order`;
  **all three F4-15 env IDs pass**: `libc_hygiene::no_migratable_libc_calls`,
  `signal_storm_oracle_rejects_a_descendant_that_escapes_cleanup`,
  `unix_pid1_wake_descriptor_preserves_bytes_and_validates_readiness`. (26.04 was still running
  when this section was written.)
- `xsh.suite.scripts.top.v1` (24.04): **5222 passed / 3 failed / 53 skipped**, `not_executed 0`,
  `cancelled 0`. Failures: `process-failure-ownership.xsh::test_partial_input_and_output_leave_no_children_or_descriptors`
  (the assertion is generated-script line 37 `assert descriptor_count() == before`, not the
  `live_children()` pgrep check — the F4-14 internal-descriptor class, `F4-14-flaky-class.md`
  §2.3/§2.4, lane F4-16; the other two pgrep IDs pass), `run.xsh` exec-format (policy §4.1) and
  `small-eval-stack` (open §4.4). Net: the git ID and 2 of the 3 pgrep IDs cleared.
- `xsh.suite.scripts.top.v1` (26.04): aborted early — 1025 passed / 4237 not_executed / 3
  cancelled / 1 timed_out, stderr `xsht: native test thread remains running after 6s of
  cancellation`, triggered by `tests/xsh/block-local-bindings.xsh::test_block_locals_load_like_top_level_and_proc_locals`
  TIMEOUT 2m — the XSH-740 class (upstream xsh sigwait race fixed in XSH branch
  `fix/stdin-pump-starvation`, not in the pinned corpus `cbfcff17`); load rotation, not an env
  gap.
- `usr.suite.hook_release.v1`, `usr.suite.sync_fresh_home.v1`: unchanged (policy list §4.2/§4.3).

Build note: the captain's combined builds first failed in `tools/runtime/incremental_targets.py`
(the diff touched `src/external/dyld` — mapped later by PR #49 — and `tests/mldr/socket_bitmap.c`,
unmapped); the explicit `build_targets="src/external/xnu/darling/src/libsystem_kernel/all
src/startup/mldr/all src/external/dyld/all"` bypass succeeded (runs 52543847579, 52556349166).

### Matrix run 52562302086 (v3, dispatched 16:20Z)

Main `20f77ded518e7494a35f3428aa5b8686ab2139ce`; fork inputs `fork_runtime_run_id=52556349166`,
`fork_runtime_sha=6bbcd64440069c75fcbb48fb8492733755bd6fe1` (combined-v3 = xnu `2d072333` with the
`/proc/self/maps` hex fix + FIFO poll fix + `darling-dyld 426d5164`; build run 52556349166
succeeded). Its exact-ID counts are appended here when the matrix settles.

## v3 acceptance matrix 52562302086 and the FIFO poll regression (2026-12-29 ~17:00–18:15Z)

`f4-qualify` run **52562302086** on main `20f77de`, fork_runtime `52556349166` / `6bbcd64439`
(combined: d2607f7e + F4-15 FIFO poll 7cfcd718 + F4-17 RLIMIT 2d072333 + dyld pin 426d5164),
both runners. Aggregate gates: fail (as expected — remaining gaps); baseline sweeps: success
both. 26.04 = 23 pass_suite / 10 incorrect; 24.04 = 24 pass_suite / 9 incorrect.

**Regression found: `xsh.suite.crate.oxish-client.v1` 121 passed / 3 failed on BOTH runners**
(was 124/0 on 26.04 and 123/1 on 24.04 in the default matrix 52506803414):
`hostile::an_output_file_that_stops_draining_does_not_defeat_the_command_deadline`,
`hostile::data_past_the_two_mib_window_is_refused_and_a_held_window_is_not_returned`,
`hostile::server_requests_are_answered_while_an_output_file_is_not_draining` — panics
`Io(Os { code: 35, kind: WouldBlock })`, `exec: Submitted { detail: "Broken pipe (os error 32)" }`,
`the client did not return within 10s`. Root cause: `poll_fifo_fixup()` in the F4-15 FIFO poll
fix (`darling-xnu 7cfcd718`) forced `POLLOUT` on every named FIFO whenever `POLLOUT` was
requested, including a buffer-full write end, so the client's back-pressure logic believed a
full FIFO was writable. Native macOS 27.3 oracle (updated `qualification/repro/fifo_poll.c`, 21
checks) shows Darwin's FIFO poll is purely the shared buffer state on either end: `POLLIN` iff
data is buffered, `POLLOUT` iff the buffer has room, never `POLLHUP`/`POLLERR` (a buffer-full write
end whose readers closed is `OUT=0`); anonymous pipes keep Linux bits.
Narrowed fix `darling-xnu 977c034b` (on `4be89a63a292`, F4-16 fd isolation untouched): clear
`POLLHUP`/`POLLERR` on named FIFOs, keep the kernel's own-direction bits exactly (a full write
end is not `POLLOUT`), add the other direction only per the oracle (read end `POLLOUT` while
`FIONREAD < F_GETPIPE_SZ`, write end `POLLIN` while `FIONREAD > 0`), recompute the ready count.
Pinned in `darling a61117845bf5` (build 52579037499); plus F4-16's poll negative-slot fix
(`fd >= DARLING_INTERNAL_FD_BASE` signed comparison so `fd=-1` ignored slots stay untouched;
xnu `955646e0`) in `darling a0ed861620b0` (build 52580872159) — the fork master candidate.

Other v3 results vs the default matrix 52506803414 (same fork-fix set via incremental artifact):
`xsh.suite.crate.xsht.v1` 641/0/3 both; `scripts.top` aborted early both runners (26.04 2515
passed / 2723 not_executed; 24.04 3002 / 2230) with `xsht: native test thread remains running
after 6s of cancellation` — the upstream XSH-740 `sigwait` race in the pinned corpus
(`cbfcff17`), not an env gap; `scripts.stdlib` 24.04 complete 1363/20, 26.04 aborted 1092/278;
`xsh.suite.crate.xsh.v1` 24.04 3734/4 (no longer hangs — F4-17 hex fix), 26.04 3736/2;
`xsh-fuzz` pass_suite both; `xshi_parity` 372/5 (26.04) / 371/6 (24.04); `integration` 26.04
341/1 (`signal_storm_handled_signal_leaves_cleanup_and_hook_waits_running` timing flake), 24.04
341/1 (`signal_storm_leaves_no_orphans…` flake). Env IDs in `integration` all pass.
XSH-740 probe on the upstream fix branch `fix/stdin-pump-starvation` (run 52571346080,
`xsh_src_ref`, both runners, `top_scalar_load`/`top_rotating_load` ×3): the fix reduces the
failure rate (baseline 50–100 % of attempts → 1/12 lanes per probe per runner) but does not
eliminate a residual timeout on `scalar-routes-live-contexts` (and once a 10-min
`binding-publication-matrix` timeout); reported to the XSH captain with artifacts.
