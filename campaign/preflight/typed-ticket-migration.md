# STUF-309 typed-ticket migration — campaign queue to work/tickets/

Date: 2027-01-02. Authority: STUF-309 (owner steering via Chief of Staff, 2027-01-02) to complete the
migration of the macOS 27 campaign queue from `campaign/queue.tsv` + `campaign/ledger/claims.tsv` +
roadmap prose into the fleet's typed ticket machinery (Stuff `work-tracking` schema v2, checkpoint
`647f2c1e` of joshuarli/usr `tools/work/work.xsh`).

## Authoritative source after this change

- `work/tickets/AMAC-N.json` — one typed ticket per queue unit, reconciled roadmap lane and new
  steering obligation (kind `ticket`, version 2, campaign `darwin-ci`, repository
  `laputa-systems/action-macos-27-emulated`).
- `work/tickets/darwin-ci.json` — campaign record (kind `campaign`, version 1, disposition `active`,
  `required_tickets` = all 70 tickets, `gate_ids` = `phase-gate`).
- `work/tickets/phase-gate.json` — the campaign's named gate record (kind `gate`, version 1,
  targets `linux-arm64` and `macos-oracle`, tool `make gate PHASE=<phase> RESULTS=<results.json>`).
- `tools/eval/run.py` reads `work/tickets/` for `make status`, `make next`, `make preflight` and
  validates the records there. `campaign/queue.tsv` and `campaign/ledger/claims.tsv` are deleted.
- `campaign/approved.tsv` (owner phase approvals) and `campaign/ledger/unlocks.tsv` (tie-break
  ordering for `make next`) stay as they are.

## Rollback point

The conversion is commit `6305489` on top of main `f4ee76a` (PR #127). To revert: restore
`campaign/queue.tsv`, `campaign/ledger/claims.tsv`, `tools/eval/run.py`, `tools/eval/negative_controls.py`
and `campaign/baseline/baseline.json` from `f4ee76a` and remove `work/tickets/`. No case ledger,
fixture, oracle receipt, manifest or pin changed, so the rollback needs no baseline regeneration
beyond the evaluator digest.

## State mapping

| legacy queue/claims state | typed ticket record | `make status`/`make next` state |
|---|---|---|
| `accepted` (queue + accepted claim row) | `state: closed`, `resolution: done`, `completion {revision, verified}` | `accepted` |
| `claimed` (queue + active claim row) | `state: open` with the recorded reservation | `claimed` |
| `blocked` (owner hold) | `state: open`, `capabilities: ["owner-hold"]` | `blocked` |
| `parked` | `state: open`, `capabilities: ["parked"]` | `parked` |
| `proposed` | `state: open`, no reservation, no capabilities | `proposed` |

- Every migrated queue ticket keeps its legacy unit ID as the title prefix (`F4-01: ...`); the
  evaluator derives the approved phase from that prefix. `campaign/README.md` documents the form.
- A reservation is recorded in the ticket's `problem` text:
  `Reservation: base_sha=<40-hex> scope=<comma-joined ticket scope> worker=<worker> expires_at=<RFC3339 Z>.`
  The pinned usr reader rejects unknown ticket fields, so the reservation lives in a schema-valid
  field; `tools/eval/run.py` parses it strictly (scope must equal the ticket scope) and `make next`
  never dispatches a reservation-holding unit; negative controls cover blocked-dispatch,
  other-unit-not-blocked and scope-mismatch rejection.
- Closed tickets carry `resolution: done` and a `completion` receipt whose `revision` is a commit in
  this history that changed the ticket's scope (verified while generating the records and in the
  `make preflight` self-check for the revision shape).

## What migrated

- 51 `campaign/queue.tsv` rows -> AMAC-1..AMAC-51 (AMAC-1..AMAC-8 F0, 9..12 F1, 13..19 F2, 20..22 F3,
  23..26 F4-01..F4-04, 27..34 F5-01..F8-01, 35 F4-05, 36 F4-06, 37 F4-08, 38 F4-07, 39..41 F4-09..F4-11,
  42..51 F4-25..F4-34). State counts of the 51 legacy units are unchanged: 25 accepted, 5 claimed,
  11 proposed, 10 blocked. F4-01, F4-02, F4-06, F4-07 and F4-08 keep the exact reservation fields
  from the retired claims ledger (base SHA, scope, worker, expiry).
- 13 extra F4 IDs from ROADMAP.md and `campaign/preflight` -> AMAC-52..AMAC-64. Closed with
  completion receipts: F4-12 (AMAC-52) and F4-13 (AMAC-53) shared delivered lane; F4-15 (AMAC-55),
  F4-16 (AMAC-56), F4-17 (AMAC-57), F4-19 (AMAC-59), F4-20 (AMAC-60), F4-22 (AMAC-62) promotion
  receipts, where F4-22 records the replacement of the rejected first lock protocol; F4-18 (AMAC-58)
  oracle epoch and XSH revision advance; F4-24 (AMAC-64) the plan behind the owner holds. Open:
  F4-14 (AMAC-54, residual flake classes), F4-21 (AMAC-61, fork qualification) and F4-23 (AMAC-63,
  native VM convergence).
- Principal 2027-01-02 steering -> AMAC-65..AMAC-70: AMAC-65 signal-storm residual fix (F4-52 section
  5), AMAC-66 owner decision usr.suite.hook_release.v1 (decided Option B, closed on the owner answer),
  AMAC-67 owner decision APFS native-oracle split (decided approved, closed on the owner answer),
  AMAC-68 XSH-781 corpus incorporation, AMAC-69 per-consumer adoption placeholder, AMAC-70
  native-oracle scope record mechanism in the F4 corpus and evaluator (P1, open, ready).
  The two owner decisions are closed records citing `f4ee76a` (PR #127, owner answers recorded in
  `campaign/preflight/owner-decisions.md`); no decision ID was invented.

### Scope normalisations (recorded deliberately)

`campaign/queue.tsv` proposed module directories that were never created or that do not exist;
their tickets carry the paths the work actually landed in (the queue row text is preserved in the
problem statement or title):

| unit | queue scope (proposed) | ticket scope |
|---|---|---|
| F2-03 | `runtime/concurrency/` | `campaign/cases`, `campaign/preflight` |
| F2-04 | `runtime/mach/` | `campaign/cases`, `campaign/preflight` |
| F2-06 | `qualification/abi/` | `campaign/cases`, `campaign/preflight` |
| F3-02 | `qualification/artifacts/, tools/eval (coordinator), campaign (coordinator)` | `qualification/release`, `campaign/cases`, `campaign/preflight` |
| F4-11, F4-29 | `runtime/*/darling-patch/` glob | `campaign/preflight/compat-convergence.md` plus the concrete `runtime/.../darling-patch` directories |
| F2-01, F2-02, F2-05, F2-07 | queue scope without the compat file | the claims-ledger scope including `runtime/compat/src/...` |

All other queue units keep the normalized queue scope (trailing `/` removed).

## Before/after evidence (same working tree at `f4ee76a`, before = `f4ee76a`, after = this tree)

- Exact case IDs: `campaign/cases/{runtime,host,cross,suite}.tsv` are untouched — runtime 56 (49
  required cli + 4 packaging + 1 services + 2 swift), host 14, cross 3, suite 31 (xsh 24, usr 3,
  release 3, host-provisioning 1). No case ID added, removed or renamed.
- Digests (`make info`): `corpus_sha256 123903bbb2658d1885e3e9146fe6e9ce8cd54fb28b8080977393cbd6d6588370`,
  `oracle_identity_sha256 bf30fcad…`, `oracle_index_sha256 fff9cd6d…`, `fixtures_manifest_sha256 bb408d97…`
  and `compat_sha256 5f79ca4d…` are byte-identical before and after. Only `evaluator_sha256` changed
  (`add2a74f…` -> `4f6d2db8…`) because `tools/eval/run.py` and `negative_controls.py` now read the
  typed tickets; `campaign/baseline/baseline.json` carries only that refreshed digest (the same
  refresh as the previous evaluator change `b57ff96`); `accepted`, `denominator`, `epoch` and
  `candidate_sha` are unchanged.
- `make status`: same header (epoch, approved phases) and same 51 legacy queue states, 5 claims with
  the same worker/base/expiry/scope (scope shown without the legacy trailing slash); plus the
  reconciled/steering tickets (37 accepted = 25 legacy + 10 reconciled closures + 2 decided owner
  records).
- `make next`: same `ACTIVE_CLAIMS:` list for F4-01, F4-02, F4-06, F4-07, F4-08 and the same
  `STOP: claimed units still open (...); no unclaimed ready unit`, exit 2.
- `make preflight`: `PREFLIGHT OK`; `NOTE: active claims: F4-01,F4-02,F4-06,F4-07,F4-08`;
  `negative_controls: 45/45 rejected bad conditions`.
- Pinned usr reader (`tools/work/work.xsh` at `647f2c1e`, `snapshot-v2 --source
  laputa-systems/action-macos-27-emulated <rev> work/tickets`): exit 0, `work-snapshot/2`, 70 rows,
  37 closed / 33 open, all records valid with no invalid reference or evidence reason.
- Stuff typed work gate (`fleet/fleet work --sources` against a clean checkout of the conversion
  commit `6305489` at reader `647f2c1e`): exit 0, projection `status: complete`, `errors: []`,
  9 ready rows, 61 blocked rows, `dispatch_authorized: false` (read-only pilot); rerunning with
  `--verify` against the saved report returned the byte-identical report.

## Ticket mapping

| ticket | legacy unit | kind | state | title |
|---|---|---|---|---|
| AMAC-1 | F0-01 | queue | closed (`done`) | Fleet workflow and required-context inventory |
| AMAC-2 | F0-02 | queue | closed (`done`) | Donor license and runtime authority audit |
| AMAC-3 | F0-03 | queue | closed (`done`) | GitHub ARM runner host capability receipts |
| AMAC-4 | F0-04 | queue | closed (`done`) | Native Mac oracle identity and Mach-O fixtures |
| AMAC-5 | F0-05 | queue | closed (`done`) | Permitted donor hello-world, exit and network trials |
| AMAC-6 | F0-06 | queue | closed (`done`) | Frozen all-profile case ledger, fixtures and oracle hashes |
| AMAC-7 | F0-07 | queue | closed (`done`) | Evaluator, baseline generator, negative controls and deterministic commands |
| AMAC-8 | F0-08 | queue | closed (`done`) | Independent scout, integrated proof and owner checkpoint |
| AMAC-9 | F1-01 | queue | closed (`done`) | Runtime provenance, integrity and host capability tests |
| AMAC-10 | F1-02 | queue | closed (`done`) | Fail-closed Mach-O loader, dylib, TLS, exit and invalid-binary probes |
| AMAC-11 | F1-03 | queue | closed (`done`) | Workspace, env, resource confinement, cleanup and cancellation controls |
| AMAC-12 | F1-04 | queue | closed (`done`) | Composite action and launcher contract on hosted ARM |
| AMAC-13 | F2-01 | queue | closed (`done`) | Frozen file, path, mmap, locking and errno cases |
| AMAC-14 | F2-02 | queue | closed (`done`) | Frozen spawn, fork, wait, signal, PTY, fd and kqueue cases |
| AMAC-15 | F2-03 | queue | closed (`done`) | Frozen pthread, workqueue, clock and atomic cases |
| AMAC-16 | F2-04 | queue | closed (`done`) | Frozen VM, IPC, ports and rights cases |
| AMAC-17 | F2-05 | queue | closed (`done`) | Frozen sockets, DNS, TLS and identity cases |
| AMAC-18 | F2-06 | queue | closed (`done`) | Integrated ABI probe set and XSH smoke |
| AMAC-19 | F2-07 | queue | closed (`done`) | XSH prebuilt smoke and representative workloads |
| AMAC-20 | F3-01 | queue | closed (`done`) | Pinned Zig toolchain provenance, Rust-to-Darwin cross-compilation and compat convergence plan |
| AMAC-21 | F3-02 | queue | closed (`done`) | Native oracle launch, packaging and build-script/target distinction |
| AMAC-22 | F3-03 | queue | closed (`done`) | Genuine outbound networking cases |
| AMAC-23 | F4-01 | queue | open, claimed (reservation) | Frozen XSH Darwin release suite |
| AMAC-24 | F4-02 | queue | open, claimed (reservation) | Frozen usr sync and usr-hook eligible test suite |
| AMAC-25 | F4-03 | queue | closed (`done`) | Non-root Darling launchd/Mach bootstrap fix and retired interposers |
| AMAC-26 | F4-04 | queue | closed (`done`) | Qualify the exact XSH release pipeline and Linux-produced artifacts |
| AMAC-27 | F5-01 | queue | open | Frozen launchd/XPC/Swift/Foundation surface if admitted |
| AMAC-28 | F5-02 | queue | open | All other admitted job and case IDs including headless Ghostty |
| AMAC-29 | F5-03 | queue | open | Independent 100% correctness gate and owner approval |
| AMAC-30 | F6-01 | queue | open | Frozen real provider performance experiment baseline |
| AMAC-31 | F6-02 | queue | open | Runtime footprint, setup, throughput and CI wall-time improvements |
| AMAC-32 | F7-01 | queue | open | Signed release, lockfile, SBOM, immutable pin and rollback |
| AMAC-33 | F7-02 | queue | open | Per-workload shadow evidence and owner-approved migration |
| AMAC-34 | F8-01 | queue | open | Native oracle residuals, upgrade checks and hosted runner elimination audit |
| AMAC-35 | F4-05 | queue | closed (`done`) | Darling capability gaps exposed by frozen XSH suite IDs |
| AMAC-36 | F4-06 | queue | open, claimed (reservation) | usr.suite.library_bootstrap.v1 hang diagnosis |
| AMAC-37 | F4-08 | queue | open, claimed (reservation) | usr.suite.sync_fresh_home.v1 capability gaps in non-root Darling |
| AMAC-38 | F4-07 | queue | open, claimed (reservation) | XSH Rust integration, socket and PTY capability gaps |
| AMAC-39 | F4-09 | queue | open | Darling fork fleet compliance and downstream patch branches |
| AMAC-40 | F4-10 | queue | open | Qualify the newer upstream Darling fork and selective CMake closure |
| AMAC-41 | F4-11 | queue | open | Upstream patch series and compat dylib elimination |
| AMAC-42 | F4-25 | queue | open, blocked (`owner-hold`) | Owner/legal donor licensing review (Carryseed, iDroid, Tabphone, x86sim, unkernel) |
| AMAC-43 | F4-26 | queue | open, blocked (`owner-hold`) | Independent reproducers from Carryseed/iDroid ABI and guest behaviour |
| AMAC-44 | F4-27 | queue | open, blocked (`owner-hold`) | Review and port kevent workloop fixes from donor forks |
| AMAC-45 | F4-28 | queue | open, blocked (`owner-hold`) | Review Mach IPC, voucher and thread/process lifecycle donor tests |
| AMAC-46 | F4-29 | queue | open, blocked (`owner-hold`) | Pin and diff-review x86sim Darling forks for Foundation, Mach, ulock and kqueue fixes |
| AMAC-47 | F4-30 | queue | open, blocked (`owner-hold`) | Page-size interposer SMP/fork lock stress and 500 fork/spawn cycle reproducers |
| AMAC-48 | F4-31 | queue | open, blocked (`owner-hold`) | Adversarial signal/fork/posix_spawn TOCTOU reproducers |
| AMAC-49 | F4-32 | queue | open, blocked (`owner-hold`) | 500-cycle restore/fork/spawn lifecycle soak with structured receipt |
| AMAC-50 | F4-33 | queue | open, blocked (`owner-hold`) | Native-Mac-vs-Darling differential parity for concurrency probes |
| AMAC-51 | F4-34 | queue | open, blocked (`owner-hold`) | Host capability matrix and feature-fallback tests |
| AMAC-52 | — | extra | closed (`done`) | xsht cancellation and process-family teardown lane (F4-12) |
| AMAC-53 | — | extra | closed (`done`) | xsht cancellation/teardown fixes and second promotion (F4-13) |
| AMAC-54 | — | extra | open | Residual flake classes and deterministic dispositions (F4-14) |
| AMAC-55 | — | extra | closed (`done`) | Guest environment gaps and third promotion (F4-15) |
| AMAC-56 | — | extra | closed (`done`) | Descriptor isolation and fourth promotion (F4-16) |
| AMAC-57 | — | extra | closed (`done`) | RLIMIT_DATA Darwin emulation rework and third promotion (F4-17) |
| AMAC-58 | — | extra | closed (`done`) | Oracle epoch and frozen XSH revision advance (F4-18) |
| AMAC-59 | — | extra | closed (`done`) | Spawn-descriptor race fix and fifth promotion (F4-19) |
| AMAC-60 | — | extra | closed (`done`) | Remaining aggregate-gate gap triage and fifth promotion (F4-20) |
| AMAC-61 | — | extra | open | Fork qualification for the xsht isolated_files signal-handler race (F4-21) |
| AMAC-62 | — | extra | closed (`done`) | Ownership-safe 16 KiB page-table lock protocol and fifth promotion (F4-22) |
| AMAC-63 | — | extra | open | Converge 16 KiB page-size virtualization into Darling native VM (F4-23) |
| AMAC-64 | — | extra | closed (`done`) | Donor review and concurrency/lifecycle coverage plan (F4-24) |
| AMAC-65 | — | extra | open | Fix the signal-storm residual from F4-52 section 5 |
| AMAC-66 | — | extra | closed (`done`, owner decision) | Owner decision: session provisioning for usr.suite.hook_release.v1 (decided: Option B) |
| AMAC-67 | — | extra | closed (`done`, owner decision) | Owner decision: APFS native-oracle split for the crate.xsh name-length ID (decided: approved) |
| AMAC-68 | — | extra | open | Incorporate XSH-781 into the frozen emulation corpus |
| AMAC-69 | — | extra | open | Per-consumer adoption tickets (placeholder for the workflow-qualification lane) |
| AMAC-70 | — | extra | open | Native-oracle scope record mechanism in the F4 corpus and evaluator |
