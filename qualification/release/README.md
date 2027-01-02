# qualification/release — XSH release-pipeline qualification (F4-04)

Qualifies the actual `laputa-systems/xsh@c7b6006068c183d49c1b57be0e878270c2543d17`
(`workload-xsh` pin) **release pipeline** for `aarch64-apple-darwin`: the exact production
release commands, profiles, linker/compiler configuration, artifact set and packaging semantics,
with **strict symbol closure** (no blanket `-Wl,-undefined,dynamic_lookup`) and execution of the
exact Linux-produced artifacts on genuine Apple hardware (the native Mac oracle host).

Upstream evidence is read from the pinned source itself (`dev/`, `Makefile`, `Cargo.toml`,
`.github/workflows/release.yml` and `.github/workflows/release-darwin.yml` at `c7b60060`), not from README or totals.

## Upstream production release commands (at c7b60060)

`.github/workflows/release-darwin.yml`, job `package-darwin` (runner `smol-macos-arm64-xcode27` or
`xcode-27`, macOS arm64, Xcode 27), in order (the Darwin build has its own workflow since
`c7b60060`; it is dispatched by the Release workflow with the `sha` input and its publish job
`release-darwin` runs `cargo dev release add-darwin`):

| step | command | notes |
|---|---|---|
| toolchain | `rustup toolchain install nightly-2026-11-09 --profile minimal --component rust-src --component llvm-tools`; `rustup target add aarch64-apple-darwin` | channel from `rust-toolchain.toml` (`nightly-2026-11-09`); rustup default set to it |
| env | `CFLAGS_aarch64_apple_darwin=-mcpu=apple-m1`, `CARGO_TARGET_AARCH64_APPLE_DARWIN_RUSTFLAGS=-C target-cpu=apple-m1`, `XSH_CODEGEN=llvm`, `CARGO_INCREMENTAL=0` | workflow-level env (`CARGO_INCREMENTAL=0`, `XSH_CODEGEN=llvm`) plus job env |
| dist build | `cargo dev dist --target aarch64-apple-darwin --docker never --ci` | dispatches `dev/dist.xsh` `native_dist` (host is Darwin arm64 so `native_possible`, `--docker never`) |
| tests | `cargo dev release test-runner darwin --target aarch64-apple-darwin` | `cargo dev test macos --ci --target aarch64-apple-darwin` with `XSH_DEV_LINKER=system`, GNU `timeout` shim, `TMPDIR` resolved `.work/tmp` |
| smoke | `cargo dev release smoke --target aarch64-apple-darwin` | `xsh --startup`, `xshi --no-config -c "echo ok"` == `ok\n` |
| package | `cargo dev release package --target aarch64-apple-darwin` | copies `target/aarch64-apple-darwin/dist/{xsh,xsht}` to `dist/<product>-<tag>-<suffix>` (0755) and writes `<artifact>.sha256` (`sha256  filename\n`) |

The Release workflow's `release` job (Linux) runs for tag `release-<sha>`:
`cargo dev release validate` (default `--targets` = all three release triples; the Darwin
per-program artifacts must be there with matching sidecars), `cargo dev release archive` (all
triples), requires the Linux entries of `SHA256SUMS` unchanged, and uploads
`dist/*-aarch64-apple-darwin`, `dist/*-aarch64-apple-darwin.sha256`,
`dist/xsh-<tag>-aarch64-apple-darwin.tar.xz` and the full `dist/SHA256SUMS`.
`cargo dev release core` runs once in the `release` job: it packages the `core/` script tree into
`dist/core-<tag>.tar.xz` and `dist/core-<tag>.sha256` (platform-independent, one archive).

### `dev/dist.xsh` `native_dist` semantics (`c7b60060`)

`dev/targets.xsh` policy for `aarch64-apple-darwin`:

- `distribution_features = "xsh/net xsh/ssh xsh/tools xsh/allocator-bun"` (`--no-default-features`
  plus these; the default feature set is `allocator-bun,native-tests,net,ssh,tools` — the release
  build drops `native-tests`; `xsht` is built separately with
  `distribution_test_features = "xsht/native-tests,xsht/allocator-bun"`).
- `build_std_flags = "-Z build-std=std -Z build-std-features=optimize_for_size"`
  (overridable with `DIST_BUILD_STD_FLAGS`), passed verbatim to cargo; the `std` rlib is built from
  the pinned `rust-src` with `optimize_for_size`.
- profile: `DIST_PROFILE` unset → `ctx.profile = "dist"`, `cargo build --profile dist`.
- `Cargo.toml` profiles:
  - `[profile.release]` `lto = "thin"`, `opt-level = 2`, (default `codegen-units = 16`,
    `strip = "none"`, `panic` default) — this is what F3 `buildxsh` used via `--release`;
  - `[profile.dist]` `inherits = "release"`, additionally `lto = "fat"`, `codegen-units = 1`,
    `strip = true` (upstream production profile).
- `distribution_env` (Darwin arm64):
  - `MACOSX_DEPLOYMENT_TARGET = DARWIN_DEPLOYMENT_TARGET` default `27.0`;
  - `CFLAGS_aarch64_apple_darwin` = inherited CFLAGS + `-mcpu=apple-m1` (workflow passes
    `-mcpu=apple-m1`, so the effective value is `-mcpu=apple-m1 -mcpu=apple-m1`);
  - `CARGO_TARGET_AARCH64_APPLE_DARWIN_RUSTFLAGS` = inherited RUSTFLAGS (workflow:
    `-C target-cpu=apple-m1`) + `-Zlocation-detail=none -Zunstable-options -Cpanic=immediate-abort
    -C target-cpu=apple-m1`.
- Three cargo invocations, each `--locked --profile dist -Z build-std=std -Z build-std-features=optimize_for_size --target aarch64-apple-darwin`:
  1. `-p xsh --no-default-features --features "xsh/net xsh/ssh xsh/tools xsh/allocator-bun" --bin xsh`
  2. `-p xsht --no-default-features --features "xsht/native-tests,xsht/allocator-bun" --bin xsht`
  3. `-p xsh ... --bin xsh-test-helper` (in `target/<triple>/dist/`, test helper — not a released
     program; `targets.programs = ["xsh", "xsht"]`, `targets.products = ["xsh", "xsht", "xshi"]`,
     `xshi` is a symlink to `xsh` created by `ln -sf xsh target/<triple>/dist/xshi`)
- `verify.verify_all(ctx, native_execution)` before the helper build: each product in
  `target/aarch64-apple-darwin/dist/` must exist, be executable, ≥1024 bytes, and `file -b` must
  report `Mach-O` and `arm64`.
- `XSH_CODEGEN=llvm` keeps cargo on rustc's LLVM backend (no Forge) for dist.
- `dev/macos_linker.xsh`: `links_with_mold` excludes `dist*` stages, so dist and release links use
  Apple's `ld` (`XSH_DEV_LINKER` only affects dev/verification stages).

### Packaging semantics (`dev/release.xsh`)

- `package_binaries` (`release package`): for each product in `targets.programs = [xsh, xsht]`,
  copies `target/<triple>/dist/<product>` to `dist/<product>-<tag>-<suffix>` mode 0755 and writes
  `dist/<product>-<tag>-<suffix>.sha256` = `"<sha256>  <filename>\n"`.
  Suffix for `aarch64-apple-darwin` is `aarch64-apple-darwin`.
- `package_core` (`release core`): walks `core/` (excluding `core/tests/`), installs each `.xsh`
  command under `core/<relative without .xsh>` mode 0755, libraries under `core/lib/...` mode
  0644, generates `core/applets.json` (deterministic JSON: `generated_by: "dev/release.xsh"`,
  sorted applets/libraries/aliases from `core/aliases.json`; aliases must target existing applets
  and not collide), writes `core/xsht-config.ini` = `"module_path = ..\n  .\n"`, then creates
  `dist/core-<tag>.tar.xz` with the repo's own `archive.create` (tar GNU headers, uid/gid 0,
  mtime 0, xz level 6 via `lzma-rust2`), and writes `dist/core-<tag>.sha256`.
- `validate_artifacts` (`release validate`): for every triple in `targets.release_triples`
  (`aarch64-apple-darwin`, `aarch64-unknown-linux-musl`, `x86_64-unknown-linux-musl`) and every
  product, the per-program artifact (executable, non-empty) and its `.sha256` must exist and match
  `sha256  filename\n`; no unexpected files may be present in `dist/` for the validated triples
  (so for the full set the directory holds exactly 6 per-program artifacts + 6 sidecars + the
  platform `.tar.xz`s + `SHA256SUMS` + the `core` archive/sidecar).
- `package_archives` (`release archive`): for each triple, creates
  `dist/xsh-<tag>-<triple>.tar.xz` from a fresh staging dir containing `xsh` (0755), `xsht`
  (0755) and `xshi -> xsh` symlink, entries sorted `[xsh, xshi, xsht]`, tar uid/gid 0, mtime 0,
  xz level 6; then writes `dist/SHA256SUMS` listing every archive (`sha256  filename\n`) in
  lexical triple order (`aarch64-apple-darwin`, `aarch64-unknown-linux-musl`,
  `x86_64-unknown-linux-musl`).
- `smoke`: `dist/xsh --startup`; `cd /` and `dist/xshi --no-config -c "echo ok"` must print exactly
  `ok\n` with empty stderr.
- `verify_shipped_seams`: dist `xsh` must reject a native test module (`err[check.unresolved-name]`
  / ``unresolved name `test` ``) and must not read `XSH_PASSWD_FILE` fixture accounts through
  `lib.auth` (it prints the canonical account database's uid, not `424242`).
- `test_runner_darwin`: `cargo dev test macos --ci --target aarch64-apple-darwin` with
  `XSH_DEV_LINKER=system`, GNU `timeout` shim on PATH, `TMPDIR` = resolved `.work/tmp`.

### Release tag / naming

`RELEASE_TAG = release-<sha>` (workflow env); the tag is the full 40-hex release commit sha. The
published Darwin assets at tag `release-52c07fa...` (used by `usr`'s `bootstrap/xsh-runtime.lock`,
23,550,208 bytes sha256 `96d5cc12...`) are named
`xsh-release-52c07fa...-aarch64-apple-darwin` — confirming the `package_binaries` naming and the
`strip = true`/fat-LTO `dist` profile size (~23.5 MB vs 51.9 MB for the unstripped `--release`
bring-up build).

## Deltas between upstream's Darwin release build and F3 `buildxsh` / `toolchain/zigcc`

| aspect | upstream release (`c7b60060`) | F3 `buildxsh/build.sh` + `zigcc` |
|---|---|---|
| profile | `--profile dist` (`lto="fat"`, `codegen-units=1`, `strip=true`, inherits release `opt-level=2`, `lto="thin"` base) | `--release` (`lto="thin"`, `opt-level=2`, `codegen-units=16`, `strip="none"`) |
| std | `-Z build-std=std -Z build-std-features=optimize_for_size` | prebuilt target std |
| features | `--no-default-features --features "xsh/net xsh/ssh xsh/tools xsh/allocator-bun"` | default features (adds `native-tests`) |
| rustflags | `-Zlocation-detail=none -Zunstable-options -Cpanic=immediate-abort -C target-cpu=apple-m1` (+ inherited) | none |
| cflags | `-mcpu=apple-m1` (twice) | none |
| deployment target | `MACOSX_DEPLOYMENT_TARGET=27.0` | unset (Zig default for target `aarch64-macos.27.0` is 27.0) |
| linker | Apple `ld` via clang | `toolchain/zigcc` (`zig cc` with `-Wl,-undefined,dynamic_lookup`) |
| products | `xsh` + `xsht` (+ `xsh-test-helper`), `xshi` symlink, core archive, checksums, tar.xz | `xsh` only |
| undefined symbols | resolved at link (no unresolved imports) | `-Wl,-undefined,dynamic_lookup`: 37 unresolved imports left to dyld (Security/CoreFoundation; libiconv declared but unimported) |

`qualification/release/build-release.sh` implements the upstream `native_dist` cargo steps for
`aarch64-apple-darwin` on the Linux arm64 host with `toolchain/relink/strictcc` as the
CC/linker. `qualification/release/verify-artifacts.py` checks the artifact set, sidecars, platform
archive determinism (uid/gid 0, mtime 0, modes, `xshi -> xsh` symlink) and `SHA256SUMS`.

## Strict symbol closure design (`toolchain/relink/`)

See `toolchain/relink/README.md`. Summary:

- `strictcc` wraps `zig cc` for the Darwin target with `-Wl,-undefined,error` instead of
  `-Wl,-undefined,dynamic_lookup`; it rewrites Apple clang target spellings and
  `-mcpu=apple-m1` → `-mcpu=apple_m1` (Zig 0.17.1's spelling), passes the stub `-F`/`-L` paths,
  and refuses any `-Wl,-undefined,dynamic_lookup` argument.
- `symbols/{Security,CoreFoundation,Hypervisor,libiconv}.txt` are the exact allowlists derived
  from the release link's imports (14 Security + 23 CoreFoundation + 21 Hypervisor; libiconv 0
  — declared by libc's link attribute but not imported by the release xsh). The Hypervisor
  symbols (the `hv_*` entry points of `darwin.hv`, `src/modules/darwin/hv.rs`) were added for
  the `c7b60060` revision, whose dist link passes `-framework Hypervisor`; the GIC entry points
  are resolved at run time with `dlsym` and are not link imports.
- `gen-stubs.py` renders the TBD v4 stubs with those exact exports (Zig 0.17.1 needs the
  `exports: - targets: [arm64-macos] / symbols: [...]` form to resolve symbols from a TBD).
- `check-closure.py` audits the linked Mach-O: no import may use the dynamic-lookup/unresolved
  ordinal (lld Mach-O encodes unresolved imports with library ordinal 0; `0xfe` is the other
  dynamic-lookup encoding), every import must bind to an explicit dylib, and the
  Security/CoreFoundation/Hypervisor/libiconv import sets must equal the allowlists exactly.
- `test-negative.sh` proves: allowlisted symbol links; non-allowlisted symbol fails with
  `undefined symbol: _<name>`; removing a symbol from the allowlist makes the allowlisted program
  fail; `-Wl,-undefined,dynamic_lookup` is refused.

## Limitations / what differs from an upstream native release

- Upstream's release link uses Apple `ld` and the Xcode 27 SDK; this campaign links on Linux with
  Zig 0.17.1's Mach-O linker against hand-written text TBD stubs (no Apple SDK content). The
  stubs list only the symbols the pinned source imports, so a new import fails the strict link
  until allowlisted. All imports from libSystem (328 symbols for `xsh` at `c7b60060`)
  resolve from Zig's bundled `libSystem.tbd`.
- Upstream builds on a macOS arm64 runner; the Linux-host build is a cross-build. The release
  artifact here is therefore a Zig-linked Linux cross-build, not byte-identical to upstream's
  Apple-ld release. Running the exact Linux-produced artifact on the native Mac oracle is the
  qualification evidence (see `dev-evidence.md`).
- `xsh-test-helper` was built by the dist recipe (not part of the published artifact set).
- The `-Z build-std` std uses the pinned `rust-src` from `nightly-2026-11-09`, as upstream.
- `xsht` imports may include additional system symbols; the strict-closure application to the
  `xsht` link uses the same allowlists (the audit in `payload-from-dist.py` checks both `xsh`
  and `xsht`).

## Files

| file | purpose |
|---|---|
| `build-release.sh` | Upstream `native_dist` cargo steps for `aarch64-apple-darwin` with `toolchain/relink/strictcc` |
| `payload-from-dist.py` | Audits `target/<triple>/dist/{xsh,xsht,xshi}` and writes `closure-<product>.json` |
| `verify-artifacts.py` | Verifies the release artifact set (binaries, sidecars, platform/core archives, `SHA256SUMS`) |
| `README.md` | This document |
| `dev-evidence.md` | Commands, outputs, hashes, negative test, native Mac and guest evidence |
