# F4-08 — usr.suite.sync_fresh_home.v1 capability gaps (opened 2026-12-27)

The candidate `usr.suite.sync_fresh_home.v1` run completes in the Darling guest but `sync apply`
reports `✗ 6 failed · 48 applied · 2 tolerated · 1 up to date` against the native Mac oracle's
`✓ 54 applied · 1 tolerated · 2 up to date` (baseline runs 52119075512/52119523277 and
52127096988 on `ubuntu-26.04-arm` and `ubuntu-24.04-arm`). Evidence for the baseline:
`report.task_lines`, `report.summary_lines`, `step_b_stdout_preview` / `step_b_stderr_preview` of
the `f4-usr-ubuntu-*-usr.suite.sync_fresh_home.v1-52127096988` artifacts.

The frozen suite and oracle receipt are unchanged (link count and links digest already match the
oracle: 229 links, `links_sha256` `703ca509…`).

## What the oracle receipt actually records

On the native macOS 27.3 (26C62) oracle, `sh sync plan --show-all` (F4-08 dev reproduction)
reports 54 `apply` tasks, `pi-extensions` `check`, `host:mac-packages` `current` (Brewfile
packages installed) and `opencode-mcp` `current` (bridge absent). In the applied run the
reconcile tasks execute, so the oracle's `2 up to date` are `host:mac-packages` and
`opencode-mcp`; the `54 applied` are the 53 other apply tasks plus `pi-extensions`, and
`1 tolerated` is `kache` with its own setup failure:

```
  tolerated  kache  RuntimeError: kache setup failed with status 1: error: init did not complete: daemon not reachable; setup-kache: failed: kache init --yes --no-shell
```

So a candidate that matches the oracle needs `host:mac-packages` to be **current** (Homebrew and
the Brewfile formulae present, so `brew bundle check` exits 0 quietly), every tool task applied
(including `agent-desktop`, `agy`, `claude`, `ghostty-custom`, `mactop`, `python3`), and `kache`
to fail through its own setup path with the same daemon-unreachable message.

## Task-by-task status

| task | oracle | candidate baseline | root cause / status |
|---|---|---|---|
| `host:mac-packages` | current | `RuntimeError: Homebrew setup failed with status 1: … A usable Git is required to install Homebrew…` | **Blocked (environment/image).** The guest has no `brew` (`/opt/homebrew/bin/brew`, `/usr/local/bin/brew`, PATH) and no `/opt`. `host/macos/setup-macos brew packages` runs Homebrew's install script, which detects Darwin, sees no `/Library/Developer/CommandLineTools/usr/bin/git`, runs Darling's `softwareupdate` → `clt_install.py` (asks for the Xcode license on stdin → EOF), then `find_tool git` finds nothing: `test_git` rejects `/usr/bin/git` for `HOMEBREW_ON_MACOS` and Darling's `/usr/bin/git` is the `xcrun` stub (no Darwin git), `xcode-select --print-path` gives no usable CLT path, and the sync-installed `tool:git` lives in `$HOME/.local/bin`, which is not on the sync task PATH. Matching the oracle needs the runtime image to carry Homebrew + the Brewfile packages (or a working Darling CLT git + writable `/opt` + non-root `brew bundle`), which is an owner/coordinator runtime-image decision, not a compat interposer. |
| `tool:agent-desktop` | applied | `RuntimeError: install agent-desktop skipped: macOS 27 or newer is required` | **Compat fix (F4-08).** `mac_version(site)` runs `sw_vers -productVersion`; Darling's `SystemVersion.plist`/CoreFoundation dictionary says 26.4 (25E246). `runtime/compat/src/version.c` builds the Darwin 27.3 (26C62) dictionary through the guest CoreFoundation API. The task then downloads the pinned `agent-desktop` release and runs its `version` / `skills get` JSON checks. |
| `tool:agy` | applied | `RuntimeError: install agy skipped: official setup failed` | **Compat fix (F4-08).** The antigravity CLI (Go) panics at startup: `runtime: mmap(0x52406a000, 4096) returned 0x0, 22` — the Go runtime reads `hw.pagesize` through `sysctl(3)` MIB (4096), aligns arena mappings to 4 KiB, and the compat 16 KiB `mmap` rejects the misaligned `MAP_FIXED`. `runtime/compat/src/identity.c` now serves the `sysctl(3)` MIB interface (`kern.ostype`, `kern.osproductversion`, `kern.osversion`, `kern.osrelease`, `hw.pagesize`) with the policy values; `agy --version` returned `1.6.4` in the dev container. |
| `tool:claude` | applied | `RuntimeError: install claude skipped: official installer failed`; Bun `dlopen(Security)` fails (`Symbol not found: ___CFConstantStringClassReference`, ColorSync) then `panic: Cannot Load CoreServices` | **Blocked (loader dependency order).** With `DYLD_FORCE_FLAT_NAMESPACE=1`, opening Security/CoreServices binds ColorSync's undefined `___CFConstantStringClassReference` before CoreFoundation's export is in the flat namespace; in the dev container a fresh process that preloads CoreFoundation or ColorSync (`RTLD_NOW|RTLD_GLOBAL`) loads Security and CoreServices successfully, so the fault is binding order. A compat `dlopen` interposer that preloaded CoreFoundation for Security/CoreServices/ColorSync was tried (`f84588f`) and hung the guest in hosted run 52130056022 (canceled after ~20 min; the hook fires during loader/runtime initialization, where resolving the real `dlopen` and opening CoreFoundation deadlocks), so it was removed. The fix belongs in Darling's dyld/mldr (`runtime/compat/darling-patch/README.md` #3). |
| `tool:ghostty-custom` | applied | `RuntimeError: install ghostty-custom skipped: release image is invalid` | **Blocked (darling-dmg).** `copy_application` runs `hdiutil attach -nobrowse -mountpoint … Ghostty-Custom-aarch64-apple-darwin.dmg` and captures its output; the attach exits non-zero (sync leaves the detached-image `hdiutil: detach failed - No such file or directory` on stderr). The oracle-side image is a read-only UDIF (zlib compressed) GPT image with an APFS partition (`hdiutil imageinfo`). The recorded `libdarling-dmg.dylib` (extracted from the runtime archive) is built with APFS support (contains `Unable to open the first APFS volume`, `NXSB`), so the failure is inside `darling-dmg`'s UDIF/APFS open or attach path; the exact `hdiutil: attach failed - …` message is hidden by sync's capture and needs a dev-container probe. Not fixable in the compat layer without fabricating the mount. |
| `tool:mactop` | applied | `InstallError: command failed (1): launchctl bootstrap gui/<uid> …/com.mactop.plist` | **Blocked (launchd/launchctl).** Darling's `launchctl` (`src/launchd/support/launchctl.c` at 4f16480b) is the 2011 command set: `bootout` and `kickstart` are unknown subcommands and `bootstrap` only accepts `-S <session-type>` (observed stderr: `launchctl: unknown subcommand "bootout"`, `usage: launchctl bootstrap [-s] -S <session-type>`). Translating to the old `load -S Aqua` path would still need the per-user launchd check-in from `runtime/mach-bootstrap/darling-patch/0001-launchd-per-user-launchd-in-non-root-mode.patch` (non-root per-user launchd never checks in on the recorded runtime). Runtime-image change. |
| `tool:python3` | applied | tolerated `RuntimeError: install python3 skipped: the cpython interpreter failed its sqlite3/ssl/subprocess smoke test (built for a newer OS?)` | **Open (Darling/CPython runtime).** Payload `cpython-3.15.1-aarch64-apple-darwin.tar.xz` (sha256 `1afacadb…`): runs natively on the Mac (`Python 3.15.1`), but in the dev-container guest `$CACHE/cpython/<sha>/bin/python3.15 --version` segfaults (exit 139) with the compat dylib loaded; the same failure underlies the sync smoke-test skip. The executable uses `LC_DYLD_CHAINED_FIXUPS` and loads `@rpath/libpython3.15.dylib` via `LC_RPATH @loader_path/../lib`; accepted `cli.macho.hello.v1`/`cli.macho.dylib_rpath.v1` show chained-fixup executables and rpath (`@executable_path`) work, so the remaining suspects are the `@loader_path` rpath or libpython's CoreFoundation/libSystem bindings. The non-compat (`darling exec` without `DYLD_INSERT_LIBRARIES`) and per-import (sqlite3/ssl/subprocess) checks remain to be run in a quiet dev container. The task must reach `applied`. |
| `kache` | tolerated (own setup error) | tolerated `failed prerequisites: host:mac-packages` | **Blocked on `host:mac-packages`.** Once that is current, `kache` runs `setup-kache` and must fail with the oracle's `kache init --yes --no-shell` daemon-unreachable line; unobserved until then. |

## Compat changes (F4-08)

Commits (lane/f4-08):

- `f84588f` (`fix(compat): F4-08 identity, CF version and dlopen preload`):
  - `runtime/compat/src/identity.c`: `sysctl(3)` BSD MIB aliases (`kern.ostype`,
    `kern.osproductversion`, `kern.osversion`, `kern.osrelease`, `hw.pagesize`) resolved via
    `sysctlnametomib`; `kern.osrelease` added to `sysctlbyname`.
  - `runtime/compat/src/version.c`: `_CFCopySystemVersionDictionary` /
    `_CFCopyServerVersionDictionary`.
  - `runtime/compat/src/dlopen.c`: CoreFoundation preload for Security/CoreServices/ColorSync
    `dlopen` — removed in the next commit after it hung the hosted guest.
- follow-up commit (`fix(compat): F4-08 drop hanging dlopen preload interposer`): removes
  `runtime/compat/src/dlopen.c`, rebuilds the dylib (sha256
  `da27d257ca21b01ec0102ea21017ad797e60ec9744094bec77408fa89487b253`), and updates the docs.
- Convergence rows in `campaign/preflight/compat-convergence.md` and `runtime/compat/README.md`;
  upstream Darling patch proposals in `runtime/compat/darling-patch/README.md`.

## Blockers and exact next tasks

1. **Runtime image: Homebrew/Brewfile baseline (`host:mac-packages`)** — owner/coordinator decision:
   either provision the Darling guest image with Homebrew + the Brewfile formulae (so
   `host:mac-packages` is `current`), or record that the oracle's preinstalled-Homebrew state is an
   environment difference that cannot be reproduced non-root and revisit the case's oracle
   environment. A compat interposer must not claim Homebrew is installed or fake `brew bundle`.
2. **Runtime image: modern `launchctl` domain subcommands + non-root per-user launchd
   (`tool:mactop`)** — implement `bootstrap gui/<uid> <plist>`, `bootout`, `kickstart -k` in
   Darling's `src/launchd/support/launchctl.c` on top of the existing per-user launchd patch, and
   build them into the recorded runtime.
3. **Runtime image: `darling-dmg` UDIF/APFS attach (`tool:ghostty-custom`)** — probe
   `hdiutil attach` on the Ghostty Custom DMG in the dev container, capture the error message, and
   fix `src/external/darling-dmg` (or build the recorded image with the needed APFS/UDIF feature);
   then re-check `ditto`/`plutil` validation in the guest.
4. **CPython smoke (`tool:python3`)** — diagnose the `python3.15` segfault in the dev container
   without the compat dylib and per import; if it is Darling's `@rpath`/dyld chained-fixups
   handling, file a Darling patch proposal, otherwise adjust the compat layer only if the fault is
   in an interposed call.
5. After (1): verify `kache`'s tolerated line matches the oracle's `kache init --yes --no-shell`
   failure; if Darling fails differently, record the exact difference.
6. **Loader/dyld dependency order (`tool:claude`)** — make Darling's flat-namespace `dlopen`
   load a framework's dependency closure (CoreFoundation) before binding ColorSync's
   `___CFConstantStringClassReference`; the compat preload hook deadlocked and cannot be used.

## Merge interaction with F4-05

A simulated merge of `lane/f4-05` into `lane/f4-08` conflicts in
`campaign/preflight/compat-convergence.md` (both lanes add/change rows in the same table),
`runtime/compat/bin/libdarwin27compat.dylib` and `runtime/compat/binary.sha256` (both lanes rebuilt
the dylib). `runtime/compat/README.md` auto-merges (both edit different rows). Resolution: keep both
lanes' source files (`runtime/compat/src/{identity,version}.c` do not touch F4-05's
`acl,clone,exfat,fsmeta,locale,pagesize,termios,xattrfds,xsh` files or `linuxsys.h`), combine the
convergence/README rows, then rebuild once with `sh runtime/compat/build.sh` and commit the merged
binary and digest.

## Verification

Hosted diagnostic: commit + `git push origin lane/f4-08`, then
`gh workflow run f4-usr-run.yml --ref lane/f4-08 -f cases=usr.suite.sync_fresh_home.v1`; inspect
`report.summary_lines`, `report.task_lines` (digest `0237ada5…` in the oracle receipt),
`launcher_count` (153), `progress_count` (45) and `body_sha256`.

Run 52130056022 (commit `f84588f`, with the dlopen preload) was canceled after ~20 minutes with the
candidate step hung; it is the evidence for removing `dlopen.c`. Run 52130721148 (commit
`7e42a64`, identity/version only) is the verification run for the kept interposers.
