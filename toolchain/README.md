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
| `zigcc` | `CC` wrapper over `zig cc` implementing the frozen cross-build contract: build scripts pass an Apple clang triple (`-target arm64-apple-macos27.0`, `--target=arm64-apple-macosx`) and the wrapper rewrites it to Zig's triple (`aarch64-macos.27.0`), defaults to `aarch64-macos.27.0`, drops `-arch <x>`, and adds the link-only Darwin stubs (`-F`/`-L`/`-Wl,-undefined,dynamic_lookup`); everything else passes through unchanged. |
| `darwin-stubs/` | Hand-written text TBD stubs (Security, CoreFoundation, Hypervisor, libiconv; no Apple content) so the Linux-host linker can resolve the framework/library names Darwin programs link against. Symbols resolve at runtime from Darling's guest frameworks; the guest oracle comparison still fails any unresolved symbol. |
| `setup_cross.sh` | Runner setup: verifies/installs Zig 0.17.1 via `zig.lock.tsv`, rustup 1.100.1 and the XSH-pinned nightly-2026-11-09 with `aarch64-apple-darwin`. Used by `.github/workflows/f1-qualify.yml`. |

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

## XSH release cross-build evidence (dev container, 2026-12-27)

`toolchain/xsh-cross-build.sh` (and the committed `campaign/cases/fixtures/buildxsh/build.sh`, which
verifies the pinned `xsh-src.tar.gz` archive sha256 `48f54813…` and uses the same recipe) built the
pinned `laputa-systems/xsh@cbfcff17…` release binary on Linux arm64:

- Zig 0.17.1 as linker/cc (`zigcc`), rust nightly-2026-11-09 (from `rust-toolchain.toml`) with target
  `aarch64-apple-darwin`, cargo registry mirror reachable; `cargo build --release --locked --target
  aarch64-apple-darwin -p xsh --bin xsh` finished rc 0.
- Artifact: 51,946,960-byte `Mach-O 64-bit arm64 executable` (`target/aarch64-apple-darwin/release/xsh`).
- Run in the dev Darling guest through the loader with `workload.xsh` (the frozen XSH fs workload
  script): output matched the Mac oracle receipt byte-exact (`write_read=true`, `alpha_size=16`,
  `binary_len=4 binary_matches=true`, `symlink_read=true`, rename/children/dangling lines).
- Link stubs: the final link needed `-framework Security -framework CoreFoundation -liconv`; Zig has
  only `libSystem.tbd`, so `toolchain/darwin-stubs` provides text TBD stubs with no Apple content.
- Mac oracle receipt: `campaign/cases/oracle/build.xsh_release.v1.json` (native nightly build on the
  Mac oracle, `run_argv ["./out/workload.xsh"]`; cross oracle receipts do not carry an artifact hash
  field — candidate artifact digests are recorded per run in the results file, e.g. 51,949,056 B
  (24.04) / 51,948,592 B (26.04) Mach-O arm64 in run 52051963836).

## Open F3-01/F3-02 items

1. First hosted qualification run at the integration SHA: confirm `toolchain/setup_cross.sh` works on
   `ubuntu-24.04-arm`/`ubuntu-26.04-arm` and the three cross cases (`build.c_project.hello.v1`,
   `build.rust_mixed_proc_macro.v1`, `build.xsh_release.v1`) build + run in the guest byte-exact.
   Candidate cross results are evaluated by `tools/eval/run.py check --suite cross` (build with
   `toolchain/zigcc`, verify ARM64 Mach-O, run under the launcher, compare receipts, record artifact
   digest before/after); the reported `pass_cross` results must be validated by the coordinator's
   ratchet (`make ratchet --update`) before acceptance.
2. Packaging `packaging.tar_roundtrip.v1` root cause: `pkg_probe.c` wrote `write(fd, pad, 1024)`
   into a 512-byte `pad` buffer, so the trailing 512 zero bytes came from uninitialized stack
   (nondeterministic between macOS and Darling); fix the fixture to two 512-byte writes and re-record
   its oracle receipt in the next epoch change (F3-02).
3. F3-03 outbound networking: `cli.net.*` (DNS non-localhost, HTTPS, cert validation, pinned
   download) still need a working guest resolver/trust path.
