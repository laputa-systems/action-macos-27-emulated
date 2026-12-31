# Runtime manifest, provenance and host capability contract (F1-01)

Scope: `runtime/manifest/**` only. This unit defines the immutable runtime manifest for the Darling
default candidate, the host capability/qualification contract, and the receipt schema/tooling that
F1-02/F1-03/F1-04 consume. It does not implement a launcher, a Darling build, a loader or a sandbox.

Owner constraints applied here (from `campaign/preflight/owner-decisions.md`):

- No Apple proprietary content (firmware/IPSW, Xcode, SDK/sysroot, system libraries, shared caches) and
  no owngoal code/assets are ingested, cached or depended on. The Apple/iDroid path stays blocked.
- Darling is the default redistributable candidate. The pinned backend is the owner fork
  `laputa-systems/darling@3d0876c7d39b21c4dddc606da53d2497766c4e0b` (upstream base
  `20a5aba22f89`; release `runtime-dev-3d0876c7`); `darlinghq/darling` remains an approved backend
  repository (the F0 donor pin was `darlinghq/darling@bc9200ec6d2d8fe9c729de9b9ce23bf02da032b0`).
  License is GPL-3.0; runtime releases ship the corresponding-source/notice bundle (`LICENSE`,
  `THIRD-PARTY-NOTICES.md`, `SOURCE-MANIFEST.tsv`, `SOURCE-OFFER.md`, `PROVENANCE.json`, the
  source archive). The owner approved the formal license sign-off on 2026-12-29T03:55Z
  (`backend.license.legal_review: "approved"`, `legal_review_decision`, `redistribution_claim: true`;
  `legal_review` may be `open` (claim false) or `approved` (claim true, decision recorded)).
- Oracle epoch is `darwin27.3.1-26C91` (advanced 2026-12-29 from `darwin27.3-26C62`, see
  `campaign/preflight/oracle-epoch-darwin27.3-26C91.md`). Oracle page size 16384 and the 4096 Linux host page are a
  required comparison, never normalized. Darling identity divergences (26.4/25E246/25.4.0/4096, Swift
  major 26) remain visible open gaps in `target.identity_divergences_open`.
- Host namespace policy is least-privilege: `DARLING_NONROOT` → `DARLING_ROOTLESS` → a narrow, explicit,
  reviewed sudo exception only if neither passes the corpus. No silent privilege escalation, no host
  toolchain deletion.
- `fallback_count` must be 0 for native execution; the manifest and every receipt reject any other value.

## Files

| path | purpose |
|---|---|
| `manifest.json` | immutable runtime manifest, schema `action-macos-27.runtime-manifest.v1` |
| `manifest_tool.py` | stdlib-only offline CLI: `validate`, `facts`, `doctor`, `capabilities`, `receipt`, `validate-receipt` |
| `test_manifest_tool.py` | offline unittest suite (`python3 -m unittest discover -s runtime/manifest -p 'test_*.py'`) |
| `README.md` | this contract |

## Commands

Run from the repository root. Exit codes: `0` success/qualified; `1` validation or qualification
failure; `2` usage, input or I/O error. All JSON output is deterministic (`sort_keys=True`, indent 2,
`ensure_ascii=True`).

```sh
python3 runtime/manifest/manifest_tool.py validate --manifest runtime/manifest/manifest.json
python3 runtime/manifest/manifest_tool.py facts --out .work/tmp/facts.json
python3 runtime/manifest/manifest_tool.py doctor --facts .work/tmp/facts.json
python3 runtime/manifest/manifest_tool.py capabilities --facts .work/tmp/facts.json
python3 runtime/manifest/manifest_tool.py receipt --manifest runtime/manifest/manifest.json \
  --action-sha <40-hex-commit> --out .work/tmp/receipt.json
python3 runtime/manifest/manifest_tool.py validate-receipt --receipt .work/tmp/receipt.json \
  --manifest runtime/manifest/manifest.json
python3 -m unittest discover -s runtime/manifest -p 'test_*.py'
```

`validate --manifest PATH [--root PATH]`: when `--root` is omitted the repository root is inferred only
for a manifest located at `runtime/manifest/manifest.json`; otherwise pass `--root`. With a root the
validator checks the relative references `probes/oracle/identity.json`,
`probes/host/receipts/ubuntu-26.04-arm-51984669813.json`,
`probes/host/receipts/ubuntu-24.04-arm-51985285898.json` and `campaign/references.tsv`
(`open-runtime-donor` row matches `backend.repository`/`backend.commit`). Artifact files listed with a
relative `path` are verified (size and sha256) when the file is present under the root.

`doctor --facts PATH [--manifest PATH]`: evaluates host facts against manifest host requirements and
prints `{qualified, checks: {name: {ok, expected, actual, reason}}, recommendations}`. Exit 0 only when
every check passes; unknown facts fail closed.

`capabilities --facts PATH [--manifest PATH]`: prints `action-macos-27.capabilities.v1` with the host
facts, doctor result, runtime status/pending fields, execution-mode policy and per-profile status for
`cli`, `build`, `services`, `swift`, `packaging`. This unit never reports `supported: true`: profiles are
`unqualified_host` when the host fails doctor, otherwise `unproven` until a built pinned runtime,
launcher and per-profile qualification receipts exist.

`receipt --manifest PATH --action-sha SHA [--out PATH] [--facts PATH]`: mints an
`action-macos-27.receipt.v1` document and self-validates it against the manifest. `--facts` substitutes a
facts document instead of collecting live facts (used by tests and offline validation). On an
unqualified host it fails closed: exit 1, no receipt printed or written. `validate-receipt --receipt
PATH [--manifest PATH]`: validates structure, required keys, `fallback_count == 0` and the receipt
self-digest; with `--manifest` it also cross-checks every manifest-derived field and replays host
qualification on the receipt's host facts.

## Manifest schema (`action-macos-27.runtime-manifest.v1`)

Required top level: `schema`, `manifest_version: 1`, `backend`, `target`, `runtime`, `runtime_digest`,
`host_requirements`, `forbidden_content`, `fallback_count: 0`, `manifest_digest`.

Digest rules (canonical JSON: UTF-8, sorted keys, separators `,` and `:`, `ensure_ascii=True`):

- `manifest_digest` = `sha256:` + sha256 of canonical JSON of the whole manifest without the
  `manifest_digest` key. Any content edit without refreshing it is rejected.
- `runtime_digest.definition_digest` = `sha256:` + sha256 of canonical JSON of
  `{backend, target, runtime}`. It identifies the pinned runtime identity statement.
- `runtime_digest.status` is `pending_build` (value `null`) while any artifact, toolchain or SDK/sysroot
  identity is pending, and `built` once every artifact has a real `size_bytes`+`sha256`, the toolchain
  and SDK/sysroot are built, and `runtime_digest.value` equals the same computed digest. Forged or stale
  `definition_digest`/`value` are rejected.
- `target.oracle_identity.sha256` pins the raw sha256 of `probes/oracle/identity.json`; schema,
  `oracle_epoch`, `arch`, `page_size`, `os_product_version`, `os_build_version` must match
  `target.oracle_identity.must_match`.

Built state (the pinned fork build `runtime-dev-3d0876c7`, commit
`3d0876c7d39b21c4dddc606da53d2497766c4e0b`):

- `runtime.artifacts`: `darling-macos-side-image`, `darling-host-arm64` and
  `darling-license-notices` are `status: "built"` with real `size_bytes`+`sha256` and immutable
  coordinates under `https://github.com/laputa-systems/darling/releases/download/runtime-dev-3d0876c7/`.
  `runtime.build_status` is `built`.
- `runtime.toolchain` and `runtime.sdk_sysroot` are `built` with their recorded identity and
  digest (`sdk_sysroot.kind: "darling-macos-side-image"`, `apple_sdk: false`).
- `runtime_digest.status` is `built` with `value` equal to the computed definition digest.
- The only remaining pending field is `runtime.execution_modes.selected` with
  `status: "pending_launcher_selection"`.
- `backend.license.legal_review` is `approved` (owner sign-off 2026-12-29T03:55Z, recorded in
  `legal_review_decision`); `open` was the pre-sign-off state.

Honest pending fields (validated only under an explicit pending marker, still the rule for any
artifact/toolchain/SDK identity that is not built):

- `runtime.artifacts[*].size_bytes`, `.sha256`, `.retrieval.coordinate`, `.path` with
  `status: "pending_build"` and `retrieval.status: "pending_build"` (`retrieval.immutable: true`).
- `runtime.toolchain.identity`, `.digest` with `status: "pending_build"`.
- `runtime.sdk_sysroot.identity`, `.digest` with `status: "pending_build"`.
- `runtime.execution_modes.selected` with `status: "pending_launcher_selection"`.
- `runtime_digest.value` with `status: "pending_build"`.

Built artifacts require non-negative integer `size_bytes`, 64-hex `sha256`, `retrieval.status:
"immutable"`, an immutable `retrieval.coordinate` (no `latest`, `main`, `master`, or `refs/heads/`) and
may set a relative `path` for local file verification. Pending artifacts must have all four fields null.
Artifact names/roles/coordinates/paths may not reference forbidden content markers (`ipsw`, `xcode`,
`owngoal`, `idroid`, `apple`, `firmware`).

F0-05 nightly checksums are recorded only under `runtime.trial_reference` with
`status: "trial_only_not_pinned"` and commit `4f16480bc4fa79c2dc51d000c416348980712863` (not the
pinned commit). They are never listed in `runtime.artifacts` and cannot satisfy the pinned runtime; the
validator rejects any trial entry not marked `trial_only_not_pinned` or colliding with a pinned
artifact name.

`forbidden_content` must declare `apple-firmware-ipsw`, `apple-xcode`, `apple-sdk-sysroot` and
`owngoal-code-assets`, each `blocked: true`, `ingested: false`; declaring any as ingested/allowed is
rejected. `fallback_count` must be integer `0`.

### Updating the manifest when a pinned build exists

The manifest is immutable evidence: F1-02 must record real artifact sizes/sha256, immutable retrieval
coordinates, toolchain identity/digest and SDK/sysroot identity, flip statuses to `built`, then refresh
the digests deterministically (never invent hashes):

```sh
PYTHONPATH=runtime/manifest python3 - <<'EOF'
import manifest_tool as mt
doc = mt.load_json("runtime/manifest/manifest.json")
# update runtime.artifacts / runtime.toolchain / runtime.sdk_sysroot / statuses from the real build
doc["runtime_digest"]["definition_digest"] = mt.compute_runtime_definition_digest(doc)
if doc["runtime_digest"]["status"] == "built":
    doc["runtime_digest"]["value"] = doc["runtime_digest"]["definition_digest"]
doc["manifest_digest"] = mt.compute_manifest_digest(doc)
with open("runtime/manifest/manifest.json", "w", encoding="utf-8") as fh:
    fh.write(mt.dumps_json(doc))
EOF
python3 runtime/manifest/manifest_tool.py validate --manifest runtime/manifest/manifest.json
```

## Host facts schema (`action-macos-27.host-facts.v1`)

`facts` collects locally and offline (no network modules are imported; no network client is invoked;
`curl --version` is skipped, only its presence path is recorded):

- `uname` (system, node, release, version, machine, raw), `arch` (raw, normalized `arm64`/`x86_64`),
  `page_size_bytes` with `page_size_sources` (`sysconf SC_PAGE_SIZE` and `getconf PAGESIZE`), `kernel`.
- `cpu`: `/proc/cpuinfo` implementer/part/model/flags/features, `atomics`/`lse` (`lse_flag`) and
  `pac_flags`; unavailable with `available: false` on non-Linux hosts.
- `memory` (`/proc/meminfo` MemTotal, Darwin `sysctl hw.memsize`, or sysconf fallback), `disk`
  (root/workspace/runner_temp/home/tmp statvfs), `proc_status`, `seccomp` (mode/filters/meaning),
  `capabilities` (CapEff/CapPrm/CapBnd/NoNewPrivs, auxv HWCAP/HWCAP2/AT_PAGESZ, lse/pac),
  `namespaces` (best-effort `unshare --user`, `--user --map-root-user`, `--mount`, `--pid --fork`,
  `--net` on Linux only), `userns_sysctls` (AppArmor/userns/max_user_namespaces),
  `lsm`, `sudo` (`sudo -n true` on Linux only, policy recorded), `binfmt_misc`, `kvm` (presence only,
  `required: false`), `tools` (presence + local version first line), `runner`, `os_release`.
- `runner.env` records `RUNNER_*` names only when not secret-named (markers `TOKEN`, `SECRET`, `KEY`,
  `PASSWORD`, `CREDENTIAL`, `COOKIE` are dropped), `ImageOS`/`ImageVersion` values, and `GITHUB_*` names
  only (never values). Derived `runner_os`, `runner_arch`, `image_os`, `image_version` and
  `qualified_label_candidate` (`ubuntu26-arm64` → `ubuntu-26.04-arm`, `ubuntu24-arm64` →
  `ubuntu-24.04-arm`) feed doctor.

## Doctor requirements (from `probes/host/README.md`)

Policy (manifest `host_requirements.policy`) vs observed (recorded under `observed_receipts` and
verified against the pinned receipts):

| check | requirement | observed (ubuntu-26.04-arm / ubuntu-24.04-arm) |
|---|---|---|
| `facts_schema` | `action-macos-27.host-facts.v1` | exact schema required; unknown fails closed |
| `host_os` | `Linux` | Linux 7.0.0-1024-azure / 7.0.0-1020-azure; macOS/Darwin is never a Linux target |
| `architecture` | uname `aarch64`, normalized `arm64` | aarch64 (Neoverse-N2, implementer `0x41`, part `0xd49`) |
| `page_size` | 4096 bytes | 4096; oracle is 16384 and the 4K/16K comparison is never normalized |
| `runner_label` | label in `ubuntu-26.04-arm`, `ubuntu-24.04-arm`; `RUNNER_OS=Linux`, `RUNNER_ARCH=ARM64` | ImageOS `ubuntu26-arm64` / `ubuntu24-arm64`; unknown runner facts fail closed |
| `memory` | >= 16 GB class = 16,000,000,000 B total | 16,715,223,040 B / 16,715,862,016 B |
| `disk_free` | >= 20,000,000,000 B free on workspace → runner_temp → root → tmp | 113,415,385,088 B / 113,747,955,712 B on `/` |
| `cpu_lse` | `/proc/cpuinfo` atomics/LSE present | `lse_flag: true`, `atomics` in Features; no `pac*` flags reported |

Not gating: `/dev/kvm` (`require_kvm: false`; absent on both receipts), passwordless sudo
(`require_passwordless_sudo: false`; present on both but not required), unprivileged user namespaces
(`require_unprivileged_userns: false`; AppArmor `kernel.apparmor_restrict_unprivileged_userns=1`
blocks unprivileged `uid_map`/mount/PID/net namespaces on both images). Doctor records those facts in
`actual`/`recommendations` and always recommends the least-privilege order `DARLING_NONROOT` →
`DARLING_ROOTLESS` → narrow reviewed sudo exception; sudo presence is never permission to escalate.
kernels 7.0.0-*-azure are recorded as observed, not a hard gate beyond Linux aarch64 + 4K + qualified
label.

## Receipt schema (`action-macos-27.receipt.v1`)

Required keys: `schema`, `action_sha`, `backend_sha`, `runtime_digest`, `target`, `fallback_count`,
`host_facts`, `sdk_sysroot_identity`, `toolchain_digests`, `artifact_hashes`, `test_ids_results`,
`timings`, `manifest_schema`, `manifest_digest`, `runtime_digest_status`,
`runtime_definition_digest`, `receipt_status`, `host_qualified`, `execution_mode`, `receipt_digest`.
The five `host.receipt.fields.v1` keys are `action_sha`, `backend_sha`, `runtime_digest`, `target`,
`fallback_count`; `validate-receipt` rejects a receipt missing any of them, any `fallback_count != 0`
(or non-integer), non-qualified `host_facts`, and any digest that does not match the receipt's
computed `receipt_digest` or the manifest (manifest digest, backend SHA, runtime digest/status/
definition, target, artifact hashes, SDK/sysroot identity, toolchain digests, execution mode).

With a `pending_build` manifest runtime, a receipt records `runtime_digest: null`,
`runtime_digest_status: "pending_build"`, `receipt_status: "pending_runtime_build"` and the
`runtime_definition_digest`; it is schema-valid but is not evidence of a built runtime. With the
built pinned runtime (`runtime_digest.status: "built"`), receipts carry the built
`runtime_digest` and `receipt_status: "built_runtime"`; `test_ids_results` stays
`{"status": "pending", "results": []}` and `timings: null` until the qualified results are
recorded. Receipts are never minted on an unqualified host.

## What F1-02/F1-03/F1-04 consume

- **F1-02 (loader):** pinned source/artifact identity, `target` + oracle identity digest and the open
  identity divergence list (`cli.identity.uname_sysctl.v1` F2, `swift.hello.v1` F5 must stay failing);
  when the pinned build exists, record artifact hashes/toolchain/SDK identity in the manifest and
  refresh both digests; populate `test_ids_results`/`timings` in receipts through the same schema.
- **F1-03 (sandbox):** `host_requirements.policy` (`min_ram_bytes`, `min_free_disk_bytes`,
  `free_disk_path_preference`, no KVM/sudo/userns requirement, no host toolchain deletion) and the
  facts fields `namespaces`, `userns_sysctls`, `sudo`, `seccomp`, `cpu`; execution mode must follow
  `runtime.execution_modes.selection_order` and record the selected mode; no silent escalation.
- **F1-04 (launcher/action):** implement `host.cli.help_surface.v1`,
  `host.cli.capabilities_report.v1`, `host.cli.doctor_ok.v1` and `host.receipt.fields.v1` from these
  contracts: `capabilities` output includes `arm64` and page-size facts, `doctor` exits 0 only when
  qualified, `receipt` prints one JSON object with the five keys and `fallback_count: 0`. The launcher
  may import `manifest_tool` functions or invoke it; it must keep the same fail-closed rules and
  validate receipts before emitting them. Host/cross cases report their own execution mode and never
  increment runtime profile passes.

## Not implemented here (out of F1-01 scope)

No `macos27` launcher CLI (`run`, `shell`), no Mach-O loader/dylib/TLS/signal handling, no Darling
build or pinned artifact production, no runtime download/verified acquisition/cache, no
namespace/sandbox/workspace/env implementation, no composite `action.yml`, no evaluator/baseline/case
ledger changes, no profile qualification claims, no Apple/owngoal content. The artifact/toolchain/SDK identities
are built for `runtime-dev-3d0876c7` (see above); `runtime.execution_modes.selected` remains
pending until the launcher selects a mode.

## Design deviation note: Python 3 stdlib only

The campaign prefers XSH/buildlib for new orchestration, packaging, test adapters and receipts, and
avoids new Rust or Python frameworks. This unit deliberately uses one Python 3 stdlib-only module
(`argparse`, `hashlib`, `json`, `os`, `re`, `shutil`, `subprocess`, `sys`) with no third-party or
framework dependency, and `unittest` for its tests:

- the qualified runners ship `python3` 3.12 (`ubuntu-24.04-arm`) / 3.14 (`ubuntu-26.04-arm`)
  (`probes/host/README.md`), and the local development host here runs Python 3.9; the module stays
  compatible with 3.9+;
- the work is deterministic JSON schema/digest validation and local host probing using only stdlib
  primitives, with no build/package orchestration and no runtime dependency to add; a stdlib script
  runs offline without a bootstrap toolchain or lock/install step and is directly auditable;
- XSH/buildlib remain the preferred tools for later orchestration, packaging and release receipts
  (F3/F4/F6/F7); replacing this module with an XSH/buildlib implementation is a reviewed change that
  must keep the same schemas, digest rules and fail-closed tests. No Python framework, package manager
  or dependency is introduced.
