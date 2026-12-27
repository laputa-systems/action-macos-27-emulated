# qualification/usr — F4-02 development evidence

Development-only evidence collected on 2026-12-27 for `usr.suite.*` at the refreshed pin
`joshuarli/usr@99ad59773c5ddd86c25909697e6512c576168c53`. It is not hosted qualification and
changes no fixture, oracle, ledger, baseline or launcher file. The coordinator integrates the
oracle receipts and runs the sharded candidate matrix.

## Source pin and archive

```sh
git -C ~/repos/usr archive 99ad59773c5ddd86c25909697e6512c576168c53 > .work/tmp/usr-pin/usr-99ad5977.tar
shasum -a 256 .work/tmp/usr-pin/usr-99ad5977.tar
```

| item | observed |
|---|---|
| commit / tree | `99ad59773c5ddd86c25909697e6512c576168c53` / `5a41a4b66a56c8954b131924a76aa0e482ea71ab` (2100 files) |
| archive | 37,580,800 bytes, sha256 `f2dae733f2bf0317975af246105fcacfdddbb15dec183d89b91a4d409d4c8b95` |
| tree manifest | `manifests/source-tree.tsv`, sha256 `309fceb1e4e20ec548e63a187c1c34d546807fb6160782c2f8770a0e23af587d` |
| treeless check | `tar -tf` 2522 entries; git `ls-tree -r` 2100 files |

The local `~/repos/usr` checkout (at `3b3bf123`) was only read with `git -C`; the extracted scratch
tree was never modified.

## Native macOS oracle host (this machine)

- OS: macOS 27.3 (26C62), Darwin arm64 (`Darwin cf98729cc590 25.4.0 ...`), oracle epoch
  `darwin27.3-26C62`.
- Rust: `~/.rustup/toolchains/1.100.1-aarch64-apple-darwin/bin/{cargo,rustc}`, `cargo 1.100.1
  (3acc79c0c 2026-11-05)`, `rustc 1.100.1 (20ddd0171 2026-11-25)`, selected by
  `tools/usr-hook/rust-toolchain.toml`.
- Host cargo config `~/.cargo/config.toml` sets `rustc-wrapper = ".cargo/bin/kache"`; a wedged
  kache daemon failed one `cargo test` run with `daemon compilation did not complete`. Oracle runs
  therefore set `CARGO_BUILD_RUSTC_WRAPPER=` (empty) and a scratch `CARGO_HOME`; observed runs used
  neither the host cache nor the wrapper.
- Host load during the runs: 50–130 (shared dev Mac).

### Oracle results (`evidence/oracle-usr.json`, receipts in `evidence/receipts/`)

| case | status | observed |
|---|---|---|
| `usr.suite.hook_release.v1` | `pass_usr` | `cargo test --locked --release --target-dir target`: 59 passed, 0 failed, `test result: ok. 59 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.72s`; `cargo build --locked --release --bin usr-hook --target-dir target --target aarch64-apple-darwin` rc 0 (12m49s under host load); artifact 1,132,448 B Mach-O arm64 sha256 `4a49ad4e7885e358d615286ea2059a0c5c3832ab21c86d41cd87c3ecec96e327`; `--version` stdout `usr-hook 0.1.0\n` sha256 `11e59b91…`, grep rc 0 |
| `usr.suite.hook_notices.v1` | `pass_usr` | fresh HOME cache; `sh bootstrap/xsh-run aarch64-apple-darwin bootstrap/xsh-runtime.lock tools/usr-hook/notices.xsh --check` rc 0, 19.4 s, stdout/stderr empty (`e3b0c442…`), downloaded XSH asset 23,550,208 B sha256 `96d5cc12e4db6d87c6d81e7683a19e53215a35dcd365e66763394d00cf259141` |
| `usr.suite.sync_fresh_home.v1` | `pass_usr` | step A rc 0 (1 s): gh-output 1933 B sha256 `a044a1ab…`, parsed metadata digest `942fedc8…`; step B `sh sync` rc 0 (775 s): `✓ 54 applied · 1 tolerated · 2 up to date`, only task line `tolerated kache RuntimeError: kache setup failed…`, 229 LINK lines, 153 launchers in `$HOME/.local/bin`, 45 progress lines; report digests in the receipt |
| `usr.suite.library_bootstrap.v1` | `pass_usr` | fresh home cache; `sh $PWD/bootstrap/xsh-library-run aarch64-apple-darwin … tools/sync/test_runtime_driver.xsh` rc 0, 11.3 s, stderr empty, stdout 2 lines `<CACHE>/usr-xsh/96d5cc12…` and `<CACHE>/usr-xsh/buildlib-0b3d4c61…` (normalized sha256 `9f2cb960…`), 31 module files verified |

The first sync attempt without the applications override (kept for the record) exited 1 because
the oracle host already has owner-managed `/Applications/{Ghostty Custom,mactop,View}.app`
(`existing … is not managed by dl`); the oracle run in `oracle-usr.json` sets
`SYNC_APPLICATIONS_DIR`/`GHOSTTY_APPLICATIONS_DIR` to an empty per-case directory, modelling the
clean CI runner's `/Applications`, and succeeds with 54 applied.

Oracle logs: `evidence/logs/oracle-*`.

## Candidate development environment

Container `docker --context ctrs exec -u 1000:1000 f2-dev` (Ubuntu 26.04 arm64, 17 CPUs shared with
other work; container load average 15–65, host load average 50–130 during this work):

- `/opt/darling-user` unprivileged Darling nightly `darling-20261225-4f16480bc4`;
  `/work/runtime/compat/bin/libdarwin27compat.dylib` sha256
  `6ecdcf6cca1e922a85e01712a61b80655179684b95cba413c85dd836fda5af43`.
- Rust: rustup at `/opt/cargo/bin`, `RUSTUP_HOME=/opt/rustup`, `CARGO_HOME=/opt/cargo`,
  toolchain `1.100.1-aarch64-unknown-linux-gnu` with target `aarch64-apple-darwin`;
  `cargo 1.100.1 (3acc79c0c 2026-11-05)`, `rustc 1.100.1 (20ddd0171 2026-11-25)`, host
  `aarch64-unknown-linux-gnu`.
- Zig 0.17.1 at `/usr/local/bin/zig`; `toolchain/zigcc` and `darwin-stubs` at `/work/toolchain`.
- No `curl` binary in the container host (`sh: curl: not found`); network to `index.crates.io`
  (HTTP 200) and GitHub releases (HTTP 206 range request) works from the host.

### Candidate `usr.suite.hook_release.v1` host stages (Linux)

Commands run in the container (as uid 1000, `RUSTUP_HOME=/opt/rustup CARGO_HOME=/opt/cargo
PATH=/opt/cargo/bin:$PATH`), after extracting the verified archive to `/tmp/f402/work-hook`:

```sh
cd /tmp/f402/work-hook/tools/usr-hook
cargo test --locked --release --target-dir /tmp/f402/target
RUSTC_WRAPPER= CARGO_TARGET_AARCH64_APPLE_DARWIN_LINKER=/work/toolchain/zigcc \
  CC_aarch64_apple_darwin=/work/toolchain/zigcc \
  cargo build --locked --release --bin usr-hook --target-dir /tmp/f402/target --target aarch64-apple-darwin
```

| stage | result |
|---|---|
| `cargo test` (host target `aarch64-unknown-linux-gnu`) | rc 0, 575 s (crates fetched cold from crates.io: index HTTP 200, `static.crates.io` reachable); `cargo 1.100.1 (3acc79c0c 2026-11-05)`, `rustc 1.100.1 (20ddd0171 2026-11-25)`; same 59 tests `ok` (log `/tmp/f402/container-hook-test.out`) |
| `cargo build --target aarch64-apple-darwin` (zigcc linker) | did not complete in the dev container: started 05:42 UTC, still running/making no visible progress after 30+ min under container load 15–65 and host load 50–130 (the shared container also ran other lanes' `rustc`/`ld` builds on its 17 CPUs). Blocked on host contention, not on a build error observed in the log tail; the exact command above is the reproduction |
| guest `--version` | not reached in the container (depends on the above artifact). On the native oracle the same command printed `usr-hook 0.1.0` from the Darwin artifact; the candidate artifact stage runs the Mach-O inside the Guest via `launcher/macos27.py run -- ./bin/guest_shell` (the loader hello fixture ran in the guest in 62 s at 05:04 UTC with the same compat dylib) |

### Candidate guest probes (container, uid 1000)

All guest invocations used a fresh prefix (`HOME=<case>/.home TMPDIR=<case>/.tmp DARLING_NONROOT=1
/opt/darling-user/bin/darling prefix create`) and
`env -i PATH=... LANG=C.UTF-8 HOME=... TMPDIR=... DARLING_NONROOT=1 DARLING_CLEAN_ENV=1
/opt/darling-user/bin/darling exec /opt/darling-user/libexec/darling/usr/bin/env
DYLD_FORCE_FLAT_NAMESPACE=1 DYLD_INSERT_LIBRARIES=./.compat/libdarwin27compat.dylib
HOME=... PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin /bin/sh -c ...`.

| probe | observed |
|---|---|
| guest path mapping | guest cwd is `/Volumes/SystemRoot<host case dir>`; `/Volumes/SystemRoot` is Darling's host-root view (the probe found `/Volumes/SystemRoot/opt/cargo/bin/rustup`; an earlier loader hello run printed `hello.darwin.arm64 argc=2 ...` and left a file in the case dir) |
| guest `sh` startup | shell starts and runs builtins (`PWD`, `HOME`, `PATH`, `PREFIX=${DARLING_PREFIX}`), but under peak shared-host load the first external command did not finish within a 150 s timeout; `/opt/darling-user` image copy for `prefix create` is 0–8 s, guest startup adds minutes under load |
| guest `id` | `id -u`/`id -un` hangs (`p1` hung at `---id` after 900 s) — the non-root Directory Services / `getpwuid` bootstrap hang (F4-03 defect), even with the compat dylib requested via `DYLD_INSERT_LIBRARIES=./.compat/...`; a bare `darling exec /bin/sh -c 'ls -la'` also hangs on the same path |
| guest `curl` / network | not reached in the container probes because the shell blocks at `id`; host network to `api.github.com`, `index.crates.io`, `static.crates.io` and the GitHub release asset works from the container (HTTP 200/206), and F3-03 recorded guest DNS/TLS as working on the hosted runners (`cli.net.*` 4/4) |
| concurrent guest commands | a second `darling exec` against a prefix held by a hung guest times out; dev runs must use fresh per-case prefixes (as `run_cases.py` does) |
| container host tools | no `curl`, `git`, `make` in the container host; `python3`, `tar`, `gzip`, `cc`, `zig` 0.17.1 present; `cargo`/`rustup` at `/opt/cargo/bin` (not on default `PATH`); `/work/toolchain/zigcc` + `darwin-stubs` present; no `/Volumes/SystemRoot` symlink needed on the host (it is the guest's view) |

### Candidate per-case status in the dev container

| case | candidate status in dev container | blocker / evidence |
|---|---|---|
| `usr.suite.hook_release.v1` | host `cargo test` rc 0 (575 s); host `cargo build --target aarch64-apple-darwin` incomplete (shared-host contention, 30+ min); guest `--version` not reached | exact commands above; container load 15–65, host load 50–130 |
| `usr.suite.hook_notices.v1` | not run to completion in the container | guest shell startup blocked by the non-root `getpwuid` hang; additionally `notices.xsh` runs `cargo tree`/`cargo metadata`, so the guest needs a Darwin `cargo` on PATH — the Linux host `cargo` under `/Volumes/SystemRoot` is not a Darwin binary (executing a Linux ELF inside the Darling guest is not established; `run_cases.py --darwin-toolchain DIR` stages Darwin `cargo`/`rustc` instead). Hosted F4 needs a pinned Darwin Rust toolchain source for the guest (coordinator/toolchain decision; not in this unit's scope) |
| `usr.suite.sync_fresh_home.v1` | not run in the container | guest shell startup blocked by the same hang; additionally the sync installs ~140 MB of locked assets and runs installers (npm, native installers, `dnf`/dmg-less tools) inside the guest, which needs several minutes on a healthy host and was not attempted under this load |
| `usr.suite.library_bootstrap.v1` | not run in the container | guest shell startup blocked by the same hang; the equivalent native oracle run passed in 11.3 s and downloads the pinned XSH + buildlib assets over guest HTTPS, which F3-03 established works on hosted runners |

The container's `/opt/darling-user` is the same Darling nightly (`darling-20261225-4f16480bc4`)
as F3; the F4-03 lane exists precisely to fix the non-root bootstrap hang. The runner
(`run_cases.py`) and the oracle receipts (`evidence/oracle-usr.json`) are ready for the
coordinator's hosted F4 sharded matrix, where the guest has full CPU and the F4-03 fix is
integrated.

### Reproduction commands

```sh
# native oracle (macOS 27.3 arm64, rustc 1.100.1):
python3 qualification/usr/run_cases.py --target oracle \
  --usr-archive .work/tmp/usr-pin/usr-99ad5977.tar \
  --toolchain-bin "$HOME/.rustup/toolchains/1.100.1-aarch64-apple-darwin/bin" \
  --out .work/tmp/oracle-usr.json

# candidate (Linux arm64 runner with Darling + launcher/macos27.py):
python3 qualification/usr/run_cases.py --target candidate \
  --usr-archive .work/tmp/usr-pin/usr-99ad5977.tar \
  --runtime-root /opt/darling --launcher launcher/macos27.py --mode nonroot \
  --out .work/tmp/candidate-usr.json
```

The two fast oracle cases (notices, library bootstrap) were produced by the first command
with `--cases usr.suite.hook_notices.v1,usr.suite.library_bootstrap.v1`; the other two oracle
receipts come from the native-host runs logged in `evidence/logs/oracle-*` and merged into
`evidence/oracle-usr.json` (the runner's `--target oracle` path reproduces the same three
commands natively).
