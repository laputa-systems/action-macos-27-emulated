# Commands run and observed exit codes (F0-02 audit)

Scratch directory (outside git, disposable): `/Users/josh/repos/laputa-systems/action-macos-27-emulated/.work/tmp/f0-02-cache/`.
All `gh` commands used the existing authenticated account (`gh auth status` exit 0; account `joshuarli`;
token never written to files). No proprietary binaries were downloaded; only metadata, raw open-source
text files, and HEAD requests were made.

## Reference verification (GitHub API)

| command | exit | observation |
|---|---|---|
| `gh api repos/{owner}/{repo}/commits/{pinned_sha}` (7 refs, loop from campaign/references.tsv) | 0 each | 7/7 commits exist; dates/subjects/verification/parents in `references-api.tsv` |
| `gh api repos/{owner}/{repo}` (7 refs) | 0 each | default_branch, archived/private/fork, license, pushed_at in `references-api.tsv` |
| `gh api repos/{owner}/{repo}/branches/{default_branch}` (7 refs) | 0 each | default heads; 5 equal pinned, darling/usr newer (see `ref-staleness.tsv`) |
| `gh api repos/darlinghq/darling/compare/ed8d8f7e...f1d27532` | 0 | status ahead, ahead_by 24, behind_by 0; files list has no LICENSE/NOTICE/README/THIRD-PARTY-NOTICES change |
| `gh api repos/joshuarli/usr/compare/d9e41b76...f49cf85c` | 0 | status ahead, ahead_by 2, behind_by 0; files list has no LICENSE/LICENSING.md change |
| `gh api repos/owngoal-dev/xcodebuild-linux-action-arm64/releases` | 0 | 2 releases, 4 assets; see `owngoal-release-assets.tsv` |
| `gh api repos/{repo}/git/trees/{sha}?recursive=1` | 0 | action-donor 23 entries, kernel-donor 2123, open-runtime-donor 41174; `.truncated=false` for all three |
| `gh api -H "Accept: application/vnd.github.raw+json" repos/.../contents/{path}?ref={sha}` | 0 for present files; 1 with "Not Found (HTTP 404)" expected for absent paths | fetched owngoal scripts/workflows, iDroid LICENSE/README/TRADEMARKS/CONTRIBUTING, darling LICENSE/THIRD-PARTY-NOTICES/README, submodule APPLE_LICENSE files; recorded sha256 in `license-files.tsv` |

## Local checkouts (no writes)

| command | exit | observation |
|---|---|---|
| `git -C <path> status --short --branch; git -C <path> rev-parse HEAD` (5 paths) | 0 | see `local-checkouts.tsv` |
| `git -C <path> cat-file -e <pinned_sha>^{commit}` (usr, buildlib, xsh, ghostty) | 0 | pinned commit present in all four local checkouts |
| `git -C ~/repos/laputa-systems/buildlib merge-base --is-ancestor HEAD d2cf4d149...` | 0 | local HEAD 11a1d8af is ancestor of pinned (144 commits behind) |
| `git -C ~/repos/laputa-systems/xsh merge-base --is-ancestor HEAD cbfcff17...` | 0 | local HEAD 96ab6516 is ancestor of pinned (3 commits behind) |
| `git -C ~/repos/usr show d9e41b76:LICENSE` etc. (4 repos) | 0 | license sha256 recorded in `license-files.tsv` |

## Open-source shallow clones (scratch only)

| command | exit | observation |
|---|---|---|
| `git init clones/idroid; git -C clones/idroid fetch --depth 1 origin 1a7bada...; git -C clones/idroid checkout FETCH_HEAD` | 0 | HEAD exact pinned; 35 MB; 1970 files |
| same for `clones/darling` @ ed8d8f7e... | 0 | HEAD exact pinned; 233 MB; 184 uninitialized submodule gitlinks |
| `file -b --mime-type` / `file -b` scans over both clones | 0 | iDroid: 0 Mach-O/ELF/PE; darling: 154 Mach-O (all `tests/src/bin/`), 77 i386 + 77 x86_64 |
| `rg -o 'SPDX-License-Identifier: ...'` in darling; SPDX first-line loop in iDroid | 0 | counts in `idroid-findings.md`, `darling-findings.md` |
| `otool -L tests/src/bin/i386/10.2/cfbridge.m.bin` | 0 | links to macOS frameworks/libSystem versions from 10.2 era (test fixture) |
| `gh api repos/darlinghq/{darling-xnu,darling-Libsystem,darling-dyld,darling-security,darlingserver,darling-libdispatch,darling-libpthread}` + tree/license reads | 0 (darlingserver/security/libpthread API license null) | submodule license survey in `darling-findings.md`, `license-files.tsv` |

## Apple CDN / Apple license verification

| command | exit / HTTP | observation |
|---|---|---|
| `curl -sIL https://updates.cdn-apple.com/2026FallFCS/c202a724-db7e-4d56-917b-110aa0226507/UniversalMac_27.2.1_26B131_Restore.ipsw` | HTTP 200 | Content-Length 25,595,954,706; Last-Modified 2026-11-06 (`ipsw-head.txt`); file not downloaded |
| `curl -sSL -o apple/macOS27.pdf https://www.apple.com/legal/sla/docs/macOS27.pdf` | HTTP 200 | 6,253,590 bytes sha256 `c84027cb...`; PDF text extracted with Python (zlib streams); clause J quoted in `apple-license-verification.md` |
| `curl -sSL -o apple/xcode.pdf https://www.apple.com/legal/sla/docs/xcode.pdf` | HTTP 200 | 201,889 bytes sha256 `5e6bd16b...`; local text extraction not possible (custom font encoding); wording recorded from web-search snippet of same official URL |
| `curl -sSL -A Mozilla/5.0 -o apple/dev-license.html https://developer.apple.com/support/terms/apple-developer-program-license-agreement/` | HTTP 200 | 849,506 bytes sha256 `04445cbb...`; HTML text extracted; SDK/macOS non-Apple-branded clause quoted in `apple-license-verification.md` |

## Worktree validation

| command | exit | observation |
|---|---|---|
| `git status --short --branch` at start | 0 | clean on `lane/f0-02` at base `4c7ebc4e6206ddd6654262cd4f88ad4bde9a286f` |
