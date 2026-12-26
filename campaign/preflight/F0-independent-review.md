# F0 independent review record

- Reviewer thread: `5fd4bb3e-1673-467a-b8eb-e78aadd12e42` (role=reviewer, fresh context, read-only worktree
  `.work/wt/reviewer`), spawned by the coordinator per hillclimb-preflight's independent-review rule.
- Reviewed commit: `4076db87f725658406e92de7a607df944a85e793`
  (`fix(f0): reconcile claims and harden evaluator stops`), full F0 diff `b4ee1e4..4076db8`.
- Follow-up fixes commit: `fae2da2` (`fix(f0): validate results provenance and recheck aux fixtures`);
  this record and the closing-set SHA references are in the next commit on `main`.
- Reviewer's own checks at `4076db8`: `make preflight` → `PREFLIGHT OK`, 7 exclusion warnings,
  `negative controls: 13/13 rejected bad conditions`, exit 0; `make check TARGET=oracle
  CASES='cli.macho.hello.v1,cli.signal.sigterm.v1'` → `pass_native: 2`, exit 0; `make status` /
  `make next` → empty baseline, `ACTIVE_CLAIMS: F0-08`, `STOP: claimed units still open (F0-08)`,
  exit 2.

## Verdict

**Conditional** — "F0's artifacts, receipts and docs are largely coherent and `make preflight`/oracle
replay pass, but the evaluator has a demonstrated trust-boundary hole in `ratchet` (a hand-written
results file with no candidate run is accepted as a new pass) and the closing-set record is
incomplete." Fixes below were required before F0 could be approved.

## Defects and disposition

| # | severity | defect (reviewer) | disposition |
|---|---|---|---|
| 1 | High | `cmd_ratchet` accepted a hand-written results file with `pass_native` copying public oracle receipt hashes, `candidate_sha: null`, `evaluator_sha256: "forged"`; `ratchet --update` would persist it. Results were not validated against `evaluator_sha256`/`candidate_sha`. | Fixed in `fae2da2`: ratchet now requires `evaluator_sha256 == current evaluator digest`, `corpus_sha256` match (already), a 40-hex `candidate_sha` (and matches `--candidate-sha` when supplied); added `--launcher/--candidate-sha/--suite/--cases/--timeout-override` to ratchet so the coordinator's independent recompute runs `check` itself on the exact candidate before ratcheting (`make ratchet LAUNCHER=... CANDIDATE_SHA=...`); negative controls `forged_evaluator_digest`, `forged_null_candidate_sha`, `forged_bad_candidate_sha` added and preflight passes 17/17. Residual risk stated honestly: a `--results` file hand-written with all current digests and a valid SHA is still not cryptographically authenticated; the authoritative path is `ratchet --launcher` re-execution and independent recomputation on the exact candidate. |
| 2 | Medium | `check_runtime_candidate` re-hashed only the main fixture after the candidate run, not `aux_files` (dylibs could be substituted undetected). | Fixed: all `aux_files` re-hashed after the run; any mismatch yields `fixture_modified_or_substituted`. Negative control `aux_file_substitution` added (17/17 controls rejected). |
| 3 | Low/Medium | `fixture_sha256_after` of `None` accepted; host/cross passes needed only a public `contract_sha256` and any all-true `checks` dict; `evaluator_sha256` unchecked in results. | Fixed: runtime pass requires exact `fixture_sha256_after`; host pass requires matching `driver`, `driver_sha256` (sha256 of `tools/eval/host_cases.py`) and non-empty all-true checks; cross pass requires `source_manifest_sha256` equality; common evaluator/candidate validation in ratchet; dead `normalize` removed from pass validation. |
| 4 | Low | Closing-set and scout docs referenced `F0-independent-review.md` and the fixes commit without exact SHAs or an existing file. | Fixed: this file exists, reviewed commit `4076db8`, fixes commit `fae2da2`; `F0-closing-set.md` and `F0-scout.md` updated with exact SHAs. |
| 5 | Low | `ROADMAP.md:5` still said "F0 proposed and ready for preflight; no implementation, test receipts...". | Fixed: status paragraph updated in place to record F0 preflight completion, accepted F0-01..F0-07 and the pending owner checkpoint; the plan itself is unchanged. |
| 6 | Low | Host cases ignored `TARGET=oracle` and `required=yes` filtering; dead `normalize` variable. | Fixed: host cases filter `required == yes` and raise a clear error for `TARGET=oracle` (no oracle replay for host contracts); cross cases filter `required == yes`; dead variable removed. |

## Coverage the reviewer explicitly did not re-derive

The reviewer carried out its practical checks and read the evaluator, ledgers and records, but stated
it did not independently re-derive the provenance evidence files (`campaign/provenance/evidence/`),
the inventory counts/`scan.py --verify`, the donor-trial receipt contents, or fixture source
originality. Those remain subject to the coordinator's own verification records: `scan.py --verify`
(`verify: ok`, 1,462 raw responses checked, 418 workflow hashes checked), the recorded run IDs
(51984669813, 51985285898, 51985289454, 51987179569), and `make oracle` drift detection. This gap is
recorded, not hidden.

## Re-verification after fixes (this commit's parent)

- `make baseline FORCE=1` regenerated `campaign/baseline/baseline.json` for the changed evaluator
  digest (oracle receipts unchanged, drift check passed).
- `make preflight` → `PREFLIGHT OK`; `WARN: 7 exclusions await owner approval`; `NOTE: active claims:
  F0-08`; `NOTE: negative controls: negative controls: 17/17 rejected bad conditions`.
- `make ratchet LAUNCHER=/usr/bin/false CANDIDATE_SHA=0123... CASES=cli.macho.hello.v1` → check
  recorded `incorrect: 1`, ratchet reported `executed: 1`, `ratchet: ok`, `new_passes: 0`.
- `make check TARGET=oracle SUITE=cross CASES=build.c_project.hello.v1` → `pass_cross: 1`.
- `make check TARGET=oracle CASES='*'` → `pass_native: 42`.
- `make next` → `ACTIVE_CLAIMS: F0-08(...)`, `STOP: claimed units still open (F0-08); no unclaimed
  ready unit`, exit 2.

With defects 1–6 fixed and the re-verification above, the reviewer's conditions are met; the closing
set and owner questions in `F0-closing-set.md` stand for owner decision.
