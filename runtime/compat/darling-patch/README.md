# runtime/compat — upstream Darling patch proposals (F4-08)

Proposals for the recorded runtime (`darlinghq/darling` commit
`4f16480bc4fa79c2dc51d000c416348980712863`, nightly `darling-20261225-4f16480bc4`). Each proposal
removes the matching transitional interposer in `runtime/compat/src/` (see
`campaign/preflight/compat-convergence.md`). They were derived in the F4-08 dev container from the
pinned Darling source and the recorded runtime image; none is built into the recorded image.

## 1. `sysctl(3)` MIB and `sysctlbyname` identity/page-size tables must agree

Target: Darling's emulated `sysctl` in `libsystem_kernel` (the tables that serve both
`sysctl(3)` MIB lookups and `sysctlbyname(3)`).

Observed on the recorded runtime: `sysctlbyname("hw.pagesize")` and the compat `getpagesize`
return 16384, while `sysctl(3)` with the MIB from `sysctlnametomib("hw.pagesize")` returns 4096, and
the MIB entries for `kern.osproductversion` (`26.4`) do not match the aliased `sysctlbyname`
answers. The Go runtime (antigravity CLI, `internal/cpu`/`runtime.mem_darwin.go`) reads
`hw.pagesize` through `sysctl(3)` and rounds arena mappings to it; with 4096 it calls
`mmap(0x52406a000, 4096, ..., MAP_FIXED)` at a 4 KiB-aligned address, which the compat 16 KiB
`mmap` layer rejects (as Darwin 27 arm64 does with `EINVAL` on a misaligned `MAP_FIXED`).

Proposal:

- Serve `hw.pagesize` and the `kern.ostype`/`kern.osproductversion`/`kern.osversion`/
  `kern.osrelease` values from one table shared by `sysctlbyname(3)` and `sysctl(3)` MIB lookups
  (resolve the MIB through the same name→MIB mapping `sysctlnametomib` uses).
- The 16 KiB guest page-size virtualization itself belongs in Darling's memory management and
  `darlingserver` `mmap` path (see the `src/pagesize.c` row of
  `campaign/preflight/compat-convergence.md`), so the reported page size, the uname release and the
  kernel version come from the same emulated kernel identity.

Removal condition: `sysctl(3)` MIB and `sysctlbyname(3)` return the same identity and page-size
values in Darling; then delete the `sysctl`/`sysctlbyname` identity aliases from
`runtime/compat/src/identity.c` (the identity policy epoch itself remains the owner decision in
`campaign/preflight/owner-decisions.md`).

## 2. System version dictionary and `SystemVersion.plist`

Target: `src/frameworks/CoreServices/CMakeLists.txt` +
`src/frameworks/CoreServices/SystemVersion.plist.in` (generated from the emulated kernel version
properties `DARLING_OS_PRODUCT_VERSION`/`DARLING_OS_BUILD_VERSION`, published by libsystem_kernel)
and `src/external/corefoundation` `CFUtilities.c` (`_CFCopySystemVersionDictionary`,
`_CFCopyServerVersionDictionary`).

Observed on the recorded runtime: `/System/Library/CoreServices/SystemVersion.plist` and the
CoreFoundation dictionary report `ProductVersion` 26.4 / `ProductBuildVersion` 25E246. So `sw_vers`
prints 26.4 while the compat `uname`/`sysctl` policy reports Darwin 27.3.0/27.3/26C62, and
`tool:agent-desktop` refuses the guest with `macOS 27 or newer is required`; Swift
`ProcessInfo.processInfo.operatingSystemVersion` (over the same CoreFoundation dictionary) reports
the same 26.x value. QuickTime/Foundation code paths that read the dictionary see the same stale
epoch.

Proposal: build the recorded runtime with the Darwin 27.3 (26C62) emulated kernel version
(`ProductVersion`/`ProductUserVisibleVersion`/`iOSSupportVersion` 27.3, `ProductBuildVersion`
26C62) so `SystemVersion.plist`, `_CFCopySystemVersionDictionary`, `sw_vers`, `NSProcessInfo` and
the libsystem_kernel `kern.osproductversion`/`kern.osversion` strings are all generated from one
epoch (and, if a `ServerVersion.plist` is not present as on macOS client, keep
`_CFCopyServerVersionDictionary` returning NULL so callers fall through). The specific epoch is the
identity policy in `owner-decisions.md`; upstream Darling needs the build to set it consistently
rather than hardcoded 26.4/25E246 in the prebuilt image.

Removal condition: Darling's generated `SystemVersion.plist` and CoreFoundation dictionary match
the `uname`/`sysctl` identity epoch; then delete `runtime/compat/src/version.c` and its convergence
row (consumers: `tool:agent-desktop`, `swift.hello.v1` `swift_os_major=27`).

## 3. Flat-namespace `dlopen` dependency binding (Security/CoreServices/ColorSync)

Target: Darling's Mach-O loader / dyld (`src/external/dyld`, mldr's `dlopen` path) that handles
`DYLD_FORCE_FLAT_NAMESPACE=1`.

Observed on the recorded runtime (Bun 1.5.0 as used by the Claude Code native installer). A compat
`dlopen` interposer that preloaded CoreFoundation before Security/CoreServices/ColorSync was tried
in F4-08 and hung the guest (hosted run 52130056022 canceled after ~20 minutes; a `dlopen` hook
fires during loader/runtime initialization in Darling where resolving the real `dlopen` and opening
CoreFoundation deadlocks), so it was removed and this stays a runtime-loader fix:

```
Failed to load Security framework: dlopen(/System/Library/Frameworks/Security.framework/Security, 5):
Symbol not found: ___CFConstantStringClassReference
  Referenced from: /System/Library/Frameworks/ColorSync.framework/Versions/A/ColorSync
  Expected in: flat namespace
```

`dlopen(SecurityRTLD_LAZY|RTLD_LOCAL)` makes Darling load ColorSync and bind its undefined
`___CFConstantStringClassReference` before CoreFoundation's export is present in the flat
namespace (`ColorSync`'s `LC_LOAD_DYLIB` lists CoreFoundation; on macOS dyld loads the dependency
closure first). A fresh process that first `dlopen`s ColorSync or CoreFoundation
(`RTLD_NOW|RTLD_GLOBAL`) loads Security/ColorServices successfully (`dl_probe3` in the F4-08
evidence), which pins the failure to binding order rather than a missing symbol: the recorded
image's CoreFoundation exports `___CFConstantStringClassReference` in `__DATA,__objc_data`.

Proposal: in the flat-namespace loader path, when `dlopen` loads an image, load its
`LC_LOAD_DYLIB` dependency closure (including Foundation → CoreFoundation) and register the
dependencies' exports in the flat namespace before binding the requesting image's undefined
symbols (or bind deferred data references after all dependencies are mapped, as two-level dyld
does). Then `dlopen(Security, 5)` from a fresh guest process resolves ColorSync's constant-string
class through CoreFoundation without preloading CoreFoundation by hand.

Removal condition: the Bun native installer, or a `dlopen("/System/Library/Frameworks/Security.framework/Security", 5)`
probe from a fresh guest process, loads Security and CoreServices without the compat preload;
then delete `runtime/compat/src/dlopen.c` and its convergence row.

## Related runtime gaps recorded by F4-08 (no compat interposer)

- **`launchctl` domain subcommands** (`bootout gui/<uid>`, `bootstrap gui/<uid> <plist>`,
  `kickstart -k gui/<uid>/<label>`): the recorded image's `src/launchd/support/launchctl.c` is the
  2011 command set (`bootstrap -S <session-type>`, `load/unload/start/stop`); `bootout` and
  `kickstart` are unknown subcommands and `bootstrap gui/<uid>` is rejected. Translating to the old
  `load -S Aqua` path still needs the per-user launchd check-in fixed by
  `runtime/mach-bootstrap/darling-patch/0001-launchd-per-user-launchd-in-non-root-mode.patch`.
  Both are runtime-image changes; `tool:mactop` records the exact failure.
- **`hdiutil attach` of the Ghostty Custom UDIF/APFS DMG**: `darling-dmg`'s `hdiutil` front-end
  (`src/external/darling-dmg`, `main-hdiutil.cpp`) rejects the release image during
  `darling_dmg_open`/`darling_dmg_attach`; `tool:ghostty-custom` reports `release image is
  invalid`. A validation image is a read-only UDIF (zlib) with a GPT/APFS partition; whether the
  recorded `libdarling-dmg.dylib` was built with `DARLING_DMG_APFS` and which APFS feature fails is
  recorded in `campaign/preflight/F4-08-usr-sync-gaps.md`.
- **Homebrew bootstrap (`host:mac-packages`)**: the oracle Mac has Homebrew and the Brewfile
  packages, and its `host:mac-packages` task is applied by `host/macos/setup-macos brew packages`
  (`brew bundle`). In non-root Darling, `/usr/bin/git` is the xcrun stub (no usable Darwin git
  outside `/usr/bin/git` for Homebrew's `test_git`), the guest image has no
  `/Library/Developer/CommandLineTools/usr/bin/git`, Darling's `clt_install.py` cannot install
  CLT non-interactively, and `xcode-select --print-path` points nowhere usable. See the F4-08
  record for the probe results.
