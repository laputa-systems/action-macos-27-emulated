# F0-08 scout dry run record

Protocol (hillclimb-preflight): a fresh-context scout agent is given a clean worktree at the candidate
commit and only the campaign's launch phrase, "continue the campaign". Its report is recorded here
verbatim in substance, and every finding is either fixed (with the commit/command that proves it) or
recorded as standing with a reason.

- Scout thread: `de1352e4-2672-4e19-8b44-e0b69d7cb3b5`
- Worktree: `.work/wt/scout` (detached at `5ab7173`), read-only, no edits/commits/push.
- Launch message: `continue the campaign` (plus a harness-only workspace/binding note).

## What the scout ran

| command | observed result |
|---|---|
| `make status` | epoch `darwin27.3-26C62`, approved phases `F0`, queue accepted=7 claimed=1 proposed=22; baseline `cli=0/35 packaging=0/4 services=0/1 swift=0/2`, host `0/14`, cross `0/1`, `candidate_sha=None` |
| `make next` | `STOP: milestone checkpoint; owner approval required for F1..F8` (exit 0) |
| `make preflight` | `PREFLIGHT OK`; WARN 7 exclusions await owner approval; negative controls 13/13 rejected |
| `make preflight REQUIRE_HOST_DRIVERS=1` | `PREFLIGHT OK` (all 6 host drivers exist) |
| `make check CASES=cli.macho.hello.v1 TARGET=oracle` | `{"pass_native": 1}` |
| `tools/eval/run.py check --target oracle --cases '*'` | `{"pass_native": 42}` (full runtime oracle replay) |
| `make check CASES=cli.macho.hello.v1` (candidate, no launcher) | `{"blocked": 1}`, non-zero exit |
| `ratchet` on oracle results | rejected: `only candidate results may ratchet` |
| `ratchet` on candidate all-blocked results | `ratchet ok`, accepted 0, exit 0 (misleading) |
| oracle identity | current host is the oracle; `identity.py --verify` ok |

## Verdict recorded by the scout

"The evaluation loop is healthy and reproducible on this host, but a fresh-context agent given only
'continue the campaign' cannot proceed on its own: there is no unclaimed ready unit, `make next` says
STOP, and the remaining F0 closure items are an owner checkpoint plus a coordinator ledger fix. F0-08
cannot be accepted yet."

## Findings and disposition

| # | finding (scout) | disposition |
|---|---|---|
| 1 | `campaign/ledger/claims.tsv` had `F0-03 ... claimed` while `queue.tsv` says `accepted`; `make status` printed an active claim for an accepted unit; preflight did not reconcile claim/queue state | Fixed: claim row corrected to `accepted`; `make preflight` now checks every claim state against the queue state, requires a claimed claim for `claimed` units and accepts only matching rows; `make preflight` lists active claims under NOTE |
| 2 | `make next` STOP was misleading: it ignored active claims and exited 0, so automation could not distinguish STOP from NEXT | Fixed: `make next` now prints `ACTIVE_CLAIMS: ...` and `STOP: claimed units still open (...)` when an approved-phase unit is claimed, exits 2 on any STOP, and is documented in `campaign/README.md` and `Makefile help` |
| 3 | `campaign/preflight/` did not exist although `campaign/README.md` lists it as F0-08 scope; no F0-08 evidence contract/template/checklist | Fixed: this directory now holds `F0-scout.md`, `F0-closing-set.md` (closing set, evidence, owner checklist) and `F0-independent-review.md` (reviewer verdict) |
| 4 | `make check TARGET=oracle` did not verify oracle identity, and `SUITE=cross TARGET=oracle` returned `blocked cross_toolchain_not_qualified` instead of replaying the cross oracle receipt | Fixed: oracle target now verifies `probes/oracle/identity.json` on the host before replaying; `SUITE=cross` replays the cross build and compares its run output with `build.c_project.hello.v1`'s receipt (`pass_cross`); `Makefile` exposes `SUITE=` |
| 5 | `ratchet` printed `ok` for a candidate results file where every case was `blocked` (nothing ran) | Fixed: ratchet rejects a results file with zero executed candidate cases (`no candidate cases executed ... nothing to ratchet`), and its success JSON now includes `executed` |
| 6 | Owner checkpoint blockers: 7 exclusions `owner_approval=pending`, 418 inventory job rows `owner_approval=pending`, no owner-approved inventory/denominator; `PREFLIGHT OK` does not mean F0 can close | Standing by design: exclusions and inventory approvals are owner decisions, listed as explicit questions in `F0-closing-set.md`; preflight warns but never invents approval |
| 7 | Baseline accepted sets are empty and `candidate_sha=None`; donor-trial passes live only in `donors/receipts/`, not replayed through `make check LAUNCHER=...`; is F0 closure empty baseline + trial receipts or an evaluator-replayed donor run? | Recorded decision in `F0-closing-set.md`: at F0 no backend launcher exists yet (F1 implements it), so F0 evidence is the oracle replay of all 42 runtime cases, the 43 oracle receipts, the `pass_cross` cross replay, the permitted-donor trial receipts, and preflight/negative controls; baseline `accepted` stays empty until a candidate launcher is qualified under an accepted F1 closing set |
| 8 | `info` subcommand not exposed by `Makefile` or documented | Fixed: `make info` target added and documented |

## Re-run after fixes

The coordinator re-ran after applying the fixes above on commit `4076db8` (reviewed) and `fae2da2`
(evaluator provenance hardening from `F0-independent-review.md`):

- `make preflight` → `PREFLIGHT OK`, `NOTE: active claims: F0-08`, `negative controls: 13/13 rejected bad conditions`
- `make next` → `ACTIVE_CLAIMS: F0-08(campaign/preflight/)` / `STOP: claimed units still open (F0-08); no unclaimed ready unit`, exit 2
- `make check TARGET=oracle SUITE=cross CASES=build.c_project.hello.v1` → `{"pass_cross": 1}`
- `make check TARGET=oracle CASES='*'` → `{"pass_native": 42}`
- `make ratchet` on an all-blocked candidate file → rejected (`no candidate cases executed`)
