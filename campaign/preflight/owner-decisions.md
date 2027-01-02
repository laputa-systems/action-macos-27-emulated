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

## F2 checkpoint decisions (owner answers, 2026-12-26)

Recorded from the owner's answers to the F2 checkpoint form, relayed by the Chief of Staff thread
`710535d1-01f9-494a-82f9-4e277d7fdd38` in work request
`f06e3468-5136-4ff7-9927-bf75d7b472e8` (acting for the owner). Selections are quoted verbatim.

| # | question | owner selection (verbatim) | applied where |
|---|---|---|---|
| 1 | F2 closing set | "Approve the F2 closing set (18 cases + optional XSH smoke) and start F2-01..F2-05" | F2 marked `approved` in `campaign/approved.tsv`; F2-01..F2-05 claimed; F2-06 remains its own unit depending on F2-01..F2-05 |
| 2 | XSH prebuilt smoke case | "Approve adding `cli.xsh.prebuilt_smoke.v1` to the corpus (cli 35→36, runtime 42→43)" | owner-approved epoch change: `cli.xsh.prebuilt_smoke.v1` added (pinned `laputa-systems/xsh@cbfcff1791a41ceecc43db100081303af6355549` release `release-cbfcff1791a41ceecc43db100081303af6355549` aarch64-apple-darwin, sha256 `0db586ffe6fbbbacc0f62fecd6e3d9581bf3a9fc08887db243a33e68f972595b`, MIT); oracle receipt on the Mac; see `campaign/cases/README.md` epoch record |
| 3 | Identity policy | "(a) Explicit documented runtime identity aliasing to Darwin 27 epoch (keep real 4K page size unless 16K emulation is separately built/tested)" | policy (a) recorded below; `cli.identity.uname_sysctl.v1` moved to owner-approved exclusions as the policy-acknowledged page-size divergence; new exact case `cli.identity.alias_policy.v1` covers the aliased identity fields on the Mac oracle receipt |

### Identity policy (a) — explicit recorded policy (owner answer 3; wording revised per principal review)

Principal review steering (request `7f510fc4-79bc-45ce-9746-17b36887d46c`, recorded below) adjusted
the wording: identity aliasing is a recorded compatibility policy, **not** a claim of Darwin 27 page
semantics or full Darwin 27 equivalence.

- **Identity fields** (`uname` sysname/release/machine, `sysctlbyname` `kern.ostype`,
  `kern.osproductversion`, `kern.osversion`) may be aliased by the runtime to the target Darwin 27
  epoch (`Darwin`, `27.3.0`, `arm64`, `27.3`, `26C62`). This is an explicit, documented compatibility
  policy, tested byte-exact by `cli.identity.alias_policy.v1` against its Mac oracle receipt. The
  policy is visible in that case's outcome/receipt: it is a **policy-aliased identity** record.
- **Page-size virtualization (16 KiB guest page semantics) was built as an explicit F2 engineering
  objective** (principal opinion 2). The original wording ("page size stays the real 4K Linux host
  page until a 16K emulation is separately built and tested") described the state at the start of
  F2. During F2 the coordinator implemented the virtualization in `runtime/compat/src/identity.c`
  (reports `hw.pagesize`, `getpagesize`, `sysconf(_SC_PAGESIZE)` = 16384) and
  `runtime/compat/src/pagesize.c` (16 KiB guest `mmap`/`mprotect`/`munmap` alignment, rounding and
  file-mapping tail semantics; Darwin `SIGBUS` for protection faults). Five differential cases
  (`cli.pagesize.query.v1`, `cli.pagesize.mmap_alignment.v1`,
  `cli.pagesize.mprotect_boundaries.v1`, `cli.pagesize.munmap_rounding.v1`,
  `cli.pagesize.file_mmap_tail.v1`) were added under this epoch and pass `pass_native` on both
  hosted runners. The virtualization is **partial and explicitly bounded**: the 16 KiB rules apply
  only to mappings created through the compat `mmap`; host pages remain 4 KiB; mappings made before
  the layer loads or through other interfaces keep host 4 KiB behavior; the zero-fill tail overlay
  is anonymous so writes through a writable `MAP_SHARED` mapping into that tail are not persisted
  (`runtime/fs/README.md`). It is **not** a claim of full Darwin 27 page semantics.
- **Consequence for the combined case `cli.identity.uname_sysctl.v1`**: it was moved to
  `campaign/cases/exclusions.tsv` with `owner_approval=approved` (owner answer 3) on the stated
  basis of "page-size divergence under policy (a)". That basis is now superseded: with the identity
  fields aliased and the 16 KiB page-size virtualization in place, the combined probe's fields
  would all match its oracle receipt, and the exclusion rests on the owner's earlier policy
  decision rather than on a current divergence. The exclusion is left in place (re-admitting the
  case would change the denominator, which needs a fresh owner approval — not self-approved); the
  owner's revisit of this disposition is requested at the F2 checkpoint. The retained oracle
  receipt's sha256 is recorded in the exclusion row. The oracle receipt itself is never edited.
- The five `cli.pagesize.*` differential cases are the contract for the virtualization; they are
  not normalized or waived. `cli.identity.alias_policy.v1` remains the exact contract for the
  aliased identity fields only.

## Principal review steering for F2+ (2026-12-26)

Relayed by the Chief of Staff in work request `7f510fc4-79bc-45ce-9746-17b36887d46c` (~21:40Z), after
the F1 qualification report. Verdict: F1 complete and qualified on actual GitHub-hosted ARM64
runners; gaps recorded. Strong opinions quoted verbatim:

- Principal concern: "My principal concern is that the current corpus is much smaller than the eventual fleet compatibility surface. We should expand it through real downstream workloads before declaring global correctness and entering optimization."
- Opinion 1 (run real XSH immediately): approve adding the pinned prebuilt Darwin XSH binary to the corpus; "GO BEYOND A HELLO-WORLD SCRIPT — run representative filesystem, subprocess, concurrency and networking workloads... add real XSH workload cases (fs, subprocess, concurrency, networking) — propose them in the F2/F4 scope (F4 is XSH end-to-end per roadmap); start with a small set under the approved policy/epoch and record exact IDs."
- Opinion 2 (implement genuine 16 KiB guest page semantics): "Both GitHub ARM runners have 4 KiB host pages. Darling also currently exposes macOS 26.4 identity. Do not simply change version strings and pretend we have Darwin 27. I would make page-size virtualization an explicit engineering objective, with differential tests for mmap, alignment, protection boundaries and unmapping." Keep the owner-approved identity aliasing as documented policy, "but do NOT claim Darwin 27 equivalence by strings alone — page-size virtualization (16 KiB guest semantics) becomes an explicit F2/F3 engineering objective with differential tests (mmap, alignment, protection boundaries, unmapping); until then record the identity case as a policy-aliased identity with page-size divergence, not as a pass that implies full Darwin 27 semantics. Revisit the identity policy wording accordingly."
- Opinion 3 (make qualification failures actually fail CI): `continue-on-error: true` on the evaluator in `.github/workflows/f1-qualify.yml` "without a subsequent explicit milestone gate — fix this BEFORE F2 qualification (the evaluator step must fail the job on any closing-set failure, or a subsequent explicit gate must fail)."
- Opinion 4 (don't lose sight of cheap runners): the runtime manifest requires 16 GB RAM and 20 GB free disk — "acceptable for initial development, but keep smaller-host qualification in the campaign's eventual acceptance criteria (propose smaller-runner config as an explicit later gate)."
- Also: expand the corpus through real downstream workloads before declaring global correctness/entering optimization; Darling redistribution license review remains open.

### How the principal review is applied

| opinion | application |
|---|---|
| 1 | Four XSH workload cases added to the frozen corpus under this F2 corpus epoch (profile `cli`, gate F2): `cli.xsh.fs_workload.v1`, `cli.xsh.subprocess.v1`, `cli.xsh.concurrency.v1`, `cli.xsh.network.v1`. Each runs a deterministic XSH script on the pinned prebuilt XSH binary (see the F2 corpus epoch record below) with a Mac oracle receipt; F4 keeps the full upstream XSH suite. |
| 2 | Identity policy wording revised above (aliasing is policy, not a Darwin 27 page-semantics claim); page-size virtualization is an explicit F2/F3 objective with five differential cases (`cli.pagesize.*`, gate F2) and Mac oracle receipts; identity stays a policy-aliased identity with page-size divergence, not a pass implying full Darwin 27 semantics. |
| 3 | `.github/workflows/f1-qualify.yml` renamed in display ("Hosted qualification") and given a `phase` input: the full-sweep evaluator step still gathers evidence (`continue-on-error: true`), followed by a mandatory `Gate closing set` step (`tools/eval/run.py gate --phase "$PHASE" --results ... --candidate-sha ...`, NO `continue-on-error`) that exits non-zero when any baseline-accepted or phase-gated case is missing or not a valid passing result. `make gate` exposes the same check; two negative controls (`gate_rejects_failing_closing_set`, `gate_rejects_stale_corpus`) prove it fails closed. |
| 4 | Smaller-runner qualification (2 vCPU / 8 GiB / 14 GB class from the ROADMAP post-correctness targets) is recorded in `F2-closing-set.md` as a proposed later gate for owner approval; it is not an F2 gate and the runtime manifest host policy is unchanged now. |

## F2 corpus epoch record (owner answers 2 and 3; principal review direction)

Old epoch corpus (`corpus_sha256 b53e8d8d…`): runtime required 42 (`cli` 35, `packaging` 4,
`services` 1, `swift` 2), host 14, cross 1, exclusions 7.

Final F2 epoch corpus (`campaign/cases/README.md` epoch record; `corpus_sha256 5f6e3a84…`):
- added `cli.xsh.prebuilt_smoke.v1` (cli +1, gate F2) — owner answer 2;
- added `cli.identity.alias_policy.v1` (cli +1, gate F2) — owner answer 3 policy (a);
- added `cli.pagesize.query.v1`, `cli.pagesize.mmap_alignment.v1`, `cli.pagesize.mprotect_boundaries.v1`, `cli.pagesize.munmap_rounding.v1`, `cli.pagesize.file_mmap_tail.v1` (cli +5, gate F2) — principal review opinion 2 relayed by the Chief of Staff in request `7f510fc4-79bc-45ce-9746-17b36887d46c` ("make page-size virtualization an explicit engineering objective, with differential tests for mmap, alignment, protection boundaries and unmapping"), directed with "Proceed with F2 including opinions 1–4";
- added `cli.xsh.fs_workload.v1`, `cli.xsh.subprocess.v1`, `cli.xsh.concurrency.v1`, `cli.xsh.network.v1` (cli +4, gate F2) — principal review opinion 1 in the same request ("GO BEYOND A HELLO-WORLD SCRIPT — run representative filesystem, subprocess, concurrency and networking workloads... add real XSH workload cases (fs, subprocess, concurrency, networking)");
- moved `cli.identity.uname_sysctl.v1` from required runtime to `exclusions.tsv` (cli −1) — owner answer 3 policy (a); reason basis revised per the F2 independent review (see the identity policy section above).

Result: runtime required **52** (`cli` 45, `packaging` 4, `services` 1, `swift` 2), host 14, cross 1,
exclusions 8. All previously accepted IDs are unchanged (identity was never accepted);
baseline regenerated by the evaluator preserving the accepted roster (start of F2: runtime 35,
host 14, cross 0; after F2 qualification: runtime 48, host 14, cross 0).

## F3 approval and principal review (2026-12-27)

Relayed by the Chief of Staff in work request `14583b30-7d46-4826-affd-0a4d14871ba0` (principal
review request `6e41e7af`, ~01:05Z, at HEAD `e32bd8e`).

F2 verdict: "Yes. Particularly with XSH. ... We have crossed an important feasibility threshold. ...
increasingly bullish on this project." All four prior steering points confirmed acted on (five real
XSH workloads, five 16 KiB page differential tests, mandatory CI qualification gate, PTY/DNS fixes,
smaller runners deferred to F6/F7, cross-compilation next).

**F3 approval (verbatim):** "F3 is awaiting approval. I would approve it with the expanded
cross-compilation scope above." → F3 recorded `approved` in `campaign/approved.tsv`; F3-01 claimed.

**Principal opinions adopted in F3 (verbatim quotes):**

1. **Bring Rust cross-compilation into F3 (not deferred to F4):** "I disagree with the proposed F3
   closing set deferring Rust qualification until F4. Use pinned Zig as the initial cross-toolchain,
   subject to provenance verification, but immediately establish: Rust-to-Darwin
   cross-compilation; Cargo build scripts and proc-macro host/target separation; C dependencies
   compiled through Zig; A REAL CROSS-BUILT XSH RELEASE BINARY, EXECUTED UNDER DARLING AND ON THE
   NATIVE MAC ORACLE. A synthetic C project is insufficient to establish the toolchain architecture
   we actually need. XSH should drive it." → F3 closing set updated with `build.rust_mixed_proc_macro.v1`
   (Rust crate with build script + proc-macro + C dependency through Zig) and `build.xsh_release.v1`
   (cross-built XSH release binary run under Darling and on the native Mac oracle); pinned Zig
   provenance in `toolchain/zig.lock.tsv` and `toolchain/README.md`.
2. **Treat the compatibility dylib as transitional infrastructure:** "DYLD_INSERT_LIBRARIES +
   DYLD_FORCE_FLAT_NAMESPACE is productive now but fragile as a permanent foundation; important
   semantic fixes should eventually migrate into the appropriate Darling components. In particular,
   16 KiB page semantics currently apply only to mappings tracked by the interposer, not all guest
   memory — 'reporting 16 KiB globally while some mappings retain 4 KiB semantics remains a
   correctness risk.' No immediate rewrite, but establish a clear convergence plan (document in the
   roadmap/preflight) and make the page-size scope honest in the receipts." →
   `campaign/preflight/compat-convergence.md`; receipts carry the compat digest and an explicit
   page-size scope statement.
3. **Qualify genuine outbound networking:** "localhost works, but non-localhost hostname resolution
   can hang per the independent review. For CI, DNS, HTTPS, certificate validation and dependency
   downloads are fundamental — 'admit those cases explicitly rather than let the five passing XSH
   workloads create an overly optimistic picture.' Add explicit F3/F5 cases for DNS (non-localhost),
   HTTPS, cert validation and dependency download." → four explicit F3-gated runtime cases added:
   `cli.net.dns_public.v1`, `cli.net.https_cert.v1`, `cli.net.https_badcert.v1`,
   `cli.net.download_pinned.v1` (see `F3-closing-set.md` and the F3 corpus epoch record below); unit
   F3-03 tracks the runtime work to make them pass.

Also carried forward: the Darling license-closure review remains a release blocker; no fleet
workflows migrated yet; push harder on real downstream workloads.

### F3 corpus epoch change (principal-directed, request 14583b30)

- added `cli.net.dns_public.v1`, `cli.net.https_cert.v1`, `cli.net.https_badcert.v1`,
  `cli.net.download_pinned.v1` (profile `cli`, gate `F3`, required; `requires_network=outbound`) —
  principal opinion 3;
- cross-profile cases `build.rust_mixed_proc_macro.v1` and `build.xsh_release.v1` are specified in
  `F3-closing-set.md` and added to `cross.tsv` by F3-02 once their oracle receipts can be recorded
  (they need the pinned Rust/Zig toolchain in the oracle build path); the F0 cross case
  `build.c_project.hello.v1` remains required.

Result at F3 start: runtime required 52 + 4 outbound = **56** (`cli` 49, `packaging` 4,
`services` 1, `swift` 2), host 14, cross 1 (→ 3 when the two cross cases are recorded), exclusions 8.

## F3 checkpoint form — owner answers (verbatim, 2026-12-27)

Relayed in Chief of Staff work request `12c1d24d-42b7-4de7-a2d0-e920bcd68326` (verbatim selections):

1. "Approve the F3 closing set as drafted" (C cross-build, Mach-O validation, packaging, tar roundtrip,
   real cross-built XSH executed under Darling and on the native Mac oracle).
2. "Pin Zig as the initial cross-toolchain (subject to provenance verification)".
3. "Approve expanded F3 scope including Rust→Darwin and XSH cross-build" — add Rust→Darwin
   cross-compilation (cargo build scripts and proc-macro host/target separation, C deps via Zig, and
   a real cross-built XSH release binary executed under Darling and on the native Mac oracle) to the
   F3 closing set; a synthetic C project is insufficient.

Recorded consequence: `campaign/approved.tsv` F3 `approved` (source updated with this request);
`campaign/preflight/F3-closing-set.md` carries the expanded closing set (runtime `packaging.tar_roundtrip.v1`
+ outbound `cli.net.{dns_public,https_cert,https_badcert,download_pinned}.v1`; cross
`build.c_project.hello.v1`, `build.rust_mixed_proc_macro.v1`, `build.xsh_release.v1`); Zig provenance pin in
`toolchain/zig.lock.tsv` (verified 2026-12-27); Rust target pin in `toolchain/rust.lock.tsv`.

Steering carried: (1) Rust cross-compilation drives F3; (2) the Darwin 27 compat dylib is transitional —
convergence plan in `campaign/preflight/compat-convergence.md`, page-size claims limited to
interposer-tracked mappings (`runtime/compat/scope.json`, receipts carry `compat_page_size_scope`);
(3) genuine outbound networking cases admitted (`cli.net.*` outbound, unit F3-03).
The Darling license-closure review remains the release blocker.

## F4 checkpoint form — owner answers (verbatim, 2026-12-27)

Relayed in Chief of Staff work request `1de46ab6-e29a-4cfe-8329-269685e0d358` (verbatim selections):

1. "Approve the F4 closing set and start F4-01..F4-02" (gate as drafted: F3 baseline no regression on
   both ARM runners, every frozen upstream test ID matches the native Mac oracle, suites replayed
   unchanged, preflight/negative controls, independent review, no redistribution claim).
2. "(A) One ledger case per upstream Rust test binary plus grouped XSH .xsh script suites, with
   complete per-test ID manifests frozen and recorded".
3. "(A) All four usr.suite.* cases (usr-hook test+build, notices via pinned XSH bootstrap,
   fresh-home sync, library bootstrap)".
4. "(A) Keep the workload-xsh pin cbfcff17 (usr's own bootstrap/xsh-runtime.lock release 52c07fa is
   only downloaded by F4-02, as usr CI does)".
5. "(A) Split F4 qualification into sharded matrix jobs (per suite group) with a 90-minute per-job
   cap and one workflow run per candidate SHA, on both ARM runners".
6. "Update the usr pin to the current usr head when F4 starts (with reviewer sign-off)" — refresh
   fleet-tools to the current usr main head, record the provenance delta (reviewer sign-off), verify
   the pin.

Recorded consequences: `campaign/approved.tsv` F4 `approved` (source updated with this request);
`campaign/references.tsv` `fleet-tools` refreshed `abf3d359…` → `99ad59773c5ddd86c25909697e6512c576168c53`
(usr main head at 2026-12-27T04:19:16Z, GitHub API `verified=true`, ahead_by=86, 128 files changed,
`LICENSE`/`LICENSING.md` blobs unchanged; provenance delta in
`campaign/provenance/repin-delta-f4.md` / `repin-delta-f4.tsv`, reviewer sign-off recorded);
`workload-xsh` stays `cbfcff17…`; F4-01 and F4-02 claimed; F4 closing set updated
(`campaign/preflight/F4-closing-set.md`: exact case IDs and per-test ID manifests, sharded matrix
plan with 90-minute per-job cap).

Standing constraints carried: suites replayed unchanged (no test/oracle mutation), no fake success,
compat convergence rows for any new interposer, no redistribution claim (Darling license-closure
review is the release blocker), F5/F6 not started, qualification failures must fail the gate.

## Owner direction: Darling fork, upstreaming and usr-sync scope (2026-12-27)

Relayed in Chief of Staff work request `d23a5cf5-c731-4bc8-8f53-6470c3d19a25` (acts for the owner);
supersedes the earlier "build our own pinned Darling fork" direction.

Owner: "We should get it fleet-compliant (use buildlib, kache, etc.) and get our patches in there
(if still applicable) then pin tip of our fork to our action."

- Fork: `https://github.com/laputa-systems/darling` (fork of `darlinghq/darling`), master tip
  `20a5aba22f89967c98f9ef36e20176e068d9ad5e` (2,554 commits ahead of the recorded nightly runtime
  source `4f16480bc4`; manifest pin `bc9200ec` unchanged until qualified). Recorded as
  `open-runtime-fork` in `campaign/references.tsv`.
- Principal review 15618547 on F4 (HEAD `ec11e50`): substantial progress; ratchet accepted 0/31
  groups so far; F4-03 accepted; F4-04 release pipeline passing (strict, 0 dynamic-lookup, exact
  Linux artifact run on Apple hardware); usr library bootstrap & hook notices passing; XSH spec
  scripts passing; stdlib partial (1,149 pass/39 fail/213 skip); xshi_parity 368/377 failing; usr
  sync 48 applied/6 failed (Homebrew, Ghostty DMG, GUI-domain launchd, Bun Apple frameworks,
  desktop installers).

Steering point 1 (now via the fork): "Keep Darling. Own the integration. Upstream the fixes. Avoid
a permanent fork." — qualify a newer upstream Darling revision against the existing corpus (compare
exact passing IDs, regressions, don't blindly upgrade); submit general-purpose fixes upstream
(minimal repros + native Mac oracle tests, follow Darling's contribution/AI policy); maintain
temporary downstream patches only when necessary, each with an upstream issue/PR and removal
condition; eventually eliminate the injected compatibility dylib via upstream fixes; keep
cross-compilation independent of Darling so builds keep working if runtime compatibility regresses.
The launchd patch (F4-03) is the first upstream contribution candidate — check whether upstream
20a5aba already fixed it (pre-check: `src/launchd/src/runtime.c` `do_file_init` now tests
`bootstrap_port == MACH_PORT_NULL` with `DARLING_NONROOT`, so the per-user launchd fix appears
present; qualified in F4-10). Use Darling's component-selective CMake builds
(core/system/cli/cli_dev/stock) — find the smallest upstream-supported component closure that
satisfies the fleet.

Steering point 2: reconsider whether full `usr sync` belongs in the mandatory emulation surface:
separate Darwin CLI/build compatibility (mandatory) from macOS desktop/host-provisioning
compatibility (separately qualified, native hardware retained where needed): "This requires an
owner-approved scope revision, not silently excluding failed tests. I don't want Homebrew or DMG
mounting to hold the entire fleet's cross-compilation infrastructure hostage." Proposal recorded
in `campaign/preflight/F4-sync-scope-proposal.md` for an owner F4 scope checkpoint; nothing is
excluded or re-classified by the coordinator.

Recorded consequences: `campaign/references.tsv` adds `open-runtime-fork` =
`laputa-systems/darling@20a5aba22f89967c98f9ef36e20176e068d9ad5e`; the runtime manifest pin is
unchanged until F4-10 qualifies the newer revision; queue rows F4-09 (fork fleet-compliance and
patch series), F4-10 (newer-upstream qualification and component closure), F4-11 (upstream patch
series and compat dylib elimination) added `proposed`; plan in
`campaign/preflight/darling-fork-plan.md`. Light documentation only at winddown; heavy builds
deferred until after the host restart. No new claims; no exclusions.

## F4 scope revision: host-provisioning profile (owner decision adc08ab1, 2026-12-27)

Relayed in Chief of Staff work request `cb7cd364-7bcf-4f3e-a4e5-f24b3ff3909d`. Owner decision
`adc08ab1`: **APPROVED** — the host-provisioning profile split (selected: "Approve the
host-provisioning profile split (move usr.suite.sync_fresh_home.v1 out of the mandatory gate; it
stays reported alongside)").

Applied as proposed in `campaign/preflight/F4-sync-scope-proposal.md`:
1. New suite profile `host-provisioning` with gate `HP`; exactly `usr.suite.sync_fresh_home.v1`
   moved from profile `usr` (gate `F4`) to `host-provisioning` (gate `HP`) in
   `campaign/cases/suite.tsv`. The case stays frozen: same manifest
   (`dbfdfa2c10afb340ca6985f78431244a3c7c5f519ff62a4a42f4b2bd41b7fefe`), same oracle receipt, same
   scoring; only profile/gate classification changed. Its shard stays `usr-sync` so every matrix
   still runs and reports it.
2. Mandatory F4 set unchanged: `usr.suite.hook_release.v1`, `usr.suite.hook_notices.v1`,
   `usr.suite.library_bootstrap.v1`, all `xsh.suite.*` / `xsh.release.*` cases, all F1–F3 cases.
3. `tools/eval/run.py`: suite profiles accept `host-provisioning` (gate must be `HP`; `HP` is
   reserved for that profile); `gate --phase F4` evaluates mandatory gates only and prints
   `host_provisioning: [{case_id, kind, status, pass, why?}]` alongside in every gate/matrix report;
   `GATES` includes `HP` so the profile can be gated on its own.
4. Baseline regenerated from the ledger with the accepted roster preserved
   (`campaign/baseline/baseline.json`: suite denominator `usr` now 3 cases, `host-provisioning` 1).
5. `F4-08` continues as the host-provisioning lane (six gaps: Homebrew bootstrap, agent-desktop
   `sw_vers` identity, desktop installers/Bun Apple frameworks, Ghostty DMG/hdiutil, gui-domain
   `launchctl`, python3 sqlite3/ssl), no longer blocking the fleet CLI/build gate. Nothing else is
   excluded; F4-qualification.md must report the host-provisioning status alongside.

## Oracle epoch advance and XSH revision advance (owner-delegated, Chief of Staff, 2026-12-29)

Chief of Staff relay 2026-12-29T20:55Z (owner-delegated decision, lane F4-18): **APPROVED** —
option (a) of the oracle identity drift raised by F4-18. The oracle host was upgraded in place
(sw_vers macOS 27.3 → 27.3.1, build 26C62 → 26C91); `probes/oracle/identity.py --verify` failed on
exactly `oracle_epoch`, `os_product_version` and `os_build_version` with every other identity
field identical (kernel 27.3.0, Xcode 27.2/27B52, SDK 27.2, clang 21.0.0, Swift 6.4.2, M5 Max,
18 CPUs, 51539607552 B, page size 16384). Approved scope, in one branch:
1. Oracle epoch advanced `darwin27.3-26C62` → `darwin27.3.1-26C91`: `probes/oracle/identity.json`
   regenerated, `runtime/manifest/manifest.json` `target.oracle_*` + `oracle_identity.sha256` +
   identity divergence record refreshed with its `runtime_digest`/`manifest_digest`, manifest
   tool/test epoch expectations updated, old receipts archived unedited under
   `campaign/cases/oracle/archive/darwin27.3-26C62/` with the superseded `baseline.json`,
   `campaign/preflight/oracle-epoch-darwin27.3-26C91.md` recorded.
2. XSH revision advance (same owner steering, earlier relay 2026-12-29): re-pin `workload-xsh`
   from `laputa-systems/xsh@cbfcff1791a41ceecc43db100081303af6355549` to the XSH `origin/master`
   after PR #1815 (the `fix/stdin-pump-starvation` signal-relay fix), archive the old cbfcff17
   receipts, re-freeze the 24 per-case manifests at the new revision, rebuild the release fixture
   at the new revision, and write the old-vs-new revision comparison. No further qualification
   cycles run on cbfcff17.
3. All 92 oracle receipts re-recorded on the new epoch on this host and the baseline regenerated
   (`make baseline FORCE=1 PRESERVE_ACCEPTED=1`), followed by evaluator self-checks (`make
   preflight`, `make manifest`).
The runtime pin, fork pins and the both-runner qualification gate are not changed by this
decision (the captain runs the both-runner gate separately).

## F4-24 owner steering: retain Darling; donor review and concurrency/lifecycle coverage (2026-12-30, Chief of Staff relay `0ce1cc27-1621-4430-9c14-85c5688cf19f`)

Owner verdict (recorded verbatim): **retain Darling as the primary backend — no architectural
pivot (do not switch to ikernel); keep the frozen qualification corpus.** Darling (Darwin ABI
compatibility; also Carryseed/iDroid ikernel as semantic donors), CPU emulation (x86Sim ARM→x86
translation; Tabphone/WASM), and GPU virtualization (reims-vgpu; wgpu/naga) are separable
technologies that must not be conflated.

Recorded deliverables (docs-only; no code transfer, runtime change, freeze mutation or new
authority):

- **A (P0)** — pinned and reviewed Carryseed (`everettjf/carryseed` `8e52a222`, not the unrelated
  `dekavit/CarrySeeds`), iDroid (`tiann/iDroid` `1a7bada`, pin unchanged), Tabphone
  (`youcci/Tabphone` `a90286e`), x86sim (`x86sim/x86sim` `1820bd7`), with unkernel
  (`pithings/unkernel` `9cf4f18`) as context; donor review table, licensing review step and
  tickets F4-26..F4-29 gated on **F4-25** (owner/legal licensing decision before any code
  transfer; Tabphone has no top-level LICENSE and is reference-only; copyleft/APSL and Apple
  restrictions recorded).
- **B (P0)** — expanded concurrency and lifecycle regression coverage: F4-30 page-size interposer
  SMP/fork stress + 500 fork/spawn cycles (`runtime/compat/src/pagesize.c` F4-22 protocol),
  F4-31 signal/fork/posix_spawn TOCTOU adversarial reproducers (`darling-xnu`
  `libsystem_kernel`), F4-32 500-cycle restore/fork/spawn lifecycle soak with structured
  correctness receipt, F4-33 native-Mac-vs-Darling differential parity (admissible invariants)
  and exact-ID frozen-baseline path for future epoch IDs, F4-34 host capability/feature-fallback
  matrix. Specified to keep frozen IDs/fixtures/oracles/baselines untouched; new gated cases only
  in a future owner-approved epoch; promotion gates compare frozen baselines by exact IDs.
- **C (P2, bounded note)** — x86-64 translation (x86Sim `ARCHITECTURE.md`/`CI.md`) evaluated as an
  optional local qualification backend on the x86-64 threadripper host: **not adopted now**
  (translated execution cannot be `pass_native`, requires a separate oracle/epoch and a second
  contaminated Darling fork, adds correctness/performance burden, and x86Sim's path downloads
  Apple's proprietary simulator runtime); native ARM64 remains the qualification priority. No
  tickets.

Full record: `campaign/preflight/F4-24-donor-concurrency-plan.md`. Queue rows F4-25..F4-34 are
added `blocked` (owner licensing decision / plan approval pending); `campaign/approved.tsv`,
`campaign/references.tsv`, frozen cases/manifests/oracles, `tools/eval` and `runtime/` are
unchanged.

## Principal review steering (2027-01-02) — native-oracle splits and independent workflow qualification

Relayed by the Chief of Staff (`710535d1-01f9-494a-82f9-4e277d7fdd38`), 2027-01-02 01:50Z–02:04Z,
acting for the owner. Principal steering: stop requiring universal Darwin fidelity before admitting
individual production workloads; separate APFS-specific and login-session tests into native-oracle
coverage (without deleting any required correctness check); qualify fleet CLI workflows
independently of F4's 100-gate; complete STUF-309 (typed tickets) before another large tranche of
emulation work; incorporate XSH-781 into the frozen emulation corpus.

### Owner answers (verbatim, via Chief of Staff 2027-01-02 02:03Z–02:04Z)

| # | question | owner answer | applied where |
|---|---|---|---|
| 1 | Native oracle host for the new corpus epoch (old `oracle` host unreachable ~61 d) | "Allow re-pinning the native oracle host to sentry (same macOS 27.3.1 26C91 build) for the new epoch." | XSH-781 corpus-revision record (`xsh-revision-df05e890-to-…`); epoch/identity docs; sentry stays non-inference (CPU test runs/builds/oracle receipts only) |
| 2 | APFS name-length test (`xsh.suite.crate.xsh.v1::xsh::modules::fs::tests::an_atomic_write_reaches_a_name_whose_cut_would_split_a_character`) | Approved the native-oracle split: one ID moves to native-oracle coverage — case + oracle receipt frozen, scope record like the host-provisioning profile split, evaluator gate reports it alongside instead of failing; the other 3,794 crate.xsh IDs stay required | native-oracle scope record (see below); F4 gate reports the ID alongside; case stays frozen |
| 3 | `usr.suite.hook_release.v1` six-process test (`mail::session::platform::tests::matches_ps_for_every_readable_process`) | "Option B": move the test to native-oracle coverage now — case stays frozen with its oracle receipt, minimal nonroot session is by design; revisit Option A's login-like session only if a richer session is wanted later | native-oracle scope record (same mechanism as #2); `usr.suite.hook_release.v1` stays frozen with its receipt |

### What the native-oracle split means

- The case and its native oracle receipt stay frozen and unchanged. The listed test ID(s) are the
  only ones excluded from candidate-pass requirement; every other ID of the case stays required.
- Mechanism: one scope record (same shape as the host-provisioning profile split) lists
  `(case_id, test_id, rationale, owner answer, oracle evidence)`; the evaluator/gate treats a
  candidate failure of a listed ID as "native-oracle covered, reported alongside" instead of a gate
  failure, and reports it in `native_oracle` alongside `host_provisioning` in every gate/matrix
  report. Removing an entry reverses the split without touching the frozen case.
- Expected effect: with both splits, F4 is 100/100 on 26.04 once the candidate qualifies; 24.04
  differs only by the F4-52 storm residual (`signal_storm_leaves_no_orphans…`).

### Consequence

- STUF-309 typed-ticket migration carries these records; the native-oracle scope implementation is
  its own lane on top of STUF-309 (one mechanism for both splits).

## XSH-781 + XSH-782 workload revision advance and oracle host re-pin to sentry (2027-01-02)

Owner steering via Chief of Staff (lane xsh781-corpus-revision, macos27 captain relay):
1. Incorporate XSH-781 (`xshi` re-enters the prompt after SIGTERM/SIGHUP) and the XSH captain's
   follow-up that XSH-782 (`wait_children` drops terminal cancellation when a cancelled stage
   finishes) must also be in the new `workload-xsh` pin, into the frozen emulation corpus
   through the normal revision qualification procedure: pick the first `origin/master` commit
   containing both fixes (`c7b6006068c183d49c1b57be0e878270c2543d17`, fixes `a600c573c` and
   `9b84e4034`), regenerate the source archive fixture, re-freeze the 24 per-case manifests,
   rebuild the release fixture, re-record the oracle receipts (`xsh.suite.*`, `xsh.release.*`,
   `build.xsh_release.v1`), regenerate the baseline and record the old-vs-new comparison. The
   superseded `df05e890` receipts are archived unedited; no further qualification cycles run on
   `df05e890`.
2. The native oracle host `oracle` was unreachable (tailscale node offline 61 days). Owner
   answer (verbatim, relayed 2027-01-02T02:03Z): "Allow re-pinning the native oracle host to
   sentry (same macOS 27.3.1 26C91 build) for the new epoch." `sentry` stays non-inference
   (CPU test runs, builds and oracle receipts only; no GPU/xinfer work; heavy concurrent load
   avoided — oracle builds and runs one at a time with capped cargo jobs). `probes/oracle/identity.json`
   already records `hostname` `sentry`, so the epoch name `darwin27.3.1-26C91` and the identity
   digest `bf30fcad…` are unchanged; the re-pin is recorded in
   `campaign/preflight/oracle-epoch-repin-sentry.md`.
The runtime pin, fork pins and the both-runner qualification gate are not changed by this
decision (the captain runs the both-runner gate separately).
