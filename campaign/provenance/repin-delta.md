# Reference re-pin provenance delta (owner answer 6, 2026-12-26)

The owner selected "Re-pin darling/usr now" at the F0 checkpoint. Both new pins were resolved and
verified on GitHub at 2026-12-26T18:49Z via `git ls-remote` and the GitHub API; both are reachable,
`signed/verified=true` commits on their default branches. The oracle epoch stays `darwin27.3-26C62`
(not changed). Machine-readable rows: `repin-delta.tsv`.

## darlinghq/darling

- Old: `ed8d8f7ef47e587da6d647d18fe948f0e1bbcd74` (2026-12-26T17:31:36Z, merge #5750)
- New: `bc9200ec6d2d8fe9c729de9b9ce23bf02da032b0` (2026-12-26T18:32:57Z, merge #5687
  "screencapturekit-audio-output"), verified=true, master head
- Delta: `ahead_by=49`, 64 files changed; top paths `src/frameworks` (26), `tests/src` (19),
  `src/private-frameworks` (10), `src/external` (5), `src/startup` (1), `tools/ci` (1),
  `tests/mldr` (1), `tests/ppc-cfm` (1).
- License/notice unchanged: `LICENSE` blob `94a9ed024d3859793618152ea559a168bbcbb5e2` and
  `THIRD-PARTY-NOTICES.md` blob `0f6ce0e44b1173ceb6380073c418408e10dd9ec6` are identical at both
  commits; `.gitmodules` blob `28e62887f062ab60b8d19e75c18181b60149d3a9` is unchanged, so the 184
  submodule URLs stay the same. Five submodule gitlink pointers moved (`src/external/WebKit`,
  `cocotron`, `darling-dmg`, `foundation`, `libc`).
- License conclusion unchanged: GPL-3.0 family; the F0-02 open questions (APSL-1.1/2.0 files and
  submodules, 154 prebuilt Mach-O test fixtures provenance, legal review) remain open and are now
  under the owner-approved legal review. No redistribution claim is made.
- Evidence commands: `git ls-remote https://github.com/darlinghq/darling.git refs/heads/master`;
  `gh api repos/darlinghq/darling/commits/bc9200ec…`;
  `gh api repos/darlinghq/darling/compare/ed8d8f7e……bc9200ec…`;
  `gh api repos/darlinghq/darling/contents/{LICENSE,THIRD-PARTY-NOTICES.md,.gitmodules}?ref=<old|new>`.

## joshuarli/usr

- Old: `d9e41b76f64c963323f98e1b3be67b8d81cef45a` (2026-12-26T16:37:38Z, merge #416)
- New: `abf3d35947ab1684b2afec56a88bfd7db380d4fc` (2026-12-26T18:33:03Z, merge #422
  "fix/su-exec-number-range"), verified=true, main head
- Delta: `ahead_by=9`, 24 files changed: `src/su-exec.c`, host-admission and
  `tools/subagent-bridge/src/host_admission.xsh`, `tools/sync/sync_host.xsh`, `dotfiles/base/.local/bin/agent-admit`
  and `setup-kache`, tests, docs (`docs/xfx-xd-state.md`, `docs/verification/…`), `tools/sync/xfx.pin.json`.
- License unchanged: `LICENSE` blob `261eeb9e9f8b2b4b0d119366dda99c6fd7d35c64` and `LICENSING.md` blob
  `54a54874d3e804fedb56d30f5c715d3b90b66517` identical at both commits (Apache-2.0 with the same
  LICENSING.md scope limitation).
- Note: `~/repos/usr` local checkout is still at the old pin `d9e41b76` (it was not modified);
  `~/repos/laputa-systems/darling` is not checked out locally. New pins are verified from GitHub
  and must be pinned by SHA in F1 work (worker checkouts may fetch them read-only).

## Other references

`campaign/references.tsv` rows `action-donor`, `kernel-donor`, `buildlib`, `workload-xsh`,
`workload-ghostty` are unchanged; their F0-02 verification stands. The F0-05 donor trial used Darling
nightly build `20261225-4f16480bc4` (commit `4f16480bc4fa79c2dc51d000c416348980712863`); it remains an
explicitly recorded non-pinned trial artifact and is not the F1 source pin.
