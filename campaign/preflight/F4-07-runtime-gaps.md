# F4-07 — XSH Rust integration/socket/PTY capability gaps (opened 2026-12-27)

Filtered hosted diagnostics at main `c024d3c1` (run 52119790358 `runtime::os::` and 52119795787
`runtime::modules::net` on ubuntu-26.04-arm): the `os_*` (16 IDs) and `net_module_*` (10 IDs)
clusters that failed at `aab0e4f` now pass in the Darling guest; the integration failures at
`aab0e4f` were a cascade from the XSH macOS TLS platform-verifier hang, fixed by
`SSL_CERT_FILE=/etc/ssl/cert.pem` (004d9a2).

Remaining known integration gap:
- `integration::runtime::unix_connect_stream::unix_connect_stream_full_backlog_is_refused_at_once`
  hangs in the Darling guest (filtered run 52119793016 never finished; the test was missing from
  the 3600 s integration run at `aab0e4f`). The test listens with backlog 0 and loops blocking
  `UnixStream::connect` until connect is refused; on macOS a connect to a full AF_UNIX backlog is
  refused at once (ECONNREFUSED), on Darling's Linux socket layer the blocking connect waits.
  Capability: Darwin AF_UNIX backlog behaviour (`connect` refusing at once when the backlog is
  full). Fix in darlingserver or a compat socket interposer with a convergence row.
- `integration::libc_hygiene::no_migratable_libc_calls` failed at `aab0e4f`; needs re-check at the
  current SHA (source-scan test, expected independent of the guest).

`xsh.suite.rust.xshi_parity.v1` (368/377 failing at F4-05 head `11e6f5e`): the ptytest scenarios
over PTYs; tracked with F4-05 (PTY capability) since it is the same terminal layer as
`core_compat_extra::pty::*` (now passing at `11e6f5e`) and `xshi_cli::terminal_storm::*` (now
passing at `11e6f5e`).

`xsh.suite.scripts.stdlib.v1` at `6c7d1cc`: 1149 passed / 39 failed / 213 skipped. Clusters seen in
the log: git passthrough tests (`xcrun: error: cannot find tool 'git'` — Darling `xcrun` cannot
resolve `git`), PTY tests (env_*/cp_update prompts — F4-05), fs tests (copy_file sparse/fifo,
watch recursive, fcTL durability), and 2-minute timeouts (process_prims unix_exec, fs_prims
copy_file fifo). To be triaged in F4-07 after the next full matrix.
