# owngoal action-donor pinned audit — owngoal-dev/xcodebuild-linux-action-arm64 @ 77bd7c74a290c1eebfb6f4f64ed63a7158b561f1

Method: GitHub API repo/commit/tree/releases metadata + raw file fetch at the pinned commit. No release
asset, OCI image, IPSW or firmware member was downloaded.

## Repository metadata (verified via API)

- Repo created 2026-12-26T07:43:04Z; pushed_at 2026-12-26T15:51:39Z; size 94 KB; owner `owngoal-dev`;
  default branch `main`; archived=false, private=false, fork=false; GitHub API license = null.
- Pinned commit 77bd7c74... is a **root commit** (no parents), author date 2026-12-26T15:45:05Z,
  committer date 2026-12-26T15:51:38Z, subject "Initial release: Apple xcodebuild & swift test on ARM64
  Linux (iDroid)", verification.verified=false reason=unsigned. It equals the default-branch head.
- Recursive tree: 23 entries, 17 blobs, `.truncated=false`. **Zero** paths match
  `licen|copying|notice`; there is no LICENSE, COPYING or NOTICE file. Default copyright applies: all
  rights reserved; no code-reuse permission is granted by the repository. Treat as **integration
  reference only** until the owner obtains permission.

## What the action does (pinned files, with line numbers)

- `action.yml:103-110`: validates Linux + aarch64; with `free-disk-space=true` (default) runs
  `sudo rm -rf /usr/share/dotnet /usr/local/lib/android /opt/ghc /opt/hostedtoolcache/CodeQL /usr/local/.ghcup`
  (line 109) — deletes preinstalled runner toolchains, which the campaign contract forbids
  ("Never delete unrelated host toolchains to squeeze in a runtime").
- `action.yml:126-133`: calls `scripts/setup-idroid-macos.sh`.
- `scripts/setup-idroid-macos.sh`:
  - lines 16-19: `git clone --depth 1 https://github.com/tiann/iDroid.git` — **unpinned mutable HEAD**.
  - lines 39-41: downloads Go from `https://go.dev/VERSION?m=text` + `https://go.dev/dl/<latest>.linux-arm64.tar.gz` — **mutable latest**.
  - lines 38-46: builds `ikernel` and Go `fwprep` (`CGO_ENABLED=1 ./with-apfs.sh build`).
  - line 50: runs `scripts/fetch-macos-firmware.py --out "$FW_DIR"`.
  - lines 53-59: `IDROID_HEADLESS_MACOS=1 fwprep install -firmware ... -root "$ROOT" -device MacBookAir10,1`.
- `scripts/fetch-macos-firmware.py`:
  - lines 13-17: `IPSW_URL = https://updates.cdn-apple.com/2026FallFCS/c202a724-db7e-4d56-917b-110aa0226507/UniversalMac_27.2.1_26B131_Restore.ipsw`.
  - lines 19-24: downloads four IPSW members by HTTP Range: `Firmware/all_flash/DeviceTree.j313ap.im4p`,
    `141-12233-179.dmg`, `141-12293-176.dmg.aea`, `141-12228-174.dmg.aea`.
  - HEAD check of that URL returned HTTP 200, Content-Length 25,595,954,706 bytes, Last-Modified
    2026-11-06 (`ipsw-head.txt`).
- `patches/fwprep-headless-macos.py`: patches iDroid `install.go` at runtime to delete GUI/media
  directories and remove large `.dmg.aea` after extraction (`IDROID_HEADLESS_MACOS=1`).
- `action.yml:135-151` + `scripts/fetch-toolchain.sh`:
  - release mode (default, `toolchain-tag=toolchain-xcode-27.3`): streams `xcode-27.3-trimmed.tar.zst`
    and `xcode-27.3-metal.tar.zst` from the GitHub Release (`fetch-toolchain.sh:17-33`).
  - xcfetch mode: `go install github.com/lbr77/xcfetch@latest` (line 46), downloads official Xcode.xip
    from Apple CDN, clones `saagarjha/unxip` unpinned (line 49).
  - lines 61-68: links `Metal.xctoolchain`; lines 70-80: inside ikernel runs `xcodebuild -license
    accept` and `clang/swiftc/metal/xcodebuild -version` checks.
- `.github/workflows/reusable-xcodebuild.yml:69`: reusable workflow calls the action at `@main`
  (mutable ref). Default runner `ubuntu-24.04-arm` (line 13).
- `.github/workflows/sync-xcode-toolchain.yml`:
  - lines 4-7: runs weekly (`cron: "0 4 * * 1"`).
  - lines 9-12: source tag in `minimillionaire/macos-golden-gate-slim-xcode` GHCR image.
  - lines 56-79: builds `tools/tart-xcode-extract` (Go, `github.com/blacktop/go-apfs` + local patch);
    lines 115-159: extracts Xcode/SDKs/PrivateFrameworks/MetalToolchain DMG from the OCI image and
    normalizes tar headers to root:wheel; lines 161-203: publishes a GitHub Release. Job runner is
    `ubuntu-24.04-arm` (line 30).
- `README.md:59`: "Toolchains are synced weekly from `MiniMillionaire/macos-image` and published as `zstd`
  archives in Releases".

## Release assets (gh api repos/owngoal-dev/xcodebuild-linux-action-arm64/releases; exit 0)

See `owngoal-release-assets.tsv`. Key values:

| tag | asset | size (bytes) | published |
|---|---|---|---|
| toolchain-xcode-27.3 | xcode-27.3-trimmed.tar.zst | 1,750,931,576 | 2026-12-26T14:49:03Z |
| toolchain-xcode-27.3 | xcode-27.3-metal.tar.zst | 333,010,964 | 2026-12-26T14:49:03Z |
| toolchain-v1 | xcode-27.0-ios27.1-trimmed.tar.zst | 1,700,863,736 | 2026-12-26T07:54:02Z |
| toolchain-v1 | xcode-27.0-extras.tar.zst | 349,532,144 | 2026-12-26T07:54:02Z |

Release body (toolchain-xcode-27.3) states source OCI image
`ghcr.io/minimillionaire/macos-golden-gate-slim-xcode:27.3.1-xcode27.3` with manifest digest
`sha256:d7d14d10d8a156db13f2c826f8bd13948a9d621743741aa892b290675ac575f6`, and contents:
trimmed `Xcode.app` (MacOSX + iPhoneOS + iPhoneSimulator SDKs + Icon Composer.app/ictool) +
`/Library/Developer/PrivateFrameworks` + `/Library/Apple`; companion asset = ARM64-thinned
`Metal.xctoolchain`.

## Conclusion

- Code license: none → cannot reuse code; integration reference only.
- Assets: publicly redistributed Apple proprietary Xcode/SDKs/PrivateFrameworks/Metal toolchain on GitHub
  by a third party, and Apple macOS firmware downloaded from Apple's CDN at action runtime. Under the
  Apple terms verified in `apple-license-verification.md` (macOS license "For use on Apple-branded
  Systems"; use of Apple SDKs restricted to Apple-branded computers), running these on
  GitHub-hosted non-Apple-branded Linux runners is not authorized on the evidence available. The
  campaign's distribution gate is not satisfied: these assets and paths are **blocked** absent
  independently established authorization; do not ingest, cache, mirror or depend on them.
