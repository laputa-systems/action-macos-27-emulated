# F3 closing set and owner checkpoint (draft — awaiting principal approval)

Milestone: F3 — Cross-toolchain and packaging. F2 is qualified (run 52022879817 at `42b2ddf`;
closing set passed on both `ubuntu-26.04-arm` and `ubuntu-24.04-arm`; baseline `runtime 48/52`
(`cli 45/45`, `packaging 3/4`, `services 0/1`, `swift 0/2`), `host 14/14`, `cross 0/1`; see
`F2-qualification.md`). F3 is **not started**; `campaign/approved.tsv` has F3 `unapproved`. This
document drafts the exact F3 closing set and tickets from `campaign/queue.tsv` and the frozen case
ledger at epoch `darwin27.3-26C62`; nothing here is an invented approval.

Standing owner constraints still apply: Apple-proprietary path blocked (no Apple SDK/Xcode/firmware
ingestion); no redistribution or license-closure claim (APSL/GPL legal review open); least-privilege
execution path (`DARLING_NONROOT` → `DARLING_ROOTLESS` → narrow reviewed sudo only if needed); no
host toolchain deletion; no fake success, hidden fallback, skip or weakened downstream test; no
performance work until F5; qualification failures must fail the gate.

## F3-gated cases (2, both required in the frozen ledger)

| queue unit | scope | case ID | profile / kind | state at 42b2ddf | what it needs |
|---|---|---|---|---|---|
| F3-01 / F3-02 | `toolchain/`, `qualification/artifacts/` | `build.c_project.hello.v1` | `build`, cross case (`cross.tsv`, stratum 5, gate F3) | **blocked** (`cross_toolchain_not_qualified`; evaluator has no candidate cross path) | A pinned lawful Linux-host ARM64 cross-toolchain that builds `buildproj` (host `sh src/build.sh`, CC/TARGET contract) into an ARM64 Mach-O executable, then executes the artifact inside the Darling guest and compares stdout/stderr/exit byte-exact with the oracle receipt (`buildproj_tag=buildproj-v1`, `buildproj_mix=113`, `buildproj_mix2=378`, exit 0). Oracle receipt exists (`campaign/cases/oracle/build.c_project.hello.v1.json`) and is reproducible on the Mac with `TARGET=arm64-apple-macos27.0 CC=clang sh src/build.sh` (`make check SUITE=cross TARGET=oracle`). |
| F3-02 | `qualification/artifacts/` | `packaging.tar_roundtrip.v1` | `packaging`, runtime fixture (`bin/pkg_probe tar`) | **incorrect**: only `tar_sha256` differs from oracle (`03b1636f…`; hosted `e8b16ba8…` on 26.04, `dfef0ec3…` on 24.04); `tar_bytes=3072`, entry names/sizes/FNV hashes and `roundtrip_ok=1` match | Root-cause and fix the divergence. The probe writes a deterministic ustar archive (`mtime=0`, `uid/gid=0`, fixed 512-byte header, zero padding) and hashes it with CommonCrypto `CC_SHA256` from inside the guest. Native macOS run reproduces the oracle hash. First step: capture the archive bytes and the CommonCrypto digest separately in the dev container to establish whether Darling's `write`/header bytes differ (e.g. `snprintf`/format handling) or Darling's `CommonCrypto` SHA-256 implementation differs; fix in the correct owner scope (`runtime/compat/src/` or `packaging/`) — no oracle/fixture edit, no normalization. |

Count: 2 required F3-gated cases. No denominator change is proposed for the existing frozen set:
`runtime` 52 (`cli 45`, `packaging 4`, `services 1`, `swift 2`), host 14, cross 1, exclusions 8.
Baseline at F3 start: accepted `runtime 48`, `host 14`, `cross 0`.

## F3 tickets (proposed; one worker per scope, isolated worktree from accepted SHA)

| unit | depends | owner scope | closing set / cases | acceptance (worker) |
|---|---|---|---|---|
| F3-01 | F2-06 (accepted) | `toolchain/` | Pinned lawful cross-toolchain + `build.c_project.hello.v1` (cross) | A pinned, sha256-verified Linux-host ARM64 cross-toolchain that builds the frozen `buildproj` sources (unmodified `build.sh` contract: `CC`, `TARGET=arm64-apple-macos27.0`, optional `SDKROOT`) into an ARM64 Mach-O executable; the artifact passes Mach-O inspection (`bin/pkg_probe macho out/hello_build` shows `magic=feedfacf`, `cputype=0100000c`, `filetype=2`) and runs inside the Darling guest under the candidate launcher with oracle-exact stdout/stderr/exit. No Apple SDK/Xcode/firmware content; toolchain license recorded; pinned digest in `toolchain/` (no mutable `latest` downloads). |
| F3-02 | F3-01 | `qualification/artifacts/` | `build.c_project.hello.v1` end-to-end evaluation + `packaging.tar_roundtrip.v1` | Evaluator candidate path for `cross` implemented (coordinator-owned `tools/eval/run.py`): build with the pinned toolchain, verify *the built artifact* is Mach-O ARM64 (no Linux binary substitution), execute it in the guest through the launcher, compare with the oracle receipt; `packaging.tar_roundtrip.v1` root-caused and fixed to oracle-exact stdout/stderr/exit; negative controls for cross (substituted ELF artifact, altered source tree manifest, host-run artifact instead of guest-run must fail). |

Notes for workers: owner scope paths are where new F3 files go; fixes that belong to
`runtime/compat/src/`, `runtime/loader/`, `launcher/`, `tools/eval/`, `campaign/**` are
coordinator-mediated (the coordinator splits a unit by causal failure without changing the
denominator or approval scope). Workers never edit `campaign/**`, `tools/eval/**`, `Makefile`,
baseline, corpus, evaluator, pins, fixtures or another lane's files.

## Open design question for F3-01 (owner/coordinator decision at this checkpoint)

Apple SDKs are blocked, so the cross-toolchain must be lawful and redistributable without Apple
content:

- **Option A (recommended): pinned Zig toolchain** (`zig cc -target aarch64-macos`) — single pinned
  tarball with recorded sha256, MIT licensed, bundles its own macOS libc headers and libSystem
  stubs, no Apple SDK needed; `CC="zig cc"` satisfies the frozen `build.sh` contract.
- **Option B: LLVM clang 21 (already on the runners) + `ld64.lld` + Darling-built libSystem
  stubs/sysroot** from the pinned Darling source tree (open licenses; heavier build recipe and
  more moving parts).
- **Option C**: keep the cross profile blocked and record it as an owner-approved gap (not
  recommended; F3 is the admission gate for cross-built artifact claims).

Also to decide: whether F3 adds new corpus cases (would be a new owner-approved epoch) for Rust
crate building (`rustc`/`cargo` host/target separation and proc-macros, relevant to XSH) and Zig
artifacts. The frozen F3 closing set above is only the 2 existing cases; the roadmap says Rust
host/proc-macro handling and Zig/clang "as inventory requires". Recommendation: keep F3 to the 2
frozen cases; defer Rust/Zig corpus additions to the F4/F5 checkpoints once the fleet inventory's
build-only macOS jobs are mapped (F0-01 inventory is the evidence base).

## F3 gate conditions (all required before F3 closes)

1. Baseline does not regress: all 48 accepted runtime IDs + 14 accepted host IDs still pass on both
   `ubuntu-26.04-arm` and `ubuntu-24.04-arm` (`make ratchet`, compare IDs).
2. `build.c_project.hello.v1` is `pass_cross` on both runners: built by the pinned lawful
   toolchain on the Linux host, verified Mach-O ARM64, executed inside the Darling guest, stdout/
   stderr/exit byte-exact against the oracle receipt (real-guest execution, not host execution).
3. `packaging.tar_roundtrip.v1` is `pass_native` on both runners (oracle-exact).
4. Host cases 14/14 still `pass_host`; `make preflight` OK; negative controls green, including new
   F3 controls: substituted ELF artifact built instead of Mach-O must fail, modified cross source
   tree (manifest mismatch) must fail, artifact run on the host instead of the guest must fail.
5. Evaluator recompute on the exact integrated candidate SHA (`make check --suite all` then
   `make ratchet ... --update` after a full sweep, `make gate PHASE=F3`); receipts/artifacts under
   `campaign/preflight/f3-runs/<run-id>/`; independent fresh-context review at the F3 gate.
6. No owner approval self-issued; no redistribution claim (legal review open); no performance
   work; exclusions unchanged (8).

## Not in F3

Services/launchd/XPC and Swift/Foundation (F5); XSH/usr full upstream suites (F4); headless
Ghostty/fleet (F5); speed/footprint (F6+); smaller-runner qualification (proposed later gate at
F6/F7 per the principal review opinion 4 — not an F3 gate, runtime manifest host policy unchanged).

## Owner decisions requested for F3

1. **Approve the F3 closing set** (2 F3-gated cases: `build.c_project.hello.v1` cross,
   `packaging.tar_roundtrip.v1`; tickets F3-01, F3-02; gate conditions 1–6) and allow F3-01..F3-02
   to start.
2. **Cross-toolchain choice for F3-01**: Option A pinned Zig (recommended), Option B LLVM +
   ld64.lld + Darling-built stubs, or Option C keep cross blocked as an owner-approved gap.
3. **Corpus scope for F3**: keep the 2 frozen cases (recommended), or add Rust/Zig build cases as a
   new owner-approved corpus epoch.
4. **Legal-review reminder (no decision needed now):** no redistribution or license-closure claim
   is made for Darling or any toolchain added in F3; GPL-3.0 source compliance continues for dev
   trials.
