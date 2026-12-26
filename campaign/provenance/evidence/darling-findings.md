# Darling (open-runtime-donor) pinned audit — darlinghq/darling @ ed8d8f7ef47e587da6d647d18fe948f0e1bbcd74

Method: GitHub API metadata + recursive tree (41,174 entries, `.truncated=false`) + shallow clone of the
pinned commit (233 MB, submodules not initialised — `git ls-files -s` shows 184 gitlinks, checked out
working tree has empty submodule dirs) + API reads of selected submodule trees and license files.
No build was attempted (feasibility audit only; F0-05 decides trials).

## License and provenance

- `LICENSE` (35,147 bytes, blob `94a9ed0...`, sha256 `8ceb4b9e...`): GNU GPL version 3 text.
- `README.md:43`: "The code of Darling is licensed under GNU GPL 3.0. Individual submodules may be
  licensed differently, as indicated within each of them." GitHub API license: GPL-3.0.
- Per-file SPDX identifiers in the checked-out main tree (`rg -o 'SPDX-License-Identifier: ...'`):
  `GPL-3.0-only` 2366 occurrences, `GPL-3.0-or-later` 176, `MIT` 6, `GPL-2.0` 1. The LICENSE file is the
  GPLv3 text without an "or later" statement by itself; most files are GPL-3.0-only. Corresponding-source
  and notice obligations apply to redistribution of Darling binaries and derivative works.
- `THIRD-PARTY-NOTICES.md` (23,494 bytes, sha256 `dcf251d4...`): lists non-GPL material in-tree (Nimbus
  Sans fonts AGPL-3.0 + font exception, Adwaita icons LGPL-3.0/CC-BY-SA, swift-crypto/BoringSSL Apache-2.0,
  FEX MIT, dlmalloc MIT-0, Dynarmic 0BSD, unar LGPL-2.1+, Quesa, FluidSynth, astc-encoder, libjxl, ...);
  lines 1-4 state submodules under `src/external` carry their own licences.
- `debian/copyright:1-3`: Copyright (C) 2012-2023 Darling developers; **Copyright (C) 1999-2017 Apple,
  Inc.**; FSF.
- **Apple open-source (APSL) material in-tree**: 156 files in the main tree mention "Apple Public Source
  License" (APSL 1.1 and APSL 2.0 headers), e.g. `src/libm/Source/complex.h:2-10` (APSL 1.1),
  `src/sandbox/sandbox.h:2-10` (APSL 2.0). Breakdown: `src/libm/Source` 90, `src/frameworks/OpenDirectory`
  22, `src/OpenDirectoryOld` 18, `Developer/Platforms/MacOSX.platform` 8, `src/frameworks/DiskArbitration`
  6, basic-headers 6, etc.
- **Submodules (184) have varying licenses** (README.md:43; THIRD-PARTY-NOTICES.md:3-4). Surveyed key
  low-level gitlinks (API at the submodule commit):
  - `src/external/xnu` gitlink `5fadaba0...` (darlinghq/darling-xnu): `APPLE_LICENSE` = Apple Public
    Source License 2.0 (sha256 `e5881019...`); upstream apple-oss-distributions/xnu tree xnu-7195.141.2 per
    darling-xnu README; API license NOASSERTION.
  - `src/external/libsystem` gitlink `5e38c796...` (darling-Libsystem): `APPLE_LICENSE` APSL 2.0 (sha256
    `212846e0...`); API license NOASSERTION.
  - `src/external/dyld` gitlink `8e09f766...` (darling-dyld): `APPLE_LICENSE` APSL 2.0 (same hash).
  - `src/external/security` gitlink `a4d8d2ec...` (darling-security): multiple `APPLE_LICENSE` files (20108
    bytes each) plus OpenSSL and antlr2 licenses; API license null.
  - `src/external/darlingserver` gitlink `89e31a84...` (darlinghq/darlingserver): `duct-tape/xnu/APPLE_LICENSE`
    APSL 2.0; no top-level LICENSE; API license null. README: "includes part of the XNU kernel as part of
    its sources".
  - `src/external/libdispatch` gitlink `9d2ca4f1...` (darling-libdispatch): LICENSE Apache-2.0.
  - `src/external/libpthread` gitlink `e45aaebb...` (darling-libpthread): no license file found in tree;
    API license null.
  - `README.md:38`: "Darling's low-level components (XNU, libSystem, Security) are based on Apple's
    open-source releases."
- **Open license-closure question (not resolved here)**: Apple Public Source License 1.1/2.0 is a
  non-GPL license; whether combining APSL-licensed files and submodules into a GPL-3.0 distribution is
  permitted/redistributable requires owner/legal review. Do not claim verified license closure for Darling.
- Other notices / unverified items:
  - 154 prebuilt Mach-O test binaries under `tests/src/bin/` (77 i386 + 77 x86-64; 10.2/10.6/10.8 dirs;
    oldest commits from 2013 e.g. a1716bdf499d "Adding a test suite for libproc"); test sources are in
    `tests/src`. `THIRD-PARTY-NOTICES.md` does not mention them. Provenance (whether built by Darling
    authors or on Apple hardware/tools) is not documented in the pinned tree — open question.
  - CI comments state two LFS-backed submodules exist (`src/external/icu` 8.4 MB data, `src/external/swift`
    35 MB prebuilt dylibs; `.github/workflows/actions.yaml:44-45`). Those submodule contents were
    not checked out or inspected at the pinned gitlinks — unverified.
  - `Developer/.../MacOSX.sdk/usr/lib/*.dylib` are symlinks to build outputs (not binary blobs).

## Proprietary Apple components: none found

- No Apple proprietary binaries, SDKs, firmware or IPSW content in the pinned main tree: the only Mach-O
  files in the checkout are the 154 test fixtures under `tests/src/bin/`; `Developer/.../*.dylib` are
  symlinks; no Xcode/DMG/IPSW assets; 261 `application/octet-stream` files are test data/vectors listed
  in THIRD-PARTY-NOTICES (e.g. ASTC reference vectors, audio/font data).
- Apple-derived *source* under APSL exists as noted above (not proprietary Apple software, but
  license-sensitive).

## ARM64-on-Linux feasibility evidence (pinned commit)

Native ARM64 Mach-O loading exists in the code; no emulation is needed for arm64-on-arm64:

- Host/target detection: `CMakeLists.txt:11-28` maps `aarch64|arm64` to target/host ARM64;
  `CMakeLists.txt:156` rejects other hosts.
- Default Mach-O slices: `CMakeLists.txt:239-246`: "The default is the slices a host of the target's
  architecture runs: **arm64 alone on arm64**, i386 and x86_64 on x86-64." `cmake/architecture.cmake:11`
  lists supported slices `i386 x86_64 arm64`; lines 19-20 map arm64 to `aarch64-apple-darwin20`.
  Packaging: `debian/rules:13` `DARLING_DEB_ARCHS ?= i386;x86_64;arm64`, line 155 passes
  `-DDARLING_ARCHS=$(DARLING_DEB_ARCHS)`; `rpm/SPECS/darling.spec:26` same default; `actions.yaml:37-41`
  builds "Architecture: all packages (the Mach-O part, with i386, x86_64 and arm64 slices) and the amd64
  darling-core-native" on `ubuntu-latest`.
- mldr native cputype: `src/startup/mldr/loader.h:356-361`: `MLDR_NATIVE_CPU_TYPE64` = `CPU_TYPE_ARM64`
  on `__aarch64__`; slice preference `loader.h:438-450` prefers `CPU_TYPE_ARM64` on aarch64; arm64e
  subtype and cputype defined at `loader.h:292,299,344-345`.
- Native tests for arm64 loader: `tests/mldr/arm64_hostlib.c`, `arm64_vm.c`, `arm64e-callbacks/`,
  `tests/mldr/segment_mapping.c:218-219,324-329` (16 KB arm64 Mach-O page alignment assumptions).
- x86_64/i386 guests on arm64 are emulated: `src/startup/CMakeLists.txt:23-35` — "On aarch64 hosts the
  guests are x86_64 and i386, and the backend is a library mldr loads at run time (FEX's
  libdarling-fexcore.so)"; lines 51-54 set FEX backend page size 4096 and say larger-page hosts run those
  guests in `muvm`. FEX is optional (`debian/rules:116-120`, off by default, `-DWITH_FEXCORE=ON`), MIT
  (THIRD-PARTY-NOTICES FEX section). So arm64 Darwin workloads are native; only x86_64/i386 Mach-O would
  need FEX or so.
- Page size: `src/startup/mldr/mldr.c:78-83` uses `sysconf(_SC_PAGESIZE)` (handles 16K-page aarch64
  kernels for MAP_FIXED); `src/startup/mldr/commpage.c:117-130` requires a >=47-bit user VA for the
  emulated x86_64 commpage, printing "CONFIG_ARM64_VA_BITS_48=y" on aarch64; arm64 CPU capabilities read
  from `getauxval(AT_HWCAP)` (`commpage.c:280-316`).
- ARM64e PAC handling (fidelity/security caveat): `src/startup/mldr/mldr.c:97-135` disables all ARM64
  pointer-authentication keys for arm64e executables via `prctl(PR_PAC_SET_ENABLED_KEYS, ...)` because
  Darling's plain-arm64 libraries do not participate in PAC; the comment states the security tradeoff
  (lines 111-116). Do not present this as PAC-hardening proof (ROADMAP forbids relaxed PAC as proof).
- Host requirements documented at pinned commit: no explicit minimum Linux kernel version found in the
  repo (rg over README/CONTRIBUTING/ci/tools/ci found none). Documented prerequisites: no kernel module
  (ci/DOCKERHUB.md:13-15); overlayfs for prefixes (README.md:100; fallback fuse-overlayfs or copy);
  root mode needs mount + PID namespaces / `CAP_SYS_ADMIN` (ci/DOCKERHUB.md:17-21); unprivileged mode
  `DARLING_ROOTLESS=1` needs user namespaces allowed, or `DARLING_NONROOT=1` without namespaces
  (ci/DOCKERHUB.md:28-35; src/startup/darling.c:1972-1990 mentions AppArmor userns restrictions).
- CI evidence at pinned commit:
  - `nightly-native.yaml:27`: matrix `runner: [ubuntu-latest, ubuntu-24.04-arm]`, distros ubuntu-26.04,
    debian-13, fedora-44, fedora-45, arch; builds `tools/ci/nightly-native.sh` in a container; that script
    configures `-DDARLING_BUILD_MACHO=OFF` (line 47) and checks ELF machine `AArch64` (lines 54, 65, 71).
    So arm64 CI compiles/packages only the **Linux native side** (mldr, darlingserver, launcher), not the
    Mach-O slices and no guest execution.
  - `subrepo-collect.yaml:155-161`: `collect-native-arm64` on `ubuntu-24.04-arm` packages
    `darling-core-native` arm64. The only `darling shell echo ok` smoke is in the `collect` job on
    `ubuntu-latest` (lines 210-216, 304-317), wrapped in `|| true`, with a comment that a prefix cannot
    start in the unprivileged container.
  - `emu-unit-tests.yaml:1-6,125-146`: runs `tests/mldr/run-emu-unit-tests.sh` on `ubuntu-24.04-arm`
    with plain clang (no full Darling build, no FEX), covering mldr emulation-layer and launcher unit
    tests; comment says "The Darling CI job builds on amd64 only".
  - `fex-shim.yaml:110-111`: builds the FEX shim on `ubuntu-24.04-arm`.
  - `swiftui.yaml:103,120`: builds fat x86_64+arm64 and greps `file` output for `arm64`.
  - README.md:61: recommended installation is nightly builds "prebuilt for x86-64 and arm64".
- **Gaps for F0-05 to test**:
  1. No workflow at the pinned commit builds the full Darling (Mach-O slices included) on an arm64 host
     or runs an arm64 Mach-O Darwin binary end-to-end on Linux arm64; existing arm64 CI is core_native
     compile/package + unit tests + FEX shim + slice build checks.
  2. Minimum kernel version / required syscalls are not documented in-tree; GitHub-hosted runner kernel
     and feature availability (unprivileged userns, AppArmor policy, overlayfs, 47-bit VA) must be probed
     by F0-03 and a trial by F0-05.
  3. Build cost/time: full Darling build is large (README/CI describe multi-hour builds; tools/ci README
     says unit CI splits 371 units, 47 cold build jobs). F0-05/F1 must evaluate package/nightly artifact
     use vs building from source and the <=500 MiB/2 GiB target (not a gate now).
  4. Submodule initialization requires 184 submodules (many from darlinghq forks; LFS for icu/swift);
     pinning/verification and license inventory of submodules is not complete.
  5. PAC is disabled for arm64e binaries (fidelity/security limitation); hardened-runtime/TLS/arm64e
     behavior needs explicit qualification against the native oracle.
