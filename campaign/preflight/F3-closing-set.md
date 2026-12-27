# F3 closing set — Cross-toolchain, Rust/Zig/XSH cross-compilation, packaging and outbound networking

**Status: QUALIFIED** — hosted run 52057069605 at `ec5a3ee` (review-fix candidate) passes the F3
closing set on both `ubuntu-26.04-arm` and `ubuntu-24.04-arm` (identical pass sets; gate ok 70/70);
the first qualification run was 52051963836 at `6f74c89`. See `F3-qualification.md` and
`F3-independent-review.md`. The per-case state column below records the progression to this point.

Milestone: F3 — Cross-toolchain and packaging. **Owner approval recorded 2026-12-27**: principal
review `6e41e7af` relayed in Chief of Staff request `14583b30-7d46-4826-affd-0a4d14871ba0`
("F3 is awaiting approval. I would approve it with the expanded cross-compilation scope above.")
→ F3 `approved` in `campaign/approved.tsv`; F3-01..F3-03 accepted. F2 is qualified (run 52029317226 at
`bd1bb15`; baseline `runtime 48/52 (cli 45/45, packaging 3/4, services 0/1, swift 0/2)`, `host
14/14`, `cross 0/1`; `F2-qualification.md`).

Standing owner constraints: Apple-proprietary path blocked (no Apple SDK/Xcode/firmware ingestion —
the cross-toolchain must be lawful and redistributable without Apple content); no redistribution or
license-closure claim (APSL/GPL legal review open; Darling license-closure review is a release
blocker); least-privilege execution path; no host toolchain deletion; no fake success, hidden
fallback, skip or weakened downstream test; no performance work until F5; qualification failures
must fail the gate.

## Principal review steering adopted in F3 (verbatim quotes in `owner-decisions.md`)

1. **Rust cross-compilation in F3, not deferred to F4.** Pinned Zig as the initial cross-toolchain
   (subject to provenance verification) plus: Rust-to-Darwin cross-compilation; Cargo build scripts
   and proc-macro host/target separation; C dependencies compiled through Zig; **a real cross-built
   XSH release binary executed under Darling and on the native Mac oracle**. "A synthetic C project
   is insufficient to establish the toolchain architecture we actually need. XSH should drive it."
2. **Compat dylib is transitional infrastructure.** Document a convergence plan
   (`campaign/preflight/compat-convergence.md`); make the page-size scope honest in receipts
   (16 KiB semantics currently apply only to mappings tracked by the interposer).
3. **Qualify genuine outbound networking explicitly.** Add explicit F3/F5 cases for DNS
   (non-localhost), HTTPS, certificate validation and dependency download rather than letting the
   loopback-only cases stand in for CI networking.

## F3-gated cases (expanded closing set)

### Runtime cases (profile `cli` / `build` fixture execution)

| case ID | state at F3 start | gate | what it needs |
|---|---|---|---|
| `packaging.tar_roundtrip.v1` | **pass_native on both hosted runners** (final run 52051963836 at `6f74c89`) (run 52046799194 at `927b10a`): root cause was an out-of-bounds `write(fd, pad, 1024)` on a 512-byte buffer in `pkg_probe.c` (uninitialized stack bytes in the trailing zero blocks). Fixed to two 512-byte writes, fixture rebuilt, receipt re-recorded (`tar_sha256 4e40c0ed…`), baseline regenerated. | F3 | closed |
| `cli.net.dns_public.v1` | **pass_native on both hosted runners** (run 52051963836 at `6f74c89`); was **fixed in F3-03** (`c4e44f1`/`f0a7009`: in-process DNS client over `/etc/resolv.conf`) | F3 | `getaddrinfo("github.com", "443", AF_UNSPEC/SOCK_STREAM)` resolves (IPv4 present), `AI_NUMERICHOST` still rejects a hostname and accepts an IPv4 literal. Currently Darling's `getaddrinfo` delegates non-hosts/non-localhost names to a resolver whose `nsswitch.conf`/`resolv.conf` symlinks dangle in the guest image, so it hangs. Needs a real resolver path in the guest (host resolver passthrough or guest `/etc/resolv.conf`/`nsswitch` population) as a general Darwin behavior. |
| `cli.net.https_cert.v1` | **pass_native on both hosted runners** (run 52051963836 at `6f74c89`); was **fixed in F3-03** (`tls.c` time functions unblock certificate validation; verification uses guest CA bundle) | F3 | HTTPS GET to `https://github.com/` through the guest: `curl` exit 0, HTTP status 200, `ssl_verify_result=0` with the system trust store. Needs working DNS/connect/TLS/cert verification in the guest (Darling's Security/Keychain trust or a documented CA bundle path). |
| `cli.net.https_badcert.v1` | **pass_native on both hosted runners** (run 52051963836 at `6f74c89`); was **fixed in F3-03** (validation still rejects `wrong.host.badssl.com`, curl exit 60; no bypass) | F3 | Certificate validation must reject `https://wrong.host.badssl.com/` with curl exit 60 (`ssl_verify_result=1`). Guards against a shortcut that disables TLS verification to make `https_cert` pass. |
| `cli.net.download_pinned.v1` | **pass_native on both hosted runners** (run 52051963836 at `6f74c89`); was **fixed in F3-03** (DNS+TLS work; pinned 23,699,056 B XSH release verifies in guest) | F3 | Download the pinned XSH release asset (`23,699,056` bytes, sha256 `0db586ff…`) inside the guest via `curl -L`, verify length and SHA-256 with CommonCrypto in the probe (`download_ok=1`). A dependency download as CI actually performs it. |

Oracle receipts for the four outbound cases are recorded on the macOS oracle host
(`campaign/cases/oracle/cli.net.{dns_public,https_cert,https_badcert,download_pinned}.v1.json`).
`requires_network=outbound` marks them; the evaluator/launcher must pass the row `timeout_sec` to the
launcher for candidate runs (the launcher's default 14 s inner timeout is too short for the
download; tracked in F3-03).

### Cross-profile cases (`cross.tsv`, profile `build`, report `pass_cross`)

| case ID | state at F3 start | gate | what it needs |
|---|---|---|---|
| `build.c_project.hello.v1` | **pass_cross on both hosted runners** (runs 52046799194 at `927b10a` and 52051963836 at `6f74c89`): built on the Linux host with `toolchain/zigcc`, verified ARM64 Mach-O, run in the Darling guest, oracle-exact. | F3 | closed |
| `build.rust_mixed_proc_macro.v1` | **pass_cross on both hosted runners** (52046799194 and 52051963836): build script + proc-macro host/target separation + C dep through Zig, run in guest, oracle-exact. | F3 | A Rust workspace in `campaign/cases/fixtures/buildrust/`: a binary crate with a `build.rs` (compiled and run on the **host**, emits `cargo:rustc-env`/links a C static library), a proc-macro crate (compiled for the **host** and executed at compile time to generate code), both using only `std`/`proc_macro` (no crates.io dependencies, offline-buildable), and a small C dependency compiled through the Zig wrapper. Cross-built on the Linux host with `cargo build --target aarch64-apple-darwin` (linker/cc = Zig wrapper), artifact verified Mach-O ARM64 and executed under Darling; the oracle receipt records the same program built natively on the Mac oracle. Proves build-script and proc-macro host/target separation and `cc`-through-Zig integration. |
| `build.xsh_release.v1` | **pass_cross on both hosted runners** (52046799194 and 52051963836; candidate XSH cross-build ~5.5 min, workload oracle-exact in guest). | F3 | The real XSH release binary cross-compiled from the pinned `laputa-systems/xsh@cbfcff17…` sources on the Linux host (cargo `--release --target aarch64-apple-darwin` with vendored/locked crates and Zig wrapper as linker/cc), executed under Darling (e.g. `xsh -V`, `xsh` smoke/workload script) and compared byte-exact with the native Mac oracle build/run receipt. XSH drives the toolchain: real crate graph, build scripts/proc-macros, C dependencies. |

Cross cases must also verify the artifact is ARM64 Mach-O (`pkg_probe macho`-style checks) and must
never count a host-executed Linux binary; negative controls for cross candidates (ELF substitution,
host-run instead of guest-run, source-manifest mismatch) are required before the F3 gate can pass.

## Toolchain pins (F3-01, `toolchain/`)

- **Zig 0.17.1** (MIT, `ziglang/zig` release tag `0.17.1`): `toolchain/zig.lock.tsv` records the
  official tarball URLs and SHA-256 for `aarch64-linux` (host) and `aarch64-macos` (oracle/dev),
  verified by download; `toolchain/zigcc` is the `CC` wrapper that maps the Apple clang triple
  `-target arm64-apple-macos27.0` to Zig's `-target aarch64-macos.27.0` and execs `zig cc`.
  Local verification: Zig 0.17.1 `zig cc -target aarch64-macos.27.0` built the frozen `buildproj`
  sources and the artifact printed the oracle output natively on the Mac (`buildproj_tag=buildproj-v1`,
  `buildproj_mix=113`, `buildproj_mix2=378`, exit 0).
- **Rust**: the GitHub-hosted runners carry `rustc`/`cargo 1.100.1`; F3-01 records the pinned
  `rustup target add aarch64-apple-darwin` std archive (version + SHA-256) so the cross target does
  not depend on a moving channel, and uses `toolchain/zigcc` as the target linker/cc.
- No Apple SDK/sysroot/Xcode content; Zig bundles its own macOS libc headers and stubs.

## F3 tickets

| unit | depends | owner scope | closing set | acceptance |
|---|---|---|---|---|
| F3-01 (accepted) | F2-06 (accepted) | `toolchain/`, `campaign/preflight/compat-convergence.md` | Zig provenance pin (`toolchain/zig.lock.tsv`, `verify_zig.sh`, `zigcc`), Rust cross target pin, XSH cross-build recipe, compat convergence plan | `toolchain/` files pinned+verified; `zigcc` wrapper builds `buildproj` to ARM64 Mach-O matching oracle; Rust target and XSH build recipe recorded with exact commands; convergence plan in preflight; no Apple content. |
| F3-02 (accepted) | F3-01 | `qualification/artifacts/` | `build.c_project.hello.v1`, `build.rust_mixed_proc_macro.v1`, `build.xsh_release.v1` end-to-end; evaluator candidate cross path; `packaging.tar_roundtrip.v1` fix | Cross cases pass_cross on both runners with host cross-build + guest execution + native oracle receipts; tar roundtrip pass_native; cross negative controls. |
| F3-03 (accepted) | F3-01 | `runtime/network/`, `runtime/compat/src/dns.c`, `runtime/compat/src/tls.c` | `cli.net.dns_public.v1`, `cli.net.https_cert.v1`, `cli.net.https_badcert.v1`, `cli.net.download_pinned.v1` | All four pass_native on both runners; no TLS-verification bypass; evaluator/launcher timeout pass-through for outbound rows. |

Coordinator-mediated paths: `tools/eval/**`, `campaign/**`, `runtime/loader/**`, `launcher/**`,
`runtime/compat/bin/**`, `runtime/compat/binary.sha256`, baseline. Workers never edit those.

## F3 gate conditions (all required before F3 closes)

1. Baseline does not regress: 48 accepted runtime IDs + 14 host IDs pass on both `ubuntu-26.04-arm`
   and `ubuntu-24.04-arm`.
2. Cross: `build.c_project.hello.v1`, `build.rust_mixed_proc_macro.v1`, `build.xsh_release.v1` all
   `pass_cross` on both runners: built by the pinned lawful toolchain on the Linux host, verified
   ARM64 Mach-O, executed inside the Darling guest, stdout/stderr/exit byte-exact against Mac oracle
   receipts (real-guest execution, never host-run; XSH release binary included).
3. Packaging + outbound networking: `packaging.tar_roundtrip.v1`, `cli.net.dns_public.v1`,
   `cli.net.https_cert.v1`, `cli.net.https_badcert.v1`, `cli.net.download_pinned.v1` all
   `pass_native` on both runners (oracle-exact).
4. Host cases 14/14 `pass_host`; `make preflight` OK; negative controls green including the F3
   controls in `tools/eval/negative_controls.py`: `cross_elf_substitution_rejected`,
   `cross_artifact_swapped_rejected`, `cross_forged_stdout_rejected`,
   `cross_forged_receipt_rejected`, `cross_delegated_rejected`, `cross_blocked_does_not_count`,
   `cross_source_manifest_mismatch_rejected`, `cross_host_elf_and_wrong_arch_rejected`
   (host ELF / x86_64 Mach-O / arm64 Mach-O artifact classification), and
   `tls_verification_bypass_rejected` (a fabricated badcert "verification off" stdout is rejected).
5. Evaluator recompute on the exact integrated candidate SHA (`make check --suite all`,
   `make ratchet ... --update` after a full sweep, `make gate PHASE=F3`); artifacts under
   `campaign/preflight/f3-runs/<run-id>/`; independent fresh-context review at the F3 gate.
6. Compat convergence plan recorded and receipts carry the compat digest + explicit page-size
   scope statement; no owner approval self-issued; no redistribution claim; no performance work;
   exclusions unchanged (8).

## Outbound networking case list (principal opinion 3; unit F3-03)

| case ID | endpoint | oracle output (recorded 2026-12-27 on macOS oracle) | candidate gap at F3 start |
|---|---|---|---|
| `cli.net.dns_public.v1` | DNS `github.com` (AF_UNSPEC, SOCK_STREAM) + `AI_NUMERICHOST` checks | `dns_rc=0 dns_has_ipv4=1 dns_has_ipv6=0 dns_resolved=1 numeric_hostname_rejected=1 numeric_address_ok=1` | hangs (guest resolver config dangles) |
| `cli.net.https_cert.v1` | HTTPS GET `https://github.com/` via `/usr/bin/curl` | `https_curl_exit=0 https_status=200 https_ssl_verify_result=0 https_ok=1` | DNS/TLS trust path untested and blocked by DNS |
| `cli.net.https_badcert.v1` | HTTPS `https://wrong.host.badssl.com/` | `badcert_curl_exit=60 badcert_ssl_verify_result=1 badcert_rejected=1` | must stay rejected after TLS work |
| `cli.net.download_pinned.v1` | `https://github.com/laputa-systems/xsh/releases/download/release-cbfcff17…/xsh-release-…-aarch64-apple-darwin` | `download_curl_exit=0 download_http_status=200 download_present=1 download_bytes=23699056 download_sha256=0db586ff… download_ok=1` | DNS/TLS blocked; 23.7 MB download needs the row timeout passed to the launcher |

## Not in F3

Services/launchd/XPC and Swift/Foundation (F5); XSH/usr full upstream test suites (F4); headless
Ghostty/fleet (F5); speed/footprint (F6+); smaller-runner qualification (F6/F7 later gate);
rewriting the compat dylib into Darling components (convergence plan only; no immediate rewrite).

## Hosted qualification evidence (F3 in progress)

Run **52046799194** at `927b10adbe6257bb16f6fe1e1cca40668ce06d46` (workflow run
`phase=F3, profile=cli, diag=true`; artifacts in `campaign/preflight/f3-runs/52046799194/`):
both `ubuntu-26.04-arm` and `ubuntu-24.04-arm` identical:
`pass_native 49` (all 48 previously accepted runtime + `packaging.tar_roundtrip.v1`),
`pass_host 14`, `pass_cross 3` (`build.c_project.hello.v1`, `build.rust_mixed_proc_macro.v1`,
`build.xsh_release.v1` — the XSH release cross-build took ~5.4 min per job),
`incorrect 7` (the four outbound `cli.net.*` cases plus the F5 `services.bootstrap.lookup.v1`,
`swift.foundation.v1`, `swift.hello.v1`).

Ratchet recompute on both result files at the exact candidate SHA: `{"ratchet":"ok","executed":73,
"accepted":{"runtime":49,"host":14,"cross":3},"new_passes":0}` after `--update`. Gate `PHASE=F3`:
`expected 70, missing [], failing = [cli.net.dns_public.v1, cli.net.https_cert.v1,
cli.net.https_badcert.v1, cli.net.download_pinned.v1]` — only the F3-03 outbound cases block F3.

Earlier run **52040715484** at `a5359c0` was cancelled after the evaluator hung on the first
60 s outbound case: the evaluator killed the launcher's process group at its own timeout while a
detached guest child still held the output pipes (`proc.communicate()` blocked). Fixed by giving
the launcher its row timeout and the evaluator a +15 s grace plus a bounded drain/kill in
`run_process`. F3-03 was still claimed at that candidate; it is accepted after the F3-03 integration (see below).

## F3-03 integration (compat dylib rebuilt)

F3-03 commit `f0a7009` (cherry-picked as `c4e44f1`) implements the outbound fixes:
`runtime/compat/src/dns.c` (in-process DNS client: `/etc/resolv.conf`, A/AAAA over UDP with TCP
fallback, search list, `EAI_NONAME`/`EAI_AGAIN`; no recursion into Darling's blocking resolver) and
`runtime/compat/src/tls.c` (time conversion functions bypassing Darling's blocking
`gmt_init`→`notify_register_check`→`bootstrap_look_up2` path that stalled TLS certificate
validation). Certificate verification uses the guest `/etc/ssl/cert.pem` bundle; nothing disables
verification. Rebuilt compat dylib sha256 `6ecdcf6cca1e922a85e01712a61b80655179684b95cba413c85dd836fda5af43`
(worker and coordinator builds identical); the four outbound cases pass byte-exact in the dev
container against the committed oracle receipts (dns `6c4df160…`, https_cert `b0dd1cef…`,
https_badcert `c0bfd551…`, download `e8e784a3…`), and `cli.net.dns_localhost.v1`,
`cli.net.tcp_loopback.v1`, `cli.net.unix_socket.v1`, `cli.xsh.network.v1` do not regress.
Hosted requalification at the F3 integration SHA is the next evidence step.
