# iDroid (kernel-donor) pinned audit — tiann/iDroid @ 1a7bdada05131e92e64c99215f5cbeb6381c6528

Method: GitHub API metadata (`references-api.tsv`) plus a shallow clone of the exact pinned commit into
`.work/tmp/f0-02-cache/clones/idroid` (35 MB; `git fetch --depth 1 origin 1a7bada...`; HEAD = pinned SHA).
No firmware, IPSWs or Apple binaries were downloaded.

## License

- `LICENSE` (35149 bytes, blob `f288702d...`, sha256 `3972dc...`): GNU General Public License version 3
  text (Copyright 2007 FSF).
- `README.md:271-276`: "GNU General Public License ... either version 3 of the License, or (at your
  option) any later version". `CONTRIBUTING.md:22`: "iDroid is under the GNU GPL, version 3 or later".
  `TRADEMARKS.md:3`: "under the GNU GPL, version 3 or later".
  => **GPL-3.0-or-later** (GitHub API reports GPL-3.0; the project text disambiguates "or later").
- Per-file headers: `// SPDX-License-Identifier: GPL-3.0-or-later` first line
  (e.g. `kernel/proc.cpp:1`, `tools/fwprep/install.go:1`, `app/src/dev/idroid/panel/BootAnimation.java:1`).
- Exceptions recorded in `CONTRIBUTING.md:31-38` and `README.md:282-290`:
  - `gpu/patches/`, `gpu/bundle/compat/` — `GPL-2.0-or-later OR LGPL-3.0-or-later` (changes to
    reims-vgpu and metal2vulkan).
  - `tools/fwprep/aea/` — MIT, blacktop (its `LICENSE`, 1070 bytes, sha256 `1be9aa...`).
  - `tools/fwprep/lzraven/` — `GPL-2.0-or-later` (Go port of liblzraven-rs; e.g. `filter.go:1`).
  - `app/libs/LICENSES.txt` (11408 bytes) lists Android-library notices (Apache-2.0) for the 6 jars under
    `app/libs/runtime/` (Shizuku, LSPosed AndroidHiddenApiBypass, AndroidX Annotation).
- SPDX scan: 1107 tracked source files (`.c .h .cc .cpp .hpp .go .java .py .sh .m .mm .S .s .rs .xsh`);
  6 files have no SPDX line in the first two lines, all in the documented third-party exception paths:
  `gpu/patches/reims-vgpu/android-as-linux.py`, `gpu/tests/env-sh.sh`, and four `tools/fwprep/aea/*.go`.
- **Additional term (GPL section 7(e))**: `TRADEMARKS.md:5-7` and `README.md:278-280` reserve the name
  "iDroid" and the project picture; a changed version must take its own name and icon
  (`TRADEMARKS.md:32-44`).
- **Corresponding-source obligations**: GPL-3.0-or-later distribution of derivative binaries requires
  complete corresponding source, license texts and notices, and the section 7(e) trademark condition
  carried forward (no use of the iDroid name/picture for modified versions).

## Proprietary Apple content in the pinned tree: none found

- `README.md:29-30`: "iDroid contains no Apple software: the app downloads the firmware directly from
  Apple's servers onto your device." `README.md:257-260`: "This repository contains no firmware and no
  code of Apple's." `CONTRIBUTING.md` section "Nothing of Apple's" forbids committing firmware, Apple
  open-source (APSL) code, keys/certificates.
- Git tree at pinned commit (API): 2123 entries, `.truncated=false`, 1970 files on disk. Largest blob
  `gpu/patches/metal2vulkan/Refresh-shader-API-and-runtime-records-for-the-rebas.patch` (1,785,323 bytes,
  text patch). Next largest are C/C++ sources (339 KB, 262 KB, ...).
- `file -b --mime-type` scan: 0 Mach-O, 0 ELF, 0 PE binaries (`find ... | xargs file -b | grep -ci -E
  'mach-o|ELF |PE32'` = 0). Non-text files are: 10 `application/octet-stream` testdata blobs
  (`tools/fwprep/lzraven/testdata/*.rav` 9 files, `gpu/record/adreno840.igdv`), 6 `.jar` Android libs
  (covered by `app/libs/LICENSES.txt`), and images under `site/`/`assets/`.
- Firmware is user-supplied/downloaded at runtime:
  - `README.md:123`: Firmware "downloaded from Apple's servers during setup (Apple's software, under
    Apple's license; complying with that license is up to you)".
  - `README.md:209-224`: arm64 Linux Docker host (Linux 5.13+) runs `ghcr.io/tiann/idroid:latest`; "The
    image contains no Apple firmware: on first start, it downloads the required iOS firmware ... from
    Apple's servers".
  - `docker/fetch-firmware.py:3-6, 25-27, 39-44`: downloads IPSW members by HTTP Range from
    `https://updates.cdn-apple.com/...` for `iPhone14,7_27.2.1_24B156_Restore.ipsw` etc.
  - The pinned owngoal action does the equivalent for macOS 27.2.1 using `scripts/fetch-macos-firmware.py`
    (see `owngoal-findings.md`).

## Authority status

- Kernel code: GPL-3.0-or-later reuse permitted with obligations above (subject to legal review of
  combining with other components).
- Running the macOS/iOS workload requires Apple proprietary firmware downloaded at runtime. The Apple
  software license restricts use to Apple-branded hardware (`apple-license-verification.md`); iDroid's
  README also places license compliance on the user. No documented authorization for GitHub-hosted
  non-Apple Linux runners was found. => **macOS/iDroid-on-GitHub-Linux experiments blocked absent owner
  authorization**; the iDroid code itself remains a permitted GPL donor for a redistributable backend.
