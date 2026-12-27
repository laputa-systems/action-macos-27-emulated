# F2 qualification — Darwin ABI

Milestone: F2 — Darwin ABI. Candidate: `bd1bb158060074d85a4b5d6c2b3c9ab51f836bf9` on `main`
(the F2 review-fix candidate; earlier passing run was 52022879817 at `42b2ddf`).
Hosted run: **52029317226** (workflow `.github/workflows/f1-qualify.yml`, name "Hosted qualification",
`workflow_dispatch` with `phase=F2`, `profile=cli`, `diag=true`), jobs `Hosted qualify
(ubuntu-26.04-arm)` and `Hosted qualify (ubuntu-24.04-arm)`, both **success**. Gate step
(`tools/eval/run.py gate --phase F2`) passed on both runners.

Between run 52022879817 and the final run, the F2 independent review
(`F2-independent-review.md`) returned PASS WITH CONDITIONS; all conditions were fixed
(`runtime/compat/src/pagesize.c` generic SIGBUS/SIGSEGV chaining and lock hardening; compat
dylib digest enforced by loader/evaluator/preflight with negative controls 23/23; dylib
`@rpath` install name; termios on `ptsname_r`; policy/epoch records corrected; identity
exclusion rationale and retained oracle receipt sha256 recorded). The rebuilt compat dylib
at `bd1bb15` is `sha256 d42890cfcd6d718fa6522bf731cbeb06ceeb41bd360b1027d82ed4f61a813dd1`.

Owner approval: F2 closing set approved and F2-01..F2-05 started (owner answers, Chief of Staff request
`f06e3468-5136-4ff7-9927-bf75d7b472e8`); principal review steering applied (request
`7f510fc4-79bc-45ce-9746-17b36887d46c`: real XSH workloads, 16 KiB guest page virtualization, mandatory
gate, smaller-runner later gate). No redistribution or license-closure claim is made; the APSL/GPL
legal review remains an open owner item.

## Epoch and corpus at qualification

- Oracle epoch `darwin27.3-26C62`, corpus `f319aa37…` (exclusions text revised by the review), manifest `8b412b1c…`, evaluator `d71c2e1e…` as recorded in `campaign/baseline/baseline.json`; compat dylib `d42890cf…`.
- Runtime denominator **52** (`cli 45`, `packaging 4`, `services 1`, `swift 2`), host 14, cross 1,
  exclusions 8 (7 F0 native residuals + `cli.identity.uname_sysctl.v1` under identity policy (a)).
- Baseline after this run: accepted **runtime 48, host 14, cross 0** (was 35/14/0 at F1). New accepted
  runtime IDs (13): `cli.identity.alias_policy.v1`, `cli.net.dns_localhost.v1`, `cli.process.pty.v1`,
  `cli.pagesize.query.v1`, `cli.pagesize.mmap_alignment.v1`, `cli.pagesize.mprotect_boundaries.v1`,
  `cli.pagesize.munmap_rounding.v1`, `cli.pagesize.file_mmap_tail.v1`, `cli.xsh.prebuilt_smoke.v1`,
  `cli.xsh.fs_workload.v1`, `cli.xsh.subprocess.v1`, `cli.xsh.concurrency.v1`,
  `cli.xsh.network.v1`. No accepted ID regressed.

## Hosted result (both runners identical)

| runner | pass_native | pass_host | incorrect | blocked |
|---|---|---|---|---|
| `ubuntu-26.04-arm` | 48 | 14 | 4 | 1 |
| `ubuntu-24.04-arm` | 48 | 14 | 4 | 1 |

Pass sets are identical across runners. The four incorrect and one blocked rows are outside F2:

- `packaging.tar_roundtrip.v1` (F3) — stdout differs from oracle (ustar output/timestamps);
- `services.bootstrap.lookup.v1` (F5) — timeout (launchd bootstrap);
- `swift.hello.v1` (F5) — `swift_os_major=26` vs oracle 27 (runtime version divergence);
- `swift.foundation.v1` (F5) — timeout;
- `build.c_project.hello.v1` (F3) — blocked (`cross_toolchain_not_qualified`).

## F2 closing set (28 F2-gated cases, all pass_native on both runners)

15 already accepted at F1 (regression ratchets): `cli.fs.basic.v1`, `cli.fs.dir_iter.v1`,
`cli.fs.mmap.v1`, `cli.fs.locks_shm.v1`, `cli.fs.errno.v1`, `cli.process.fork_exec_spawn_fd.v1`,
`cli.process.poll_kqueue.v1`, `cli.concurrency.threads_tls_atomics.v1`,
`cli.concurrency.workqueue_gcd.v1`, `cli.time.clocks.v1`, `cli.mach.vm_ports_messages.v1`,
`cli.net.unix_socket.v1`, `cli.net.tcp_loopback.v1`, `cli.macho.abi_calls.v1`,
`cli.macho.arm64e_pac.v1`.

13 new at F2 (owner-approved epoch additions, see `owner-decisions.md`):

| unit | case IDs | how resolved |
|---|---|---|
| F2-01 | `cli.pagesize.query.v1`, `cli.pagesize.mmap_alignment.v1`, `cli.pagesize.mprotect_boundaries.v1`, `cli.pagesize.munmap_rounding.v1`, `cli.pagesize.file_mmap_tail.v1` | `runtime/compat/src/pagesize.c`: 16 KiB guest page semantics on the 4 KiB host (mmap/munmap/mprotect alignment and rounding, file-mapping tail zero-fill, Darwin SIGBUS for protection faults), applied only to ranges created by the compat mmap, with a fork-epoch lock guard (Darling never runs the `pthread_atfork` child handler). `runtime/fs/README.md`, `runtime/fs/dev-evidence.md`. |
| F2-02 | `cli.process.pty.v1` | `runtime/compat/src/termios.c`: `tcgetattr` on a PTY master → `-1/ENOTTY`; `isatty` on a PTY master → `1` (Darling's `isatty` uses `ioctl(FIODTYPE)`, which disagreed on the hosted runners). `runtime/process/tcgetattr_sanity.c`. |
| F2-05 | `cli.net.dns_localhost.v1`, `cli.identity.alias_policy.v1` | `runtime/compat/src/dns.c`: `getaddrinfo` resolved from the guest `/etc/hosts` + numeric/invalid handling (Darling hung on the dangling `nsswitch.conf`/`resolv.conf` symlinks). `runtime/compat/src/identity.c`: identity fields aliased to Darwin 27.3.0/27.3/26C62 under owner identity policy (a), page size 16384 reported for `getpagesize`/`sysconf`/`sysctl hw.pagesize`. `runtime/network/README.md`. |
| F2-07 | `cli.xsh.prebuilt_smoke.v1`, `cli.xsh.fs_workload.v1`, `cli.xsh.subprocess.v1`, `cli.xsh.concurrency.v1`, `cli.xsh.network.v1` | `runtime/compat/src/xsh.c`: `getpwuid`/`getpwnam` from the guest `/etc/passwd` (Darling's Directory Services path blocks on a non-root Mach bootstrap lookup), `open`/`openat` clear `O_NOFOLLOW` for `/dev/fd` only. `qualification/xsh/README.md`, `qualification/xsh/dev-evidence.md`. |

F2-06 (integrated ABI set `cli.macho.abi_calls.v1`, `cli.macho.arm64e_pac.v1` plus XSH verification) is
satisfied by the same run.

## Coordinator recompute

From the run artifacts (`campaign/preflight/f2-runs/52022879817/`):

- `tools/eval/run.py ratchet --results …/results-ubuntu-26.04-arm.json --candidate-sha 42b2ddf…` →
  `{"ratchet": "ok", "executed": 66, "accepted": {"runtime": 48, "host": 14, "cross": 0}, "new_passes": {"runtime": 13, "host": 0, "cross": 0}}`.
- `… ratchet … --update` → `{"baseline_updated": true}` (baseline accepted runtime 35 → 48).
- `tools/eval/run.py gate --phase F2` → `{"gate": "ok", "phase": "F2", "expected": 62, "passed": 62}`
  on both `ubuntu-26.04-arm` and `ubuntu-24.04-arm` results.

## Run history in this epoch

| run | candidate | outcome |
|---|---|---|
| 52016191893 | `3e72eb8` | first F2-epoch sweep: 42 pass_native / 14 host / 10 incorrect (pty, 5 XSH timeouts, packaging, services, 2 swift, cross blocked); gate failed as expected; `campaign/preflight/f2-runs/52016191893/` |
| 52020475259 | `48c8d88` | pagesize/termios/dns/xsh fixes: 47 pass_native / 14 host / 5 incorrect (pty `isatty_master=0`, packaging, services, 2 swift) + cross blocked; gate failed on pty only; `campaign/preflight/f2-runs/52020475259/` |
| 52022879817 | `42b2ddf` | `isatty` master fix: 48 pass_native / 14 host / 4 incorrect (F3/F5 only) + cross blocked; gate ok; `campaign/preflight/f2-runs/52022879817/` |
| 52029317226 | `bd1bb15` | F2 review-fix candidate (hardened pagesize.c, digest enforcement): identical pass sets 48 pass_native / 14 host / 4 incorrect (F3/F5) + cross blocked; gate ok on both runners; `campaign/preflight/f2-runs/52029317226/` |

Hosted diagnostics (`qualification/diag/mactty_probe.c`, `diag=true`):
- Run 52022879817 could not run the probe: the diagnostic case directory was inside the repository
  path and Darling's unix socket exceeded `sun_path` (112 > 107 bytes); the workflow now creates the
  diagnostic directory under `/tmp` (fixed in `7a4bb93`, and its stdout redirect moved outside the
  case directory so the loader's fixture-integrity snapshot sees no new file).
- Run 52029317226 captured it on both runners: for a PTY master on the GitHub-hosted runners,
  `ioctl(FIODTYPE)` returns `v=2` (D_DISK) where the macOS oracle returns `v=3` (D_TTY); Darling's
  `isatty` therefore answered 0 for the master fd (matching the run 52020475259 `isatty_master=0`
  divergence), and `runtime/compat/src/termios.c` now identifies the master side directly through
  `ptsname_r` so `isatty(master)` reports 1 as Darwin does. Slave, `/dev/null`, regular-file and pipe
  results match the oracle diagnostic (`fiodtype_v`=3/2/2/2, `isatty`=1/0/0/0).
Diagnostics are not part of the gate.

## Negative controls and preflight

`make preflight` is green at this candidate: digests, ledgers, receipts, baseline and
`tools/eval/negative_controls.py` **21/21** (including gate rejects a failing closing set, gate rejects
a stale corpus, ENOSYS-as-success rejection, substituted binary/aux fixtures, forged receipts).

## Independent review

See `campaign/preflight/F2-independent-review.md` for the fresh-context reviewer verdict and the
disposition of its findings.
