# F0-03 — GitHub-installed ARM64 runner capability receipts

Unit: F0-03 (phase F0), owner scope `probes/host/`. Capability probe source: `probes/host/probe.py`
(executed by `.github/workflows/f0-host-probe.yml` at the exact workflow SHA recorded below).
Receipts are raw JSON captured from the GitHub Actions artifact; nothing is hand-computed.

## Receipts (verified runs)

| runner label | workflow run | head SHA | queue→start | receipt | bytes | sha256 |
|---|---|---|---|---|---|---|
| ubuntu-26.04-arm | 51984669813 | 4c7ebc4e6206ddd6654262cd4f88ad4bde9a286f | 17:45:22Z→17:55:01Z | `receipts/ubuntu-26.04-arm-51984669813.json` | 39336 | `403371cf4ae2457003468ef7d5527e9ca948fc6fcf8780c01d4b2c76623b46eb` |
| ubuntu-24.04-arm | 51985285898 | 4c7ebc4e6206ddd6654262cd4f88ad4bde9a286f | 17:50:29Z→started later | `receipts/ubuntu-24.04-arm-51985285898.json` | see `sha256sum receipts/*.json` | `57a1d13f1d812e19c7f5e303fe40799a846082a2c409fd9a97fbc11d5656f108` |

Both runs completed `success`: the probe records every capability attempt (including failures) and
still exits 0; the receipt, not the workflow status, is the evidence.

Contrast receipt: a `ubuntu-26.04` x86_64 probe (run 51985289454, completed 2026-12-26T18:10:12Z)
was also recorded as `receipts/ubuntu-26.04-51985289454.json` (sha256
`0e59c0273b1873b726f97e8cf1e94a7b300a9a3368058993b3cd320738ad8a34`). It reports x86_64, 4 vCPU, 4K
page, Ubuntu 26.04.1 (`ImageOS=ubuntu26`, `ImageVersion=20261214.36.1`, `RUNNER_ARCH=X64`),
`systemd-detect-virt` = `amazon`, `/dev/kvm` present, and the same restricted unprivileged uid_map
failure. The arm64 x64 differences (virtualization vendor, `/dev/kvm`, LLVM binfmt registrations) are
informational; the ARM64 receipts above are the ones the campaign relies on.

## Observed facts

| fact | ubuntu-26.04-arm | ubuntu-24.04-arm |
|---|---|---|
| OS image | Ubuntu 26.04.1 LTS (Resolute Raccoon), `ImageOS=ubuntu26-arm64`, `ImageVersion=20261213.214.1` | Ubuntu 24.04.5 LTS (Noble Numbat), `ImageOS=ubuntu24-arm64`, `ImageVersion=20261213.212.1` |
| kernel | `7.0.0-1024-azure #25-Ubuntu SMP ... aarch64` | `7.0.0-1020-azure #21~24.04.2-Ubuntu SMP ... aarch64` |
| virtualization | `systemd-detect-virt` = `microsoft` (Hyper-V guest VM) | same |
| CPU | 4 vCPU, ARM Neoverse-N2 (implementer `0x41`, part `0xd49`), affinity 0-3 | same |
| glibc | 2.43 | 2.39 |
| page size | 4096 (host 4K; no 16K-page runner in this probe) | 4096 |
| CPU features | `atomics`/LSE present (`lse_flag=true`), HWCAP `0xeeffffff`, HWCAP2 `0x73f7`; no `pac*` flags in `/proc/cpuinfo` (PAC not exposed to the guest) | same |
| memory | 16,715,223,040 B total (~15.57 GiB), 3,221,221,376 B swap | 16,715,862,016 B total, same swap |
| disk (`/`) | ext4, 154.9 GB total, 113.4 GB free | 105 GiB free (see receipt) |
| process context | seccomp `0`/`0`, no Linux capabilities (`CapEff=0`), `NoNewPrivs=0`, LSM `lockdown,capability,landlock,yama,apparmor,bpf,ima,evm` | same |
| unprivileged namespaces | `unshare --user true` works, but `--map-root-user` and any namespace requiring uid_map fail: `write failed /proc/self/uid_map: Operation not permitted` (`kernel.apparmor_restrict_unprivileged_userns=1`, `kernel.unprivileged_userns_clone=1`, `user.max_user_namespaces=58304`) | identical |
| unprivileged mount/pid/net/uts/ipc/cgroup | all fail `Operation not permitted` (`unshare --mount/--pid/--net/--uts/--ipc/--cgroup`) | identical |
| sudo | `sudo -n true` rc 0, `sudo -n id -u` = 0 (passwordless root available to the runner user) | same |
| privileged mounts | `sudo mount -t tmpfs tmpfs DIR` rc 0 and `sudo umount` rc 0; `sudo mount --bind` with mixed file/dir types rc 32 (probe fixture mismatch; directory bind not yet separately probed) | same |
| KVM | `/dev/kvm` absent | absent |
| binfmt_misc | only `llvm-20/21/22-runtime.binfmt` and `python3.14`; no qemu/macos registration | `llvm-16/17/18-runtime.binfmt`, `python3.12` |
| toolchain present | gcc 15.2.0, clang 21.1.8, cmake 4.5.1, ninja, rustc 1.100.1, node 24.24.0, python 3.14.4, go (on PATH), docker 29.4.2, podman, zstd 1.6.0, xz, curl, git, unzip, jq, capsh, unshare, setpriv | gcc 13.3.0, clang 18.1.3, cmake 3.31.6, rustc 1.100.1, node 22.24.0, python 3.12.3, docker 28.0.4, zstd 1.6.0 |
| network (runner egress) | `api.github.com` 200, `github.com` 200, Apple IPSW CDN HEAD 200, `ghcr.io/v2/` 401 (anonymous), `pypi.org` 200, DNS resolves | same |
| runner identity | `RUNNER_NAME=GitHub Actions 1000102733`, `RUNNER_ENVIRONMENT=github-hosted`, `RUNNER_ARCH=ARM64`, `RUNNER_OS=Linux`, workspace `/home/runner/work/action-macos-27-emulated/action-macos-27-emulated` | same class |
| limits | NOFILE 65536, NPROC 58304, STACK 16 MiB, AS/FSIZE unlimited | same |

Runner policy notes recorded from the receipt environment: `GITHUB_WORKSPACE` is the repository
checkout, `RUNNER_TEMP=/home/runner/work/_temp`, `RUNNER_TOOL_CACHE=/opt/hostedtoolcache`, and
`ACTIONS_RUNNER_RETURN_JOB_RESULT_FOR_HOSTED=1`. `free`/`ulimit` values are the values at probe time,
not an advertised runner class guarantee.

## Consequences for the campaign

- Default unprivileged execution cannot create user/mount/PID namespaces on these images (AppArmor
  restricts unprivileged uid maps); a sandbox design must either use the explicit narrow sudo/capability
  exception described in the contract, or the copy-prefix non-namespace mode. This is recorded, not
  silently worked around.
- LSE is present and no PAC gap is reported by CPU flags; arm64e PAC behavior still requires explicit
  oracle comparison (native oracle reports 4K page size? see `probes/oracle/identity.json`: 16384).
  The 4K/16K difference is real and must be tested, not normalized away.
- The `sudo mount --bind` probe used mismatched file/directory targets; directory bind must be
  verified before relying on it (the F0-05 donor trial records it empirically).
- `/dev/kvm` is absent on these hosted runners; virtualization cases stay native (excluded).
- Network egress from the runner reaches GitHub, Apple's CDN, and PyPI.

## Reproduce

```sh
gh workflow run f0-host-probe.yml -R laputa-systems/action-macos-27-emulated \
  -f runner=ubuntu-26.04-arm --ref main
gh run watch <run-id> -R laputa-systems/action-macos-27-emulated
gh run download <run-id> -R laputa-systems/action-macos-27-emulated -D <dir>
```

To regenerate the exact receipt on a non-GitHub host (dev use only; identity fields will differ):

```sh
python3 probes/host/probe.py --runner-label local --out host-probe.json
```
