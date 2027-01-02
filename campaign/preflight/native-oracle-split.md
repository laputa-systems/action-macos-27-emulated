# Native-oracle scope splits (owner answers 2027-01-02; ticket AMAC-70)

Status: applied. The two owner-approved native-oracle splits are recorded in one scope record,
`campaign/cases/native-oracle-scope.tsv`, implemented by ticket AMAC-70 on top of STUF-309
(`5a546ea`). The frozen cases, manifests and oracle receipts are unchanged; the baseline accepted
roster is unchanged (only the baseline `evaluator_sha256` field is refreshed for the changed
evaluator files, as STUF-309 did).

## Owner answers (verbatim, `campaign/preflight/owner-decisions.md`, commit `f4ee76a`)

Source section: "Principal review steering (2027-01-02) — native-oracle splits and independent
workflow qualification", owner answers relayed 2027-01-02 02:03Z–02:04Z via Chief of Staff
`710535d1-01f9-494a-82f9-4e277d7fdd38`.

| # | question | owner answer (verbatim) |
|---|---|---|
| 2 | APFS name-length test (`xsh.suite.crate.xsh.v1::xsh::modules::fs::tests::an_atomic_write_reaches_a_name_whose_cut_would_split_a_character`) | "Approved the native-oracle split: one ID moves to native-oracle coverage — case + oracle receipt frozen, scope record like the host-provisioning profile split, evaluator gate reports it alongside instead of failing; the other 3,794 crate.xsh IDs stay required" |
| 3 | `usr.suite.hook_release.v1` six-process test (`mail::session::platform::tests::matches_ps_for_every_readable_process`) | "Option B": move the test to native-oracle coverage now — case stays frozen with its oracle receipt, minimal nonroot session is by design; revisit Option A's login-like session only if a richer session is wanted later |

## Scope record entries

`campaign/cases/native-oracle-scope.tsv` has columns `case_id`, `test_id`, `rationale`,
`owner_answer`, `manifest`, `manifest_sha256`, `oracle_receipt`, `oracle_receipt_sha256`:

1. **`xsh.suite.crate.xsh.v1`** — `xsh::modules::fs::tests::an_atomic_write_reaches_a_name_whose_cut_would_split_a_character`
   - Rationale: APFS limits a filename to 255 UTF-16 code units (not 255 bytes); the frozen test
     creates 200 copies of `U+00E9` (400 UTF-8 bytes), which passes on the native macOS 27.3 APFS
     oracle and necessarily returns `ENAMETOOLONG` (63) on the Linux backing filesystem's 255-byte
     component limit. Known host-filesystem divergence, F4-47 §3
     (`campaign/preflight/F4-47-apfs-filename-semantics.md`); a compat-only name-translation layer
     was evaluated and rejected as unsafe.
   - Oracle evidence: manifest `campaign/cases/suites/xsh.suite.crate.xsh.v1.json` sha256
     `a5dde705e37b8c4d91233f27526e72052bd2f9ea2a45e66ad020ed139ad08638`; oracle receipt
     `campaign/cases/oracle/xsh.suite.crate.xsh.v1.json` sha256
     `ec31e054a525496fc0a46268859c32a215c4c5a67ee8d71376dbb24ce82c5afd` (oracle `per_test` records
     the ID as `passed`; 3,858 IDs total, the other 3,857 stay required). Digests and counts
     refreshed by the XSH-781/XSH-782 revision advance
     (`xsh-revision-df05e890-to-c7b60060.md`); the scope record entry is the same ID.
2. **`usr.suite.hook_release.v1`** — `mail::session::platform::tests::matches_ps_for_every_readable_process`
   - Rationale: the test needs at least six same-user processes whose full `proc_bsdinfo` record is
     readable; Darwin `proc_pidinfo` returns `EPERM` for other users and the minimal non-root
     Darling session has only four steady uid-1001 processes because its user agents run as uid 0
     and there is no per-user launchd. Option B (native-oracle coverage) is by design; revisit
     Option A's login-like session only if a richer session is wanted later.
   - Oracle evidence: manifest `campaign/cases/suites/usr.suite.hook_release.v1.json` sha256
     `ab4d9868f1c37e302e6caf9ef59322e84c4cad35ab9e82ada6bf712c932de929`; oracle receipt
     `campaign/cases/oracle/usr.suite.hook_release.v1.json` sha256
     `a431450e733615d509517d11d0c67e1891c23833232900f3e53a245acf33dcb3` (oracle `test_ids` records
     the ID as `ok`; 59 IDs total, the other 58 stay required).

## Mechanism

`tools/eval/run.py`:

- `suite_oracle_compare(runner, oracle_entry, candidate_entry, allowed_ids=None)` accepts candidate
  failures of listed IDs only: for `xsh_suite` a listed ID may differ from the oracle only by a
  failed outcome (and a harness run may exit nonzero when all observed failures are listed); for
  `usr_suite` `hook_release` the listed ID may change `ok` → `failed`, the `cargo_test` step rc may
  be nonzero, and the summary may report the corresponding passed/failed count shift. An unlisted
  failing ID still fails every check with the existing messages.
- `check_suite_case` reads the scope record; for a `usr_suite` candidate whose runner exited
  nonzero with only the listed `hook_release` test failed it still evaluates the written runner
  entry instead of failing on the runner rc. Result entries carry `failed_ids` for usr suites too
  (derived from the candidate `test_ids` map) so the gate can report the covered failure.
- `valid_pass_for_result` (suite branch) allows `failed_ids` only within the case's listed IDs:
  xsh candidate failures must be a subset of `oracle_failed ∪ listed`; every other suite runner
  (including `usr_suite`) rejects any unlisted failed ID. The oracle replay path
  (`make check TARGET=oracle`) stays strict.
- `make gate PHASE=...` prints `native_oracle: [{case_id, test_id, status, pass, why?}]` alongside
  `host_provisioning`. `status` is the observed listed-test outcome (`failed`/`passed`/`missing`),
  `pass` is the gate validity of that case result; a listed failure accepted as coverage reports
  `status: "failed"`, `pass: true`, `why: "native-oracle covered failure"`. An unlisted failure
  fails the gate (`failing`) and the listed entry reports `pass: false` with the reason.
- `make preflight` validates the record: exact columns (unknown/missing fields fail), no duplicate
  `(case_id, test_id)`, non-empty `rationale`/`owner_answer`, frozen required suite case,
  non-`host-provisioning` profile, test ID present in the case's frozen manifest, manifest path and
  digest equal to the frozen suite ledger, oracle receipt path and digest equal to the suite ledger
  and oracle index, and the oracle receipt records the ID as passing natively.
- The scope record is a scope classification, not part of `corpus_sha256`: no frozen case ledger,
  manifest, receipt, fixture or oracle index changed, the corpus digest and fixture/oracle digests
  are identical to the previous epoch, and the baseline accepted roster is untouched. Only the
  baseline `evaluator_sha256` field is refreshed for the evaluator changes (STUF-309 precedent).

## Expected effect

With both rows recorded and no other change, `make gate PHASE=F4` is expected to pass **100/100 on
`ubuntu-26.04-arm`** once the candidate qualifies: the 98 currently passing cases plus
`xsh.suite.crate.xsh.v1` (3,777 passed / 1 listed failure / 17 skipped) and
`usr.suite.hook_release.v1` (58 passed / 1 listed failure) both count as valid gate passes with the
listed IDs reported in `native_oracle`. On `ubuntu-24.04-arm` the only expected remaining non-pass
is the F4-52 storm residual (`signal_storm_leaves_no_orphans…`, 357/1/2) — the two splits remove the
APFS and session-policy gaps only; no other case coverage changes.

## Reversing an entry

Delete that row from `campaign/cases/native-oracle-scope.tsv` (keep the header and any other row)
and run `make preflight`; the case, manifest and oracle receipt are unchanged, so the candidate is
required to pass that test ID again and the gate reverts to strict comparison for it. No baseline
edit is needed (the scope record is not part of `corpus_sha256` or `evaluator_sha256`). Record a
fresh owner answer in `campaign/preflight/owner-decisions.md` before removing an owner-approved
entry.

## Verification

- `make preflight` (with the new scope validation and full negative controls) — PASS.
- `make status` / `make next` — unchanged behaviour.
- Negative controls (`tools/eval/negative_controls.py`, 54/54):
  `native_oracle_listed_failure_passes_and_reported_alongside`,
  `native_oracle_listed_pass_reported`, `native_oracle_unlisted_failure_fails_gate`,
  `native_oracle_check_suite_case_listed_failure_passes`,
  `native_oracle_check_suite_case_unlisted_failure_rejected`,
  `native_oracle_preflight_rejects_unknown_case`,
  `native_oracle_preflight_rejects_unknown_test_id`,
  `native_oracle_preflight_rejects_duplicate`,
  `native_oracle_preflight_rejects_unknown_field`.
- Synthetic gate runs use a minimal evaluator root built from the real frozen manifests, oracle
  receipts, scope record and compat digest: both listed IDs failing yields `gate: ok`, `passed: 2`,
  `failing: []` with two `native_oracle` entries (`status: failed`, `pass: true`); both listed IDs
  passing yields `gate: ok` with `status: passed`; an unlisted failing ID in either case yields
  `gate: fail` with that case in `failing` and its `native_oracle` entry `pass: false`.
