# toolchain — pinned cross-toolchain (F3-01)

Lawful, redistributable Linux-host cross-toolchain for the ARM64 Darwin 27 target, without any
Apple SDK/sysroot/Xcode content. The initial toolchain is **Zig 0.17.1** (MIT), used both for C
(`buildproj`, C dependencies in Cargo build scripts) and as the link/cc driver for Rust's
`aarch64-apple-darwin` target.

## Files

| file | purpose |
|---|---|
| `zig.lock.tsv` | Pinned Zig release tag/version, license, official tarball URL, SHA-256 and byte size per architecture (`aarch64-linux` host, `aarch64-macos` oracle/dev). Both rows were verified 2026-12-27 by downloading the tarball and comparing size+SHA-256 with `ziglang.org/download/index.json`. |
| `verify_zig.sh` | Downloads the pinned tarball for an architecture, verifies size+SHA-256 against `zig.lock.tsv`, extracts it. `sh toolchain/verify_zig.sh aarch64-linux <dest>`. |
| `rust.lock.tsv` | Rust target pin for Rust-to-Darwin cross-compilation: `rust-std 1.100.1 aarch64-apple-darwin` archive URL and SHA-256 from `channel-rust-1.100.1.toml`, matching the runners' `rustc 1.100.1` (host receipt). |
| `zigcc` | `CC` wrapper over `zig cc` implementing the frozen cross-build contract: build scripts pass an Apple clang triple (`-target arm64-apple-macos27.0`) and the wrapper rewrites it to Zig's triple (`aarch64-macos.27.0`); everything else passes through unchanged. |

## Provenance verification (done)

- `zig-aarch64-linux-0.17.1.tar.xz`: 52,977,364 bytes, sha256
  `a1546d5646eb184437918d6635ca6b762a0e889eac09cef720ee7a1ed3fe7795` (matches the official
  `ziglang.org/download/index.json` shasum for 0.17.1).
- `zig-aarch64-macos-0.17.1.tar.xz`: 54,001,240 bytes, sha256
  `75f1bc7a1e9852f17ec9a0c1895f767c4ec56d46bc8a834920eece1d0359dd8d` (matches the official index).
- License: Zig is MIT (`ziglang/zig` LICENSE); no Apple content is bundled or needed (Zig ships its
  own macOS libc headers and libSystem stubs).

## Cross-build contract evidence (F3-01 start, 2026-12-27)

`campaign/cases/fixtures/buildproj` is built by `build.sh` with `CC=<zigcc> TARGET=arm64-apple-macos27.0`.
On the macOS host with Zig 0.17.1:

```sh
cc=campaign/cases/fixtures/buildproj/../../../../toolchain/zigcc
CC="$cc" TARGET=arm64-apple-macos27.0 sh src/build.sh "$PWD/out/hello_build"
./out/hello_build
```

Observed: a 50 KB `Mach-O 64-bit executable arm64`; running it natively printed exactly the oracle
receipt output (`buildproj_tag=buildproj-v1`, `buildproj_mix=113`, `buildproj_mix2=378`, exit 0).
`-target aarch64-macos`, `-target aarch64-macos.27.0` and `-target aarch64-macos.26.0` all built and
ran identically on the host; the wrapper pins `aarch64-macos.27.0` to match the target triple.

## Cross-build verification on Linux arm64 (dev container, 2026-12-27)

Container: Ubuntu 26.04 arm64 (`ctrs`), Zig 0.17.1 extracted from the verified
`zig-aarch64-linux` tarball, Rust 1.100.1 (`rustc 1.100.1 (20ddd0171 2026-11-25)`, `cargo 1.100.1`)
with target `aarch64-apple-darwin`, host `cc` (Ubuntu 15.2.0) for host-side crates.

- **C project (`buildproj`)**: `CC=toolchain/zigcc TARGET=arm64-apple-macos27.0 sh src/build.sh out/hello_build`
  produced a 50,312-byte `Mach-O 64-bit arm64 executable`; run through the candidate loader in the
  Darling guest it printed the oracle output (`buildproj_tag=buildproj-v1`, `buildproj_mix=113`,
  `buildproj_mix2=378`, exit 0).
- **Rust fixture (`campaign/cases/fixtures/buildrust`)**: workspace with a binary crate, a
  `build.rs` that compiles `csrc/mix.c` with `CC_aarch64_apple_darwin=<zigcc>` into an object linked
  into the binary, and a `proc-macro` crate (`buildrust-macros`, `std`/`proc_macro` only, no
  crates.io dependencies). Built with
  `RUSTC_WRAPPER= CARGO_TARGET_AARCH64_APPLE_DARWIN_LINKER=<zigcc> CC_aarch64_apple_darwin=<zigcc> cargo build --release --locked --offline --target aarch64-apple-darwin`
  → 783,248-byte `Mach-O 64-bit arm64 executable`. Run under Darling through the loader it printed
  exactly the native Mac build output:
  `buildrust_ok=1`, `c_tag=buildrust-c-v1`, `c_mix=113`, `c_mix2=378`, `macro_value=42`,
  `macro_tag=buildrust-macro-v1`, `build_target_is_darwin=1`.
  Notes: `zigcc` must rewrite `-target arm64-apple-macos27.0` → `aarch64-macos.27.0`, default to
  `aarch64-macos.27.0` when rustc passes no `-target`, and drop clang's `-arch arm64`; the host
  proc-macro and build-script crates link with the host `cc` (gcc). `rustc` emits a harmless
  `xcrun` SDK-search warning when no Apple SDK exists; Zig links `-lSystem`/`-lc` from its bundled
  macOS stubs (`-nodefaultlibs` is passed by rustc).
- **XSH release binary (`toolchain/xsh-cross-build.sh`)**: script written: installs the source's
  pinned toolchain from `rust-toolchain.toml` (`nightly-2026-11-09`, verified available on
  static.rust-lang.org) plus target `aarch64-apple-darwin`, then runs
  `cargo build --release --locked --target aarch64-apple-darwin -p xsh --bin xsh` with `zigcc` as
  linker/cc. The source's cargo config uses a sparse registry mirror
  (`crates.17166969.xyz`, reachable, HTTP 200). Full cross-build run is the next F3-01/F3-02 step.

## F3-01 remaining work (F3-01 is claimed; this directory is its start)

1. Run `verify_zig.sh` on the hosted runners (or the evaluator's toolchain setup step) and pin the
   `rust-std 1.100.1 aarch64-apple-darwin` archive install (verify against `rust.lock.tsv`) in the
   evaluator/action path.
2. Run `toolchain/xsh-cross-build.sh` against a clean checkout of the pinned `workload-xsh`
   reference on Linux arm64, record the artifact hash and run it under Darling and on the native Mac
   oracle (F3-02 adds the cross oracle receipts and `cross.tsv` rows for `build.xsh_release.v1` and
   `build.rust_mixed_proc_macro.v1`).
3. Add the evaluator's candidate cross path (build with pinned toolchain, verify ARM64 Mach-O, run
   in guest, negative controls) and the packaging/outbound fixes (F3-02, F3-03).
