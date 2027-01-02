# Frozen case ledger (F0-06)

This directory is the coordinator-owned, immutable-for-epoch functional corpus consumed by
`tools/eval/run.py`. Changes to the frozen case ledgers or receipts here change `corpus_sha256` and
require a new epoch and a regenerated baseline; the owner-approved `native-oracle-scope.tsv` record
below is a separate scope layer validated by `make preflight` (its entries never edit a frozen case,
manifest or oracle receipt).

- `fixtures/src/` — original small C (and two Swift) probe sources. `fixtures/build.sh` compiles them on
  the oracle host with Apple clang for `arm64-apple-macos27.0` (plus one `arm64e` binary) into
  `fixtures/bin/`, and writes deterministic malformed inputs into `fixtures/malformed/`. No Apple
  proprietary files are stored, only compiled probe binaries from our own source.
- `fixtures-manifest.tsv` — sorted `path`, `bytes`, `sha256` for every file under `fixtures/`; generated
  by `make manifest` and checked by `make preflight`.
- `runtime.tsv` — target-side cases: a fixture from `fixtures/`, argv JSON, optional env, stdin,
  normalization token and a 20 s timeout. Required columns are enforced by preflight.
  - `profile` is one of `cli`, `packaging`, `services`, `swift` (the `build` profile lives in `cross.tsv`
    because its candidate execution is a host cross-build plus guest run).
  - `kind` is `fixture`; `fixture` is relative to `fixtures/`; `aux_files`/`aux_sha256` list extra files
    staged in the same directory (for example `bin/libprobe.dylib`).
  - `normalize` currently admits only `signal_shell_exit` (a launcher reporting a child killed by signal
    N as shell exit 128+N). No other output normalization is allowed; stdout/stderr are compared by
    SHA-256 against the oracle receipt.
  - `requires_network` is `none` or `loopback`. All cases run offline except loopback sockets.
- `host.tsv` — host-side action/launcher contract cases executed by `tools/eval/host_cases.py`
  drivers: `cli_expect`, `fixture_expect`, `fixture_timeout`, `host_path_isolation`, `receipt_fields`,
  `repeated_invocation`. `spec_json` describes inputs; `expect_json` describes the expected contract.
  These report `pass_host` and cannot count as native runtime passes.
- `cross.tsv` — build-profile cases. `source_dir` is hashed into `source_manifest_sha256`;
  `build_argv_json` runs the host cross-build; the resulting Mach-O must run in the guest and on the
  native oracle. These report `pass_cross`.
- `exclusions.tsv` — enumerated native-only residuals (GUI/GPU/APFS/keychain/sandbox/virtualization/
  Rosetta/full Xcode) with reason and residual native coverage. Every entry starts `owner_approval =
  pending`; `make preflight` warns until the owner approves them. Exclusions never remove a required
  case from the ledger.
- `native-oracle-scope.tsv` — owner-approved native-oracle scope record: `case_id`, `test_id`,
  `rationale`, `owner_answer`, `manifest`, `manifest_sha256`, `oracle_receipt`,
  `oracle_receipt_sha256`. Each row names one test ID inside a frozen suite case whose candidate
  failure is accepted as native-oracle coverage; every other ID of the case stays required. The case,
  manifest and oracle receipt stay frozen and unchanged. `make preflight` rejects unknown cases, IDs
  not in the frozen manifest, host-provisioning duplicates, missing/unknown fields, duplicates,
  non-empty rationale/owner-answer requirements and oracle evidence digest mismatches. `make gate`
  reports the listed IDs in `native_oracle` alongside `host_provisioning`; removing a row reverses
  the split. See `campaign/preflight/native-oracle-split.md`.
- `oracle/index.tsv` — `case_id`, `receipt`, `sha256`, `oracle_epoch` for each recorded oracle receipt.
- `oracle/<case_id>.json` — recorded native-oracle observations: oracle epoch and identity digest,
  fixture hash, aux hashes, argv, env, stdin hash, exit code/signal and base64 stdout/stderr. Receipts
  are compared byte-for-byte on re-recording (`make oracle`) so volatile oracle behavior fails loudly.
- `fixtures/buildproj/` — the source tree for the single cross-profile case.

Oracle epoch: `darwin27.3.1-26C91` (macOS 27.3.1 build 26C91 on the Mac17,7 Apple M5 Max host; see
`probes/oracle/identity.json` and the epoch record at the end of this file). The oracle page size is
16384 while the hosted ARM Linux runners report 4096; that difference is deliberate and must be
compared, not normalized away. Epochs `darwin27.3-26C62` (F0–F3 and the first F4 freeze) and
`darwin27.3.1-26C91` (from 2026-12-29) are distinct reference epochs; the old epoch's receipts are
archived in `oracle/archive/darwin27.3-26C62/`.

Counts at F0 freeze: runtime required 42 (`cli` 35, `packaging` 4, `services` 1, `swift` 2), host
required 14, cross required 1, exclusions 7.

## Epoch record — F2 corpus change (owner-approved; see `campaign/preflight/owner-decisions.md`)

Corpus digest: `b53e8d8d…` (F0/F1) → `5f6e3a84d9aed1032f895cdedf5acad69b73ee5422bffd41c558e75eb720f9e8` (F2).
Owner approval: request `f06e3468-5136-4ff7-9927-bf75d7b472e8` (answers 2 and 3) plus the
owner-directed principal review relayed in request `7f510fc4-79bc-45ce-9746-17b36887d46c`
("Proceed with F2 including opinions 1–4"; approval basis also recorded in `campaign/approved.tsv`).

Added (all profile `cli`, gate F2, required):
- `cli.xsh.prebuilt_smoke.v1` (owner answer 2; pinned prebuilt XSH `release-cbfcff1791a41ceecc43db100081303af6355549`, MIT);
- `cli.identity.alias_policy.v1` (owner answer 3, identity policy (a));
- `cli.pagesize.query.v1`, `cli.pagesize.mmap_alignment.v1`, `cli.pagesize.mprotect_boundaries.v1`,
  `cli.pagesize.munmap_rounding.v1`, `cli.pagesize.file_mmap_tail.v1` (principal opinion 2);
- `cli.xsh.fs_workload.v1`, `cli.xsh.subprocess.v1`, `cli.xsh.concurrency.v1`,
  `cli.xsh.network.v1` (principal opinion 1).

Moved to `exclusions.tsv`: `cli.identity.uname_sysctl.v1` (owner answer 3 policy (a); exclusion
reason basis and retained oracle receipt sha256 revised after the F2 independent review — the
page-size virtualization built in F2 means the case no longer diverges; its re-admission is an
owner decision).

Counts at F2: runtime required **52** (`cli` 45, `packaging` 4, `services` 1, `swift` 2), host
required 14, cross required 1, exclusions 8 (7 F0 native residuals + 1 identity policy exclusion).
Oracle epoch unchanged: `darwin27.3-26C62`.

## Epoch record — F3 corpus change (principal-directed, request 14583b30 / principal review 6e41e7af)

Corpus digest: `f319aa37…` (F2) → F3 epoch with outbound networking cases (see `campaign/baseline/baseline.json`
for the current `corpus_sha256`). Approval: principal opinion 3 in `campaign/preflight/owner-decisions.md`
("Add explicit F3/F5 cases for DNS (non-localhost), HTTPS, cert validation and dependency download").

Added (profile `cli`, gate `F3`, required, `requires_network=outbound`, fixture `bin/net_public_probe` from
`src/net_public_probe.c`, oracle receipts recorded on the macOS oracle host 2026-12-27):
- `cli.net.dns_public.v1` — non-localhost `getaddrinfo("github.com")` plus `AI_NUMERICHOST` checks;
- `cli.net.https_cert.v1` — HTTPS GET `https://github.com/` with system trust (status 200, ssl verify 0);
- `cli.net.https_badcert.v1` — certificate validation must reject `wrong.host.badssl.com` (curl exit 60);
- `cli.net.download_pinned.v1` — download the pinned XSH release binary (23,699,056 B, sha256 `0db586ff…`)
  in the guest and verify length+SHA-256 with CommonCrypto.

Planned cross-profile cases (specified in `campaign/preflight/F3-closing-set.md`; added to `cross.tsv`
with oracle receipts by F3-02): `build.rust_mixed_proc_macro.v1`, `build.xsh_release.v1`.

Counts at F3 start: runtime required **56** (`cli` 49, `packaging` 4, `services` 1, `swift` 2), host
required 14, cross required 1 (→ 3 with the two planned cross cases), exclusions 8. Oracle epoch
unchanged: `darwin27.3-26C62`.

## Epoch record — F4 XSH revision advance and oracle epoch advance (owner-approved 2026-12-29)

Owner steering (approved by Chief of Staff; lane F4-18): qualify and merge XSH PR #1815, then
advance the frozen XSH workload revision and establish a new native oracle. `workload-xsh`
moves from `laputa-systems/xsh@cbfcff1791a41ceecc43db100081303af6355549` to
`laputa-systems/xsh@df05e890cc1d518343944e3108c311a11b852ac7` (first `origin/master` commit
containing PR #1815 `edb2fe3e1`); the source archive fixture is regenerated (`git archive
--format=tar R | gzip -n`, 23,730,669 B sha256 `8786d24b3b0d3221812372c4093e9c28d6e6aa33ef24c9bb3b2a24b26ecea89a`),
the 24 per-case manifests and the release fixture are re-frozen at the new revision
(`campaign/preflight/xsh-revision-cbfcff17-to-df05e890.md`).
The oracle epoch advances `darwin27.3-26C62` → `darwin27.3.1-26C91` (host upgraded in place;
`campaign/preflight/oracle-epoch-darwin27.3-26C91.md`); all receipts are re-recorded on the new
epoch and the old epoch's receipts are archived unedited under `oracle/archive/darwin27.3-26C62/`
(old cbfcff17 subset in `oracle/archive/cbfcff17/`). Counts and denominators are unchanged
(no case added, removed or reclassified); oracle epoch: `darwin27.3.1-26C91`.

## Epoch record — XSH-781/XSH-782 revision advance (owner-approved 2027-01-02)

Owner steering (via Chief of Staff; lane xsh781-corpus-revision): incorporate XSH-781 (`xshi`
re-enters the prompt after SIGTERM/SIGHUP) and XSH-782 (`wait_children` drops terminal
cancellation when a cancelled stage finishes) into the frozen emulation corpus through the
normal revision qualification procedure. `workload-xsh` moves from
`laputa-systems/xsh@df05e890cc1d518343944e3108c311a11b852ac7` to
`laputa-systems/xsh@c7b6006068c183d49c1b57be0e878270c2543d17` (the first `origin/master` commit
containing both fixes `a600c573c` and `9b84e4034`); the source archive fixture is regenerated
(`git archive --format=tar R | gzip -n`, 24,142,661 B sha256
`43a97c37c7e0c49b2642a789bdf7c8f6d4c87e14df5ad869688a38279cc40fca`), the 24 per-case manifests
and the release fixture are re-frozen at the new revision
(`campaign/preflight/xsh-revision-df05e890-to-c7b60060.md`); the strict-closure allowlist gains
`Hypervisor.txt` (21 `hv_*` symbols) for the new `-framework Hypervisor` link import.
The oracle epoch name stays `darwin27.3.1-26C91` (identity digest `bf30fcad…` unchanged): the
native oracle host was re-pinned from the unreachable `oracle` alias to `sentry` (same
27.3.1/26C91 build; owner answer recorded in `campaign/preflight/oracle-epoch-repin-sentry.md`).
All `xsh.suite.*`, `xsh.release.*` and `build.xsh_release.v1` receipts are re-recorded on
`sentry`; the superseded `df05e890` receipts are archived unedited under
`campaign/cases/oracle/archive/df05e890/`. Counts and denominators are unchanged (no case added,
removed or reclassified); oracle epoch: `darwin27.3.1-26C91`.
