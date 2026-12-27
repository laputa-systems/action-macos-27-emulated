# F4-08 — usr.suite.sync_fresh_home.v1 capability gaps (opened 2026-12-27)

The candidate `usr.suite.sync_fresh_home.v1` run now completes in the Darling guest (79 s, rc 0
for the guest shell) but `sync apply` reports `✗ 6 failed · 48 applied · 2 tolerated · 1 up to
date` against the native Mac oracle's `✓ 54 applied · 1 tolerated · 2 up to date`. Evidence:
runs 52119075512 (summary diff) and 52119523277 (full step-b output) on both `ubuntu-26.04-arm`
and `ubuntu-24.04-arm`.

The failing tasks are genuine non-root Darling capability gaps, not runner defects:

| task | failure in the Darling guest | capability |
|---|---|---|
| `host:mac-packages` | `Homebrew setup failed… A usable Git is required to install Homebrew. Install Git, Xcode or the Xcode Command Line Tools.` | `xcrun`/`git` (no Darwin git; host git is a Linux ELF), Homebrew bootstrap |
| `tool:agent-desktop` | `install agent-desktop skipped: macOS 27 or newer is required` | `sw_vers`/SystemVersion identity (Darling reports 26.x; oracle macOS 27.3) |
| `tool:agy` | `install agy skipped: official setup failed` | installer path (ledger: curl/TLS/shell in guest) |
| `tool:claude` | `install claude skipped: official installer failed`; Bun: `Failed to load Security framework: dlopen(...) Symbol not found: ___CFConstantStringClassReference` (ColorSync), `panic: Cannot Load CoreServices` (abort 6) | CoreServices/ColorSync flat-namespace symbol resolution, Security framework load for Bun |
| `tool:ghostty-custom` | `install ghostty-custom skipped: release image is invalid` | DMG/disk-image (`hdiutil`) validation |
| `tool:mactop` | `launchctl bootstrap gui/1001 …/com.mactop.plist` failed (1) | launchd GUI domain / `launchctl bootstrap` in non-root Darling (F4-03 follow-on) |
| `tool:python3` (tolerated) | cpython failed sqlite3/ssl/subprocess smoke test | guest python3 build/smoke |
| `kache` (tolerated) | failed prerequisites `host:mac-packages` | consequence of `host:mac-packages` |

The evaluator compares `summary_lines`, `task_lines_sha256`, link/launcher counts and body digest
against `campaign/cases/oracle/usr.suite.sync_fresh_home.v1.json`; the frozen suite and the oracle
receipt must not be changed. Fixing this case needs valid Darwin implementations (not shims that
lie) for the capabilities above, each with a convergence row and an upstream patch proposal, or an
owner decision if the pin's `sync` surface is out of reach for non-root Darling.
