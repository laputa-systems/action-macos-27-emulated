# F4-04 dev evidence — XSH release pipeline qualification

Status at this commit: upstream release pipeline, strict symbol closure, negative controls and
the baseline (F3) closure audit are **run and recorded** below. The full strict-closure
`--profile dist` cross-build (`qualification/release/build-release.sh` on the Linux arm64 dev
container `f2-dev`), native Mac execution of that artifact and guest parity are **in progress**
under heavy shared-host load and are updated in the follow-up commit; the exact command, its
observed progress and the remaining blockage are recorded in "In progress" below.

All commands were run verbatim; outputs are excerpts of the real logs.

## 1. Upstream pipeline read at the pin

Source: `laputa-systems/xsh@cbfcff1791a41ceecc43db100081303af6355549`
(`campaign/cases/fixtures/buildxsh/xsh-src.tar.gz`, sha256
`48f548139f1f8f88fa2d644e48a629afeecabb4680f77608eb8e6251891cc7b2`, 23,344,760 bytes).

Files read from the archive: `.github/workflows/release.yml`, `Makefile`, `dev/main.xsh`,
`dev/dist.xsh`, `dev/targets.xsh`, `dev/context.xsh`, `dev/release.xsh`, `dev/release_ci.xsh`,
`dev/verify.xsh`, `dev/install.xsh`, `dev/stage.xsh`, `dev/cargo_steps.xsh`, `dev/codegen.xsh`,
`dev/macos_linker.xsh`, `dev/libc.xsh`, `Cargo.toml`, `.cargo/config.toml`,
`rust-toolchain.toml`, `crates/xsh-codec/src/compression.rs`,
`crates/xsh-archive/src/create.rs`. The exact commands, profile, env and packaging semantics
are summarized in `README.md` ("Upstream production release commands", "Deltas table").

Key facts (evidence in the files above):

- Darwin release job runs on native macOS arm64 with Apple `ld`:
  `cargo dev dist --target aarch64-apple-darwin --docker never --ci`,
  `cargo dev release test-runner darwin`, `cargo dev release smoke`,
  `cargo dev release package`.
- `DIST_PROFILE` default `dist`; `Cargo.toml` `[profile.dist]` inherits `release`
  (`lto="thin"`, `opt-level=2`) and sets `lto="fat"`, `codegen-units=1`, `strip=true`.
- `-Z build-std=std -Z build-std-features=optimize_for_size`;
  `--no-default-features --features "xsh/net xsh/ssh xsh/tools xsh/allocator-bun"` for `xsh`;
  separate `xsht` build with `xsht/native-tests,xsht/allocator-bun`;
  `xsh-test-helper` built into `dist/` (not published).
- `MACOSX_DEPLOYMENT_TARGET=27.0`, `CFLAGS_aarch64_apple_darwin=-mcpu=apple-m1` (workflow env +
  policy appends `-mcpu=apple-m1`), `CARGO_TARGET_AARCH64_APPLE_DARWIN_RUSTFLAGS=-C target-cpu=apple-m1`
  + `-Zlocation-detail=none -Zunstable-options -Cpanic=immediate-abort -C target-cpu=apple-m1`.
- `XSH_CODEGEN=llvm`, `CARGO_INCREMENTAL=0` (workflow env); `links_with_mold` excludes `dist*`
  stages so release links use the system linker.
- Artifacts: `dist/{xsh,xsht}-<tag>-aarch64-apple-darwin` (0755) + `.sha256`;
  `dist/core-<tag>.tar.xz` + `.sha256`; `dist/xsh-<tag>-aarch64-apple-darwin.tar.xz` with
  `xsh`, `xshi -> xsh`, `xsht` (tar uid/gid 0, mtime 0, mode 0755, xz level 6); `dist/SHA256SUMS`.
  Tag = `release-<sha>`.
- Published sample confirming the naming/profile: `usr`'s pinned
  `xsh-release-52c07face589edfd1638557c3671e714f11185bc-aarch64-apple-darwin`
  23,550,208 B, sha256 `96d5cc12...` vs F3's 51,946,960 B unstripped `--release` build.

## 2. Deltas: upstream release vs F3 `buildxsh` / `toolchain/zigcc`

Recorded in `README.md` §"Deltas". In short, F3 `campaign/cases/fixtures/buildxsh/build.sh` runs:

```sh
RUSTC_WRAPPER= RUSTC="$rustc_bin" \
CARGO_TARGET_AARCH64_APPLE_DARWIN_LINKER="$cc" \
CC_aarch64_apple_darwin="$cc" \
    "$cargo_bin" build --release --locked --target aarch64-apple-darwin -p xsh --bin xsh
```

with `toolchain/zigcc` (`-Wl,-undefined,dynamic_lookup`), producing one 51,946,960 B
unstripped thin-LTO binary with default features (`native-tests` included), no `build-std`
optimize_for_size, no `-Zlocation-detail=none`/`-Cpanic=immediate-abort`, no target-cpu, no
`xsht`/`xshi`/core archive/checksums. The upstream release differs on every one of those
axes (`qualification/release/build-release.sh` reproduces the upstream cargo steps).

## 3. Strict symbol closure

Files: `toolchain/relink/` (see its README). Built from the permissive F3 binary's imports:

```sh
python3 toolchain/relink/check-closure.py <f3-xsh> --json f3_closure.json
```

Observed on the F3 `--release` binary (51,946,960 B, sha256
`00274423b7077ddf15de8d6ce0149bed9709e377385325dbf633042729ada59d`, in the dev container):

```
dylibs: ['/System/Library/Frameworks/CoreFoundation.framework/Versions/A/CoreFoundation',
         '/System/Library/Frameworks/Security.framework/Versions/A/Security',
         '/usr/lib/libSystem.B.dylib', '/usr/lib/libiconv.2.dylib']
imports total 380: libSystem 343, dynamic-lookup/unresolved 37 (Security 14, CoreFoundation 23)
dynamic_lookup_ordinal_imports: 37
closure-fail: 37 imports use the dynamic-lookup/unresolved ordinal (0xfe or 0)
audit_rc=1
```

So the F3 bring-up build fails the strict audit: its 37 unresolved imports are resolved by dyld
at run time instead of at link time. Full report: `evidence/f3_closure.txt` and
`evidence/f3_closure.json`.

Allowlists (`toolchain/relink/symbols/`): Security 14 symbols, CoreFoundation 23 symbols,
libiconv 0 (linked by libc's `#[link(name = "iconv")]` but no entry point imported).
`gen-stubs.py` renders the TBD v4 stubs with exactly these exports:

```
Security.tbd      exports: - targets: [ arm64-macos ] / symbols: [ _SecCertificateCopyData, ... 14 ]
CoreFoundation.tbd exports: - targets: [ arm64-macos ] / symbols: [ _CFArrayCreate, ... 23 ]
libiconv.tbd      exports: []
```

`strictcc` replaces `-Wl,-undefined,dynamic_lookup` with `-Wl,-undefined,error`, passes the stub
`-F`/`-L` paths, rewrites Apple clang target spellings, maps `-mcpu=apple-m1` to Zig's
`-mcpu=apple_m1`, and refuses any command-line `-undefined,dynamic_lookup`.

Zig 0.17.1 TBD parser finding (tested in f2-dev): `exports: []` accepts nothing, so the symbols
had to be declared; the accepted v4 form is `exports: - targets: [arm64-macos] / symbols: [...]`
(`exports: - symbol: _X` and `symbols: [...]` without the targets item fail with
`failed to parse TBD file: NotLibStub`). `-Wl,-U,_sym` is rejected by Zig's linker
(`unsupported linker arg: -U`).

### Negative controls

`sh toolchain/relink/test-negative.sh` (Zig 0.17.1) on the Mac host and in `f2-dev`:

Mac host (`evidence/negative-mac.log`):

```
[relink] allowlisted symbol _SecCertificateCopyData links with -undefined,error
/tmp/.../allowlisted: Mach-O 64-bit executable arm64
[relink] non-allowlisted symbol fails to link
error: undefined symbol: _strict_missing_probe
    note: referenced by .../missing.o:_main
[relink] removing _SecCertificateCopyData from the stub makes the allowlisted program fail
error: undefined symbol: _SecCertificateCopyData
    note: referenced by .../allowlisted.o:_main
[relink] permissive -Wl,-undefined,dynamic_lookup is refused
strictcc: refusing permissive undefined-symbol option: -Wl,-undefined,dynamic_lookup
[relink] all controls passed
```

Container log identical in substance: `evidence/negative-container.log`.

## 3b. Packaging and case-runner self-tests (Mac host)

- `qualification/release/package-release.py` on a synthetic source tree (the Zig `hello` Mach-O
  as `xsh`/`xsht`): `package: ok`, `validate: ok` (before core/archive, matching CI order),
  `core: ok`, `archive: ok`; `verify-artifacts.py` reports `artifact set ok: 8 files` and
  `tar -tvJf` of the platform archive shows `xsh` (0755, uid 0/gid 0, mtime 0), `xshi -> xsh`
  symlink, `xsht`; the core archive holds `core/lib/foo.xsh`, `core/ls`, `core/applets.json`,
  `core/xsht-config.ini`; `shasum -a 256 -c SHA256SUMS` OK. The core sidecar is named
  `core-<tag>.sha256` containing `core-<tag>.tar.xz` (upstream `checksum_line` semantics).
- `check-closure.py` exit codes: strict Zig-linked `hello` → 0; F3 permissive `xsh` → 1.
- `run-case.py --case xsh.release.pipeline.v1 --target oracle` and
  `run-case.py --case xsh.release.parity.v1 --target oracle` on this Mac host: `pass_release`
  with every policy invariant true and allowlist digests
  (`Security.txt` sha256 `bc45f639...`, 14; `CoreFoundation.txt` sha256 `87988f36...`, 23;
  `libiconv.txt` sha256 `e41485d5...`, 0); evidence `evidence/oracle-pipeline.json`,
  `evidence/oracle-parity.json`.

## 3c. Strict-closure full link (`--release` probe) executed on the Mac oracle

While the `--profile dist` build (section 4) was still compiling under shared-host load, a
strict-closure full xsh link was built with the same `toolchain/relink/strictcc` in the same
container on the pinned archive (`/tmp/xsh-rel/src-rel`, `cargo build --release --locked
--target aarch64-apple-darwin -p xsh --bin xsh`, default features — i.e. the F3 recipe with the
strict linker instead of `toolchain/zigcc`):

```
Finished `release` profile [optimized] target(s) in 108m 17s
51946944 bytes  sha256 622b4b65abe9da30ecb308cbf9e23f108e1842af91d488cda48558ce6d25016e
```

Strict closure audit (`check-closure.py`, `evidence/strict-release-closure.txt`/`.json`):

```
library[1] /System/Library/Frameworks/CoreFoundation.framework/Versions/A/CoreFoundation: 23 imports
library[2] /System/Library/Frameworks/Security.framework/Versions/A/Security: 14 imports
library[3] /usr/lib/libSystem.B.dylib: 343 imports
dynamic_lookup_ordinal_imports: 0
total_imports: 380
closure: strict (no dynamic-lookup imports)
```

The same 380 imports as the F3 permissive build, now bound to explicit dylib ordinals, zero
dynamic-lookup imports; the link fails on any non-allowlisted symbol (negative controls).

This exact 51,946,944-byte Linux-produced artifact (copied byte-for-byte to the Mac oracle host,
sha256 re-verified `622b4b65…`) was executed natively on this Mac (macOS 27.3 arm64, epoch
`darwin27.3-26C62`) with `qualification/release/run-native.sh`
(`evidence/native-strict-release-run.log`):

```
Darwin arm64
Mach-O 64-bit executable arm64
622b4b65abe9da30ecb308cbf9e23f108e1842af91d488cda48558ce6d25016e  xsh_strict_release
xsh 0.0.1
workload_rc=0
6a39b667df3b57d6678e34a16922c4d48e419f88bbcb06e1b0c2470411fae82b  workload.stdout
E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855  workload.stderr (empty)
write_read=true
alpha_size=16
binary_len=4 binary_matches=true
symlink_read=true
rename_old_absent=true rename_new_present=true
children=alpha.txt,link.txt,moved.bin,nested
alpha_removed=true dangling_read_fails=true
children_after=link.txt,moved.bin,nested
startup_rc=0  (stdout/stderr empty)
xshi_rc=0  xshi.stdout sha256 dc51b8c96c2d745df3bd5590d990230a482fd247123599548e0632fdbf97fc22  ("ok\n")
```

The workload stdout sha256 `6a39b667df3b57d6678e34a16922c4d48e419f88bbcb06e1b0c2470411fae82b`
equals the `build.xsh_release.v1` oracle receipt byte-for-byte, and `--startup` / `xshi` smoke
match upstream's release smoke contract.

Note: this is the F3 `--release` profile (thin LTO, unstripped) linked strictly; the `dist`
profile build (fat LTO, codegen-units 1, strip, optimize_for_size std, upstream features) is
section 4.

## 4. In progress: exact production release pipeline build

Command (Linux arm64 dev container `f2-dev`, Ubuntu 26.04 arm64):

```sh
# /tmp/xsh-rel/src = pinned archive extracted (sha256 48f54813...)
# /tmp/xsh-rel/relink = toolchain/relink (strictcc, symbols, stubs)
export RUSTUP_HOME=/opt/rustup CARGO_HOME=/opt/cargo PATH=/opt/cargo/bin:/usr/local/bin:/usr/bin:/bin
sh /tmp/xsh-rel/build-release.sh /tmp/xsh-rel/src /tmp/xsh-rel/relink
```

Toolchain: cargo/rustc `nightly-2026-11-09` (cargo 1.102.0-nightly (c07ac2c4d 2026-11-06),
rustc 1.102.0-nightly (5b7b37aef 2026-11-08), host aarch64-unknown-linux-gnu) from
`/opt/rustup` with target `aarch64-apple-darwin`; Zig 0.17.1 (`/opt/zig/zig-aarch64-linux-0.17.1`,
on PATH as `/usr/local/bin/zig`); crates from the pinned mirror.

Observed as of 2026-12-27T06:45Z (build started 05:06Z): the first cargo step
(`--profile dist -Z build-std=std -Z build-std-features=optimize_for_size ... -p xsh --bin xsh`)
compiled with the upstream flags (`-C opt-level=2 -C linker-plugin-lto -C codegen-units=1
-C strip=symbols ... -Zlocation-detail=none -Zunstable-options -Cpanic=immediate-abort
-C target-cpu=apple-m1 --cfg feature="allocator-bun" --cfg feature="net" --cfg feature="ssh"
--cfg feature="tools" -C linker=/tmp/xsh-rel/relink/strictcc`), and is still in the final
`xsh` lib/bin units (fat LTO + build-std under shared-host load; the container is also running
other lanes' F4-01/F4-04 verification builds and Darling guest loops, load average 40-50 on
38 GiB with ~1 GiB free at times). Log:
`/tmp/xsh-rel/logs/dist-discovery.log` (inside the container).

Remaining once the build finishes: `payload-from-dist.py` (strict closure audit of dist
`xsh`/`xsht`), `package-release.py package|validate|core|archive`, `verify-artifacts.py`, copy
of `xsh-<tag>-aarch64-apple-darwin` to this Mac host and `sh run-native.sh ...` (workload +
smoke), guest parity through the launcher, artifact sha256/size table and oracle receipts.

### Guest parity try (blocked in this dev container)

Running the strict release xsh in the Darling guest in `f2-dev` through the launcher
(`launcher/macos27 run --timeout 120 --runtime-root /opt/darling -- ./xsh ./workload.xsh` as
`ubuntu`, and a direct `DARLING_NONROOT=1 /opt/darling-user/bin/darling exec ./xsh ./workload.xsh`
with `timeout 240`) returned `macos27: error=timeout detail=guest timed out after 120.0s` /
`direct_rc=124` with empty stdout/stderr. A trivial 50 KB Zig Mach-O `hello` and the F2
`identity_alias_probe` also timed out non-root in this container, and root mode fails
`Cannot unshare the UTS namespace to create darling-init: Operation not permitted`, so the
blocker is the non-root Darling bootstrap hang (principal steering lane F4-03), not this
artifact. The equivalent F3 cross case (`build.xsh_release.v1`) already passed in the guest on
both hosted ARM runners at `ec5a3ee` (run 52057069605). Guest parity for the strict dist
artifact remains to be run once F4-03 fixes the non-root hang or on the hosted runners.

### Reproducibility (not yet proven)

Only one strict build has completed (the `--release` probe); the `dist` build is still running,
and a second build at a different source directory was not feasible under the host load. The
byte-identical claim for two Linux rebuilds is therefore unproven at this commit; the probe log
is `/tmp/xsh-rel/logs/strict-release.log` (container) and the artifact sha256
`622b4b65…`. The oracle policy invariants (`run-case.py --target oracle`) carry the pinned
configuration; a reproducibility check needs two builds of the same recipe once the host is idle.

### Hosted-runner time estimate

On a 4 vCPU ARM runner: `build-std` optimize_for_size (std rebuild) plus the xsh `--profile dist`
compile (fat LTO, codegen-units=1) and the second xsh compile for `xsht` (`native-tests`
features) plus xsht link; the `--release` probe took 108 min on this contended 17-core container
with 1-2 CPU shares, which does not translate directly. A clean 4 vCPU estimate is ~40-70 min
for the three cargo steps; it fits the 90-minute cap but leaves little margin, so the release
build should run in its own job and pass the `dist` artifact/sha to other shards by artifact
transfer (the guest/parity and native_hardware candidate steps accept `--work-dir` and reuse a
cached build if the shards share a workspace; otherwise they need the transferred artifact).
