# Coordinator patches for F4-04 (files outside this lane's owned paths)

This lane owns `qualification/release/` and `toolchain/relink/` only. The changes below are
proposed exact patches for the coordinator to apply to `toolchain/zigcc` and
`campaign/cases/fixtures/buildxsh/`.

## 1. `toolchain/zigcc`: strict-symbol-closure mode

Bring-up stays as is (`-Wl,-undefined,dynamic_lookup`) for non-release exploratory builds.
Release/qualification links set `ZIGCC_STRICT=1`; the wrapper then hands the same argv to
`toolchain/relink/strictcc` (which passes `-Wl,-undefined,error`, uses the allowlist TBD stubs
in `toolchain/relink/stubs/` generated from `toolchain/relink/symbols/*.txt`, and refuses any
`-Wl,-undefined,dynamic_lookup`), so the permissive flag cannot leak into a release link.

Patch `toolchain/zigcc` (insert after the `stubs=...` assignment, before `normalize_target`):

```diff
 stubs="$here/darwin-stubs"
+# Strict release linking (F4-04): -Wl,-undefined,error with explicit per-library
+# symbol allowlists in relink/symbols, never blanket -undefined,dynamic_lookup.
+if [ "${ZIGCC_STRICT:-0}" = "1" ]; then
+    ZIG="$zig" exec sh "$here/relink/strictcc" "$@"
+fi
```

(`relink/strictcc` reads `ZIG` and `RELINK_STUBS` from the environment and performs the same
target normalization; `RELINK_STUBS` defaults to `<relink>/stubs`.)

## 2. `campaign/cases/fixtures/buildxsh/build.sh`: upstream production release recipe

The F3 script (`cargo build --release --locked --target aarch64-apple-darwin -p xsh --bin xsh`,
default features, no upstream flags, single `xsh`) must become the upstream `dev/dist.xsh`
`native_dist` sequence with the strict linker. The full recipe is
`qualification/release/build-release.sh`; call it from `build.sh` after verifying the pinned
archive and extracting, e.g.:

```sh
tar -xzf "$archive" -C "$work"
src="$work"
relink="$here/../../../../toolchain/relink"
ZIG="${ZIG:-zig}" sh "$here/../../../../qualification/release/build-release.sh" "$src" "$relink"
# upstream artifacts: src/target/aarch64-apple-darwin/dist/{xsh,xsht,xshi->xsh}
cp "$src/target/aarch64-apple-darwin/dist/xsh" "$out"
cp "$here/workload.xsh" "$(dirname -- "$out")/workload.xsh"
```

(`build-release.sh` invokes `toolchain/relink/strictcc` directly; the `ZIGCC_STRICT` patch above
is for other callers that go through `toolchain/zigcc`.)

with `build-timeout` raised (upstream dist build; the case row's `build_timeout_sec` should be
5400 s). `qualification/release/run-case.py` already runs the build + closure + packaging +
verification for the ledger cases; the coordinator can either keep `buildxsh/build.sh` for the
F3 `build.xsh_release.v1` case unchanged (recommended: do not mutate an accepted F3 case fixture)
and add the F4 cases through `run-case.py` with `runner = release_suite`, or add a separate
`campaign/cases/fixtures/buildxsh_release/` fixture. Do not change the accepted F3 case's
`source_manifest_sha256` without re-recording its receipt.

## 3. `toolchain/relink` allowlists (if a dependency change introduces new imports)

The strict link fails with `undefined symbol: _<name>` for any symbol not in
`toolchain/relink/symbols/{Security,CoreFoundation,libiconv}.txt`. Add the symbol to the owning
library's list, run `python3 toolchain/relink/gen-stubs.py`, and keep `gen-stubs.py --check`
green (the oracle `xsh.release.pipeline.v1` asserts the counts/digests and stub agreement).

## 4. Oracle receipts and evaluator wiring (proposal, see cases.md)

- `campaign/cases/suite.tsv` rows with `runner = release_suite`:
  - `xsh.release.pipeline.v1`: `candidate_argv = python3 qualification/release/run-case.py --case xsh.release.pipeline.v1 --target candidate --work-dir {workdir}/release-build --out {out}`;
    `oracle_argv = python3 qualification/release/run-case.py --case xsh.release.pipeline.v1 --target oracle --out {out}`
    (Mac only; asserts pinned policy invariants and allowlist digests; no rebuild).
  - `xsh.release.native_hardware.v1`:
    oracle (Mac, once per artifact): `python3 qualification/release/run-case.py --case xsh.release.native_hardware.v1 --target oracle --artifact <path-to-copied-linux-artifact> --work-dir {workdir} --out {out} --receipt campaign/cases/oracle/xsh.release.native_hardware.v1.json`
    then commit the receipt (`artifact_sha256`, `artifact_size`, workload/--startup/xshi outputs).
    candidate (Linux): `python3 qualification/release/run-case.py --case xsh.release.native_hardware.v1 --target candidate --work-dir {workdir}/release-build --out {out}`
    (rebuilds/reuses the cached build, requires built `xsh` sha256 == receipt `artifact_sha256`
    and stdout hashes equal; `incorrect` otherwise).
  - `xsh.release.parity.v1`:
    candidate: `python3 qualification/release/run-case.py --case xsh.release.parity.v1 --target candidate --work-dir {workdir}/release-build --launcher {launcher} --runtime-root {runtime_root} --out {out}`
    (guest run of the built strict artifact: workload + `--startup` + xshi smoke; compares with
    `build.xsh_release.v1` oracle stdout hash `6a39b667…` and the native_hardware receipt);
    oracle (Mac): `python3 qualification/release/run-case.py --case xsh.release.parity.v1 --target oracle --out {out}`.
- The native_hardware receipt needs a new kind (`release_native`, schema
  `action-macos-27.release-receipt.v1`); `tools/eval/run.py` should accept it with the same
  oracle identity/epoch checks and require `artifact_sha256` equality on the candidate side.
- The artifact transfer is the coordinator's step: candidate uploads
  `xsh-release-<sha>-aarch64-apple-darwin` (and its sha256) as an artifact; the Mac receipt step
  downloads it and checks the hash before running.
- Note on the F3 accepted fixture: keep `build.xsh_release.v1` unchanged (it is a frozen F3
  case); adding the strict mode only to the F4 cases avoids mutating an accepted case.
