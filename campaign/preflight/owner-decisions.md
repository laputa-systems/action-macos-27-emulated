# Owner checkpoint decisions — F0 closing set

Recorded 2026-12-26 from the owner's answers to the F0 checkpoint form, relayed by the Chief of Staff
thread `710535d1-01f9-494a-82f9-4e277d7fdd38` in work request
`b72924c2-c0b4-4c2e-a324-5f02fd83301f` (acting for the owner). Selections are quoted verbatim; where a
selection refers to an option, the option text is the one from `campaign/preflight/F0-closing-set.md`.
No answer is inferred beyond its selection.

| # | question | owner selection (verbatim) | applied where |
|---|---|---|---|
| 1 | Apple-proprietary path | "Keep blocked: no Apple/owngoal asset ingestion or redistribution; pursue the redistributable backend" | remains recorded in `campaign/provenance/`; no Apple/owngoal content ingested; F1 uses redistributable backend only |
| 2 | Default runtime | "Approve Darling as default candidate; legal review in parallel; no closure claim until review completes" | Darling default candidate for F1; legal review open; `campaign/provenance/README.md` unchanged |
| 3 | Exclusions | "Approve all 7 as native residuals" | all 7 rows in `campaign/cases/exclusions.tsv` set `owner_approval=approved` |
| 4 | Inventory / denominator | "Approve with recorded coverage gaps (unknown stays unknown)" | `campaign/inventory/` and frozen denominators accepted as basis; gaps stay recorded |
| 5 | License closure + GPL source offer | "Commission legal review; F1 dev trials OK under GPL-3.0 source compliance; no redistribution claim until review closes" | F1 dev trials permitted with GPL-3.0 source compliance; legal review remains open owner work; no redistribution claim |
| 6 | Oracle epoch and pins | "Re-pin darling/usr now" | `campaign/references.tsv` updated: darling `ed8d8f7e…` → `bc9200ec…`, usr `d9e41b76…` → `abf3d359…`; provenance delta recorded in `campaign/provenance/repin-delta.md` + `repin-delta.tsv`; oracle epoch stays `darwin27.3-26C62` (not selected for change) |
| 7 | F1 closing set | "Approve F1 closing set and start F1-01" | F1 marked `approved` in `campaign/approved.tsv`; closing set is the exact IDs in `campaign/preflight/F0-closing-set.md` question 7 (14 host + 20 F1-gated runtime = 34 cases; the form's earlier "cli.macho.* 15 + packaging 3" wording is superseded by the exact list); F1-01 claimed |

## Consequences recorded in the ledgers

- `campaign/queue.tsv`: F0-08 → `accepted`; F1-01 → `claimed`.
- `campaign/ledger/claims.tsv`: F0-08 → `accepted`; F1-01 claimed with the accepted base SHA.
- `campaign/approved.tsv`: F1 → `approved` with source this request; F2–F8 remain unapproved.
- `campaign/cases/exclusions.tsv`: all 7 rows `owner_approval=approved`; the exclusion rows remain in the
  ledger (never removed from required coverage; they document native residuals).
- `campaign/references.tsv`: darling and usr re-pinned; other rows unchanged.
- Baseline regenerated (`make baseline FORCE=1`) because `exclusions.tsv` is part of `corpus_sha256`;
  oracle receipts and evaluator are unchanged. `make preflight` re-verified.

## Standing owner constraints for F1 (carried from the answers and F0)

1. No Apple proprietary content, Apple firmware, Xcode/SDK archives, owngoal code or owngoal release
   assets are ingested, cached, redistributed or depended on. The iDroid/Apple-firmware path stays
   blocked.
2. Darling is the default redistributable candidate; GPL-3.0 source/notice obligations apply to F1 dev
   trials; no redistribution claim or license-closure claim is made until legal review completes.
3. Identity divergences (Darling reports Darwin 26.4/25E246/4K and Swift major 26 vs oracle
   27.3/26C62/16K/27) remain visible failures until the runtime reproduces oracle behavior or the
   owner records a new epoch policy; nothing is normalized away.
4. Host namespace policy stays least-privilege: `DARLING_NONROOT` first, `DARLING_ROOTLESS` if usable,
   and only a narrow, explicit, reviewed sudo exception if neither passes the corpus; no silent
   privilege escalation and no host toolchain deletion.
5. Pins must align: F1 builds/trials use the re-pinned references or record a fresh provenance delta;
   no mutable main/tag/latest dependency in the action path.
6. Final global correctness gate (F5-03, 100% across all profiles) and owner checkpoints still gate
   optimization (F6+) and migration (F7+).
