# action-macos-27-emulated

**Status: planning / F0, not yet usable.**

Eliminate the fleet's dependency on GitHub-hosted macOS runners by executing qualified ARM64 Darwin 27 workloads on ordinary GitHub-hosted Linux ARM64 runners. This is a production CI action, not a desktop emulator. Niceforge and real Apple hardware remain authoritative oracles, not a prerequisite for developing the action.

- [Campaign roadmap](ROADMAP.md) — authority, phase gates, architecture and migration.
- [Agent instructions](AGENTS.md) — execution protocol.
- [Work tickets](work/tickets/) — typed unit records, dependencies, ownership and reservations (campaign `darwin-ci`); see [campaign/README.md](campaign/README.md#work-tracking-typed-tickets).
- [Reference lock](campaign/references.tsv) — immutable starting revisions.

The proposed interface is a composite setup action plus an explicit guest execution wrapper. No public release or functional compatibility is claimed yet.

```yaml
# Proposed usage, not implemented.
runs-on: ubuntu-26.04-arm
steps:
  - uses: actions/checkout@<verified-sha>
  - uses: laputa-systems/action-macos-27-emulated@<qualified-release-sha>
    with:
      profile: cli
  - run: macos27 run -- /bin/sh -c 'uname -s; xsh --version'
```

The host remains Linux; GitHub runner context must not be falsified. Real macOS tests that cannot be faithfully reproduced remain native until an equivalent is independently qualified.

No Apple firmware, SDK, proprietary system libraries or Xcode archives are distributed by this project. Any use of proprietary Apple components requires independently established authorization for the actual hardware and distribution path. The default public runtime must be redistributable.
