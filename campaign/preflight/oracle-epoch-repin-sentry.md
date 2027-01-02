# Oracle host re-pin — native oracle host `oracle` → `sentry` (epoch `darwin27.3.1-26C91` unchanged), 2027-01-02

Owner-approved operational change for the XSH-781 revision advance
(`campaign/preflight/xsh-revision-df05e890-to-c7b60060.md`). It changes which machine is the
native oracle host; it does not change the frozen oracle epoch, the identity digest or any
receipt field.

## Situation

The native oracle host was reachable only as the ssh alias `oracle`. When this lane was
dispatched it was unreachable: `timeout 10 ssh -o BatchMode=yes oracle 'sw_vers -buildVersion'`
exits 124 (timeout) from `sentry`, and was also unreachable from `m1-max`; the Chief of Staff
confirmed the tailscale node `oracle` offline for 61 days (ping loss, could not be woken).
`sentry` has no `oracle` ssh-host definition (`ssh -G oracle` falls back to hostname `oracle`).

## Decision (owner answer via Chief of Staff, 2027-01-02T02:03Z)

> "Allow re-pinning the native oracle host to sentry (same macOS 27.3.1 26C91 build) for the
> new epoch."

`sentry` is the CoS/primary host and runs the same macOS build `27.3.1` `26C91` as the frozen
epoch. Constraints on the re-pin: `sentry` stays non-inference (no GPU/xinfer work); CPU test
runs, builds and oracle receipts are allowed; heavy concurrent load is avoided — oracle builds
and suite runs are done one at a time with capped cargo jobs.

## Identity (captured from `sentry`)

`probes/oracle/identity.json` (sha256 `bf30fcadfbdc1b03c9451f98df2a0b652967c956d7f083a6ad137fbff31366c4`)
already records `sentry`: the epoch advance commit `4a59606` regenerated the file on this host,
so the recorded identity is this machine's. Verification on `sentry` 2027-01-02:

```sh
python3 probes/oracle/identity.py --verify probes/oracle/identity.json
# {"ok": true, "oracle_epoch": "darwin27.3.1-26C91"}   (exit 0)
```

| field | value on `sentry` |
|---|---|
| `hostname` | `sentry` |
| `oracle_epoch` | `darwin27.3.1-26C91` |
| `os_product_name` / `os_product_version` / `os_build_version` | macOS / 27.3.1 / 26C91 |
| `kernel_release` / `kernel_version` | 27.3.0 / `Darwin Kernel Version 27.3.0: Sat Nov 14 16:59:30 PST 2026; root:xnu-13432.61.2~6/RELEASE_ARM64_T6050` |
| `arch` / `machine_model` / `cpu_brand` / `cpu_count` / `memory_bytes` | arm64 / Mac17,7 / Apple M5 Max / 18 / 51539607552 |
| `page_size` | 16384 |
| `xcode_version` / `xcode_build` / `macos_sdk_version` | Xcode 27.2 / 27B52 / 27.2 |
| `clang_version` / `swift_version` | Apple clang 21.0.0 (clang-2100.4.1.1) / Apple Swift 6.4.2 |

## Effect on the epoch and pins

`probes/oracle/identity.py` records `hostname` as a field of the identity document, but the
identity comparison (`--verify`) checks only `oracle_epoch`, `os_product_name`,
`os_product_version`, `os_build_version`, `kernel_release`, `arch`, `machine_model`,
`cpu_brand`, `cpu_count`, `memory_bytes`, `page_size`, `xcode_version`, `xcode_build`,
`macos_sdk_version`, `clang_version`, `swift_version`. The identity document already names
`sentry`, so the digest is unchanged and the epoch name stays `darwin27.3.1-26C91`. No
`runtime/manifest/manifest.json` field (`target.oracle_epoch` `darwin27.3.1-26C91`,
`target.oracle_build` `26C91`, `target.oracle_identity.sha256`) changes, and the receipts
recorded on `darwin27.3.1-26C91` (identity digest `bf30fcad…`) are stamped with the same
`oracle_identity_sha256` whether recorded before or after the re-pin.

## Receipts recorded under the re-pin

The XSH-781 revision receipts (`xsh.suite.*` ×24, `xsh.release.*` ×3, `build.xsh_release.v1`)
and the regenerated baseline in `campaign/preflight/xsh-revision-df05e890-to-c7b60060.md` are
recorded on `sentry` under epoch `darwin27.3.1-26C91`. All other receipts in the ledger are
unchanged (their recorded bytes and `oracle_identity_sha256` already match this identity).
