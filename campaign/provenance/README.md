# F0-02 — Donor component license and authority ledger; public runtime decision

Unit: F0-02 (phase F0), owned scope `campaign/provenance/`. Base commit `4c7ebc4e6206ddd6654262cd4f88ad4bde9a286f`
on `lane/f0-02`. Audit performed 2026-12-26 UTC. This is an evidence-first provenance audit; no donor code
was built, executed, copied, re-pinned or redistributed. No proprietary Apple binaries, firmware, Xcode
archives or OCI layers were downloaded or stored; scratch metadata and open-source shallow clones live
outside git under `.work/tmp/f0-02-cache/` and are disposable.

Deliverables in this directory:

- `donors.tsv` — one row per reference/component (7 references from `campaign/references.tsv`).
- `apple-components.tsv` — proprietary Apple components, providers, sizes, terms and authorization status.
- `evidence/` — curated excerpts, hashes and API tables (`references-api.tsv`, `ref-staleness.tsv`,
  `local-checkouts.tsv`, `license-files.tsv`, `owngoal-release-assets.tsv`, `ipsw-head.txt`,
  `owngoal-findings.md`, `idroid-findings.md`, `darling-findings.md`, `apple-license-verification.md`,
  `commands.md`).

Labels used below: **verified** = observed in this audit via GitHub API at the pinned SHA, a local git
object, or a fetched official document; **unverified** = not established by this audit.

## 1. Reference verification (task 1)

Method: `gh api repos/{owner}/{repo}/commits/{sha}` (all 7 returned exit 0), repo metadata, default-branch
head and compare API (see `evidence/commands.md`, `evidence/references-api.tsv`). Local checkouts were
inspected read-only (`git rev-parse HEAD`, `git cat-file -e`, ancestry checks) — see `evidence/local-checkouts.tsv`.

| role | repo | pinned | exists/reachable | commit verification | default branch | matches default head? | stale vs default head |
|---|---|---|---|---|---|---|---|
| action-donor | owngoal-dev/xcodebuild-linux-action-arm64 | 77bd7c74 | yes (root commit; equals main head) | unsigned (`verified=false`) | main | yes | no |
| kernel-donor | tiann/iDroid | 1a7bada | yes (equals main head) | valid | main | yes | no |
| open-runtime-donor | darlinghq/darling | ed8d8f7e | yes (ancestor of master head) | valid | master | no | **24 ahead** (`f1d27532...`) |
| fleet-tools | joshuarli/usr | d9e41b76 | yes (ancestor of main head) | valid | main | no | **2 ahead** (`f49cf85c...`) |
| buildlib | laputa-systems/buildlib | d2cf4d149 | yes (equals main head) | valid | main | yes | no |
| workload-xsh | laputa-systems/xsh | c7b60060 | yes (ancestor of master head) | valid | master | no | **131 ahead** (`f5272d9c...`) |
| workload-ghostty | joshuarli/ghostty | 9c4c98b1 | yes (equals main head) | valid | main | yes | no |

All repositories: archived=false, private=false, license metadata recorded in `evidence/references-api.tsv`.
`joshuarli/ghostty` is a fork of `ghostty-org/ghostty` (API `fork=true`, parent/source `ghostty-org/ghostty`).
`owngoal-dev/xcodebuild-linux-action-arm64` is a brand-new repository (created 2026-12-26T07:43:04Z) with
one root commit (author 15:45:05Z, committer 15:51:38Z).

Staleness details (`evidence/ref-staleness.tsv`):
- **darling**: pinned `ed8d8f7e` is 24 commits behind default head `f1d27532a7fecc8684b8326b786edcd6003b8342`
  (2026-12-26T17:46:16Z, "Merge pull request #5762 ... sound-channel-info"). Compare files (`ahead_by=24,
  behind_by=0`) touch framework CMakeLists/tests only; LICENSE, THIRD-PARTY-NOTICES.md, README.md and
  `.gitmodules` are not modified in the range. No evidence requires re-pinning for this audit.
- **usr**: pinned `d9e41b76` is 2 commits behind default head `f49cf85cbf51b211d63fa93358da373ae2821b4d`
  (2026-12-26T17:37:30Z, admission-accounting changes; LICENSE/LICENSING.md untouched).
- Recommendation (do **not** re-pin here; coordinator owns pins): re-pinning is optional and not required
  by this audit; if the coordinator wants upstream current for F0-05/F1, re-pin darling and usr at a
  checkpoint with the new SHAs recorded in `campaign/references.tsv` and a fresh provenance delta.

Local checkouts (verified):
- `~/repos/usr` HEAD == pinned `d9e41b76` (branch `main`); pinned present; upstream default head now 2 ahead.
- `~/repos/ghostty` HEAD == pinned `9c4c98b1` (branch `main`); pinned present.
- `~/repos/laputa-systems/buildlib` HEAD `11a1d8af...` (branch `fix/xsh-mutants-diff`, 2026-12-22 13:08 -0800)
  is an **ancestor** of pinned `d2cf4d149` (144 commits behind); pinned present. (The brief's guess that
  local HEAD was newer is not what the objects show: the checkout is older than the pin.)
- `~/repos/laputa-systems/xsh` HEAD `96ab6516...` (branch `master`, behind 3) is an **ancestor** of pinned
  `cbfcff17` (pinned merge's first parent is local HEAD); pinned present. (Again the local checkout is
  older than the pin, not newer.)
- `~/repos/laputa-systems/stuff` registry-location checkout: HEAD `e99bec74b63abe93a6f12111fc4b1f8111cb9c6c`
  (2026-12-26 12:18:04 -0500); not a reference row; F0-01 owns fleet inventory.

## 2. License audit per donor component (task 2)

Evidence: `evidence/license-files.tsv` (path, blob sha, bytes, sha256, interpretation), plus findings files.
All hashes below are sha256 of the file content at the pinned commit.

### action-donor — owngoal-dev/xcodebuild-linux-action-arm64 @ 77bd7c74 (verified: **no license**)
- Pinned tree: 23 entries, 17 blobs; **zero** paths matching `licen|copying|notice`; no LICENSE/COPYING/NOTICE.
  GitHub API license = null; repo has one root commit and no license metadata.
- Default copyright therefore applies: **all rights reserved; no code reuse granted**. Code reuse: denied
  without permission from owngoal-dev. Treat as integration reference only.
- Beyond licensing: the action's own workflows use mutable refs and unpinned downloads (`@main` in
  `reusable-xcodebuild.yml:69`; `git clone --depth 1 tiann/iDroid` at `setup-idroid-macos.sh:18`; Go from
  `go.dev/VERSION?m=text` lines 39-41; `xcfetch@latest` line 46; unpinned `saagarjha/unxip` clone line 49;
  see findings), and the
  default `free-disk-space=true` deletes preinstalled runner toolchains (`action.yml:109`), contrary to the
  campaign contract. See `evidence/owngoal-findings.md`.
- OSI/redistributable: **no** (no license).

### kernel-donor — tiann/iDroid @ 1a7bada (verified: **GPL-3.0-or-later with exceptions**)
- `LICENSE` 35,149 bytes sha256 `3972dc...` is the GPL-3.0 text; README.md:271-276, CONTRIBUTING.md:22 and
  TRADEMARKS.md:3 all state "version 3 or later". GitHub API reports GPL-3.0 (does not distinguish or-later).
- Per-file SPDX `GPL-3.0-or-later` first line (e.g. `kernel/proc.cpp:1`, `tools/fwprep/install.go:1`); 1107
  tracked source files scanned, 6 lack SPDX and all sit in documented exception paths.
- Exceptions (CONTRIBUTING.md:31-38; README.md:282-290): `gpu/patches/` and `gpu/bundle/compat/`
  `GPL-2.0-or-later OR LGPL-3.0-or-later`; `tools/fwprep/aea/` MIT (`tools/fwprep/aea/LICENSE`, 1070 bytes,
  sha256 `1be9aa...`); `tools/fwprep/lzraven/` `GPL-2.0-or-later`; Android jars covered by
  `app/libs/LICENSES.txt` (Apache-2.0).
- **Additional term (GPL §7(e))**: name "iDroid" and picture reserved (TRADEMARKS.md:1-7, 32-44;
  README.md:278-280); changed versions must rename, change icon, and not publish under `dev.idroid.panel`.
- OSI/redistributable: yes (GPL-3.0-or-later). Obligations: corresponding source, license/notice texts,
  carry §7(e) term and rename/icon on modification. Combining with GPL-3.0-only code (parts of Darling) or
  GPL-2.0-or-later/LGPL-3.0-or-later components needs legal review — recorded as an open question, not
  resolved here.
- `README.md:257-260` and CONTRIBUTING "Nothing of Apple's" state no Apple firmware/code is in the tree.

### open-runtime-donor — darlinghq/darling @ ed8d8f7e (verified: GPL-3.0-family, mixed; closure open)
- `LICENSE` 35,147 bytes sha256 `8ceb4b9e...` = GPL-3.0 text; README.md:43 "GNU GPL 3.0"; API GPL-3.0.
- In-tree SPDX occurrence counts: `GPL-3.0-only` 2366, `GPL-3.0-or-later` 176, `MIT` 6, `GPL-2.0` 1
  (note: LICENSE file alone does not say "or later"; most files are GPL-3.0-only).
- `THIRD-PARTY-NOTICES.md` 23,494 bytes sha256 `dcf251d4...` lists non-GPL in-tree material (fonts AGPL-3.0
  + exception, Adwaita icons LGPL-3.0/CC-BY-SA, swift-crypto/BoringSSL Apache-2.0, FEX MIT, dlmalloc MIT-0,
  Dynarmic 0BSD, unar LGPL-2.1+, Quesa, FluidSynth, astc-encoder, libjxl, ...); `debian/copyright:1-3`
  includes "Copyright (C) 1999-2017 Apple, Inc.".
- **License-closure gaps (verified facts, unresolved legally)**:
  - 156 files in the main tree carry Apple Public Source License headers (APSL 1.1 in `src/libm/Source`,
    APSL 2.0 in `src/sandbox`, `src/libsystem_coreservices`, `src/OpenDirectoryOld`, `Developer/...`, etc.).
    APSL is not a GPL license; GPL compatibility/redistributability of the combined work is an open
    question requiring legal review.
  - 184 submodules carry their own licenses. Surveyed low-level gitlinks: `src/external/xnu` (APPLE_LICENSE
    APSL-2.0; upstream apple-oss-distributions/xnu xnu-7195.141.2), `libsystem` (APSL-2.0), `dyld`
    (APSL-2.0), `security` (multiple APSL-2.0 APPLE_LICENSE plus OpenSSL/antlr2), `darlingserver`
    (`duct-tape/xnu/APPLE_LICENSE` APSL-2.0; no top-level LICENSE; API license null), `libdispatch`
    (Apache-2.0), `libpthread` (no license file found; API license null). README.md:38 confirms low-level
    components are based on Apple's open-source releases.
  - 154 prebuilt Mach-O test binaries under `tests/src/bin/` (77 i386 + 77 x86-64; 10.2/10.6/10.8; test
    sources in `tests/src`) are not mentioned in THIRD-PARTY-NOTICES; their build origin is not documented
    in the pinned tree (open question).
  - CI comments say two LFS-backed submodules (`src/external/icu`, `src/external/swift` 35 MB prebuilt
    dylibs; `actions.yaml:44-45`) exist; contents not inspected (unverified).
- OSI/redistributable: GPL-3.0 is OSI/redistributable, but **full license closure is not verified** because
  of the APSL/GPL and submodule questions. Obligations known: corresponding source, notices, license texts.
- Proprietary components: none found in the pinned tree (no Apple proprietary binaries/SDKs/firmware; the
  only Mach-O files are the 154 test fixtures; `Developer/.../*.dylib` are symlinks to build outputs).

### fleet-tools / buildlib / workloads (verified: Apache-2.0 / MIT)
- **fleet-tools** joshuarli/usr @ d9e41b76: `LICENSE` 11,357 bytes sha256 `c71d239d...` Apache-2.0;
  `LICENSING.md` 821 bytes sha256 `d34e2447...` limits the grant to authorized original redistributable
  tooling/docs, preserves upstream/vendored terms, grants nothing for private data/credentials/third-party
  material. Redistributable with Apache-2.0 attribution/NOTICE obligations.
- **buildlib** laputa-systems/buildlib @ d2cf4d149: `LICENSE` 11,339 bytes sha256 `23304219...` Apache-2.0.
  Redistributable with attribution.
- **workload-xsh** laputa-systems/xsh @ c7b60060 (re-pinned from df05e890 2027-01-02 for XSH-781; original F0 audit was at cbfcff17): `LICENSE` 1087 bytes sha256 `5f4c3422...` MIT (unchanged at all three revisions)
  (Copyright 2026 Joshua Li and XSH contributors) — SPDX confirmed MIT (API also MIT). Bundled vendored
  licenses exist (`third_party/regex-lite/LICENSE-*`, `crates/oxish-client/vendor/LICENSE-*`,
  `crates/xsh-allocator/LICENSE`), not individually audited. Redistributable with MIT notice.
- **workload-ghostty** joshuarli/ghostty @ 9c4c98b1: `LICENSE` 1097 bytes sha256 `38621187...` MIT
  (Copyright 2024 Mitchell Hashimoto, Ghostty contributors); bundled `LICENSES/Monstar-MIT.txt` plus 5
  other third-party license files (`pkg/afl++`, `pkg/simdutf` Apache/MIT, `src/sound/assets/LICENSE-kbsim.md`,
  `vendor/nerd-fonts/LICENSE`), not individually audited. Fork of ghostty-org/ghostty. Redistributable with
  MIT notice.
- These are fleet tooling/workloads, not runtime components; none contains Apple proprietary components
  (not audited for binaries in this pass; scope was license metadata at pinned commits). Unverified: deep
  vendored-dependency license audit for usr/xsh/ghostty.

## 3. Proprietary Apple components and authority (task 3)

Evidence: `apple-components.tsv`, `evidence/owngoal-findings.md`, `evidence/idroid-findings.md`,
`evidence/darling-findings.md`, `evidence/apple-license-verification.md`.

### owngoal action path (verified at pinned commit; no assets downloaded)
- `action.yml:126-133` calls `scripts/setup-idroid-macos.sh`, which clones iDroid, builds `ikernel` and
  `fwprep`, then runs `scripts/fetch-macos-firmware.py` (line 50) and `fwprep install -device MacBookAir10,1`
  (`setup-idroid-macos.sh:55-59`), producing a headless macOS 27.2.1 rootfs.
- `scripts/fetch-macos-firmware.py:13-24` downloads macOS 27.2.1 (26B131) IPSW members from
  `updates.cdn-apple.com` (URL verified HTTP 200, Content-Length 25,595,954,706 bytes,
  Last-Modified 2026-11-06; `evidence/ipsw-head.txt`).
- `action.yml:135-151` + `scripts/fetch-toolchain.sh:17-33` (default `toolchain-mode=release`) download
  `xcode-27.3-trimmed.tar.zst` and `xcode-27.3-metal.tar.zst` from GitHub Releases and extract into the rootfs.
- Releases verified via `gh api .../releases` (`evidence/owngoal-release-assets.tsv`):
  - `toolchain-xcode-27.3` (published 2026-12-26T14:49:03Z): `xcode-27.3-trimmed.tar.zst` =
    **1,750,931,576 bytes**, `xcode-27.3-metal.tar.zst` = **333,010,964 bytes**.
  - `toolchain-v1` (2026-12-26T07:54:02Z): `xcode-27.0-ios27.1-trimmed.tar.zst` = 1,700,863,736 bytes,
    `xcode-27.0-extras.tar.zst` = 349,532,144 bytes.
  - Release body: extracted from `ghcr.io/minimillionaire/macos-golden-gate-slim-xcode:27.3.1-xcode27.3`
    (manifest digest `sha256:d7d14d10...`); contents = trimmed `Xcode.app` (MacOSX + iPhoneOS +
    iPhoneSimulator SDKs + Icon Composer.app/ictool) + `/Library/Developer/PrivateFrameworks` +
    `/Library/Apple`; companion = ARM64-thinned `Metal.xctoolchain`.
  - `.github/workflows/sync-xcode-toolchain.yml` reruns weekly (cron line 6, job runner
    `ubuntu-24.04-arm` line 30) and publishes releases (lines 161-203).
- Classification: **proprietary Apple components redistributed publicly on GitHub by a third party**
  (owngoal-dev and MiniMillionaire), plus Apple firmware fetched from Apple's CDN at action runtime.

### iDroid at pinned commit: no Apple proprietary binaries/firmware in tree (verified)
- 2123 tree entries, largest blob 1.78 MB text patch; `file` scan: 0 Mach-O/ELF/PE, non-text files are
  `.rav` testdata, one GPU record blob, 6 Android jars (covered by `app/libs/LICENSES.txt`), and images.
- Firmware is downloaded/possibly user-supplied at runtime (`README.md:29-30, 123, 209-224`;
  `docker/fetch-firmware.py:3-6, 25-27`; CONTRIBUTING "Nothing of Apple's").

### Darling at pinned commit: no Apple proprietary components found (verified); Apple open-source source present
- No proprietary Apple binaries/SDKs/firmware in the pinned tree; Apple-derived *source* under APSL-1.1/2.0
  and APSL-2.0 submodules is present (license question in §2).
- 154 prebuilt Mach-O test fixtures under `tests/src/bin/` (origin unverified/open question).

### Apple license terms (verified official sources; quoting recorded in `evidence/apple-license-verification.md`)
- **macOS 27 SLA** `https://www.apple.com/legal/sla/docs/macOS27.pdf` (HTTP 200, sha256 `c84027cb...`),
  "For use on Apple-branded Systems"; §2.J: "The grants set forth in this License do not permit you to,
  and you agree not to, install, use or run the Apple Software on any non-Apple-branded computer, or to
  enable others to do so." (exact text extracted from the PDF).
- **Xcode and Apple SDKs Agreement** `https://www.apple.com/legal/sla/docs/xcode.pdf` (HTTP 200, sha256
  `5e6bd16b...`): wording observed only via web-search snippet of the official URL ("... Apple Software or
  Apple Services on any non-Apple-branded computer or device, or to enable others to do so."); local text
  extraction not possible (custom font encoding) — treat as snippet-verified, not transcript-verified.
- **Apple Developer Program License Agreement** (HTML, HTTP 200, sha256 `04445cbb...`): "You agree not to
  install, use or run the Apple SDKs on any non-Apple-branded computer, and not to install, use or run
  iOS, iPadOS, macOS, tvOS, visionOS, watchOS, and Provisioning Profiles on or in connection with devices
  other than Apple-branded products, or to enable others to do so." (extracted from page text).

### Conclusion per donor/workload path
- **owngoal action code**: reuse **denied** (no license). **Running its path** (iDroid + Apple macOS firmware
  + redistributed Xcode/SDKs + Metal toolchain on GitHub-hosted Linux ARM64): **unauthorized / blocked** —
  non-Apple-branded hardware is outside the Apple license, public redistribution of Apple Xcode/SDKs by
  owngoal-dev is not an Apple grant, and the campaign's distribution gate forbids publishing/caching
  proprietary firmware, Xcode or SDKs. Do not claim authorization exists.
- **tiann/iDroid kernel code**: reuse **allowed** under GPL-3.0-or-later with corresponding-source, notice
  and §7(e) trademark obligations (legal review for combination with GPL-3.0-only/APSL material). **iDroid
  macOS workload with Apple firmware on GitHub-hosted Linux**: **blocked** absent owner authorization.
- **Darling runtime source**: **redistribution candidate** under GPL-3.0 obligations pending legal closure
  of APSL/GPL compatibility, submodule licenses and prebuilt-fixture provenance. No documented
  authorization needed for the open-source runtime itself; the Apple-proprietary path is not involved.
- **workloads/fleet tools (usr, buildlib, xsh, ghostty)**: open-source (Apache-2.0/MIT); permitted with
  attribution; no proprietary Apple content established.

## 4. Darling arm64-on-Linux feasibility evidence (task 4; audit only, no build)

Full citations in `evidence/darling-findings.md`.
- **Native ARM64 Mach-O loading exists and is the default on arm64 hosts**: `CMakeLists.txt:239-246`
  ("arm64 alone on arm64, i386 and x86_64 on x86-64"); `cmake/architecture.cmake:11,19-20`;
  `src/startup/mldr/loader.h:356-361` (`MLDR_NATIVE_CPU_TYPE64 CPU_TYPE_ARM64` on `__aarch64__`) and
  `loader.h:438-450` slice preference; `debian/rules:13,155` packages i386;x86_64;arm64 slices.
  Tests exist: `tests/mldr/arm64_hostlib.c`, `arm64_vm.c`, `arm64e-callbacks/`, `segment_mapping.c:218-219`.
- **x86_64/i386 on arm64 is translation, not native**: `src/startup/CMakeLists.txt:23-35` — on aarch64 hosts
  guests x86_64/i386 run through FEX's `libdarling-fexcore.so` loaded at runtime; optional/off by default
  (`debian/rules:116-120`), MIT (THIRD-PARTY-NOTICES FEX section). arm64 Darwin binaries are not translated.
- **Page size / address space**: `mldr.c:78-83` uses host `sysconf(_SC_PAGESIZE)` (16K-page aarch64 aware);
  `commpage.c:117-130` requires >=47-bit user VA for the x86_64 guest commpage, mentioning
  `CONFIG_ARM64_VA_BITS_48=y` on aarch64; `commpage.c:280-316` reads `AT_HWCAP`.
- **PAC caveat**: `mldr.c:97-135` disables all ARM64 PAC keys for arm64e executables (and opt-in for all);
  comment documents the security tradeoff. Not PAC-hardening proof.
- **Kernel/host requirements**: no minimum Linux kernel version documented in the pinned tree (rg found
  none); documented: no kernel module (ci/DOCKERHUB.md:13-15), overlayfs for prefixes (README.md:100,
  fallback fuse-overlayfs/copy), root mode needs mount+PID namespaces / CAP_SYS_ADMIN
  (ci/DOCKERHUB.md:17-21), rootless `DARLING_ROOTLESS=1` needs user namespaces or `DARLING_NONROOT=1`
  (ci/DOCKERHUB.md:28-35; src/startup/darling.c:1972-1990).
- **CI at pinned commit**: arm64 runners are used for `nightly-native.yaml` (core_native with
  `DARLING_BUILD_MACHO=OFF`, checks ELF `AArch64`), `subrepo-collect.yaml:155-161` (package arm64
  core_native), `emu-unit-tests.yaml:125-146` (mldr emulation/launcher unit tests with plain clang, no
  Darling build), `fex-shim.yaml:110` (FEX shim) and fat-slice checks (`swiftui.yaml:103,120`). The main
  DEB build runs on `ubuntu-latest` amd64 (`actions.yaml:37-41`); the only `darling shell echo ok` smoke is
  amd64 `collect`, wrapped in `|| true` with a comment that a prefix cannot start in the unprivileged
  container (subrepo-collect.yaml:304-317). README.md:61 says nightly builds are prebuilt for x86-64 and arm64.
- **Open gaps for F0-05**: (1) no pinned-CI evidence of a full Darling build on arm64 nor of end-to-end
  arm64 Mach-O guest execution on Linux arm64; (2) minimum kernel/syscall requirements undocumented — F0-05
  must probe GitHub runner kernel, unprivileged userns/AppArmor, overlayfs, 47-bit VA; (3) full build cost
  (371 units/47 cold jobs per tools/ci README) — prefer packages/nightly artifacts or a pinned build if
  permitted; (4) 184 submodules incl. LFS `icu`/`swift` need pinning/verification; (5) arm64e PAC is
  relaxed/disabled — qualify explicitly against the native oracle; (6) license closure legal review (§2).

## 5. Public runtime decision draft (task 5)

- **Default lawful candidate (draft)**: **Darling / open Darwin runtime (darlinghq/darling @ ed8d8f7e, or an
  independently implemented compatibility closure)**. Rationale: only runtime candidate in references with
  source-based reimplementation, native arm64 Mach-O loader, no Apple proprietary binaries/firmware/SDKs,
  OSI license (GPL-3.0 family). Conditions before calling it the confirmed default: owner/legal review of
  (a) APSL-1.1/2.0 files and APSL-2.0 submodules combined with GPL-3.0, (b) mixed GPL-3.0-only/or-later
  SPDX in the tree, (c) submodule license inventory (notably `libpthread` has no license file found and
  `darlingserver`/`security` have API license null), (d) provenance of the 154 prebuilt Mach-O test
  fixtures, (e) GPL corresponding-source and notice obligations (source offer, ship LICENSE and
  THIRD-PARTY notices, submodule sources). No claim of verified license closure is made.
- **Source-level donor permitted with obligations**: tiann/iDroid GPL-3.0-or-later kernel code, for a
  redistributable backend or clean reimplementation, preserving corresponding source, notices, the §7(e)
  trademark term (rename/icon), and with legal review of GPL-2.0-or-later/LGPL parts and any combination
  with GPL-3.0-only/APSL code.
- **Integration reference only**: owngoal-dev action (no license). Read its scripts and workflows for
  empirical behavior; do not copy code, do not depend on `@main`, do not vendor/use its release assets;
  reimplement clean-room. Obtain written permission if any code reuse is ever desired.
- **Blocked absent owner authorization**: any path that runs Apple macOS firmware userland or Xcode/SDKs
  on GitHub-hosted (non-Apple-branded) Linux ARM64 — including the owngoal/iDroid+macOS-27.2.1+Xcode-27.3
  workflow and its OCI/Release assets. The ROADMAP distribution gate applies: default public runtime must
  be redistributable; iDroid with proprietary userland needs independently established authorization.
  Absent documented authorization these experiments stay blocked and the redistributable backend is
  pursued. No authorization exists in the audited evidence; none is claimed or invented.
- **Workloads/fleet tools**: redistributable (Apache-2.0/MIT) with attribution; not runtime blockers.

## 6. Owner checkpoint decisions needed

1. **Apple-proprietary path (p0 for that path)**: confirm iDroid + Apple macOS firmware/Xcode experiments
   remain blocked, or provide documented authorization covering the actual hardware (GitHub-hosted
   non-Apple Linux ARM64) and distribution path. Recommended: keep blocked; do not ingest/cache Apple
   firmware/Xcode or owngoal release assets; no public or cache redistribution.
2. **Default runtime confirmation (p1)**: approve Darling/open-runtime as the default candidate for F0-05
   trials, subject to legal review of the GPL/APSL/submodule closure questions recorded in §2/§5, or direct
   an independently implemented closure instead. Recommended: proceed with Darling feasibility trials in
   F0-05 while legal review of license closure runs in parallel; do not claim closure before it completes.
3. **GPL/notice/source-offer policy (p1)**: approve release mechanics for GPL-3.0 obligations
   (corresponding source offer for Darling + submodules, LICENSE/THIRD-PARTY-NOTICES shipping, iDroid
   §7(e) rename/icon rule if any iDroid code is used).
4. **owngoal permission (p2)**: decide whether to request written permission/license from owngoal-dev for
   any code reuse; default is clean-room reimplementation (recommended: clean-room; no request needed now).
5. **Reference re-pinning (p2)**: decide whether to re-pin darling (24 behind) and usr (2 behind) at the
   next checkpoint; not required by this audit. Recommendation: optional; re-pin only with coordinator-owned
   pin update and refreshed provenance delta.
6. **Submodule/prebuilt-fixture audit depth (p2)**: decide whether F0-05/F1 must complete a full
   184-submodule license inventory and provenance verification of Darling's 154 prebuilt Mach-O fixtures
   before any redistribution, or whether a legal opinion on the APSL/GPL question suffices. Recommended:
   complete the inventory before any public release; record as open question until then.

## 7. Open questions / unverified items

- Whether Darling's combination of GPL-3.0(-only and -or-later) code with APSL-1.1/2.0 files and APSL-2.0
  submodules is legally distributable — **open legal question**, not resolved here.
- Exact license of `darlinghq/darling-libpthread` (no license file found in tree; API license null) and of
  `darlingserver`/`security` as repositories (API license null; APSL files found inside their trees).
- Origin and license provenance of Darling's 154 prebuilt Mach-O test binaries (`tests/src/bin/`).
- Contents/licenses of Darling LFS-backed submodules `src/external/icu` and `src/external/swift` (not
  checked out; CI comment says 35 MB prebuilt dylibs in swift — unverified).
- Deep vendored-dependency license audit for usr, xsh, ghostty, iDroid Android jars (only top-level and
  documented license files audited).
- Xcode PDF clause exact text was verified only via web-search snippet (PDF custom-encoded locally);
  re-extract before quoting verbatim.
- No arm64 end-to-end runtime trial was performed (F0-05 owns trials after F0-03/F0-04); arm64 feasibility
  conclusions are source/CI evidence only.
- No Apple authorization document, owner approval, or third-party permission was found; absence of evidence
  is not a legal conclusion of non-authorization, but the campaign gate requires documented authorization
  before the blocked path can proceed.
