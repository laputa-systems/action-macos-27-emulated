# F0 closing set and owner checkpoint

Milestone: F0 — Preflight and inventory. This document drafts the milestone closing set and the
questions only the owner can settle. It is a proposal until the owner approves it; nothing here is an
invented approval. The canonical plan remains `ROADMAP.md`; this is the checkpoint record.

## Closing set (what F0 delivers)

| unit | deliverable | evidence | state |
|---|---|---|---|
| F0-01 | Fleet workflow, job, required-check and provider-receipt inventory | `campaign/inventory/` (`scan.py --verify` ok; 133 repos, 418 jobs, 264 required-check rows, 106 CI-index rows, 1,599 run/job rows, 1,462 hashed raw responses) | accepted |
| F0-02 | Donor license and authority audit; public runtime decision | `campaign/provenance/` (`donors.tsv`, `apple-components.tsv`, `evidence/`) | accepted |
| F0-03 | ARM hosted runner capability receipts | `probes/host/` (`ubuntu-26.04-arm` run 51984669813, `ubuntu-24.04-arm` run 51985285898, x64 contrast run 51985289454) | accepted |
| F0-04 | Oracle identity, original Mach-O fixtures, oracle receipts | `probes/oracle/` (epoch `darwin27.3-26C62`), `campaign/cases/fixtures/`, `campaign/cases/oracle/` | accepted |
| F0-05 | Permitted donor trial receipts | `donors/` (Darling nightly `20261225-4f16480bc4` on `ubuntu-26.04-arm`, run 51987179569) | accepted |
| F0-06 | Frozen all-profile case ledger | `campaign/cases/` (`runtime.tsv` 42, `host.tsv` 14, `cross.tsv` 1, `exclusions.tsv` 7, `fixtures-manifest.tsv`, `oracle/index.tsv`) | accepted |
| F0-07 | Evaluator, baseline generator, negative controls, deterministic commands | `tools/eval/`, `Makefile`, `campaign/baseline/baseline.json` | accepted |
| F0-08 | Independent scout, integrated proof, owner checkpoint | `campaign/preflight/` (this file, `F0-scout.md`, `F0-independent-review.md`) | under review |

### Frozen denominators (immutable inside epoch `darwin27.3-26C62`)

Runtime required cases = 42, by profile:

- **cli (35)**: `cli.macho.hello.v1`, `cli.macho.exit_zero.v1`, `cli.macho.exit_nonzero.v1`,
  `cli.macho.exit_boundary.v1`, `cli.macho.argv_env.v1`, `cli.macho.cwd.v1`, `cli.macho.self_hash.v1`,
  `cli.macho.stdio_binary.v1`, `cli.macho.stdin_hash_empty.v1`, `cli.macho.stdin_hash_binary.v1`,
  `cli.macho.dylib_dlopen.v1`, `cli.macho.dylib_rpath.v1`, `cli.macho.arm64e_pac.v1`,
  `cli.macho.abi_calls.v1`, `cli.signal.sigterm.v1`, `cli.signal.sigint.v1`,
  `cli.signal.handler_usr1.v1`, `cli.signal.child_kill_wait.v1`, `cli.signal.sigpipe_ignored.v1`,
  `cli.fs.basic.v1`, `cli.fs.dir_iter.v1`, `cli.fs.mmap.v1`, `cli.fs.locks_shm.v1`,
  `cli.fs.errno.v1`, `cli.process.fork_exec_spawn_fd.v1`, `cli.process.pty.v1`,
  `cli.process.poll_kqueue.v1`, `cli.concurrency.threads_tls_atomics.v1`,
  `cli.concurrency.workqueue_gcd.v1`, `cli.mach.vm_ports_messages.v1`, `cli.net.unix_socket.v1`,
  `cli.net.tcp_loopback.v1`, `cli.net.dns_localhost.v1`, `cli.identity.uname_sysctl.v1`,
  `cli.time.clocks.v1`
- **packaging (4)**: `packaging.tar_roundtrip.v1`, `packaging.macho_validate_hello.v1`,
  `packaging.macho_validate_truncated.v1`, `packaging.macho_validate_elf.v1`
- **services (1)**: `services.bootstrap.lookup.v1`
- **swift (2)**: `swift.hello.v1`, `swift.foundation.v1`

Host cases = 14: `host.cli.help_surface.v1`, `host.cli.capabilities_report.v1`,
`host.cli.doctor_ok.v1`, `host.receipt.fields.v1`, `host.run.exit_status.v1`,
`host.run.signal_status.v1`, `host.run.malformed_truncated.v1`, `host.run.linux_elf_rejected.v1`,
`host.run.missing_fixture.v1`, `host.run.timeout_cleanup.v1`, `host.env.no_secret_passthrough.v1`,
`host.workspace.cwd_files.v1`, `host.sandbox.no_host_path.v1`,
`host.cleanup.repeated_invocation.v1`.

Cross case = 1: `build.c_project.hello.v1`.

Exclusions = 7, each `owner_approval=pending` (see decision 3):
`excluded.gui.appkit_windowserver.v1`, `excluded.gpu.metal_device.v1`,
`excluded.fs.apfs_snapshot_clonefile.v1`, `excluded.security.keychain_sandbox_tcc.v1`,
`excluded.virtualization.hvf.v1`, `excluded.rosetta.translation.v1`,
`excluded.xcode.gui_build_tools.v1`.

## F0 proof commands and observed results

All run on the oracle host at main `fae2da2` (after the F0-08 coordinator fixes `4076db8` and
`fae2da2`; reviewed commit `4076db8`); the closing-set record itself was committed in `376df55`.
Digests are in `make info` and `campaign/baseline/baseline.json`:

- `make preflight` → `PREFLIGHT OK`; `WARN: 7 exclusions await owner approval`; `negative controls:
  13/13 rejected bad conditions`.
- `make check TARGET=oracle CASES='*'` → `pass_native 42/42` (all runtime cases replay receipts).
- `make check TARGET=oracle SUITE=cross CASES=build.c_project.hello.v1` → `pass_cross 1`.
- `python3 tools/eval/negative_controls.py` → 13/13 controls rejected (missing case, duplicate ID,
  oracle-as-candidate, forged stdout/receipt hashes, hidden delegation, wrong result, timeout,
  incorrect exit status, wrong stdout, substituted binary, self-hash substitution).
- `make next` → `STOP: claimed units still open (F0-08); no unclaimed ready unit`, exit 2.
- `python3 campaign/inventory/scan.py --verify` → `verify: ok`.

### Treatment of the baseline at F0

No candidate launcher exists yet (F1 implements the first one), so `campaign/baseline/baseline.json`
has frozen denominators and empty `accepted` sets and `candidate_sha: null`. F0 evidence is the oracle
replay (42 runtime + 1 cross), the 43 oracle receipts, the permitted donor-trial receipts and the
negative controls — not an accepted native pass. Candidate pass accounting starts when a launcher is
checked with `make check LAUNCHER=...` and accepted with `make ratchet UPDATE=1` after a full sweep in
F1. `make ratchet` refuses a results file with nothing executed, so "ratchet ok" can only appear when
candidate cases actually ran.

## Owner decisions requested at this checkpoint

Each question has a recommendation; the owner answers, the coordinator does not self-approve.

1. **Apple-proprietary path (p0 for that path).** Confirm that iDroid + Apple macOS 27.2.1 firmware and
   Xcode/SDK experiments on GitHub-hosted Linux ARM64 stay blocked, or provide documented authorization
   covering the actual non-Apple hardware and distribution path. Evidence: Apple macOS 27 SLA §2.J and
   Apple Developer Program License Agreement restrict Apple software to Apple-branded hardware;
   `campaign/provenance/apple-components.tsv`; owngoal action has no license. *Recommendation: keep
   blocked; do not ingest or redistribute Apple firmware/Xcode/owngoal assets; pursue the
   redistributable backend.*
2. **Default runtime confirmation (p1).** Approve Darling/open-runtime (`darlinghq/darling@ed8d8f7e`)
   as the default redistributable candidate for F1, subject to legal review of the recorded license
   closure questions, or direct an independently implemented closure. *Recommendation: approve Darling
   as default candidate and run the license-closure review in parallel; do not claim closure until the
   review completes.*
3. **Exclusion approvals (p1).** Approve the 7 native-only exclusions in `campaign/cases/exclusions.tsv`
   (GUI/WindowServer, Metal GPU, APFS semantics, keychain/sandbox/TCC, HVF virtualization, Rosetta,
   full Xcode GUI/signing/notarization) or send any back to scope. *Recommendation: approve all 7 as
   native residuals; none is silently dropped from the ledger.*
4. **Inventory and denominator approval (p1).** Approve `campaign/inventory/` as the frozen
   inventory/denominator basis (133 repos; 33 GitHub-hosted macOS job instances in 11 repos; 137
   self-hosted Apple instances; 12 repos with unreadable 403 protection and 5 inaccessible 404 repos
   recorded honestly; 54 repos with partial rate-limited run receipts). *Recommendation: approve with
   the recorded coverage gaps; the rate-limited and 403 items remain unknown, not assumed zero.*
5. **License closure and GPL source-offer policy (p1).** State the owner position on Darling's APSL
   1.1/2.0 files and APSL-2.0 submodules combined with GPL-3.0, the 154 prebuilt Mach-O test fixtures
   of unknown provenance, and the GPL corresponding-source/notice obligations (source offer, ship
   LICENSE and THIRD-PARTY-NOTICES). *Recommendation: commission legal review before any public
   release; F1 development trials may proceed under GPL-3.0 corresponding-source compliance; no
   redistribution claim until review closes.*
6. **Epoch and re-pinning (p2).** Confirm oracle epoch `darwin27.3-26C62` (macOS 27.3 on the Mac17,7
   M5 Max; 27.2.1 was not available on this host) and whether to re-pin Darling (pinned `ed8d8f7e` is
   24 behind; F0-05 trial used nightly build `4f16480bc4`) and usr (2 behind) at F1. *Recommendation:
   keep epoch `darwin27.3-26C62`; keep `ed8d8f7e` as the pinned source reference for now and record
   the F0-05 nightly as an explicitly non-pinned trial artifact; re-pin darling/usr only with a
   provenance delta and coordinator pin update.*
7. **F1 closing set (next milestone; approve after F0 closes).** Proposed from `campaign/queue.tsv`:
   F1-01 runtime manifest/provenance/host capability tests; F1-02 Mach-O loader/dylib/TLS/exit and
   invalid-binary probes; F1-03 sandbox/workspace/env/cleanup/cancellation; F1-04 composite action +
   launcher contract and repeated invocation on hosted ARM. Closing set: the 14 host-contract cases
   (`host.cli.help_surface.v1`, `host.cli.capabilities_report.v1`, `host.cli.doctor_ok.v1`,
   `host.receipt.fields.v1`, `host.run.exit_status.v1`, `host.run.signal_status.v1`,
   `host.run.malformed_truncated.v1`, `host.run.linux_elf_rejected.v1`, `host.run.missing_fixture.v1`,
   `host.run.timeout_cleanup.v1`, `host.env.no_secret_passthrough.v1`, `host.workspace.cwd_files.v1`,
   `host.sandbox.no_host_path.v1`, `host.cleanup.repeated_invocation.v1`) plus the 20 F1-gated runtime
   cases: 12 `cli.macho.*` (`hello`, `exit_zero`, `exit_nonzero`, `exit_boundary`, `argv_env`, `cwd`,
   `self_hash`, `stdio_binary`, `stdin_hash_empty`, `stdin_hash_binary`, `dylib_dlopen`, `dylib_rpath`),
   5 `cli.signal.*` (`sigterm`, `sigint`, `handler_usr1`, `child_kill_wait`, `sigpipe_ignored`) and 3
   `packaging.macho_validate_*` (`hello`, `truncated`, `elf`) — all suffixed `.v1`. Run on
   `ubuntu-26.04-arm` and `ubuntu-24.04-arm` with receipts, negative controls and a full `make ratchet`
   sweep. The other 22 runtime cases are gated F2 (18), F3 (1), F5 (3) and keep failing visibly until
   their gates; in particular `cli.identity.uname_sysctl.v1` and `swift.hello.v1` are expected gaps.

## F1 design requirements recorded during F0 (for the next closing set)

- **Host namespace policy (from F0-03 and F0-05).** `ubuntu-26.04-arm`/`ubuntu-24.04-arm` block
  unprivileged uid_map/mount/pid/net namespaces through AppArmor
  (`kernel.apparmor_restrict_unprivileged_userns=1`); `sudo -n` works and `sudo mount` tmpfs works.
  The F0-05 Darling trial used the setuid-root privileged launcher path. F1 must choose and document
  the least-privilege execution mode: `DARLING_NONROOT=1` (copy prefix, no mounts/namespaces) first,
  `DARLING_ROOTLESS=1` if user namespaces can be made to work within policy, and only a narrow,
  explicit, reviewed sudo exception if neither passes the corpus. No silent privilege escalation.
- **Identity divergence is an open gap, not normalized away.** Darling nightly `4f16480bc4` reports
  `kern.osproductversion=26.4`, `kern.osversion=25E246`, `release=25.4.0`, `hw.pagesize=4096` and
  Swift `operatingSystemVersion.majorVersion=26`, while the oracle epoch `darwin27.3-26C62` reports
  27.3 / 26C62 / 27.3.0 / 16384 page and Swift 27. `cli.identity.uname_sysctl.v1` and `swift.hello.v1`
  must fail until the runtime reproduces the oracle behavior or the owner records a new epoch policy;
  the host 4K vs oracle 16K page size stays a required comparison.
- **Pin alignment.** F0-05 ran a nightly build from a newer commit than the Darling pin; F1 must either
  build at the pinned commit or record a re-pin with provenance delta; no unreviewed moving artifacts.
- **No Apple proprietary content; no privileged oracle on untrusted PRs; no gate removal.**

## Independent review

See `F0-independent-review.md` for the fresh-context reviewer verdict on the F0 diff at commit
`4076db8` (conditional, defects 1–6 fixed in `fae2da2`) and `F0-scout.md` for the scout dry run at
`5ab7173`.
