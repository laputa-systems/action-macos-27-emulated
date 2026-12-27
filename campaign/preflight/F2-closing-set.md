# F2 closing set and owner checkpoint (draft — awaiting principal approval)

Milestone: F2 — Darwin ABI. F1 is qualified (run 52003805154 at `3c54a07`; closing set 34/34 on both
hosted ARM runners; baseline `runtime 35/42`, `host 14/14`, `cross 0/1`; see
`F1-qualification.md`). F2 is **not started**; `campaign/approved.tsv` has F2 `unapproved`. This
document drafts the exact F2 closing set and tickets from `campaign/queue.tsv` and the frozen case
ledger at epoch `darwin27.3-26C62` (`corpus_sha256
b53e8d8dbe189b239f484469df16f3519cb2de53782d4e2778f4d90e3db307a5`, evaluator `c7410954…`). Owner
answers needed below; nothing here is an invented approval.

Standing owner constraints from the F0/F1 checkpoints still apply: Apple-proprietary path blocked (no
Apple/owngoal content); Darling is the default redistributable candidate under GPL-3.0 with **no
redistribution or license-closure claim** — the APSL/GPL closure review is an open owner/legal item
(owner answer 5, "Commission legal review; F1 dev trials OK under GPL-3.0 source compliance; no
redistribution claim until review closes"), and F2 dev/qualification trials proceed only under that
same GPL-3.0 source-compliance footing; no host toolchain deletion; least-privilege execution path;
no fake success, hidden fallback, skip, or weakened downstream test; no performance work until F5.

## The 18 F2-gated cases at candidate `3c54a07` (from run 52003805154)

Baseline `accepted` already contains 15 of these (they passed as extra genuine `pass_native` during
the F1 qualification full sweep and were accepted by `make ratchet --update`; they are F1-baseline IDs
and must not regress). Three are `incorrect` and are the real F2 work.

| queue unit | scope | F2 case ID | now at 3c54a07 | what it needs |
|---|---|---|---|---|
| F2-01 | `runtime/fs/` | `cli.fs.basic.v1` | accepted pass_native | keep passing (regression ratchet) |
| F2-01 | `runtime/fs/` | `cli.fs.dir_iter.v1` | accepted pass_native | keep passing |
| F2-01 | `runtime/fs/` | `cli.fs.mmap.v1` | accepted pass_native | keep passing |
| F2-01 | `runtime/fs/` | `cli.fs.locks_shm.v1` | accepted pass_native | keep passing |
| F2-01 | `runtime/fs/` | `cli.fs.errno.v1` | accepted pass_native | keep passing |
| F2-02 | `runtime/process/` | `cli.process.fork_exec_spawn_fd.v1` | accepted pass_native | keep passing |
| F2-02 | `runtime/process/` | `cli.process.poll_kqueue.v1` | accepted pass_native | keep passing |
| F2-02 | `runtime/process/` | `cli.process.pty.v1` | **incorrect** (stdout hash `1d457b1f…` vs oracle `0e674f24…`; exit 0 both) | Fix PTY/termios behavior in Darling path so stdout matches oracle literally |
| F2-03 | `runtime/concurrency/` | `cli.concurrency.threads_tls_atomics.v1` | accepted pass_native | keep passing |
| F2-03 | `runtime/concurrency/` | `cli.concurrency.workqueue_gcd.v1` | accepted pass_native | keep passing |
| F2-03 | `runtime/concurrency/` | `cli.time.clocks.v1` | accepted pass_native | keep passing |
| F2-04 | `runtime/mach/` | `cli.mach.vm_ports_messages.v1` | accepted pass_native | keep passing |
| F2-05 | `runtime/network/` | `cli.net.unix_socket.v1` | accepted pass_native | keep passing |
| F2-05 | `runtime/network/` | `cli.net.tcp_loopback.v1` | accepted pass_native | keep passing |
| F2-05 | `runtime/network/` | `cli.net.dns_localhost.v1` | **incorrect** (exit 124 = evaluator 20 s timeout; empty stdout; stderr differs from oracle) | Make `getaddrinfo("localhost")` resolve without hanging |
| F2-05 | `runtime/network/` | `cli.identity.uname_sysctl.v1` | **incorrect** (stdout hash `fb3fa442…` vs oracle `11722875…`) | Owner identity/epoch policy decision first (see below), then runtime change or owner-approved disposition |
| F2-06 | `qualification/abi/` | `cli.macho.abi_calls.v1` | accepted pass_native | keep passing; integrated ABI probe set |
| F2-06 | `qualification/abi/` | `cli.macho.arm64e_pac.v1` | accepted pass_native | keep passing; PAC behavior note: Darling relaxes arm64e PAC keys, so this records execution, not hardening proof (F0-02 evidence) |

Count: 5 (F2-01 fs) + 3 (F2-02 process) + 3 (F2-03 concurrency/time) + 1 (F2-04 mach) + 4 (F2-05
network/identity) + 2 (F2-06 ABI) = **18**. All 18 are already required in `campaign/cases/runtime.tsv`
(profile `cli`); F2 does not change the existing denominator.

### What each of the 3 failing rows needs

1. **`cli.process.pty.v1` (F2-02).** Oracle receipt (`campaign/cases/oracle/cli.process.pty.v1.json`)
   expects exactly: `posix_openpt=0`, `grantpt=0`, `unlockpt=0`, `ptsname_ok=1`,
   `tcgetattr_master=-1`, `isatty_master=1`, `pty_read_positive=1`,
   `pty_contains_child_output=1`, `pty_child_exited=1`, `pty_child_status=0`, exit 0. Darling exits 0
   but stdout differs; the first step is to capture Darling's actual stdout in a dev container
   (F1-02 style `ctrs` run, no pass claim) and identify the diverging field(s) — likely candidates are
   `tcgetattr`/`isatty` on the master fd, `grantpt`/`unlockpt`/`ptsname`, PTY read/EIO semantics, or
   child termios behavior in the Darling launcher/shellspawn path. The fix is a runtime behavior
   change (not a fixture or oracle edit, no normalization); if the cause lies outside `runtime/process/`
   (e.g. launcher PTY allocation in `launcher/` or `runtime/loader/`), the coordinator splits the unit
   by causal failure under the recorded rule (same denominator, same approval scope).
2. **`cli.net.dns_localhost.v1` (F2-05).** Oracle expects `dns_localhost_rc=0`,
   `dns_localhost_ipv4_loopback=1`, `dns_localhost_ipv6_loopback=1`, `dns_numeric_ok=1`,
   `dns_invalid_numeric_nonzero=1`, exit 0. Darling times out (evaluator 20 s timeout → exit 124,
   stderr timeout text): `getaddrinfo("localhost", "80", …)` blocks in the guest (likely waiting on a
   resolv.conf/mDNSResponder/nscd path that does not answer without host DNS configuration). Needs the
   guest localhost/hosts resolution path (e.g. guest `/etc/hosts` or Darling resolver configuration)
   so `localhost` resolves to 127.0.0.1 and ::1 offline; the numeric flags (`AI_NUMERICHOST`) and
   invalid-numeric error path must keep working. No test weakening; keep the 20 s bound.
3. **`cli.identity.uname_sysctl.v1` (F2-05) — owner policy decision needed.** Oracle receipt expects
   `uname_rc=0`, `sysname=Darwin`, `release=27.3.0`, `machine=arm64`, `kern.ostype=Darwin`,
   `kern.osproductversion=27.3`, `kern.osversion=26C62`, `hw.pagesize=16384`, `getpagesize=16384`,
   `sysconf_pagesize=16384`. Darling nightly `20261225-4f16480bc4` reports `release=25.4.0`,
   `kern.osproductversion=26.4`, `kern.osversion=25E246`, `hw.pagesize=4096` (the real 4K Linux host
   page). This is not a one-line bug: it is the runtime's own userland version plus the real host page
   size versus the oracle epoch's Darwin 27.3/26C62/16K identity. The owner must choose a policy
   (F2 cannot silently normalize or edit the oracle receipt):
   - **(a) Runtime identity aliasing to the target epoch** — the runtime reports the target Darwin 27
     identity (`Darwin 27.3.0`, `kern.osproductversion=27.3`, `kern.osversion=26C62`) as the emulated
     OS identity. This is a deliberate compatibility claim and must be explicit and tested; the page
     size 4096 is still the real Linux host page (reporting 16384 would be a separate page-size
     emulation claim unless the runtime emulates 16K pages).
   - **(b) Record identity as a declared epoch difference** — owner records an epoch/reference policy
     that identity fields are informational for the runtime (with the divergence documented as a known
     gap in receipts). That requires an owner-approved disposition for this case (e.g. move to
     exclusions or a new epoch policy); it cannot be done by a worker.
   - **(c) Keep it failing/blocked** until a runtime reproduces the oracle values.
   *Recommendation: (a) only if the runtime can do it as an explicit, documented emulated-identity
   policy for the Darwin 27 target (and keep real 4K page size reported unless a 16K emulation is
   deliberately implemented and tested); otherwise (c) keep the case visibly failing and treat the
   owner policy decision as the F2 unblock.* F2 can close 17 of the 18 + the XSH smoke only if the
   owner explicitly approves the identity disposition; otherwise the F2 gate stays open on this case.

## F2-06 XSH prebuilt smoke — proposed new case (owner approval for the denominator change)

ROADMAP F2: "Run XSH prebuilt smoke and known failing cases continuously; group causal failures."
The F0 ledger froze 42 runtime cases and has no XSH smoke case yet. To close F2-06 an XSH prebuilt
Darwin smoke case must be added by the coordinator (corpus is coordinator-owned; a denominator change
needs owner approval at this checkpoint). Proposed exact case:

- Case ID: `cli.xsh.prebuilt_smoke.v1` (profile `cli`, gate `F2`, stratum 4, `kind: fixture`,
  `required: yes`).
- Fixture (MIT-licensed, redistributable; from the pinned `workload-xsh` reference
  `laputa-systems/xsh@cbfcff1791a41ceecc43db100081303af6355549`, GitHub release
  `release-cbfcff1791a41ceecc43db100081303af6355549`, published 2026-12-26T19:56:26Z):
  `xsh-release-cbfcff1791a41ceecc43db100081303af6355549-aarch64-apple-darwin`, 23,699,056 bytes,
  sha256 `0db586ffe6fbbbacc0f62fecd6e3d9581bf3a9fc08887db243a33e68f972595b`. Companion optional:
  `xsht-release-…-aarch64-apple-darwin` 35,013,552 bytes, sha256
  `d730f4b16557559c1a4191eab2b69cdb6e87cb7bf57280230a9308d4ac0aa87f` (only if a second `xsht` smoke
  case is wanted; default is one XSH case). Download at F2-06 time, verify size+sha256, store under
  `campaign/cases/fixtures/bin/` with its license notice; record the oracle receipt on the Mac oracle
  host (`make oracle`) with a small deterministic script (e.g. a fixed `.xsh` aux script printing
  deterministic values and exiting 0/42) and add the ledger row + oracle index entry.
- Effect on denominator: `cli` 35 → 36, runtime total 42 → 43; existing accepted IDs and all 18
  F2-gated IDs are unchanged (owner-approval required for the addition; baseline regenerated by the
  evaluator `make baseline FORCE=1`, accepted set preserved).
- Negative controls for the new case: fixture substitution (wrong sha256) rejected; missing fixture
  fails closed; prebuilt binary is Mach-O arm64 (checked by preflight `verify_fixture_macho`).

If the owner prefers not to change the denominator at F2, the alternative is to record the XSH
prebuilt smoke as an F2-06 qualification receipt outside the frozen corpus (no pass_native claim until
a later owner-approved corpus epoch). Recommendation: approve the single case addition now; it is
the F2-06 closing set per `campaign/queue.tsv`.

## F2 tickets (proposed; one worker per scope, isolated worktree from accepted SHA)

| unit | depends | owner scope | closing set / cases | acceptance (worker) |
|---|---|---|---|---|
| F2-01 | F1-04 (accepted) | `runtime/fs/` | `cli.fs.basic.v1`, `cli.fs.dir_iter.v1`, `cli.fs.mmap.v1`, `cli.fs.locks_shm.v1`, `cli.fs.errno.v1` | regression ratchet on the 5 cases via `make check --suite runtime --cases …`; no regression; fix any regression found in runtime paths (coordinator splits if outside scope) |
| F2-02 | F1-04 | `runtime/process/` | `cli.process.fork_exec_spawn_fd.v1`, `cli.process.poll_kqueue.v1`, `cli.process.pty.v1` | all 3 `pass_native` on `ubuntu-26.04-arm` + `ubuntu-24.04-arm`; PTY divergence diagnosed and fixed (no fixture/oracle edits) |
| F2-03 | F1-04 | `runtime/concurrency/` | `cli.concurrency.threads_tls_atomics.v1`, `cli.concurrency.workqueue_gcd.v1`, `cli.time.clocks.v1` | all 3 `pass_native` on both runners; no regression |
| F2-04 | F1-04 | `runtime/mach/` | `cli.mach.vm_ports_messages.v1` | `pass_native` on both runners; no regression |
| F2-05 | F1-04 | `runtime/network/` | `cli.net.unix_socket.v1`, `cli.net.tcp_loopback.v1`, `cli.net.dns_localhost.v1`, `cli.identity.uname_sysctl.v1` | unix/tcp remain `pass_native`; `cli.net.dns_localhost.v1` `pass_native` (localhost resolves offline, bounded 20 s); `cli.identity.uname_sysctl.v1` resolved per owner identity policy (a), (b) or (c) — if (c) it stays visibly failing and is listed as the open F2 item |
| F2-06 | F2-01..F2-05 | `qualification/abi/` | integrated ABI probe set (`cli.macho.abi_calls.v1`, `cli.macho.arm64e_pac.v1`) + `cli.xsh.prebuilt_smoke.v1` (new, owner-approved) | ABI set `pass_native` on both runners; XSH prebuilt smoke `pass_native` with oracle receipt and fixture sha256 verified; causal grouping of any failures; no ENOSYS-as-success |

Notes for workers: owner scope paths are where new F2 files go; fixes that belong to `runtime/loader/`,
`launcher/` or `runtime/manifest/` are coordinator-mediated (the coordinator may split a unit by causal
failure without changing the denominator or approval scope). Workers never edit `campaign/**`,
`tools/eval/**`, `Makefile`, baseline, corpus, evaluator, pins or another lane's files. Every worker
brief carries exact case IDs, oracle digest context, owned paths, acceptance command and stop
conditions; no normalization of stdout/stderr; no ENOSYS treated as success; identity policy only per
owner answer.

## F2 gate conditions (pre-approval draft — superseded by the post-approval addendum at the end of this file and by `F2-qualification.md`)

1. Accepted F1 baseline does not regress: all 35 accepted runtime IDs + 14 accepted host IDs still
   pass on both `ubuntu-26.04-arm` and `ubuntu-24.04-arm` (`make ratchet` full sweep, compare IDs).
2. All 18 F2-gated cases pass (`pass_native`) on both runners, plus the owner-approved XSH prebuilt
   smoke case if approved. Of the 18, 15 are already in the accepted baseline (`runtime accepted 35`),
   so F2 adds 3 new accepted runtime IDs (`pty`, `dns_localhost`, `identity` once its policy is
   resolved) → accepted 35 → 38, plus 1 if the XSH case is approved → 39; denominator 42 → 43 only if
   the XSH case is approved (otherwise 42, unchanged).
3. `cli.identity.uname_sysctl.v1` is either `pass_native` under an explicit owner-approved runtime
   identity policy, or the owner has explicitly approved its disposition (exclusion/epoch policy);
   no silent waiver, no edited oracle receipt, no normalization.
4. Host cases 14/14 still `pass_host`; `make preflight` OK; all negative controls green (currently
   18/18) plus new F2 controls: XSH fixture substitution/missing rejected (if added); at least one
   negative control that fails if an unsupported call returns ENOSYS-as-success.
5. Evaluator recompute on the exact integrated candidate SHA: `make check --target candidate --suite
   all --launcher … --candidate-sha <sha>` and `make ratchet --launcher … --candidate-sha <sha> --suite
   all --update` after a full sweep; corpus/evaluator digests match; receipts/artifacts stored under
   `campaign/preflight/f2-runs/<run-id>/`; independent review at the F2 gate (fresh-context reviewer).
6. No owner approval self-issued; no redistribution claim (legal review open); no performance work;
   exclusions list unchanged (the 7 F0-approved native residuals only).

## Owner decisions requested for F2 (answered; see addendum)

1. **Approve the F2 closing set** (the 18 F2-gated cases listed above; F2-01..F2-06 tickets; gate
   conditions 1–6) and allow F2-01..F2-05 to start. *Recommendation: approve; the 15 already-accepted
   F2 cases are regression ratchets, the substantive work is `pty`, `dns_localhost` and the identity
   policy.*
2. **Approve adding `cli.xsh.prebuilt_smoke.v1`** to the frozen corpus for F2-06 (cli denominator
   35 → 36, runtime 42 → 43; fixture = pinned XSH prebuilt Darwin binary, MIT, sha256
   `0db586ff…`; oracle receipt on the Mac oracle host). *Recommendation: approve the single-case
   addition.* Alternative: keep XSH smoke outside the denominator as a qualification receipt.
3. **Identity policy for `cli.identity.uname_sysctl.v1`**: choose (a) explicit runtime identity
   aliasing to the target Darwin 27 epoch (while honoring real 4K page size unless a 16K emulation is
   separately built and tested), (b) owner-recorded epoch/reference policy declaring identity fields
   informational and approving an exclusion/disposition for this case, or (c) keep it visibly failing
   and treat it as the open F2 blocker. *Recommendation: (a) as a documented compatibility policy if
   the runtime team implements it explicitly; do not fake 16K page size without page-size emulation;
   (c) acceptable to keep the honesty if the owner prefers not to claim identity aliasing.*
4. **Legal-review reminder (no decision needed now):** no redistribution or license-closure claim is
   made for Darling/APSL/GPL; F2 dev/qualification trials continue under the owner's F1 footing
   (GPL-3.0 source compliance); the legal review remains an open owner item from answer 5.

## Not in F2

Cross-build `build.c_project.hello.v1` (F3), packaging tar roundtrip/strict validation (F3),
services/launchd/swift (F5), XSH/usr full suites (F4), ghostty/fleet (F5), speed/footprint (F6+).

## Post-approval updates (owner F2 answers + principal review, 2026-12-26)

F2 is **approved** (`campaign/approved.tsv`, owner answers relayed in Chief of Staff request
`f06e3468-5136-4ff7-9927-bf75d7b472e8`); `campaign/preflight/owner-decisions.md` records the
verbatim answers and the principal review steering (request `7f510fc4-79bc-45ce-9746-17b36887d46c`).
Changes applied at the F2 epoch:

- **Owner answer 2**: `cli.xsh.prebuilt_smoke.v1` added (XSH pinned prebuilt, MIT).
- **Owner answer 3 / principal opinion 2**: `cli.identity.uname_sysctl.v1` moved to
  `campaign/cases/exclusions.tsv` (owner-approved; page-size divergence under identity policy (a));
  `cli.identity.alias_policy.v1` covers the aliased identity fields byte-exact.
- **Principal opinion 1**: four XSH workload cases added under the approved epoch: `cli.xsh.fs_workload.v1`,
  `cli.xsh.subprocess.v1`, `cli.xsh.concurrency.v1`, `cli.xsh.network.v1`.
- **Principal opinion 2**: five page-size differential cases added: `cli.pagesize.query.v1`,
  `cli.pagesize.mmap_alignment.v1`, `cli.pagesize.mprotect_boundaries.v1`,
  `cli.pagesize.munmap_rounding.v1`, `cli.pagesize.file_mmap_tail.v1`.
- **Principal opinion 3**: hosted qualification workflow now has a mandatory `Gate closing set` step
  (`tools/eval/run.py gate`); `make gate` and two negative controls added.
- **Principal opinion 4**: proposed later gate (not an F2 gate, no manifest change): after F5
  correctness closes, qualify a smaller runner class (2 vCPU / 8 GiB / 14 GB) against the frozen
  corpus on both runner images and record cold setup/RSS/disk; add to F6/F7 acceptance criteria by
  owner checkpoint.

F2 closing set after these updates: 28 F2-gated cases = the 15 already-accepted F2 cases
(5 `cli.fs.*`, `cli.process.fork_exec_spawn_fd.v1`, `cli.process.poll_kqueue.v1`,
`cli.concurrency.*`, `cli.time.clocks.v1`, `cli.mach.vm_ports_messages.v1`,
`cli.net.unix_socket.v1`, `cli.net.tcp_loopback.v1`, `cli.macho.abi_calls.v1`,
`cli.macho.arm64e_pac.v1`) + 13 new/failing (`cli.process.pty.v1`, `cli.net.dns_localhost.v1`,
`cli.identity.alias_policy.v1`, 5 `cli.pagesize.*`, `cli.xsh.prebuilt_smoke.v1`, 4 `cli.xsh.*_*.v1`).
Runtime denominator 43 → 52 (`cli` 36 → 45), host 14, cross 1, exclusions 8. Accepted baseline at
epoch start: runtime 35, host 14, cross 0. The 4 failing/blocked rows at F1 (`pty`, `dns_localhost`,
identity combined, plus the new pagesize/XSH additions) are the F2 work.

### F2-07 split (causal failure, 2026-12-26)

During F2 bring-up the five XSH cases (`cli.xsh.prebuilt_smoke.v1` and the four
`cli.xsh.{fs,subprocess,concurrency,network}_*.v1` workloads) timed out on Darling: the guest XSH
process hangs before `main` output (mldr sleeping at 0% CPU). Per the recorded split rule
(campaign/README.md: "coordinator may split units by causal failure without changing denominator or
approval scope"), the XSH bring-up is its own unit **F2-07** (`qualification/xsh/`,
`runtime/compat/src/xsh.c`; claimed at base 184cf53) while F2-06 stays the integrated ABI probe set
(`cli.macho.abi_calls.v1`, `cli.macho.arm64e_pac.v1`) plus the final XSH verification. No case ID,
profile or denominator changed.
