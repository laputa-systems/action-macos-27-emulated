# Frozen case ledger (F0-06)

This directory is the coordinator-owned, immutable-for-epoch functional corpus consumed by
`tools/eval/run.py`. Changes to any file here change `corpus_sha256` and require a new epoch and a
regenerated baseline.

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
- `oracle/index.tsv` — `case_id`, `receipt`, `sha256`, `oracle_epoch` for each recorded oracle receipt.
- `oracle/<case_id>.json` — recorded native-oracle observations: oracle epoch and identity digest,
  fixture hash, aux hashes, argv, env, stdin hash, exit code/signal and base64 stdout/stderr. Receipts
  are compared byte-for-byte on re-recording (`make oracle`) so volatile oracle behavior fails loudly.
- `fixtures/buildproj/` — the source tree for the single cross-profile case.

Oracle epoch: `darwin27.3-26C62` (macOS 27.3 build 26C62 on the Mac17,7 Apple M5 Max host; see
`probes/oracle/identity.json`). The oracle page size is 16384 while the hosted ARM Linux runners report
4096; that difference is deliberate and must be compared, not normalized away.

Counts at F0 freeze: runtime required 42 (`cli` 35, `packaging` 4, `services` 1, `swift` 2), host
required 14, cross required 1, exclusions 7.
