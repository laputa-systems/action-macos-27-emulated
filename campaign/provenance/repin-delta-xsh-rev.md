# Reference re-pin provenance delta — workload-xsh (F4-18, 2026-12-29)

Owner steering (approved by Chief of Staff, 2026-12-29; F4-18): qualify and merge XSH PR #1815,
then formally advance the frozen XSH workload revision, establish a new native oracle and compare
the old and new workload revisions explicitly. The oracle epoch advance to
`darwin27.3.1-26C91` lands in the same lane (`campaign/preflight/oracle-epoch-darwin27.3-26C91.md`).

## laputa-systems/xsh (workload-xsh)

- Old: `cbfcff1791a41ceecc43db100081303af6355549` (master head at the F0 freeze, 2026-12-26; frozen F4-01 corpus, source archive
  23,344,760 B sha256 `48f548139f1f8f88fa2d644e48a629afeecabb4680f77608eb8e6251891cc7b2`).
- New: `df05e890cc1d518343944e3108c311a11b852ac7` — the first `laputa-systems/xsh` `origin/master` commit that contains PR #1815
  (`fix/stdin-pump-starvation`, commit `edb2fe3e1503a46e87f546eaf57accfe3cc1d18d`: the Darwin-only
  `sigwait` signal-relay race fix in `src/runtime/process.rs`), resolved via
  `git ls-remote origin refs/heads/master` and verified with
  `git -C ~/repos/laputa-systems/xsh merge-base --is-ancestor edb2fe3e1503a46e87f546eaf57accfe3cc1d18d df05e890cc1d518343944e3108c311a11b852ac7` (exit 0).
- Source archive fixture: `campaign/cases/fixtures/buildxsh/xsh-src.tar.gz` regenerated with
  `git -C ~/repos/laputa-systems/xsh archive --format=tar df05e890cc1d518343944e3108c311a11b852ac7 | gzip -n` — 23,730,669 B sha256 `8786d24b3b0d3221812372c4093e9c28d6e6aa33ef24c9bb3b2a24b26ecea89a`.
- License unchanged: `LICENSE` blob content sha256 `5f4c342289f94a4d110aadbf35f3ca4a49c76ce92301c8524078499e31bd722c` at both
  commits (MIT; Copyright 2026 Joshua Li and XSH contributors); no redistribution claim; bundled
  vendored third-party license files unchanged in scope (not newly audited).
- Delta: `git rev-list --count cbfcff1791a41ceecc43db100081303af6355549..df05e890cc1d518343944e3108c311a11b852ac7` commits; the drift includes PR #1814/#1818/#1822/#1813, the
  #1815 signal-relay fix and the intervening feature work (xsh-net proxy/url, xsht CLI surface,
  prepared-cache integration tests, stdlib html.xsh, tests/xsh additions, Linux kvm/net modules).
  Test-ID set changes and outcome comparison: `campaign/preflight/xsh-revision-cbfcff17-to-df05e890.md`.
- Verification commands: `git ls-remote origin refs/heads/master`;
  `git merge-base --is-ancestor edb2fe3e1 df05e890cc1d518343944e3108c311a11b852ac7`; `git rev-parse df05e890cc1d518343944e3108c311a11b852ac7^{tree}` (shell-quoted);
  `git diff --name-status <old> <new>`; `git show df05e890cc1d518343944e3108c311a11b852ac7:LICENSE | sha256sum`;
  archive sha256 recomputed with `git archive --format=tar df05e890cc1d518343944e3108c311a11b852ac7 | gzip -n | sha256sum`.
- The `~/repos/laputa-systems/xsh` local checkout was only read (`git fetch`, `archive`, `diff`);
  fixtures are built from the pinned commit tree, not the working tree.

## Related pins in the same lane (not runtime pins)

- Release fixture `campaign/cases/fixtures/release/xsh-release-df05e890cc1d518343944e3108c311a11b852ac7-aarch64-apple-darwin` rebuilt from the
  exact `df05e890cc1d518343944e3108c311a11b852ac7` tree in the Linux arm64 dev container (strict symbol closure; allowlists unchanged).
- `campaign/cases/fixtures/bin/xsh_prebuilt` (the `cli.xsh.*` fixture) stays the upstream
  `release-cbfcff17` release binary (`0db586ffe6fbbbacc0f62fecd6e3d9581bf3a9fc08887db243a33e68f972595b`);
  not rebuilt at `df05e890` in this lane.
- `tools/xsh-runtime.lock` (the campaign's pinned public XSH release for host tooling /
  `qualification/semantics`) and `qualification/usr`'s pinned `52c07fa` asset are unchanged: no
  `laputa-systems/xsh` GitHub release for `df05e890` exists yet (releases are cut from tags).
- Runtime pin (`runtime/manifest` backend `laputa-systems/darling`), fork pins and the both-runner
  qualification gate are untouched.
