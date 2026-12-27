# F3 qualification — Cross-toolchain, Rust/Zig/XSH cross-compilation, packaging and outbound networking

Milestone: F3 — Cross-toolchain and packaging. Candidate: `ec5a3ee8bcc5185c332ddeb87a5b1a6c248acdb3`
on `main` (the review-fix candidate; the first qualification run was 52051963836 at `6f74c89`).
Hosted run: **52057069605** (workflow `.github/workflows/f1-qualify.yml`, name "Hosted
qualification", `workflow_dispatch` with `phase=F3`, `profile=cli`, `diag=true`), jobs `Hosted
qualify (ubuntu-26.04-arm)` and `Hosted qualify (ubuntu-24.04-arm)`, both **success**. Gate step
(`tools/eval/run.py gate --phase F3`) passed on both runners; artifacts are in
`campaign/preflight/f3-runs/52057069605/` (results, launcher receipts, facts, diag) and
`campaign/preflight/f3-runs/52051963836/` (first run).

Owner approval: F3 owner checkpoint form answers relayed in Chief of Staff request
`12c1d24d-42b7-4de7-a2d0-e920bcd68326` ("Approve the F3 closing set as drafted"; "Pin Zig as the
initial cross-toolchain (subject to provenance verification)"; "Approve expanded F3 scope including
Rust→Darwin and XSH cross-build") and principal review `6e41e7af` via request `14583b30` (F3
approved with expanded cross-compilation scope; opinions: Rust cross-compilation drives F3, compat
dylib is transitional with a convergence plan and honest page-size scope, outbound networking cases
admitted). Recorded in `campaign/preflight/owner-decisions.md`; F3 `approved` in
`campaign/approved.tsv`. No redistribution or license-closure claim is made; the Darling
license-closure review remains the release blocker.

## Epoch and corpus at qualification

- Oracle epoch `darwin27.3-26C62`; corpus `d83b4b7f7eafca7844e32912ad734937a2ca97078100ba43b25173c117e9a635`,
  fixtures manifest `cb3148ccc94b5acfc6613da603556adf677517647fefa5b68ce0a464a1f2bf54`, evaluator
  `ecf5a0bd750cff479a03aa8c3a962208856d5a43084d71fdeb943a9a780a2e9a` (review-fix evaluator; the
  first run used `80332323…`), oracle index
  `2043db5af6523cb9264d3fbd3addeaad84bcd5918761d9dea1a32cd077455f95`; compat dylib
  `6ecdcf6cca1e922a85e01712a61b80655179684b95cba413c85dd836fda5af43` with
  `compat_page_size_scope partial-tracked-mappings-v1` (recorded in candidate results and in the
  launcher receipts' `compat` block).
- Runtime denominator **56** (`cli 49`, `packaging 4`, `services 1`, `swift 2`), host 14, cross 3
  (`build.c_project.hello.v1`, `build.rust_mixed_proc_macro.v1`, `build.xsh_release.v1`),
  exclusions 8 (7 F0 native residuals + `cli.identity.uname_sysctl.v1` under identity policy (a)).
- Baseline after this run: accepted **runtime 53, host 14, cross 3** (was 49/14/3 at run
  52046799194, 48/14/0 at F2). New accepted runtime IDs (5): `packaging.tar_roundtrip.v1`,
  `cli.net.dns_public.v1`, `cli.net.https_cert.v1`, `cli.net.https_badcert.v1`,
  `cli.net.download_pinned.v1`. New accepted cross IDs (3): `build.c_project.hello.v1`,
  `build.rust_mixed_proc_macro.v1`, `build.xsh_release.v1`.

## Hosted results (identical on both runners)

Both `ubuntu-26.04-arm` and `ubuntu-24.04-arm`: `pass_native 53`, `pass_host 14`, `pass_cross 3`,
`incorrect 3`; pass sets identical (70 passing IDs). Wrongly rejected / unsupported / delegated:
none. Remaining incorrect cases are all outside F3 (F5): `services.bootstrap.lookup.v1` (guest
timeout, exit 124), `swift.foundation.v1`, `swift.hello.v1` (stdout differs: Darling reports macOS
26.4 identity for `swift_os_major`; policy-aliased identity, F5 scope).

Ratchet recompute on the exact candidate SHA (worktree at `6f74c89`):
`ratchet --results results-ubuntu-26.04-arm.json --candidate-sha 6f74c89… --update` →
`{"accepted": {"cross": 3, "host": 14, "runtime": 53}, "baseline_updated": true}`; the 24.04 results
give `{"ratchet": "ok", "executed": 73, "accepted": {...}, "new_passes": {"cross": 0, "host": 0,
"runtime": 0}}`. Gate recompute on both runners: `{"gate": "ok", "expected": 70, "missing": [],
"failing": []}`.

## What closed F3

### Cross-profile cases (profile `build`, `pass_cross`)

Built on the Linux ARM64 runner by `toolchain/setup_cross.sh` (Zig 0.17.1 verified against
`toolchain/zig.lock.tsv`, rustup 1.100.1 and nightly-2026-11-09 with `aarch64-apple-darwin`), the
candidate cross path in `tools/eval/run.py` (`CC=toolchain/zigcc`,
`TARGET=arm64-apple-macos27.0`), artifact verified ARM64 Mach-O (`artifact_macho_verified`),
artifact digest recorded before and after guest execution, run inside the Darling guest through the
launcher, and compared byte-exact with the Mac oracle receipt:

- `build.c_project.hello.v1` — C project via `zig cc` (9.2 s / 11.0 s build+run on 24.04 / 26.04).
- `build.rust_mixed_proc_macro.v1` — Rust workspace: `build.rs` compiles a C dependency through
  Zig, a `proc-macro` crate runs on the host, binary runs in the guest (13.9 s / 18.6 s).
- `build.xsh_release.v1` — the real pinned XSH release binary (`laputa-systems/xsh@cbfcff17…`)
  cross-compiled on the Linux runner (`cargo build --release --locked --target
  aarch64-apple-darwin -p xsh --bin xsh`, Zig linker, crates from the pinned registry mirror),
  then running the frozen XSH filesystem workload script in the Darling guest byte-exact against
  the Mac oracle receipt (205 s / 320 s).
- Cross negative controls added (`tools/eval/negative_controls.py`): ELF substitution, artifact
  swap, forged stdout, forged receipt hash, hidden delegation, blocked-not-counted — 29/29 controls
  reject bad conditions.

### Packaging and outbound networking (profile `cli`, `pass_native`)

- `packaging.tar_roundtrip.v1` — root cause was an out-of-bounds `write(fd, pad, 1024)` on a
  512-byte buffer in `pkg_probe.c` (uninitialized stack bytes in the trailing zero blocks); fixed
  to two 512-byte writes, fixture rebuilt, oracle receipt re-recorded (`tar_sha256 4e40c0ed…`).
- `cli.net.dns_public.v1`, `cli.net.https_cert.v1`, `cli.net.https_badcert.v1`,
  `cli.net.download_pinned.v1` — F3-03 added an in-process DNS client in `runtime/compat/src/dns.c`
  (guest `/etc/resolv.conf`, A/AAAA over UDP with TCP fallback, search list) and time functions in
  `runtime/compat/src/tls.c` (bypass Darling's blocking `gmt_init` → `notify_register_check` →
  `bootstrap_look_up2` path that stalled TLS certificate validation). Certificate verification
  uses the guest CA bundle; nothing disables verification (`https_badcert` still rejects
  `wrong.host.badssl.com`, curl exit 60), and the pinned XSH release (23,699,056 B, sha256
  `0db586ff…`) downloads and verifies in the guest (7.8 s / 8.7 s).

### Run history

- 52046799194 at `927b10a`: pass_native 49, pass_host 14, pass_cross 3, incorrect 7 (four outbound
  + three F5); F3 gate failed only on the outbound cases.
- 52040715484 at `a5359c0`: cancelled after an evaluator hang on the first 60 s outbound timeout
  (fixed: launcher gets the row timeout, evaluator a +15 s grace plus bounded drain/kill in
  `run_process`).
- 52051963836 at `6f74c89`: pass_native 53, pass_host 14, pass_cross 3, incorrect 3; F3 gate ok
  70/70 — first qualification run (evaluator `80332323…`).
- 52057069605 at `ec5a3ee` (review fixes: added cross negative controls, cross receipt ledger
  verifier, doc corrections): pass_native 53, pass_host 14, pass_cross 3, incorrect 3; identical
  pass sets on both runners; ratchet `--update` → `{"accepted": {"cross": 3, "host": 14, "runtime":
  53}, "baseline_updated": true}`; 24.04 ratchet `ok`, executed 73, 0 new passes; gate `PHASE=F3`
  ok on both (expected 70, missing [], failing []) — the qualification run of record.

## Checks at the candidate SHA

- `make preflight`: OK, negative controls 32/32 (including the F3 cross controls, the cross
  receipt/source-manifest checks and the TLS-verification-bypass control); no active claims after
  F3-01..F3-03 were accepted.
- Independent fresh-context review: PASS WITH CONDITIONS, all resolved —
  `campaign/preflight/F3-independent-review.md`. Because conditions 1–2 changed
  `tools/eval/run.py` / `tools/eval/negative_controls.py` (both part of `EVALUATOR_FILES`), the
  baseline was regenerated and the hosted qualification re-run on the review-fix candidate; the
  final run, digests and accepted roster are recorded below.

## Known limits carried forward (not F3 blockers)

- Compat page-size virtualization stays partial (`partial-tracked-mappings-v1`): 16 KiB semantics
  apply only to interposer-tracked mappings; reported honestly in every result and receipt.
- The launcher receipt for the recorded nightly runtime reports `pending_runtime_build` /
  `runtime_digest null` (runtime artifact digests pending build; loader runs the recorded nightly
  image from the runner manifest); host qualification and runtime usability are true.
- The compat dylib remains transitional; convergence rows for `dns.c` and `tls.c` were added to
  `campaign/preflight/compat-convergence.md` with Darling-component removal conditions.
- F5 (services/launchd/XPC, Swift/Foundation), F4 (full XSH/usr suites), fleet migration, and the
  Darling license-closure review are still open.
