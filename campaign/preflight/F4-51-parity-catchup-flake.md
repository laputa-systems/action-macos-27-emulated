# F4-51 — `xshi_parity` catchup/editor rotation (lane F4-51)

Status: the rotating 24.04 `xsh.suite.rust.xshi_parity.v1` failure is an upstream `xsh`
interactive-shell signal-handler race, not a Darling or compat defect. The rotated ID is
`catchup::sigterm_and_sighup_end_a_blocked_foreground_child_and_exit_promptly` (and its
sibling `catchup::sigterm_and_sighup_end_a_foreground_child_that_ignores_hangup`) in the
frozen pin `laputa-systems/xsh@df05e890`; the earlier `editor::repeated_stop_resume_preserves_command_boundaries`
flake is the separate 30 s PTY step-timeout load class. No compat, fork, workflow, pin,
corpus, manifest, oracle, fixture or frozen test changed. A `lib_parity_catchup_sigterm`
probe is added to `qualification/xsh/repro/flake_probe.xsh` (coordinator note: the file is
shared with other lanes).

## 1. Failure evidence (matrix 53090032560, 24.04, runtime-dev-aa590ee8)

`f4-qualify` run 53090032560 at main `cfffa52` ran the full `xshi_parity` libtest binary
with `--test-threads=4`; 24.04 reported 376 passed / 1 failed (26.04 passed 377/0 in the
same run; the next matrix 53096012659 passed 377/0 on both). The 24.04 `rust-compat` shard
artifact (`f4-shard-ubuntu-24.04-arm-rust-compat-53090032560-1`) recorded
`failed_ids = ["xshi_parity::catchup::sigterm_and_sighup_end_a_blocked_foreground_child_and_exit_promptly"]`
and this failure block:

```
---- catchup::sigterm_and_sighup_end_a_blocked_foreground_child_and_exit_promptly stdout ----

thread 'catchup::sigterm_and_sighup_end_a_blocked_foreground_child_and_exit_promptly' (25155) panicked at crates/xshi/tests/parity.rs:1255:14:
exit restores represented terminal modes: SnapshotMismatch { path: "terminal-baseline", diff: "expected lifecycle modes TerminalModes { alternate_screen: false, application_cursor: false, application_keypad: false, bracketed_paste: false, cursor_visible: true, mouse: Disabled }, actual TerminalModes { alternate_screen: false, application_cursor: false, application_keypad: false, bracketed_paste: true, cursor_visible: true, mouse: Disabled }", artifact_dir: Some("target/ptytest-failures/parity-xshi-24669-7") }
```

The failure is not a timeout: the shell exited, `wait_for_exit` returned, and
`Live::expect_exit_restored` (`crates/xshi/tests/parity.rs:1247-1259`) called
`ptytest::PtyTest::assert_terminal_restored(&self.baseline)`. The only difference is
`bracketed_paste: true` where the pristine start-of-test baseline (`PtyTest::terminal_baseline`,
captured before the shell writes anything) has `false`. The earlier 24.04 failure of the
sibling scenario `catchup::sigterm_and_sighup_end_a_foreground_child_that_ignores_hangup`
(run 52859368427 artifact `f4-shard-ubuntu-24.04-arm-rust-compat-52859368427-1`,
371 passed / 6 failed) is the same scenario shape, which calls the same two
`end_child(...)`/`expect_exit_restored` steps; the recorded failure text beyond the tail was
not retained in that older shard.

The scenario (`crates/xshi/tests/parity/catchup.rs:879-905`) is:

1. `line_until(ANNOUNCED_SLEEP, ":READY")` forks `/bin/sh -c 'printf "CHILD:%s:%s:%s\n" $$ $PPID READY; exec /bin/sleep 60'`.
2. `signal(SIGTERM)` (or `SIGHUP` on the peer shell) sends the signal to the shell's process
   group through `ptytest::PtyTest::signal` (`kill(-pgid, sig)`); the foreground child is in
   its own process group, so only the shell receives it.
3. `expect_exit_restored("exit_status")` waits for the shell to exit and asserts the
   terminal modes match the baseline.
4. `gone_else_killed(child)` expects the foreground child to be gone within 3 s.

The golden transcript (`tests/fixtures/interactive-parity/macos/sigterm_and_sighup_end_a_blocked_foreground_child_and_exit_promptly.txt`)
has only effects: `exit_status Code(143)`, `exited_within_1500ms true`, `child_gone true`,
`sighup/exit_status Code(129)`, `sighup/exited_within_1500ms true`, `sighup/child_gone true`.
Bracketed paste is enabled by `xshi` itself at each prompt (`\x1b[?2004h`) and disabled when
the line editor releases raw mode or when the termination handler restores the terminal.

## 2. Root cause: upstream `xshi` handler/evaluator race

The interactive shell runs its whole REPL and evaluator on a spawned worker thread
(`crates/xshi/src/app.rs:32-40`, `run_on_interactive_evaluator_stack`), while the main
thread waits in `thread::join`. `xshi` sends `SIGTERM`/`SIGHUP` through the XNU
`get_signalthread()` rule (F4-35 `tgkill` to the lowest willing tid), so the signal handler
runs on the **main thread**, while the evaluator thread is concurrently blocked in
`wait_managed` on the foreground child (`crates/xshi/src/interactive/app.rs:2517-2600`).

`RawMode::enable()` (`crates/xshi/src/interactive/term.rs:76-101`) installs
`restore_terminal_on_signal` once per process for `SIGTERM`, `SIGHUP`, `SIGABRT`, `SIGBUS`,
`SIGFPE`, `SIGILL`, `SIGSEGV`, `SIGTRAP` (`term.rs:12-51`). The handler (`term.rs:53-67`):

1. calls `interactive::signal::end_foreground_job()` (`signal.rs:40-66`), which
   `kill(-group, SIGKILL)`s the foreground job, **reaps it with `waitpid(-group, ...)`**,
   and does `tcsetpgrp` back to the shell;
2. `tcsetattr(stdin, TCSANOW, RESTORE_TERMIOS)` and raw `write(1, "\x1b[?2004l", 8)`;
3. `libc::_exit(128 + signal)` (143 for SIGTERM, 129 for SIGHUP).

Reaping the foreground child unblocks the evaluator thread. Its wait path
(`src/runtime/process.rs:4923-4963` `wait_managed_status`, `wait4_locked` at
`process.rs:373-391`) sees either the child's `SIGKILL` status (if it reaped first) or
`ECHILD` `ChildWait::OwnershipLost` (if the handler reaped first). Either way
`run_external_foreground` returns and `run_with_options` (`interactive/app.rs:157-235`)
loops to `repl::read_line` (`interactive/repl.rs:330-333`), which calls `RawMode::enable()`,
which writes `\x1b[?2004h` and a fresh prompt.

The handler does not stop the other thread: it only restores the terminal, writes
`\x1b[?2004l`, and calls `_exit` *after* the child has already been reaped. If the handler
thread is preempted (or delayed in the `tcsetpgrp`/`tcsetattr`/`_exit` guest syscalls,
which on Darling are darlingserver RPCs) after writing `\x1b[?2004l` but before exit takes
effect, the evaluator thread reaches `RawMode::enable()` and writes `\x1b[?2004h` plus a
new prompt. The PTY stream then ends in `?2004h`, the shell process exits with status 143
(or 129 for the SIGHUP peer), `wait_for_exit` returns, and `assert_terminal_restored` sees
`bracketed_paste: true` — the recorded failure. (The matrix shard recorded
`compat_sha256 9a96a756…`; the container runs below used the committed `699fdeb8…` dylib.
Neither compat version interposes the `tcsetattr`/`tcsetpgrp`/`_exit`/signal path, and the
race reproduces on both.) If instead the evaluator's `?2004h` lands before the handler's
`?2004l`, the mode check passes and the test passes; that ordering is the usual case, which
is why the failure rotates with scheduling/load.

Why Darling exposes it and the native macOS oracle does not: the sequence is race-prone on
any kernel (XNU also picks the main thread for a process-directed `kill`), but on native
macOS the handler's syscalls are direct and the window between `write(?2004l)` and
`_exit` is nanoseconds; in the Darling guest the same operations cross the
mldr/darlingserver boundary (and the `waitpid`/`tcsetpgrp`/`tcsetattr`/`_exit` calls are
RPCs), so a loaded 4-vCPU 24.04 runner can preempt the main thread in that window. Nothing
in the compat layer is involved: `runtime/compat/src/termios.c` only interposes
`tcgetattr`, `isatty` and `openpty`; `tcsetattr`, `tcsetpgrp`, `_exit` and signal delivery
are not wrapped. F4-35 made the signal target deterministic per XNU (`get_signalthread`
chooses the main thread), which is behavioral parity, not a defect.

### Proposed upstream fix (not applied; frozen pin `df05e890`)

`xshi` should mark the process as terminating in the handler before it reaps the job, and
the normal REPL/evaluator path must not re-enter `RawMode::enable()` once that flag is set.
For example in `crates/xshi/src/interactive/term.rs`:

- add `static TERMINATING: AtomicBool` (the signal number can live in a second atomic);
- at the top of `restore_terminal_on_signal`, store the signal and
  `TERMINATING.store(true, Release)` before `end_foreground_job()`;
- in `RawMode::enable()` (before writing `\x1b[?2004h`, and optionally in the REPL loop
  after `execute_line`), if `TERMINATING.load(Acquire)` is set, park the current thread so
  it never writes terminal modes or a prompt again — the handler itself finishes
  `end_foreground_job()`, `tcsetattr`, `write(?2004l)` and `_exit(128 + signal)`, and that
  `_exit` ends every thread. (Do not call `_exit` from the evaluator's check: it could kill
  the process before the handler has restored the terminal or reaped the foreground job.)

That closes the window: after the handler has restored the terminal and written `?2004l`,
no other thread can write `?2004h` or a prompt. Reordering the handler alone (writing
`?2004l` before reaping) is not sufficient because the evaluator can still re-enter the
prompt before `_exit`. The scenario and golden stay unchanged; the fix is a small
upstream `xsh` change (upstream issue/PR to be filed by the coordinator; this lane does not
open one).

## 3. Reproduction

### 3.1 Native macOS 27.3 host (frozen `df05e890` verification binary)

The frozen source archive (`campaign/cases/fixtures/buildxsh/xsh-src.tar.gz` sha256
`8786d24b…`) was extracted and built on the macOS 27.3 host with Rust `nightly-2026-11-09`,
target `aarch64-apple-darwin`, `--profile verification` (`cargo test --no-run -p xsh --test xshi_parity`):
`xsh` sha256 `03e71595e298d335b236ea16121689601b838dd9b735b20db7801cdce0904b47` (53,808,400 B),
`xshi_parity` sha256 `921a948b9ba5b080052f68d3d7e7eec21356ba07ff109a6b325b5363a6e4e8be` (2,275,520 B).
The target scenario passes **35/35** native runs: 15 isolated `--test-threads=4 --exact` runs
(0.53–1.09 s each) and 20 runs under four concurrent lanes (`--test-threads=1`, 4 parallel
processes × 5) — all `1 passed; 0 failed; 376 filtered out`.
`editor::repeated_stop_resume_preserves_command_boundaries` passes 5/5 isolated native runs.

**Diagnostic wide-window experiment (scratch copy only, not the frozen archive).** To prove
the mechanism and the proposed fix without touching the frozen pin, a scratch copy of the
source under `.work/tmp/f451/xsh-delay` added `libc::usleep(400_000)` between the handler's
`write(1, "\x1b[?2004l")` and `libc::_exit(128 + signal)` in
`crates/xshi/src/interactive/term.rs` — only widening the existing race window; the frozen
verification binary was unchanged.

- Delay only: the frozen scenario fails **3/3** natively with the exact matrix failure
  (`parity.rs:1255:14`, expected `bracketed_paste: false`, actual `bracketed_paste: true`).
  The ptytest failure artifact (`parity-xshi-8780-0`) shows `exit-status.txt` `Code(143)` and
  the PTY stream ending
  `…CHILD:8859:8798:READY\r\n\x1b[?2004l\x1b[?2004h\x1b]7;file:///…/home\x07\r\n\x1b[?25l…`
  with the screen showing the original command, `CHILD:8859:8798:READY`, and then a **fresh
  prompt** on the next row: the `?2004l` is the termination handler's restore write and the
  following `?2004h` + OSC 7 prompt is the evaluator thread re-entering `RawMode::enable()`.
- Delay + proposed `TERMINATING` flag check in `RawMode::enable()` (park the evaluator
  thread; let the handler restore and `_exit`): **5/5 pass** under the same 400 ms window
  (1.34–1.82 s each). This confirms both the race and the proposed upstream fix.

The scratch copy and its build are disposable `.work/` evidence, not deliverables.

### 3.2 Container (`ctrs`, Ubuntu 24.04 arm64, runtime-dev-aa590ee8)

Container `f451` (`docker --context ctrs run -d --name f451 ubuntu:24.04`; python3,
xz-utils, ca-certificates, file, procps; user `ubuntu` uid 1000). Runtime
`runtime-dev-aa590ee8` was extracted to `/opt/darling` (`darling-macho.tar.xz` sha256
`88444e3b6a590f273c2a69903d4cbcbce52767a8fff758c0bbf8b22787a713e0`,
`darling-host-arm64.tar.xz` sha256
`e7bf4ddadcd9ff4de07d8f0167dc53b3757697a492b83b3b69055ca3dcff3fa3`; `chown -R 1000:1000`,
`chmod -R a-s`). Compat was the committed
`699fdeb80bbd3d16873e8ebe2bf0351828006b3790ab843486027a0a4af61d78` with `binary.sha256`,
the loader `runtime/loader/loader.py`, the host-built guest shim `f401_shim` sha256
`b77fe8360b0c622f2ddb5576676fa78f3e761d4ff4ce08eecffd47ffc045edd3`, and the pinned Git
2.56.0 tree at `/tmp/f4-01/tools/git` (archive sha256 `05f072a8…`). The frozen host-built
verification `xsh` (`03e71595…`) and `xshi_parity` (`921a948b…`) were staged in a
persistent Darling prefix at their baked `CARGO_MANIFEST_DIR` path with `tests/fixtures`,
`core/` and the root `xsht-config.ini`. (`xsht-config.ini` is required for the `fdu`
scenarios: a first 24.04 full run without it reported 363 passed / 14 failed, all `fdu::`,
203.79 s.) The container was limited to 4 CPUs (`docker update --cpus 4 f451`) to match the
GitHub-hosted arm64 runner; guest runs used the campaign loader invocation
(`loader.py --runtime-root /opt/darling --case-dir … --timeout 600 --mode nonroot
--env XSH_CODEGEN=llvm --env XSH_DEV_LINKER=system --env SSL_CERT_FILE=/etc/ssl/cert.pem
-- ./bin/f401_shim /Volumes/SystemRoot…/bin/xshi_parity --test-threads=4 …`).

| run set | result |
|---|---|
| isolated `--exact catchup::sigterm_and_sighup_end_a_blocked_foreground_child_and_exit_promptly`, 17 CPUs (before `--cpus 4`) | 10/10 passed |
| isolated same ID, 4 CPUs, sequential | **8 passed / 2 failed** (runs 4, 5; 0.76–1.32 s) |
| loaded same ID, 4 CPUs, four concurrent invocations × 5 | **19 passed / 1 failed** (lane 1 run 1; artifact `parity-xshi-11114-0`) |
| full binary `--test-threads=4`, 4 CPUs, four runs | 377/0 (175.11 s), 377/0 (100.05 s), **376/1** (116.79 s), **376/1** (104.65 s) |
| isolated `editor::repeated_stop_resume_preserves_command_boundaries`, 4 CPUs | 10/10 passed |
| loaded editor, 4 CPUs, four concurrent invocations × 5 | 20/20 passed |

Every catchup failure has the exact matrix failure at `crates/xshi/tests/parity.rs:1255:14`
(`expected bracketed_paste: false, actual bracketed_paste: true`). The full-binary
reproductions are the two rotating members of the same helper pair: run 4 failed
`catchup::sigterm_and_sighup_end_a_foreground_child_that_ignores_hangup` (376 passed / 1
failed, 116.79 s, artifact `parity-xshi-16724-7`, exit `Code(129)` — the SIGHUP peer) and
run 5 failed the matrix ID
`catchup::sigterm_and_sighup_end_a_blocked_foreground_child_and_exit_promptly`
(376 passed / 1 failed, 104.65 s, artifact `parity-xshi-21560-7`, exit `Code(143)` — the
SIGTERM peer). The ptytest artifacts show the race directly in the PTY stream, e.g.
`parity-xshi-21560-7` (`output.bin` 7,909 B, `exit-status.txt` `Code(143)`):

```
… CHILD:22060:22050:READY\r\n \x1b[?2004l \x1b[?2004h \x1b]7;file:///…/home\x07 …
modes: … bracketed-paste=true
02│CHILD:22060:22050:READY
04│testuser@sentry ~ $
```

The `?2004l` at byte 7793 is the signal handler's restore write; `?2004h` at byte 7801
followed by OSC 7 and a new prompt is the evaluator thread re-entering `RawMode::enable()`
and printing a red-status prompt. The same ordering appears in the isolated failures
`parity-xshi-26680-0` (`Code(129)`) and `parity-xshi-26783-0` (`Code(143)`).
(Every full run also leaves eight `operation: drop cleanup / Operation canceled (os error
89)` artifacts from the crash-signal scenarios — e.g. `Code(134/136/132/133/139/138)` — in
passing runs as well; only the `operation: assert terminal restored` bundle is the race.)

The container was removed after the runs (`docker --context ctrs rm -f f451`).

### 3.3 Hosted probe (`f4-flake-probe.yml`, run 53105093839)

Dispatched on branch `lane/f4-51-parity-catchup` at commit `82a5c34` with
`probes=lib_parity_catchup_sigterm,lib_parity_editor` (default repeats 10/5), both runners:

| runner | probe | result |
|---|---|---|
| ubuntu-24.04-arm | `lib_parity_catchup_sigterm` | 10/10 ok (8.8–9.7 s each) |
| ubuntu-24.04-arm | `lib_parity_editor` | 5/5 ok (9.0–9.1 s) |
| ubuntu-26.04-arm | `lib_parity_catchup_sigterm` | 10/10 ok (8.5–9.8 s each) |
| ubuntu-26.04-arm | `lib_parity_editor` | 5/5 ok (8.8–8.9 s) |

This validates the new `flake_probe.xsh` entry on both hosted runners and confirms that,
like the earlier F4-14 `lib_parity_*` probes, the catchup scenario normally passes in
isolation; the race appears under the full-binary and concurrent-process pressure measured
in §3.2 and the matrices.

Hosted `f4-xsh-debug.yml` run 53105096363 on the same branch commit (`ubuntu-26.04-arm`,
`cases=xsh.suite.rust.xshi_parity.v1`, `extra_args=catchup::sigterm_and_sighup_end_a_`) also
completed success: the diagnostics report `passed 2 / failed 0 / skipped 0` (`missing 375`
is the diagnostic selector's unselected remainder), `rc 0`, covering both sibling scenarios
`catchup::sigterm_and_sighup_end_a_blocked_foreground_child_and_exit_promptly` and
`catchup::sigterm_and_sighup_end_a_foreground_child_that_ignores_hangup`. It is one run on
26.04 only, so it cannot catch a rotating 24.04 flake; it confirms the IDs pass on a hosted
runner in isolation.

## 4. Disposition and re-gate inputs

- Root cause: upstream `xsh` interactive termination-handler race (frozen pin `df05e890`),
  observed through the 30 s step-timeout-free `assert_terminal_restored` mode check. Not a
  Darling semantic gap, not a compat interposer bug, not an F4-35 defect; no fork-runtime
  build or compat edit is warranted.
- Disposition: **characterized upstream xsh timing issue with deterministic failure
  evidence; recorded, no product change**. The expected failure remains in the rotating
  F4-14 flake class until the upstream fix is adopted in a future XSH pin (pin changes are
  not in this lane's scope; frozen corpus/pin unchanged).
- The earlier `editor::repeated_stop_resume_preserves_command_boundaries` 24.04 failure is
  a separate PTY 30 s step-timeout load class (F4-14 §2.7), not this race: it passed 5/5
  native, 10/10 isolated and 20/20 loaded in the 24.04 container (`f451`). It has not been
  reproduced in this lane; the matrix record stands as a load/timing flake for the
  captain's ledger.
- Container reproduction: on the 4-CPU 24.04 container with runtime-dev-aa590ee8 and the
  frozen verification binary the catchup ID failed 2/10 isolated and 1/20 loaded (four
  concurrent invocations). In four full-binary runs, two failed with 376 passed / 1 failed
  — one the matrix ID and one its sibling
  `catchup::sigterm_and_sighup_end_a_foreground_child_that_ignores_hangup` — matching
  matrix 53090032560's 376/1 on 24.04.
- Tooling: new probe `lib_parity_catchup_sigterm` in
  `qualification/xsh/repro/flake_probe.xsh` (selects the exact catchup ID with
  `--test-threads=4`, 10 repeats, 180 s loader timeout). Other lanes touching
  `flake_probe.xsh` should keep this entry when merging.
- No changes to `tools/eval`, frozen corpus/cases/oracles/manifests/fixtures, pins,
  workflows, `ROADMAP.md`, `campaign/preflight/F4-determinism-and-license-plan.md`, or
  `qualification/xsh/scripts/*`. No compat sources edited.
