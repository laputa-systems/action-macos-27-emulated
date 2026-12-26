# F0-05 — Permitted donor trial on GitHub-hosted ARM64 Linux

Unit: F0-05 (phase F0), owner scope `donors/`. First runnable experiment of the F0 milestone:
an authorized/redistributable donor loads and executes original ARM64 Mach-O probes on a
GitHub-hosted ARM64 Linux runner, with separate hello-world, process-exit and network probes recorded
as receipts.

## Preconditions (all satisfied before the trial)

- F0-02 provenance: Darling is the default redistributable runtime candidate (GPL-3.0; license-closure
  legal questions recorded as open, not needed to run a trial); the Apple-proprietary iDroid +
  macOS-firmware + Xcode path is blocked absent owner authorization, so this trial uses only Darling
  and its own macOS-side image built from open source. See `campaign/provenance/README.md`.
- F0-03 host probe: `ubuntu-26.04-arm` has 4 vCPU Neoverse-N2, 16 GB RAM, 4K page size, glibc 2.43,
  passwordless sudo, no KVM, and AppArmor restricting unprivileged user-namespace uid maps.
- F0-04 oracle: epoch `darwin27.3-26C62`, original ARM64 Mach-O fixtures and receipts in
  `campaign/cases/`.

## Trial identity

- Workflow: `.github/workflows/f0-donor-trial.yml` at commit
  `fbbdf4448200cb843c8af070ad045f80b1268fae` (workflow_dispatch, permissions `contents: read`).
- Run: https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/51987179569
  (job `160736824139`, labels `ubuntu-26.04-arm`, `runner_name` GitHub Actions 1000102836).
  queued 2026-12-26T18:06:12Z → started 18:10:57Z → completed 18:11:18Z; install step 13 s,
  probe step 3 s.
- Runner image at run time: Ubuntu 26.04.1 (`ubuntu26-arm64`, `ImageVersion 20261213.214.1`),
  kernel `7.0.0-1024-azure` (see receipt `host_uname`), 104 GiB free after install.
- Donor artifact: Darling nightly build `20261225` — `darling-20261225-4f16480bc4`, built from
  `darlinghq/darling` commit `4f16480bc4fa79c2dc51d000c416348980712863` (2026-12-25). Downloaded from
  `https://objectstorage.eu-frankfurt-1.oraclecloud.com/n/frkl6trjljgg/b/darlinghq/o/nightly/20261225/`:
  - `darling-20261225-4f16480bc4-macho.tar.xz` — 325,100,712 bytes, sha256
    `abcfe146e93379919de35c95ac1eab3ae59fd0c6ee2e04de89668e2f8060d1d7`
  - `darling-20261225-4f16480bc4-host-arm64.tar.xz` — 6,207,600 bytes, sha256
    `b2fef07bcfb8b4696ba9d69ea193527df7f059badabe8d7e1062e45b91dd4eb1`
  - `darling-20261225-4f16480bc4-host-x86_64.tar.xz` (not downloaded) —
    `6c813aacc1db68c584a91df601ef41a4e2b327fd71be1c2dde02d1cdf65441a4`
  - checksums verified in the workflow with `sha256sum -c --ignore-missing
    darling-20261225-4f16480bc4-SHA256SUMS` (exit 0, step success).
- Note on the pin: the nightly was built from commit `4f16480bc4…`, which is newer than the
  `campaign/references.tsv` row for Darling (`ed8d8f7e…`). This is recorded explicitly; a source build
  at the pinned commit, or a re-pin with a provenance delta, is an F1 decision and not claimed here.
- Install: upstream README procedure — `sudo tar -xJf ...macho.tar.xz -C /` and
  `sudo tar -xJf ...host-arm64.tar.xz -C /` (the archive preserves the setuid bit the launcher needs).
  This is the one sudo use as root in the trial; it is explicit in the workflow.

## Executed probes and results

Receipts committed in `donors/receipts/` (raw artifact files, unmodified):

| file | bytes | sha256 |
|---|---|---|
| `trial-51987179569.json` | 5609 | `aaa4660280c662f2120d436f692e31ea8b4a85e6d12056be849b1a01010e21db` |
| `darling-version-51987179569.json` | 1921 | `6e9e89594a739dff96bee660aaad886c7985ed7cf5b73f5c878af29bbba7e415` |
| `probe-results-51987179569.tsv` | 1844 | `e092d4278a47509050a8c3b1a6ab626d56539d08e24ea04069fec76b15e235f1` |

Per-probe verdicts are in `trial-summary.tsv`; the output strings in the receipt are newline-collapsed
to spaces by the workflow's `tr`, so a `match` means the same fields in the same order as the oracle
receipt.

- **hello-world**: `darling exec ./bin/hello one "two three" ""` (original `arm64-apple-macos27.0`
  Mach-O from `campaign/cases/fixtures/bin/hello`) exited 0 and printed
  `hello.darwin.arm64 / argc=3 / arg1.len=3 / arg1=one / arg2.len=9 / arg2=two three / arg3.len=0 /
  arg3=` — the same fields as oracle receipt `cli.macho.hello.v1`. `darling shell echo Hello world`
  also printed `Hello world` (stderr carried the first-run "The Darling image has changed" prefix
  message).
- **process exit**: `darling exec ./bin/exitcode 0` exited 0 and `... 42` exited 42 — matching oracle
  `cli.macho.exit_zero.v1` / `cli.macho.exit_nonzero.v1`.
- **network (loopback only)**: `net_probe tcp`, `net_probe unix`, `net_probe dns` all exited 0 with
  the same fields as oracle `cli.net.tcp_loopback.v1`, `cli.net.unix_socket.v1`,
  `cli.net.dns_localhost.v1` (guest loopback sockets and numeric/localhost resolution work). No
  external network egress from the guest was exercised in this trial.
- **self identity**: `self_hash` exited 0 and printed `size=34216
  sha256=a5d171c55bd32e9202f5ddd0c3e5fdcd7f603be5c6f39fff9dab6fa8e102d049`, equal to the oracle
  receipt and the fixture hash: the guest binary read its own bytes faithfully.
- **expected divergences recorded, not hidden**: `identity_probe` reports
  `kern.osproductversion=26.4`, `kern.osversion=25E246`, `release=25.4.0`, `hw.pagesize=4096` against
  the oracle's 27.3/26C62/27.3.0/16384; `swift_hello` runs and reports `swift_os_major=26` instead of
  27. These are open gaps for `cli.identity.uname_sysctl.v1` and `swift.hello.v1` (and the 4K vs 16K
  page-size comparison). They are not counted as passes.
- **host context**: `uname -a` on the runner stayed Linux `7.0.0-1024-azure aarch64`; the runner
  context was not falsified. 16,715,272,192 B RAM; 145G root filesystem with 104G available after
  install.

## Execution mode finding (important for F1)

`darling status --json` (committed verbatim in `darling-version-51987179569.json`) reported:

- `mode.selected = "root"`, `mode.reason = "setuid-install"`, `mode.privilege = "privileged"`;
- `darling.setuid = true`;
- `host.userns_allowed = false`, `host.apparmor_restricts_userns = true`,
  `host.fuse_overlayfs = true`, `host.bwrap_available = true`;
- prefix created on first use with `overlayfs` (`/home/runner/.darling`, initialized).

So on this hosted image Darling ran through its setuid-root privileged path because unprivileged
user namespaces are restricted by AppArmor (F0-03 independently observed the same restriction). The
campaign contract prefers default unprivileged execution with any sudo exception explicit, narrow and
reviewed. This trial's sudo install is explicit and recorded; the F1 launcher design must evaluate
`DARLING_NONROOT=1` / `DARLING_ROOTLESS=1` alternatives and the exact privilege boundary before
claiming a default unprivileged path. No conclusion about security is drawn from a privileged trial.

## Verdict

F0-05's permitted-donor condition is met for the redistributable backend: Darling nightly
`20261225-4f16480bc4` (open-source GPL-3.0 runtime, downloaded with verified checksums) loaded original
ARM64 Darwin Mach-O binaries on GitHub-hosted `ubuntu-26.04-arm` and produced hello-world, exit-status,
self-hash, Swift-runtime and loopback-network output matching the oracle receipts, with the
identity/OS-version/page-size divergences recorded above. The Apple-proprietary donor path remains
blocked under F0-02 and was not exercised; nothing proprietary was downloaded, cached or published.

## Reproduce

```sh
gh workflow run f0-donor-trial.yml -R laputa-systems/action-macos-27-emulated \
  -f runner=ubuntu-26.04-arm -f darling_build=20261225 -f darling_commit=4f16480bc4 --ref main
gh run watch <run-id> -R laputa-systems/action-macos-27-emulated
gh run download <run-id> -R laputa-systems/action-macos-27-emulated -D <dir>
```
