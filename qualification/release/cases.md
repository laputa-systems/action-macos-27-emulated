# F4-04 case definitions and oracle receipt policy (proposal for the coordinator)

The campaign ledgers (`campaign/cases/cross.tsv`, `campaign/cases/oracle/index.tsv`,
`campaign/cases/fixtures-manifest.tsv`) are coordinator-owned. This file lists the exact
proposed rows, argv and receipts for F4-04; values are based on the pinned archive and F3
precedent, and the artifact hashes filled in by the qualification run are in `dev-evidence.md`.

## xsh.release.pipeline.v1 — Linux-host release build + strict closure + artifact set

- Ledger: `campaign/cases/cross.tsv`, profile `build`, stratum 5, gate `F4`, driver
  `cross_build`, `source_dir = buildxsh` (same pinned archive), `required = yes`.
- Candidate (Linux runner / dev container, profile `build`):
  ```
  build_argv: ["sh", "src/build_release.sh", "{build_dir}/out"]
  ```
  where `src/build_release.sh` wraps the upstream `native_dist` recipe from pinned source and
  `toolchain/relink/strictcc` (this campaign's `qualification/release/build-release.sh` calls
  the same `cargo build --locked --profile dist -Z build-std=std -Z build-std-features=optimize_for_size
  --target aarch64-apple-darwin ...` sequence). The candidate evaluator step must, after the
  build:
  1. run `payload-from-dist.py` (strict closure audit `check-closure.py` for `xsh` and `xsht`:
     `dynamic_lookup_ordinal_imports == 0`, Security/CoreFoundation/Hypervisor/libiconv import sets equal
     the allowlists; non-zero → case `incorrect`, error `strict_closure_failed`);
  2. assemble the release artifact set from the upstream tag
     (`release-c7b6006068c183d49c1b57be0e878270c2543d17`): `xsh-<tag>-aarch64-apple-darwin`,
     `xsht-<tag>-aarch64-apple-darwin`, both `.sha256`, `core-<tag>.tar.xz` + `.sha256`,
     `xsh-<tag>-aarch64-apple-darwin.tar.xz`, `SHA256SUMS`, and check them with
     `verify-artifacts.py` (sidecars, tar uid/gid 0 / mtime 0 / mode 0755 / `xshi -> xsh`).
- Output/artifacts recorded in the candidate result: per-artifact `sha256` and `size`
  (`xsh`, `xsht`, `xsh-<tag>-aarch64-apple-darwin.tar.xz`, `core-<tag>.tar.xz`, `SHA256SUMS`),
  the closure report (`dynamic_lookup_ordinal_imports: 0`, per-library import counts) and the
  exact cargo/rustc/Zig invocations.
- Oracle receipt: none beyond the existing `build.xsh_release.v1` receipt semantics — this case
  is a property case (build succeeds with strict closure and the full artifact set exists and
  validates); the oracle side records the expected artifact-validator invariants in the task
  description, not a stdout hash. A `cross_oracle` receipt is not needed; the coordinator should
  register it as a required cross case whose pass is the closure report + artifact validation.

## xsh.release.native_hardware.v1 — exact Linux-produced artifact executed on the native Mac

- The principal requirement: the *same* Linux-produced release artifact (byte-identical sha256)
  is executed on the native Mac oracle host (this Mac, macOS 27.3 arm64, epoch
  `darwin27.3-26C62`).
- Proposed flow (coordinator applies; evaluator candidate step + Mac-hosted verification):
  1. Candidate (Linux runner): after `xsh.release.pipeline.v1` produces
     `xsh-<tag>-aarch64-apple-darwin`, record its `sha256`/`size` in the candidate results and
     upload it as a result artifact (e.g. `xsh-release-aarch64-apple-darwin`).
  2. Oracle host (Mac): receipt step downloads the exact candidate artifact, checks its sha256
     equals the candidate-recorded hash, and runs it:
     ```
     ./xsh-release-<tag>-aarch64-apple-darwin --version
     ./xsh-release-<tag>-aarch64-apple-darwin <workload.xsh>     # F3 frozen workload
     ./xsh-release-<tag>-aarch64-apple-darwin --startup
     ./xshi --no-config -c "echo ok"   # xshi symlink -> xsh, per release smoke
     ```
     recording a receipt (`kind: release_native`): `artifact_sha256`, `artifact_size`, `exit_code`,
     `stdout_sha256`, `stderr_sha256`, `argv`, `oracle_epoch`, `oracle_identity_sha256`, and the
     full stdout. This is not a `make oracle` re-record of the runtime/cross suites; it is a new
     receipt kind that `tools/eval/run.py` should validate by the same identity/epoch rules and by
     `artifact_sha256` equality with the candidate record.
  3. Gate: the Linux candidate's artifact hash must equal the hash the Mac executed, and the
     workload stdout must equal `build.xsh_release.v1`'s oracle stdout
     (`6a39b667df3b57d6678e34a16922c4d48e419f88bbcb06e1b0c2470411fae82b`).
- Oracle receipt location: `campaign/cases/oracle/xsh.release.native_hardware.v1.json`
  (recorded only on the Mac oracle host; deterministic given the artifact, so re-recording the
  same artifact is stable).

## xsh.release.parity.v1 — release artifact in guest and on native hardware, identical outputs

- Candidate (Linux runner): run the strict-closure release `xsh` in the Darling guest through the
  launcher (`launcher/macos27 run --timeout N -- ./xsh <workload>`) with the same frozen
  workload script as F3 `build.xsh_release.v1` (`campaign/cases/fixtures/buildxsh/workload.xsh`,
  sha256 `6c033257a7997f9b8ba8da4ec1f87cf00b9728d06db0e3b0ee27619585c91a90`, identical to
  `campaign/cases/fixtures/src/xsh_fs_workload.xsh`), plus `--startup` and
  `xshi --no-config -c "echo ok"`, compare stdout/stderr/exit against the Mac receipt from
  `xsh.release.native_hardware.v1` (or the F3 cross oracle receipt `build.xsh_release.v1`,
  stdout sha256 `6a39b667df3b57d6678e34a16922c4d48e419f88bbcb06e1b0c2470411fae82b`).
- `workload.xsh` sha256 verification: `6c033257...` (same as `xsh_fs_workload.xsh`).
- Oracle receipt: reuse `campaign/cases/oracle/build.xsh_release.v1.json` (cross_oracle; its
  `run_argv ["./out/workload.xsh"]`, stdout sha256 `6a39b667...`), or a new
  `xsh.release.parity.v1.json` recorded on the Mac with the release artifact — the coordinator
  should pick one; reuse keeps a single workload oracle.

## Evaluator/receipt notes for the coordinator

- All three cases belong to profile `build`, gate `F4`, required `yes`.
- `xsh.release.pipeline.v1` should fail (status `incorrect`, error `strict_closure_failed`) when
  `check-closure.py` reports any dynamic-lookup/unresolved import or any import outside the
  allowlists; the negative controls in `toolchain/relink/test-negative.sh` are the required
  guard (optionally also added to `tools/eval/negative_controls.py` as a build-level control).
- `xsh.release.native_hardware.v1` cannot be decided on the Linux runner alone: it needs the
  Mac-hosted receipt step described above (artifact upload → Mac download+execute → receipt
  compared on candidate SHA). If the coordinator wants it wholly in the runner gate, the
  receipt step must be scheduled as a separate Mac-hosted job and its receipt hash included in
  the candidate result.
- The 26-existing `make oracle` flow records runtime rows on the Mac; these cases need no new
  runtime row (they are `build` profile cross cases). A new `release_native` receipt kind is
  proposed rather than overloading `runtime` rows with an opaque 23-52 MB binary fixture.
