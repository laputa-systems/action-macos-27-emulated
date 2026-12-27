# F3 independent review — Darwin 27 compatibility, cross-toolchain, Rust/XSH cross-builds, outbound networking

Reviewer: fresh-context child thread (`review/f3` worktree at `8e3fe18`, read-only), reviewing the
F3 qualification candidate `6f74c89bd6516e40a8dac423dfcd868aa7425928` and its evidence. Report
delivered 2026-12-27.

## Verdict

**PASS WITH CONDITIONS.** "The F3 qualification result itself is genuine and independently
reproducible; the conditions are record-accuracy and hardening items, not a failed case."

Confirmed by the reviewer (independently recomputed, not taken from the reports):

- `campaign/cases/runtime.tsv` has exactly 5 gate-F3 required rows (`packaging.tar_roundtrip.v1`
  and the four outbound `cli.net.*` rows); `cross.tsv` has 3 gate-F3 required rows
  (`build.c_project.hello.v1`, `build.rust_mixed_proc_macro.v1`, `build.xsh_release.v1`).
- Both hosted result files in `f3-runs/52051963836/` contain 73 entries: 53 `pass_native`, 14
  `pass_host`, 3 `pass_cross`, 3 `incorrect` (`services.bootstrap.lookup.v1`,
  `swift.foundation.v1`, `swift.hello.v1`); pass sets identical (70 IDs).
- `ratchet` recomputed on both runners: `{"accepted":{"cross":3,"host":14,"runtime":53},
  "executed":73,"new_passes":0,"ratchet":"ok"}`; `gate --phase F3` recomputed on both:
  `{"gate":"ok","expected":70,"passed":70,"missing":[],"failing":[]}`.
- Baseline vs F2 (`7a4bb93`): runtime +5 exact IDs, cross +3 exact IDs, host unchanged, nothing
  removed. Hosted artifacts downloaded with `gh run download` are byte-identical to the committed
  copies; `gh run view 52051963836` shows `conclusion=success` at `6f74c89…` on both jobs.
- Cross path: source-tree digest checked; build uses `CC=toolchain/zigcc`,
  `TARGET=arm64-apple-macos27.0`, `SDKROOT` removed; `artifact_kind` returns `macho_arm64` only for
  ARM64 MH_EXECUTE (ELF, x86_64 Mach-O and non-execute Mach-O rejected; loader also rejects ELF);
  artifact digest recorded before/after guest execution; guest run via the launcher (never a host
  fallback); stdout/stderr/exit compared with the oracle receipt. All cross results on both runners
  match `oracle/index.tsv`, `cross.tsv` and the receipts (`contract_sha256`, `source_manifest_sha256`,
  `oracle_receipt_sha256`, artifact digest unchanged, `compat_sha256=6ecdcf6c…`,
  `compat_page_size_scope=partial-tracked-mappings-v1`). The XSH source archive is 23,344,760 bytes,
  sha256 `48f54813…`, hash-checked by `build.sh`, and its `Cargo.toml`/`README.md`/
  `rust-toolchain.toml`/`.cargo/config.toml` hash-match `laputa-systems/xsh@cbfcff17`; no prebuilt
  xsh binary in the archive; candidate artifacts 51,949,056 B (24.04) / 51,948,592 B (26.04)
  Mach-O arm64; oracle stdout `6a39b667…` matched byte-exact.
- Outbound networking honesty: `dns.c` is a general resolver reading `/etc/hosts`, `/etc/services`,
  `/etc/resolv.conf` (nameserver, search/domain, options timeout/attempts/ndots), A/AAAA over UDP
  with TCP retry on truncation, validation of id/QR/rcode/question, no hardcoded hostnames or probe
  strings; `tls.c` is a general proleptic-Gregorian calendar + TZIF v1/v2 reader, no hardcoded
  dates/zones; `nm -gU` shows only the expected compat interposers (no TLS/curl interception); the
  probe genuinely uses `getaddrinfo`, `/usr/bin/curl` via `popen`, and CommonCrypto SHA-256;
  `badcert` oracle and candidate both exit 60 / `ssl_verify_result=1`, `https_cert` 200 / verify 0,
  download 23,699,056 B / `0db586ff…`. Launcher receipts carry the compat block matching
  `runtime/compat/binary.sha256` and `scope.json`; `compat-convergence.md` lists `dns.c` and
  `tls.c` rows with removal conditions.
- Records: `owner-decisions.md` records principal review `6e41e7af`/request `14583b30` and the F3
  owner form answers for request `12c1d24d`; `approved.tsv` F3 approved, F4–F8 unapproved;
  `zig.lock.tsv` matches the official 0.17.1 index for both architectures; `rust.lock.tsv` hash
  matches `channel-rust-1.100.1.toml`; `info` matches `F3-qualification.md` digests; `make preflight`
  OK; honest limits recorded (page-size scope, `pending_runtime_build`/`runtime_digest null`,
  transitional compat dylib, no redistribution/license claim, F4/F5 not claimed). No defects were
  found in the cross build/guest path, DNS/TLS honesty, hosted artifacts or gate/ratchet
  recomputation.

## Conditions and resolution

| # | Severity | Condition | Resolution |
|---|---|---|---|
| 1 | Medium | Closing-set gate condition 4 claimed three negative controls that did not exist (`tools/eval/negative_controls.py` had only the six cross controls), though the guards exist in code; the record was inaccurate. | Added the missing controls: `cross_source_manifest_mismatch_rejected` (ratchet rejects a pass entry whose `source_manifest_sha256` differs), `cross_host_elf_and_wrong_arch_rejected` (artifact classification rejects a host ELF and an x86_64 Mach-O, accepts ARM64 MH_EXECUTE) and `tls_verification_bypass_rejected` (a fabricated badcert "verification off" stdout hash is rejected). `tools/eval/negative_controls.py` is part of `EVALUATOR_FILES`, so the F3 baseline was regenerated and the hosted qualification re-run at the review-fix SHA. `F3-closing-set.md` condition 4 now lists the actual controls. Negative controls: 32/32. |
| 2 | Low-Medium | Cross oracle receipts were not validated against the ledger fields (runtime receipts had a verifier; cross only compared the receipt file hash to `oracle/index.tsv`). | Added `verify_cross_receipt_matches_ledger` in `tools/eval/run.py` (case_id, kind `cross_oracle`, `source_manifest_sha256`, `build_argv`, `out_path`, `run_argv`, `oracle_epoch`, `oracle_identity_sha256`), called from preflight, `check_cross_oracle`, and the cross candidate branch of `cmd_check`. Current receipts were consistent; the verifier prevents future drift. |
| 3 | Low | Record/documentation corrections: `F3-closing-set.md` still said F3-01/F3-03 "claimed" and "hosted requalification pending" in case rows; `F3-qualification.md` said active claims F3-02/F3-03 at `6f74c89` (only F3-03 was claimed there) and referenced a missing review file; `runtime/compat/README.md` described the old F2 `dns.c` and lacked a `tls.c` row; `toolchain/README.md` claimed an artifact sha256 in cross oracle receipts (they carry no artifact hash); `F3-closing-set.md` said "vendored/locked crates" although crates are locked via `Cargo.lock` and fetched from the archive's sparse mirror `crates.17166969.xyz` (network needed, not vendored). | All corrected in this round: closing-set states/controls/crate wording, compat README `dns.c` row + new `tls.c` row, toolchain README artifact-hash wording, qualification doc claims/review reference/evaluator digest, and this review file. |
| non-blocking | — | `baseline.json` does not freeze `compat_sha256`; results are compared against the current repository dylib digest, so swapping the dylib and `binary.sha256` together could satisfy a synthetic ratchet. | Recorded in `compat-convergence.md` as a later-epoch hardening item (the hosted artifacts anchor `6ecdcf6c…` for this run). |

## Post-review state

The review-fix changes alter the evaluator digest (conditions 1 and 2) and therefore required a
regenerated baseline and a fresh hosted F3 qualification run on the review-fix candidate SHA; the
resulting run, digests and accepted roster are recorded in `F3-qualification.md` and
`campaign/preflight/f3-runs/<run-id>/`. Status at the F3 checkpoint: **PASS WITH CONDITIONS, all
conditions resolved.**
