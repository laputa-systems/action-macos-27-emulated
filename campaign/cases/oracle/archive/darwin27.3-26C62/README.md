# Archived oracle receipts — epoch `darwin27.3-26C62` (recorded 2026-12-27, superseded 2026-12-29)

These are the exact, unedited oracle receipts recorded on the first frozen oracle host
(macOS 27.3 build 26C62, Mac17,7 Apple M5 Max, 18 CPUs, 48 GiB, page size 16384; identity file
sha256 `1db53173a5d7fcff34419faa44adbad2d2ba4c980af6015cf5ac7fb23d7cd9b2`) while the worktree
pinned `workload-xsh` at `laputa-systems/xsh@cbfcff1791a41ceecc43db100081303af6355549`. The
receipts are historical evidence and are never edited; `index.tsv` is the archived copy of
`campaign/cases/oracle/index.tsv` at supersession (paths rewritten to this directory), and
`baseline.json` is the copy of `campaign/baseline/baseline.json` at supersession.

Superseded 2026-12-29 because the oracle host was upgraded in place to macOS 27.3.1 build 26C91
(three identity fields changed; every other identity field is identical) and the owner approved
an oracle epoch advance (`campaign/preflight/oracle-epoch-darwin27.3-26C91.md`) together with the
XSH revision advance to the post-PR-#1815 `origin/master`. Live receipts now live in
`campaign/cases/oracle/<case>.json` on the new epoch. The archived `xsh.*` receipts from this
epoch additionally preserve the old XSH revision evidence; the old-revision subset with its own
index and README is also kept in `campaign/cases/oracle/archive/cbfcff17/` for the revision
comparison (`campaign/preflight/xsh-revision-*.md`).

Contents: every `*.json` receipt that existed at supersession (90 indexed ledger receipts plus
`cli.identity.uname_sysctl.v1.json`, which moved to `campaign/cases/exclusions.tsv` and is not in
the index, and `xsh.release.native_hardware.v1.release-receipt.json`, the native-hardware receipt
referenced by the release case).
