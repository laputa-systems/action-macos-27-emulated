# Reference re-pin provenance delta — workload-xsh (XSH-781 + XSH-782 revision advance, 2027-01-02)

Owner-approved revision advance: incorporate XSH-781 (`xshi` re-enters the prompt after
SIGTERM/SIGHUP) and XSH-782 (`wait_children` drops terminal cancellation when a cancelled stage
finishes) into the frozen emulation corpus through the normal revision qualification procedure
(`campaign/preflight/xsh-revision-df05e890-to-c7b60060.md`). The oracle-host re-pin to `sentry`
(same macOS 27.3.1 build 26C91) is recorded in `campaign/preflight/oracle-epoch-repin-sentry.md`;
the frozen epoch name `darwin27.3.1-26C91` and `probes/oracle/identity.json`
(sha256 `bf30fcad…`) are unchanged.

## laputa-systems/xsh (workload-xsh)

- Old: `df05e890cc1d518343944e3108c311a11b852ac7` (first `origin/master` commit containing PR #1815;
  source archive 23,730,669 B sha256 `8786d24b3b0d3221812372c4093e9c28d6e6aa33ef24c9bb3b2a24b26ecea89a`).
- New: `c7b6006068c183d49c1b57be0e878270c2543d17` — the first `laputa-systems/xsh`
  `origin/master` commit that contains both upstream fixes:
  - XSH-781 fix `a600c573c74a134d2d4e1c9e282a657e854dd5a0`
    (`fix(xshi): stop re-entering prompt after a termination signal`; PR #1928 from
    `fix/xsh-781-sigterm-prompt`, merged as `941d713b5` on 2027-01-01 10:04:29 -0500);
  - XSH-782 fix `9b84e403427bc8863eda254e06049bdc9a3ceeec`
    (`fix(process): check cancellation after the last stage finishes`; PR #1933 from
    `fix/xsh-782-wait-children-order`, merged as `c7b600606` on 2027-01-01 11:09:43 -0500).

  `c7b600606` is the merge commit `Merge pull request #1933 from
  laputa-systems/fix/xsh-782-wait-children-order`, the first first-parent master commit after
  `941d713b5`. Verified with
  `git -C ~/repos/laputa-systems/xsh merge-base --is-ancestor a600c573c74a134d2d4e1c9e282a657e854dd5a0 c7b6006068c183d49c1b57be0e878270c2543d17`
  (exit 0) and
  `git -C ~/repos/laputa-systems/xsh merge-base --is-ancestor 9b84e403427bc8863eda254e06049bdc9a3ceeec c7b6006068c183d49c1b57be0e878270c2543d17`
  (exit 0); both also exit 0 against `07c42cdadc5a6ecb4aacf157fa3355d5ab8137fb`
  (tag `release-07c42cdadc5a6ecb4aacf157fa3355d5ab8137fb` on origin, the complete release after
  both, 2027-01-01 17:35:52 -0500). Between `df05e890` and `c7b600606` there are 592 commits
  (81 first-parent merges; 696 / 97 for the release commit). The first-origin/master-commit
  choice matches the previous revision advance (`edb2fe3e1` → `df05e890`).
- Source archive fixture: `campaign/cases/fixtures/buildxsh/xsh-src.tar.gz` regenerated with
  `git -C ~/repos/laputa-systems/xsh archive --format=tar c7b6006068c183d49c1b57be0e878270c2543d17 | gzip -n` — 24,142,661 B sha256 `43a97c37c7e0c49b2642a789bdf7c8f6d4c87e14df5ad869688a38279cc40fca`.
- License unchanged: `LICENSE` blob content 1087 B sha256 `5f4c342289f94a4d110aadbf35f3ca4a49c76ce92301c8524078499e31bd722c` at
  both commits (MIT; Copyright 2026 Joshua Li and XSH contributors); no redistribution claim.
  New bundled vendored crate `crates/vendor/aes-kw` (aes-kw 0.3.1, `license = "MIT OR Apache-2.0"`,
  `LICENSE-MIT` and `LICENSE-APACHE` present; vendored because the dependency mirror lacks
  aes-kw 0.3.1 — the Cargo.toml comment says to remove the path and vendor copy once the mirror
  serves it). Existing bundled vendored licenses (`third_party/regex-lite/LICENSE-*`,
  `crates/oxish-client/vendor/LICENSE-*`, `crates/xsh-allocator/LICENSE`) unchanged in scope (not
  newly audited).
- Delta: `git rev-list --count df05e890cc1d518343944e3108c311a11b852ac7..c7b6006068c183d49c1b57be0e878270c2543d17` = 592 commits
  (81 first-parent merges). Includes the XSH-781 prompt re-entry fix
  (`crates/xshi/src/interactive/term.rs`, `repl.rs`; new PTY regression test
  `termination_signal_does_not_reprint_the_prompt_after_cleanup` in
  `crates/xshi/tests/terminal_storm/mod.rs`), the XSH-782 termination cancellation fix in
  `src/runtime/process.rs` (new unit test
  `wait_children_observes_a_cancellation_recorded_as_the_last_stage_finishes`), the duplex poll
  wait fix XSH-779 (new script test `test_duplex_echo_round_trips_do_not_pay_a_poll_sleep` in
  `tests/xsh/process-duplex.xsh`), the darwin.hv Hypervisor.framework module, crypto
  SAE/AES-KW/HMAC/PBKDF2 additions, zip/search/fuzzy/source_count stdlib modules and their
  `tests/xsh/stdlib` suites, `native_executable_cache`, native profile phases, and the cgroup,
  process, unix and sema changes.
  Test-ID set changes and outcome comparison: `campaign/preflight/xsh-revision-df05e890-to-c7b60060.md`.
- Verification commands: `git -C ~/repos/laputa-systems/xsh fetch origin`;
  `git -C ~/repos/laputa-systems/xsh rev-parse origin/master`;
  `git merge-base --is-ancestor a600c573c74a134d2d4e1c9e282a657e854dd5a0 c7b6006068c183d49c1b57be0e878270c2543d17`;
  `git merge-base --is-ancestor 9b84e403427bc8863eda254e06049bdc9a3ceeec c7b6006068c183d49c1b57be0e878270c2543d17`;
  `git rev-parse c7b6006068c183d49c1b57be0e878270c2543d17^{tree}`;
  `git diff --name-status df05e890cc1d518343944e3108c311a11b852ac7 c7b6006068c183d49c1b57be0e878270c2543d17`;
  `git show c7b6006068c183d49c1b57be0e878270c2543d17:LICENSE | shasum -a 256`;
  archive sha256 recomputed with `git archive --format=tar c7b6006068c183d49c1b57be0e878270c2543d17 | gzip -n | shasum -a 256`.
- The `~/repos/laputa-systems/xsh` local checkout was only read (fetch, archive, diff, show);
  fixtures are built from the pinned commit tree, not the working tree.

## Related pins in the same lane (not runtime pins)

- Release fixture `campaign/cases/fixtures/release/xsh-release-c7b6006068c183d49c1b57be0e878270c2543d17-aarch64-apple-darwin`
  rebuilt from the exact `c7b6006068c183d49c1b57be0e878270c2543d17` tree in the Linux arm64 build
  container (strict symbol closure; allowlists unchanged).
- `campaign/cases/fixtures/bin/xsh_prebuilt` (the `cli.xsh.*` fixture) stays the upstream
  `release-cbfcff17` release binary (`0db586ffe6fbbbacc0f62fecd6e3d9581bf3a9fc08887db243a33e68f972595b`);
  not rebuilt in this lane.
- `tools/xsh-runtime.lock` (the campaign's pinned public XSH release for host tooling) and
  `qualification/usr`'s pinned `52c07fa` asset are unchanged.
- Runtime pin (`runtime/manifest` backend `laputa-systems/darling`), fork pins and the both-runner
  qualification gate are untouched.
