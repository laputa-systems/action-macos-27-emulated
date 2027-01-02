# F4-66 — Darling guest Hypervisor.framework stub for the c7b60060 XSH pin (lane hypervisor-stub)

Owner request (ticket AMAC-75, P1; blocker for AMAC-68): the `c7b60060` XSH pin links
`-framework Hypervisor`, which the `runtime-dev-c6606824` guest lacks, so the revision was reverted
by PR #133. Provide a fail-closed `Hypervisor.framework` in the Darling guest and the matching
Linux-host `toolchain/darwin-stubs` TBD so the `c7b60060` corpus can build and run again.

Base accepted main `87fae967` (after PR #133, workload pin `df05e890`); branch
`lane/hypervisor-stub`.

## 1. Root cause and evidence

`laputa-systems/xsh@c7b6006068c183d49c1b57be0e878270c2543d17` added the `darwin.hv_*` module
(`src/modules/darwin/hv.rs`), which declares `#[link(name = "Hypervisor", kind = "framework")]`
and calls 21 `hv_*` C entry points. The GIC v3 entry points (`hv_gic_*`) are resolved with
`dlsym(RTLD_DEFAULT, ...)` and are optional: the module reports the GIC device absent when they do
not resolve (`gic_unavailable()`). Two consequences were observed in matrix run
[53239581337](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/53239581337)
on main `cc711d0a` (`c7b60060` corpus):

1. Candidate cross-build (`toolchain/zigcc` → `toolchain/darwin-stubs`): the link of the XSH
   verification profile failed with `error: unable to find system framework "Hypervisor"`:
   `toolchain/darwin-stubs` had only `Security`, `CoreFoundation` and `libiconv`, while #131 had
   added a Hypervisor stub only to the release-relink path (`toolchain/relink/stubs`).
2. Guest load of the `c7b60060` release fixture on `runtime-dev-c6606824`
   (`laputa-systems/darling` fork master `c6606824`, xnu `1e8ecd02`):
   `dyld: Library not loaded: /System/Library/Frameworks/Hypervisor.framework/Versions/A/Hypervisor`
   / `Referenced from: /Volumes/SystemRoot/work/case/./xsh` / `Reason: image not found` (rc 134).
   `/opt/darling/libexec/darling/System/Library/Frameworks` had no `Hypervisor.framework`.

PR #133 reverted the revision to `df05e890` (main `87fae967`) and the re-land is tracked by
AMAC-68; the regression and revert are also recorded in
[F4-determinism-and-license-plan](F4-determinism-and-license-plan.md).

XSH fails closed when the framework reports the host cannot virtualize: `darwin::vm_create()` maps
`hv_vm_create()`'s `HV_UNSUPPORTED` (`0xfae9400f`) to `Failure { kind: Unsupported, code: Some(0xfae9400f) }`,
and its `vm_create_denies_without_the_entitlement_or_builds_one_vm` test accepts `Kind::Unsupported`
with code `0xfae9400f` (alongside `Kind::Denied` and a working VM). The stub therefore reports
`HV_UNSUPPORTED` from every entry point: callers conclude Unsupported instead of treating a fake
success as a real VM.

## 2. Fork change — `laputa-systems/darling` `fix/f4-66-hypervisor-framework`

Branch `fix/f4-66-hypervisor-framework` (never merged into fork master; the captain promotes):

- `3ce44e5ae8cd1fa37ec060e46fa4d987df779ce1` — `feat(hypervisor): add a fail-closed
  Hypervisor.framework stub`, parent fork master `c6606824b4a9e3a71f634e32f1a4edae47c3e7c2`
  (the `runtime-dev-c6606824` pin). Only the darling superproject changes; no xnu/darlingserver
  fork branch is needed.

Files:

- `src/frameworks/Hypervisor/CMakeLists.txt` — `add_framework(Hypervisor FAT CURRENT_VERSION
  VERSION A SOURCES src/Hypervisor.c DEPENDENCIES system)`, mirroring the small stub frameworks
  (`vmnet`, `CoreDisplay`). Install: `libexec/darling/System/Library/Frameworks/Hypervisor.framework/Versions/A/Hypervisor`,
  install name `/System/Library/Frameworks/Hypervisor.framework/Versions/A/Hypervisor`,
  `Versions/Current` and `Hypervisor.framework/Hypervisor` symlinks as `add_framework` creates
  for every framework.
- `src/frameworks/CMakeLists.txt` — `darling_add_unit(fw-Hypervisor Hypervisor)` in the
  `COMPONENT_cli OR COMPONENT_dev_gui_common` (`cli_gui_common`) block, so the stock build
  (`stock,jsc,cli_extra,cli_dev_gui_stubs`) includes it.
- `src/frameworks/Hypervisor/include/Hypervisor/Hypervisor.h` — public declaration of the arm64
  C interface Darling implements: `hv_return_t` (`int32_t`), `hv_vcpu_t` (`uint64_t`),
  `hv_ipa_t`/`hv_memory_flags_t` (`uint64_t`), `hv_reg_t`/`hv_simd_fp_reg_t`/`hv_interrupt_type_t`
  (`uint32_t`), `hv_sys_reg_t` (`uint16_t`), `bool` (`_Bool`), an opaque pointer for
  `hv_vm_config_t`/`hv_vcpu_config_t`, and the 16-byte `hv_simd_fp_uchar16_t` vector passed in a
  vector register on arm64 (matching Rust's `uint8x16_t` in `hv.rs`). The return codes
  `HV_SUCCESS`..`HV_UNSUPPORTED` are the framework's public ABI (`0xfae94001`..`0xfae9400f`).
  Written for this stub from the ABI facts; no Apple header content is copied.
- `src/frameworks/Hypervisor/src/Hypervisor.c` — the 21 entry points, each ignoring its
  arguments and returning `HV_UNSUPPORTED` (`0xfae9400f`):
  `hv_vm_create`, `hv_vm_destroy`, `hv_vm_get_max_vcpu_count`, `hv_vm_map`, `hv_vm_unmap`,
  `hv_vcpu_create`, `hv_vcpu_destroy`, `hv_vcpu_run`, `hv_vcpus_exit`, `hv_vcpu_get_reg`,
  `hv_vcpu_set_reg`, `hv_vcpu_get_simd_fp_reg`, `hv_vcpu_set_simd_fp_reg`, `hv_vcpu_get_sys_reg`,
  `hv_vcpu_set_sys_reg`, `hv_vcpu_set_pending_interrupt`, `hv_vcpu_get_vtimer_mask`,
  `hv_vcpu_set_vtimer_mask`, `hv_vcpu_get_vtimer_offset`, `hv_vcpu_set_vtimer_offset`,
  `hv_vcpu_get_exec_time`. The optional GIC v3 entry points (`hv_gic_*`) stay absent on purpose:
  `hv.rs` resolves them with `dlsym` and reports "no GIC device" when they are missing.
- SDK header surface (`framework-include/Hypervisor` and the `Developer/.../Hypervisor.framework`
  symlinks) following the `vmnet`/`ServiceManagement` layout; `generate_sdk_framework` is declared
  like the other frameworks.

No hidden fallback or fake success: every call returns the public "unsupported on this host" code,
and nothing is written through the output pointers.

## 3. Build

Incremental fork artifact, `fork-runtime-build.yml` run
[53247246516](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/53247246516)
(ubuntu-26.04-arm, success; linkage probes on ubuntu-24.04-arm and ubuntu-26.04-arm success):

- inputs: `fork_sha=3ce44e5ae8cd1fa37ec060e46fa4d987df779ce1`,
  `baseline_sha=c6606824b4a9e3a71f634e32f1a4edae47c3e7c2`,
  `baseline_run_id=53107178521`, `build_targets='src/frameworks/Hypervisor/all'` (explicit
  because the new superproject directory is outside the incremental target map; the Configure
  step ran cmake on the fork tree, so the normal configure generated the new framework target).
- artifact `darling-runtime-arm64-3ce44e5ae8cd1fa37ec060e46fa4d987df779ce1`,
  `sha256sum -c artifacts.sha256` OK:
  - `darling-macho.tar.xz` 171,453,980 B sha256
    `5808582d55adc493ac3839c1116dceeeffe21bfefe22bd4cee5e28981a2223db`
  - `darling-host-arm64.tar.xz` 5,366,600 B sha256
    `a2ee1f6eab549467fcee45a1dee352a147e54f478579925cb0bc9e40ef1aa484`
  - `incremental.json`: 2 changed files
    (`libexec/darling/System/Library/Frameworks/Hypervisor.framework/Hypervisor` and
    `.../Hypervisor.framework/Versions/A/Hypervisor`, 36,416 B each). The incremental overlay
    copies regular files from the install tree and does not carry symlinked directories, so
    this candidate has the framework root name as a copy and no `Versions/Current` symlink
    (`darling-macho-manifest.txt` lists both files). Loads use the install-name path
    `Versions/A/Hypervisor`, which is present.

Full clean build, `fork-runtime-build.yml` run
[53248279557](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/53248279557)
(ubuntu-26.04-arm, success; `baseline_sha` empty, default
`components=stock,jsc,cli_extra,cli_dev_gui_stubs`, `install_prefix=/opt/darling`):

- artifact `darling-runtime-arm64-3ce44e5ae8cd1fa37ec060e46fa4d987df779ce1`,
  `sha256sum -c artifacts.sha256` OK, `incremental.json` `{"incremental": false, "fork_sha":
  "3ce44e5ae8cd1fa37ec060e46fa4d987df779ce1"}`:
  - `darling-macho.tar.xz` 171,426,984 B sha256
    `da981a26393e163570605d35e07ed94bb50b96f0e893e8e6aceedbc9f8afe980`
  - `darling-host-arm64.tar.xz` 5,369,304 B sha256
    `b52a58d81a015fa42048c2976130b85b0388137fbb515e6545dfa923783e3987`
- the archive carries the complete framework layout: `System/Library/Frameworks/Hypervisor.framework/Versions/A/Hypervisor`
  (36,416 B sha256 `2462a9f7c3ed2863176e04926f2ee91385cc3c1357b777611943c78d2aaf287e`; Mach-O
  arm64 dylib, install name
  `/System/Library/Frameworks/Hypervisor.framework/Versions/A/Hypervisor`, the same 21 `_hv_*`
  exports as the incremental artifact), `Versions/Current -> A`,
  `Hypervisor.framework/Hypervisor -> Versions/Current/Hypervisor`, and the installed SDK header
  `Library/Developer/CommandLineTools/SDKs/MacOSX.sdk/System/Library/Frameworks/Hypervisor.framework/Versions/A/Headers/Hypervisor.h`
  (3,895 B sha256 `7653b95fd74f04b6319e794d454a9030a00e37d264643bf0dfbff925831a5e79`). This
  clean run is the promotion candidate; the incremental artifact from run 53247246516 (which has
  the framework root name as a copy and no `Versions/Current` symlink) was the one installed in
  the container and used for the hosted matrix in §4–§5, and exports the same symbols.

## 4. Container verification (sentry `ctrs`, container `f466`)

The runtime from run 53247246516 was installed in container `f466` (sentry `ctrs`,
`ubuntu:26.04` arm64, 4 CPUs, removed after use; recipe in §6): `darling-macho.tar.xz` entries
are `./opt/darling/libexec/darling/...`, so both archives extract with `-C /`; then chown 1000:1000,
`chmod -R a-s /opt/darling`, `/Volumes/SystemRoot -> /`.

- Guest root has `/opt/darling/libexec/darling/System/Library/Frameworks/Hypervisor.framework/Versions/A/Hypervisor`
  (`Mach-O 64-bit arm64 dynamically linked shared library`). A Mach-O `LC_ID_DYLIB`/symbol-table
  check inside the container reports install name
  `/System/Library/Frameworks/Hypervisor.framework/Versions/A/Hypervisor` and **21** exported
  `_hv_*` symbols: `_hv_vm_create`, `_hv_vm_destroy`, `_hv_vm_get_max_vcpu_count`,
  `_hv_vm_map`, `_hv_vm_unmap`, `_hv_vcpu_create`, `_hv_vcpu_destroy`, `_hv_vcpu_run`,
  `_hv_vcpus_exit`, `_hv_vcpu_get_reg`, `_hv_vcpu_set_reg`, `_hv_vcpu_get_simd_fp_reg`,
  `_hv_vcpu_set_simd_fp_reg`, `_hv_vcpu_get_sys_reg`, `_hv_vcpu_set_sys_reg`,
  `_hv_vcpu_set_pending_interrupt`, `_hv_vcpu_get_vtimer_mask`, `_hv_vcpu_set_vtimer_mask`,
  `_hv_vcpu_get_vtimer_offset`, `_hv_vcpu_set_vtimer_offset`, `_hv_vcpu_get_exec_time`.
- The `c7b60060` release fixture (24,557,344 B sha256
  `27caad7ce0077e65a5f5b40770d8427e819f0ea7603e85ea34d8c98ba2910c36`) and the frozen
  `campaign/cases/fixtures/buildxsh/workload.xsh` (sha256
  `6c033257a7997f9b8ba8da4ec1f87cf00b9728d06db0e3b0ee27619585c91a90`) in `/work/case`, run as
  user `ubuntu` (uid 1000):

  ```
  $ python3 /work/repo/launcher/macos27.py run --timeout 60 --runtime-root /opt/darling -- ./xsh ./workload.xsh
  rc=0
  stdout sha256 6a39b667df3b57d6678e34a16922c4d48e419f88bbcb06e1b0c2470411fae82b
  write_read=true
  alpha_size=16
  binary_len=4 binary_matches=true
  symlink_read=true
  rename_old_absent=true rename_new_present=true
  children=alpha.txt,link.txt,moved.bin,nested
  alpha_removed=true dangling_read_fails=true
  children_after=link.txt,moved.bin,nested
  (stderr empty)
  ```

  The stdout sha256 equals `F3_WORKLOAD_STDOUT_SHA` (`qualification/release/run-case.py`) and
  the dyld `Library not loaded: /System/Library/Frameworks/Hypervisor.framework/Versions/A/Hypervisor`
  error of run 53239581337 is gone.
- `./xsh --version`: rc 0, `xsh 0.0.1`; `./xsh --startup`: rc 0 (empty stdout); `./xsh -c 'echo ok'`
  is not an xsh option (rc 2 `xsh: unknown xsh option '-c'`); the release-case smoke with a copy
  of the same binary named `xshi`, `./xshi --no-config -c "echo ok"`: rc 0, stdout `ok`.
- Fail-closed probe (`./xsh ./hv_probe.xsh`, rc 0) against the new framework:

  ```
  hv_vm_create=Unsupported operation=hv_vm_create message=darwin.hv_vm_create: Hypervisor.framework does not support this feature on this host (code 0xfae9400f)
  hv_gic_config=Unsupported darwin.hv_gic_config: this macOS release or host has no Hypervisor.framework GIC v3 device
  ```

  `darwin.hv_vm_create()` reached `hv_vm_create()` in the stub and reported `HvError.Unsupported`
  with `HV_UNSUPPORTED` (`0xfae9400f`); `hv_gic_config()` took the absent-`hv_gic_*` path.

## 5. Hosted matrix

`f4-qualify.yml` run
[53248256944](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/53248256944)
on `probe/hypervisor-stub` (`d364e4c2`, i.e. this branch's `toolchain/darwin-stubs` Hypervisor.tbd
+ the `c7b60060` corpus) with `fork_runtime_run_id=53247246516`,
`fork_runtime_sha=3ce44e5ae8cd1fa37ec060e46fa4d987df779ce1` (the fork runtime from §3 installed
on both `ubuntu-26.04-arm` and `ubuntu-24.04-arm` instead of the nightly `runtime-dev-c6606824`):

- Both aggregate gate jobs succeeded on attempt 2 (after `gh run rerun --failed`).
  `tools/eval/run.py gate --phase F4 --results` on the attempt-2 merged "f4-results-*" artifacts
  (`results-ubuntu-{26.04,24.04}-arm.json`, 104 entries each):
  - `ubuntu-26.04-arm`: **`gate: ok`, expected 100, passed 100**.
  - `ubuntu-24.04-arm`: **`gate: ok`, expected 100, passed 100**.
- Status counts on both runners: 3 `pass_cross`, 55 `pass_native`, 14 `pass_host`, 27 `pass_suite`,
  3 `pass_release`, 2 `incorrect` reported alongside the gate: `swift.foundation.v1` (F5,
  `stdout hash differs`) and `usr.suite.sync_fresh_home.v1` (`host_provisioning`, `sync mismatch`,
  both pre-existing and outside F4). The run conclusion is `failure` only because the two
  `usr-sync` shard jobs exit 1 for that expected-failing host-provisioning case.
- Native-oracle splits alongside (both runners): `xsh.suite.crate.xsh.v1`'s
  `xsh::modules::fs::tests::an_atomic_write_reaches_a_name_whose_cut_would_split_a_character` and
  `usr.suite.hook_release.v1`'s `mail::session::platform::tests::matches_ps_for_every_readable_process`
  `pass: true`.
- **Cross-build with the new `darwin-stubs` TBD**: `build.xsh_release.v1` `pass_cross` on both
  runners — `qualification/xsh/scripts/build_host.sh` linked the `c7b60060` verification profile
  with `toolchain/zigcc` (no `unable to find system framework "Hypervisor"`), artifact sha256
  `4d59e5e8…` (26.04) / `db6f0480…` (24.04).
- **`c7b60060` corpus in the guest with the fork runtime**: all 27 `xsh.suite.*` cases pass
  (`pass_suite`), and the release cases pass on the `c7b60060` release fixture
  sha256 `27caad7ce0077e65a5f5b40770d8427e819f0ea7603e85ea34d8c98ba2910c36`:
  `xsh.release.native_hardware.v1` `pass_release`, `xsh.release.parity.v1` `pass_release`,
  `xsh.release.pipeline.v1` `pass_release` — the fixture loads and prints the frozen workload
  stdout (`F3_WORKLOAD_STDOUT_SHA`) in the guest with the fork runtime.
- Attempt 1 had two transient shard failures that passed on the failed-job rerun (attempt 2):
  26.04 `scripts-top` (`tests/xsh/process-failure-ownership.xsh::test_partial_input_and_output_leave_no_children_or_descriptors`,
  the F4-15/F4-49 `pgrep` loading class) and 24.04 `rust-integration`
  (`signal_storm_handled_signal_leaves_cleanup_and_hook_waits_running` and
  `unix_connect_stream::line_protocol::abrupt_close_mid_frame_is_reported_and_leaks_no_descriptors`).
  The candidate runtime here is `runtime-dev-c6606824` + the Hypervisor stub only: it does **not**
  carry the F4-65 storm heads (see §7).

## 6. Commands

Fork branch (pushed, never merged into fork master):

```sh
# laputa-systems/darling fix/f4-66-hypervisor-framework -> 3ce44e5ae8cd1fa37ec060e46fa4d987df779ce1
# parent c6606824b4a9e3a71f634e32f1a4edae47c3e7c2
```

Incremental build (candidate artifact used for the hosted proof):

```sh
gh workflow run fork-runtime-build.yml -R laputa-systems/action-macos-27-emulated \
  --ref main -f fork_sha=3ce44e5ae8cd1fa37ec060e46fa4d987df779ce1 \
  -f baseline_sha=c6606824b4a9e3a71f634e32f1a4edae47c3e7c2 \
  -f baseline_run_id=53107178521 -f build_targets='src/frameworks/Hypervisor/all'
# run 53247246516
gh run download 53247246516 -R laputa-systems/action-macos-27-emulated \
  -n darling-runtime-arm64-3ce44e5ae8cd1fa37ec060e46fa4d987df779ce1 -D .work/tmp/f466-art
(cd .work/tmp/f466-art && sha256sum -c artifacts.sha256)
```

Container verification (`docker --context ctrs`, container `f466`, removed after use):

```sh
docker --context ctrs run -d --name f466 --platform linux/arm64 ubuntu:26.04 sleep infinity
docker --context ctrs update --cpus 4 f466
docker --context ctrs exec f466 sh -c 'mkdir -p /work/art /work/repo /work/case && id ubuntu'
docker --context ctrs cp .work/tmp/f466-art/. f466:/work/art/
docker --context ctrs cp <launcher+runtime tar> f466:/work/repo-subset.tar
docker --context ctrs exec -i f466 tar -xf - -C /work/repo < repo-subset.tar
docker --context ctrs cp c7b60060-release-xsh f466:/work/xsh
docker --context ctrs cp workload.xsh f466:/work/workload.xsh
docker --context ctrs exec f466 sh -c '
  set -eu
  cd /work/art && sha256sum -c artifacts.sha256
  mkdir -p /opt/darling
  tar -xJf /work/art/darling-macho.tar.xz -C /    # entries ./opt/darling/libexec/darling/...
  tar -xJf /work/art/darling-host-arm64.tar.xz -C /
  chown -R 1000:1000 /opt/darling && chmod -R a-s /opt/darling
  mkdir -p /Volumes && ln -sfn / /Volumes/SystemRoot
  cp /work/xsh /work/workload.xsh /work/case/ && chown -R 1000:1000 /work/case'
docker --context ctrs exec -u ubuntu -e HOME=/work/case/.home -e TMPDIR=/work/case/.tmp \
  -e LANG=C.UTF-8 -w /work/case f466 python3 /work/repo/launcher/macos27.py \
  run --timeout 60 --runtime-root /opt/darling -- ./xsh ./workload.xsh
docker --context ctrs rm -f f466
```

Hosted qualification of the candidate build with the `c7b60060` corpus (branch
`probe/hypervisor-stub` = `lane/hypervisor-stub` + `git revert 87fae967`, commit `d364e4c2`):

```sh
gh workflow run f4-qualify.yml -R laputa-systems/action-macos-27-emulated \
  --ref probe/hypervisor-stub -f fork_runtime_run_id=53247246516 \
  -f fork_runtime_sha=3ce44e5ae8cd1fa37ec060e46fa4d987df779ce1
# run 53248256944
```

## 7. Disposition and promotion next steps

The stub is complete and independently verified: the Darling fork branch
(`fix/f4-66-hypervisor-framework`, `3ce44e5ae8cd1fa37ec060e46fa4d987df779ce1`, parent fork master
`c6606824`) provides a fail-closed `Hypervisor.framework` exporting the 21 `hv_*` entry points
XSH's `darwin.hv` links (each returning `HV_UNSUPPORTED = 0xfae9400f`), and
`toolchain/darwin-stubs/System/Library/Frameworks/Hypervisor.framework/Hypervisor.tbd` lets the
Linux-host Zig linker link `-framework Hypervisor`. With the fork runtime installed, the
`c7b60060` corpus builds, loads and runs in the guest (workload stdout sha256 `6a39b667…`, dyld
error gone) and the F4 gate is 100/100 on both hosted runners (run 53248256944 attempt 2).

Promotion composition (captain; the stub branch is based on the `runtime-dev-c6606824` fork
master, not on the F4-65 heads):

- `laputa-systems/darling` `fix/f4-66-hypervisor-framework`
  `3ce44e5ae8cd1fa37ec060e46fa4d987df779ce1`: parent `c6606824b4a9e3a71f634e32f1a4edae47c3e7c2`;
  touches only `src/frameworks/Hypervisor/*`, `src/frameworks/CMakeLists.txt`,
  `framework-include/Hypervisor` and the `Developer/.../Hypervisor.framework` include symlinks —
  no overlap with the F4-65 darling branch `98a7f41abea17805fa12c98cdf2454e4b728b7ec` (parent
  `c6606824` too), which pins `src/external/xnu` to `7ae57755…` and `src/external/darlingserver`
  to `c03c3198…` and edits `src/startup/mldr/resources/dserver-rpc-defs.h`. For the tenth
  promotion: base `c6606824`, merge `98a7f41ab` (F4-65 storm heads: xnu `7ae57755`,
  darlingserver `c03c3198`) and `3ce44e5a` (Hypervisor stub) — a clean merge — then run the full
  clean `fork-runtime-build.yml` and promote the release.
- **Candidate build**: run 53247246516 is an incremental candidate (framework root name copied,
  no `Versions/Current` symlink); the full clean build is run 53248279557
  (`da981a26393e163570605d35e07ed94bb50b96f0e893e8e6aceedbc9f8afe980` /
  `b52a58d81a015fa42048c2976130b85b0388137fbb515e6545dfa923783e3987`) and its archive has the
  complete symlink layout and the SDK header. Promotion needs a clean full build of the composed
  fork master.
- **Corpus**: re-land the `c7b60060` revision through AMAC-68 (revert `87fae967` or re-cherry-pick
  #131 keeping this PR's `toolchain/darwin-stubs/Hypervisor.tbd`) after the promoted runtime
  ships `Hypervisor.framework`; no oracle receipts, manifests or baseline change in this PR.
- **Follow-up (not this PR)**: the F4-15/F4-49 `scripts-top` `process-failure-ownership` flake and
  the F4-14 `rust-integration` load flakes are independent of the Hypervisor stub; the F4-65
  storm fix (and XSH-782 in `c7b60060`) is expected to reduce the latter once promoted.
