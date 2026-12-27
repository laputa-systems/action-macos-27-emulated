# Reference re-pin provenance delta — F4 (owner answer 6, 2026-12-27)

Owner F4 checkpoint form answer 6 (Chief of Staff request `1de46ab6-e29a-4cfe-8329-269685e0d358`):
"Update the usr pin to the current usr head when F4 starts (with reviewer sign-off)". The
`fleet-tools` pin (`joshuarli/usr`) is refreshed to the usr `main` head at F4 start; `workload-xsh`
stays at `cbfcff1791a41ceecc43db100081303af6355549` (owner answer 4). The oracle epoch stays
`darwin27.3-26C62`.

## joshuarli/usr

- Old: `abf3d35947ab1684b2afec56a88bfd7db380d4fc` (2026-12-26T18:33:03Z, merge #422
  "fix/su-exec-number-range")
- New: `99ad59773c5ddd86c25909697e6512c576168c53` (2026-12-27T04:19:16Z, "fix(checks): refuse cached
  passes after checkout changes"), `main` head resolved via `git ls-remote origin refs/heads/main`
  and GitHub API `commits/99ad5977…` → `verified=true`, reason `valid`.
- Delta: `ahead_by=86`, `behind_by=0`, 128 files changed, +10889/−530. F4-relevant upstream files
  are unchanged between the pins: `.github/workflows/ci.yml` blob `4a89c08f50f4`,
  `.github/scripts/usr-hook-build-macos.sh` blob `49c717a9500f`, `.github/workflows/usr-hook-release.yml`
  blob `2748c969e21c`, `tools/usr-hook/rust-toolchain.toml` blob `78d08ced70f7` (channel 1.100.1,
  targets aarch64-apple-darwin), `bootstrap/xsh-library.lock` blob `23fb030715ce`. Changed:
  `bootstrap/xsh-runtime.lock` blob `037342152906` → `e24f9532c847` (still pins XSH release
  `52c07face589edfd1638557c3671e714f11185bc`, aarch64-apple-darwin 23,550,208 B,
  sha256 `96d5cc12…`) and `bootstrap/xsh-checker.lock` blob `2350559d7a15` → `9afd33c3b790` (xsht
  release `52c07fa`).
- License unchanged: `LICENSE` blob `261eeb9e9f8b2b4b0d119366dda99c6fd7d35c64` and `LICENSING.md`
  blob `54a54874d3e804fedb56d30f5c715d3b90b66517` identical at both commits (Apache-2.0 with the
  same LICENSING.md scope limitation). No redistribution claim is made.
- Verification commands: `git ls-remote https://github.com/joshuarli/usr.git refs/heads/main`;
  `gh api repos/joshuarli/usr/commits/99ad5977…`;
  `gh api repos/joshuarli/usr/compare/abf3d359…...99ad5977…`; `git rev-parse <old|new>:{LICENSE,LICENSING.md}`;
  `git cat-file -t 99ad5977:<path>` for each F4-relevant file.
- The `~/repos/usr` local checkout is at `3b3bf123` and was only read (`git show`/`git rev-parse`),
  not modified; F4 fixtures are built from the pinned commit tree, not the working tree.
