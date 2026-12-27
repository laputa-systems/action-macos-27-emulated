# qualification/usr — usr end-to-end on the Darling candidate (F4-02)

Status: F4-02 dev prototype. This directory freezes the four owner-approved `usr.suite.*` cases
(F4 closing set, owner answer 3) against the refreshed `fleet-tools` pin
`joshuarli/usr@99ad5977…`, defines the exact upstream commands, where each stage runs, the oracle
comparison, and the runner that reproduces them on the candidate Darling guest and on the native
macOS oracle host. It is rationale and record plus an executable runner; the coordinator owns
`campaign/cases/usr.tsv`, the oracle receipts/index and the evaluator integration.

## Pinned source

| item | value |
|---|---|
| repository | `joshuarli/usr` |
| commit | `99ad59773c5ddd86c25909697e6512c576168c53` (2026-12-27T04:19:16Z) |
| tree | `5a41a4b66a56c8954b131924a76aa0e482ea71ab` (2100 files) |
| archive | `git -C ~/repos/usr archive 99ad5977…` — 37,580,800 B, sha256 `f2dae733f2bf0317975af246105fcacfdddbb15dec183d89b91a4d409d4c8b95` |
| tree manifest | `manifests/source-tree.tsv` (sorted `path`, `bytes`, `sha256`/symlink target), sha256 `309fceb1e4e20ec548e63a187c1c34d546807fb6160782c2f8770a0e23af587d` |
| license | Apache-2.0 with the `LICENSING.md` scope limitation (`LICENSE` blob `261eeb9e9f8b`, `LICENSING.md` blob `54a54874d3e8`); no redistribution claim |

The pinned usr tree is never modified: the runner extracts the verified archive into its scratch
directory per run.

## Frozen cases

`cases.json` is the frozen definition; `manifests/hook-release-test-ids.txt` (59 IDs, sha256
`99295e7e…`) is the complete per-test manifest for `usr.suite.hook_release.v1`.

| case ID | upstream command (unchanged) | candidate (Linux runner + Darling guest) | oracle (native macOS 27.3 arm64) |
|---|---|---|---|
| `usr.suite.hook_release.v1` | `.github/scripts/usr-hook-build-macos.sh` lines 8–11: in `tools/usr-hook`, `cargo test --locked --release --target-dir <root>/target`; `cargo build --locked --release --bin usr-hook --target-dir <root>/target --target aarch64-apple-darwin`; `<root>/target/aarch64-apple-darwin/release/usr-hook --version \| grep -q '^usr-hook [0-9]'` | `cargo test` and `cargo build --target aarch64-apple-darwin` run on the Linux arm64 host (rustc 1.100.1 from `tools/usr-hook/rust-toolchain.toml`, rust-std `aarch64-apple-darwin`, `toolchain/zigcc` as linker/cc — the same F3 cross-toolchain); the produced Mach-O arm64 `usr-hook` runs its `--version` stage inside the Darling guest | all three commands natively with rustc 1.100.1; `--version` prints `usr-hook 0.1.0` |
| `usr.suite.hook_notices.v1` | `sh bootstrap/xsh-run aarch64-apple-darwin bootstrap/xsh-runtime.lock tools/usr-hook/notices.xsh --check` | inside the Darling guest with a fresh cache: guest `sh`/`curl` download and verify the pinned XSH release asset (`52c07fa`, 23,550,208 B, sha256 `96d5cc12…`), XSH runs `notices.xsh --check`; the guest `cargo`/`rustc` are the pinned Darwin `1.100.1-aarch64-apple-darwin` rustup toolchain staged by `fetch-darwin-cargo.sh`, with a per-case `CARGO_HOME` whose registry cache is prefetched on the host before the guest run | native host, rustc 1.100.1 cargo; rc 0, empty stdout/stderr |
| `usr.suite.sync_fresh_home.v1` | `.github/workflows/ci.yml` macOS job: `sh tools/sync/github-release.sh pnpm --github-output <out>`; then `HOME=<ws>/.work/ci-home XDG_CONFIG_HOME=<ws>/.work/ci-home/.config TMPDIR=<ws>/.work/tmp SYNC_TOLERATE="tool:agent-browser,tool:ffmpeg,tool:python3,tool:zzz,kache" USR_PNPM_RELEASE_METADATA=<resolved> sh sync` | both commands inside the Darling guest (pinned XSH download + HTTPS API in guest; `xsh-library-run` + buildlib modules; fresh home and workspace staged under the case `.home`) | both commands natively with a fresh HOME; `SYNC_APPLICATIONS_DIR`/`GHOSTTY_APPLICATIONS_DIR` point at an empty per-case directory to model a clean runner `/Applications` |
| `usr.suite.library_bootstrap.v1` | `sh "$PWD/bootstrap/xsh-library-run" aarch64-apple-darwin "$PWD/bootstrap/xsh-runtime.lock" "$PWD/bootstrap/xsh-library.lock" tools/sync/test_runtime_driver.xsh` (the `RUNTIME_PROBE` usage in `tools/checks/check_driver.xsh`) | inside the Darling guest with a fresh cache and `SSL_CERT_FILE=/etc/ssl/cert.pem`: guest `sh` runs `xsh-library-run`, downloads the pinned XSH asset + `buildlib-xsh.zip` (316,606 B, sha256 `7f43a4db…`) over HTTPS, verifies all 31 module hashes, then runs the probe under XSH with `XSH_MODULE_PATH` | native host with a fresh cache; two stdout lines naming the cached XSH and `buildlib-<sha256(lock)>` |

The pnpm metadata step and fresh-home sync are the two upstream steps of the macOS CI job. The
job's other steps are host-runner prep and out of scope: removing preinstalled Brewfile packages
(the clean oracle/CI runner has none of the owner-managed apps), appending `/.work/` to
`.git/info/exclude` (an extracted archive has no `.git`), and `GITHUB_TOKEN` (the public pnpm
release endpoint works unauthenticated; a token, when present, is passed only through the
environment and never recorded).

## What is compared (gate observables)

- `usr.suite.hook_release.v1`: exit code 0 for test/build/version/grep; the complete 59-ID test map
  must equal `manifests/hook-release-test-ids.txt` (every ID `ok`, no missing/extra IDs) and match
  the oracle map; version stdout bytes equal the oracle (`usr-hook 0.1.0\n`); the artifact must be
  an ARM64 Mach-O executable (its sha256 is recorded, not compared across hosts).
- `usr.suite.hook_notices.v1`: exit code 0, stdout/stderr byte-identical to the oracle (empty),
  and the cached XSH asset bytes/sha256 equal the pinned `96d5cc12…`.
- `usr.suite.sync_fresh_home.v1`: step A exit 0 with one `result=` JSON line whose parsed metadata
  digest equals the oracle's (same pnpm release); step B exit 0 and the normalized report digest
  equals the oracle's: sorted task lines, final summary count line, sorted `LINK:` lines,
  normalized script stdout body (`$WS`, `.tmpXXXXXX`, `<HOST>` placeholders), installed launcher
  set under `HOME/.local/bin`, and the count of progress lines. stderr is recorded and hashed for
  evidence but not compared byte-for-byte (host tools such as `xattr`/`codesign` differ between
  macOS and Darling).
- `usr.suite.library_bootstrap.v1`: exit code 0, stderr empty and equal to oracle; stdout is two
  lines with fixed basenames (`96d5cc12…` and `buildlib-0b3d4c61…`) after normalizing the cache
  prefix to `<CACHE>`, equal to the oracle; cached asset bytes/sha256 and 31 library modules
  verified.

## Running

```sh
python3 qualification/usr/run_cases.py --target oracle \
  --usr-archive .work/tmp/usr-pin/usr-99ad5977.tar \
  --toolchain-bin "$HOME/.rustup/toolchains/1.100.1-aarch64-apple-darwin/bin" \
  --out qualification/usr/evidence/oracle-usr.json

python3 qualification/usr/run_cases.py --target candidate \
  --usr-archive .work/tmp/usr-pin/usr-99ad5977.tar \
  --runtime-root /opt/darling --launcher launcher/macos27.py \
  --guest-backend launcher --out .work/tmp/candidate-usr.json
```

`--target oracle` runs only on Darwin (it asserts `os.uname().sysname == "Darwin"`). Rust selection:
the oracle uses the pinned `1.100.1` toolchain binaries on PATH (`--toolchain-bin`); the candidate
host stages use `cargo` from PATH (rustup default `1.100.1` with target `aarch64-apple-darwin`,
installed by `toolchain/setup_cross.sh`) plus `toolchain/zigcc`, and clear `RUSTC_WRAPPER`/
`CARGO_BUILD_RUSTC_WRAPPER` so a host-level rustc wrapper cannot apply. `CARGO_HOME` may be
`--cargo-home`; a cold home fetches the 25 `Cargo.lock` packages from crates.io (sparse index +
`static.crates.io`) — the only network requirement of the build stages — and a warm home works
offline.

Candidate guest execution uses `launcher/macos27.py run` from a per-case directory with the small
Mach-O fixture `guest_shell.c` (built for `aarch64-macos.27.0`, source in this directory), so the
loader stages the compat dylib and runs the case's `sh` command inside the Darling guest exactly
like other cases. `--guest-backend exec` is a development-only shortcut that invokes
`<runtime>/bin/darling exec` directly with the same clean environment and compat injection.

## Candidate guest bridge for host tools

The Darling guest sees the host filesystem under `/Volumes/SystemRoot`. `hook_notices` runs `cargo
tree` and `cargo metadata` inside the guest, so the runner stages the pinned Darwin
`1.100.1-aarch64-apple-darwin` toolchain (`fetch-darwin-cargo.sh`): a `cargo`/`rustc` wrapper under
the case workspace execs the real Darwin binaries through `/Volumes/SystemRoot`. Before the guest
run the host `cargo` (`cargo metadata --locked` for the same manifest) fills a per-case
`CARGO_HOME` under the case `.home` with the crates.io sparse index and crate cache; the guest
wrapper points `CARGO_HOME` at that tree so `cargo tree`/`cargo metadata` need no network. This is
required because Darwin `cargo` dies with SIGILL while updating the crates.io index over HTTPS in
the non-root Darling guest (see `dev-evidence.md`, F4-06). The host must provide a
`/Volumes/SystemRoot -> /` symlink so the staged binaries and manifest paths resolve inside the
guest. No compilation happens through this bridge. XSH, its runtime and the buildlib modules are
the pinned Mach-O binaries executed inside the guest.

`library_bootstrap` runs the upstream `xsh-library-run` unchanged with `SSL_CERT_FILE=/etc/ssl/cert.pem`
(the guest's own system CA bundle). XSH's macOS `rustls-platform-verifier` path (native Security
framework/trustd trust evaluation) does not return in the non-root Darling guest; the explicit CA
bundle selects XSH's rustls/webpki/graviola verifier and the HTTPS download of `buildlib-xsh.zip`
still occurs inside the guest with certificate verification.

## Oracle policy and limitations

- Oracle receipts are recorded on the native macOS 27.3 (26C62) arm64 oracle host by
  `--target oracle`; candidate results are compared by the coordinator's evaluator against those
  receipts (IDs/maps, not totals).
- The oracle host's `/Applications` contains owner-managed apps (`Ghostty Custom.app`,
  `mactop.app`, `View.app`). Those make `sh sync` fail three tools with "existing … is not managed
  by sync" (observed in `dev-evidence.md`). The oracle run therefore sets the upstream-supported
  `SYNC_APPLICATIONS_DIR`/`GHOSTTY_APPLICATIONS_DIR` overrides (the same ones upstream's own
  `tools/sync/xsh_prepared.xsh` uses) to an empty per-case directory, modelling the clean runner's
  `/Applications`. Candidate and oracle both set them.
- `sh sync` installs the full default tool inventory for a desktop Darwin host (harnesses enabled
  in `harnesses.json`): ~150 launchers, ~140 MB of locked assets plus installers from GitHub
  releases and npm. It needs outbound HTTPS in the guest and takes several minutes on a healthy
  host; under a heavily loaded shared dev host it is much slower.
- Rust test binaries run on the host toolchain target (Linux `aarch64-unknown-linux-gnu` on the
  candidate, Darwin `aarch64-apple-darwin` on the oracle) because that is what upstream's
  `cargo test` does on its Linux and macOS runners; the compared unit is the 59 test IDs.
- The candidate `usr-hook --version` stage runs the Linux-produced Mach-O inside the Darling
  guest. The oracle runs its own Mach-O natively.
- Dev-container evidence in `dev-evidence.md` is development-only: it was collected in the shared
  Docker container `f2-dev` (Darling nightly `20261225-4f16480bc4`) under extreme host load
  (load average 50–130), not on hosted runners. `prefix create` and guest startup are much slower
  there than on hosted runners.
