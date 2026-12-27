# F4 scope checkpoint proposal — host-provisioning profile (owner decision required)

Owner steering (request `d23a5cf5`, 2026-12-27): reconsider whether full `usr sync` belongs in the
mandatory emulation surface — "separate Darwin CLI/build compatibility (mandatory) from macOS
desktop/host-provisioning compatibility (separately qualified, native hardware retained where
needed)". "This requires an owner-approved scope revision, not silently excluding failed tests. I
don't want Homebrew or DMG mounting to hold the entire fleet's cross-compilation infrastructure
hostage."

Status: **APPROVED** (owner decision `adc08ab1`, 2026-12-27; Chief of Staff request `cb7cd364`): the
`host-provisioning` profile split is applied — see `campaign/preflight/owner-decisions.md` and
`campaign/approved.tsv`. `usr.suite.sync_fresh_home.v1` is now profile `host-provisioning`, gate
`HP`, still frozen and still run/reported in every matrix; the mandatory F4 gate evaluates the
remaining profiles only and prints the host-provisioning status alongside.

## Evidence driving the proposal

- `usr.suite.sync_fresh_home.v1` (case ID
  `usr.suite.sync_fresh_home.v1`, profile `usr`, stratum 6, manifest sha256
  `dbfdfa2c10afb340ca6985f78431244a3c7c5f519ff62a4a42f4b2bd41b7fefe`, oracle receipt
  `campaign/cases/oracle/usr.suite.sync_fresh_home.v1.json`) runs usr's `ci.yml` macOS job:
  `sh tools/sync/github-release.sh pnpm …` then `sh sync apply` with `SYNC_TOLERATE=…`.
- In the Darling guest it completes in ~79 s (was a 1800 s timeout before the
  `SSL_CERT_FILE=/etc/ssl/cert.pem` fix) and reports `✗ 6 failed · 48 applied · 2 tolerated · 1 up
  to date` against the native Mac oracle's `✓ 54 applied · 1 tolerated · 2 up to date` (runs
  52119075512 / 52119523277, both ARM runners; details in `F4-08-usr-sync-gaps.md`):
  - `host:mac-packages` — Homebrew bootstrap needs a Darwin `git` / Xcode CLT (`A usable Git is
    required to install Homebrew`);
  - `tool:agent-desktop` — `install agent-desktop skipped: macOS 27 or newer is required` (`sw_vers`
    identity; Darling reports 26.x vs oracle macOS 27.3);
  - `tool:agy`, `tool:claude` — desktop installers; claude's Bun aborts loading Apple frameworks
    (CoreServices/ColorSync flat-namespace symbols, Security framework);
  - `tool:ghostty-custom` — `release image is invalid` (DMG/`hdiutil` validation);
  - `tool:mactop` — `launchctl bootstrap gui/1001 …` (launchd GUI domain in non-root Darling);
  - `tool:python3` (tolerated) — cpython sqlite3/ssl smoke test; `kache` fails as a consequence of
    `host:mac-packages`.
- These are macOS desktop/host-provisioning behaviours (Homebrew, DMG mounting, GUI-domain launchd,
  Apple framework loading, desktop app installers), not Darwin CLI/build compatibility.

## Proposed revision (for owner approval)

1. Add a new profile **`host-provisioning`** (separately qualified; native macOS hardware retained
   where needed) and move exactly this case ID from the mandatory `usr` profile into it:
   - `usr.suite.sync_fresh_home.v1` (the whole case stays frozen: same manifest, oracle receipt,
     scoring; only its profile/gate classification changes).
2. Keep in the mandatory emulation surface (unchanged):
   - `usr.suite.hook_release.v1` (manifest sha256 `ab4d9868…`; passing on both runners),
   - `usr.suite.hook_notices.v1` (manifest sha256 `a94fa70b…`; passing on both runners),
   - `usr.suite.library_bootstrap.v1` (manifest sha256 `27943d03…`; passing on both runners),
   - all `xsh.suite.*` / `xsh.release.*` / F1–F3 cases (CLI/build compatibility).
3. Gate consequence: the F4 aggregate gate would evaluate mandatory profiles only; the
   `host-provisioning` profile gets its own qualification status reported alongside (never
   silently dropped, listed in every matrix report and in `F4-qualification.md`). F4-08 stays open
   as the host-provisioning lane rather than blocking the whole fleet's cross-compilation
   qualification.
4. If the owner declines, the proposal is withdrawn and `usr.suite.sync_fresh_home.v1` remains
   mandatory (F4-08 continues on the six capability gaps).

Owner answer needed: approve / decline the `host-provisioning` profile split (case ID above),
recorded in `campaign/approved.tsv`/`campaign/preflight/owner-decisions.md` and applied by the
coordinator only after that answer.
