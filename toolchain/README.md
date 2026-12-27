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

## F3-01 remaining work (F3-01 is claimed; this directory is its start)

1. Linux-arm64 verification: run `verify_zig.sh aarch64-linux` on `ubuntu-26.04-arm`/`24.04-arm`
   (or in the ctrs dev container), build `buildproj` with it, verify the artifact is ARM64 Mach-O
   and runs in the Darling guest byte-exact against `campaign/cases/oracle/build.c_project.hello.v1.json`.
2. Rust: write `campaign/cases/fixtures/buildrust/` (binary crate with `build.rs` → C dependency via
   `toolchain/zigcc`, a proc-macro crate using only `std`/`proc_macro`, no crates.io deps), and
   `build.xsh_release.v1` recipe (cross-compile pinned `laputa-systems/xsh@cbfcff17…` with cargo
   `--target aarch64-apple-darwin`, Zig wrapper as linker/cc, vendored/locked crates; run the artifact
   under Darling and on the native Mac oracle). Oracle receipts and `cross.tsv` rows are added by
   F3-02 through the coordinator.
3. Record the `rustup target add aarch64-apple-darwin` archive pin installation step for the
   runners in the evaluator/toolchain setup (download verified against `rust.lock.tsv`, not a
   moving channel).
