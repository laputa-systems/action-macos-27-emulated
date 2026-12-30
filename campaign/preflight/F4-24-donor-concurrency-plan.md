# F4-24 — donor review and concurrency/lifecycle coverage plan (owner steering 2026-12-30)

Docs-only planning record. No code was transferred, no runtime, fixture, manifest, oracle,
evaluator, approval ledger or reference pin was changed, and no donor code was built or run.

## Owner steering (recorded 2026-12-30, Chief of Staff relay `0ce1cc27-1621-4430-9c14-85c5688cf19f`)

Verbatim verdict (also in `campaign/preflight/owner-decisions.md`):

> Retain **Darling as the primary backend** — no architectural pivot (do not switch to ikernel);
> keep the frozen qualification corpus. Darling (Darwin ABI compatibility; also Carryseed/iDroid
> ikernel as semantic donors), CPU emulation (x86Sim ARM→x86 translation; Tabphone/WASM), and GPU
> virtualization (reims-vgpu; wgpu/naga) are separable technologies that must not be conflated.

Consequences for this campaign:

- **Darling remains the only qualification backend.** Carryseed and iDroid's `ikernel` are
  semantic donors for Darwin ABI behaviour and test methodology, not a replacement runtime and
  not a second backend to route cases through.
- **The frozen qualification corpus is unchanged.** No frozen ID, fixture, manifest or oracle is
  edited; any new adversarial test is either a reproducer under `qualification/repro/` or a new
  case ID in a future owner-approved epoch.
- **Keep the technologies separate.** Darling = Darwin ABI compatibility; the ikernel-family
  projects = semantic donors (BSD/Mach/kqueue/VM/thread/process semantics); x86Sim's ARM64→x86-64
  translator and Tabphone's WebAssembly browser stack = CPU emulation (section C, not adopted);
  reims-vgpu / wgpu / naga = GPU virtualization (out of scope for the CLI qualification profile).

## 0. Remaining-failure roster used for donor mapping

Evidence: both-runner F4 qualification run **52802285367** (main `22a79da`, runtime `a09399c0`,
compat `522cffab`), aggregate artifacts `f4-results-ubuntu-26.04-arm-52802285367` and
`f4-results-ubuntu-24.04-arm-52802285367`; the gate at main `533f2a6` (run 52821820751, with F4-21
and F4-22 merged) was still in progress when this plan was written.

| suite / case | failing IDs (both runners unless noted) | class (F4-14 / F4-20) |
|---|---|---|
| `xsh.suite.rust.xshi_parity.v1` (5) | `builtins::bg_is_not_a_builtin`; `catchup::git_log_pages_on_a_converged_terminal`; `catchup::single_command_sees_one_terminal_for_all_standard_streams`; `fs::native_fs_broken_stderr_cancels_bounded_work_and_keeps_the_prompt_usable`; `scenarios::exit_code_wraps_modulo_256` | guest image `/usr/bin/bg`, git CLT shim, `/dev/pts/N` vs `/dev/ttysNNN`, `/dev/full` in Linux `/dev`, `waitid si_status` 8-bit mask (all F4-20 triage) |
| `xsh.suite.scripts.stdlib.v1` (16) | `fs_durability.xsh::test_fs_durability_reaches_the_requested_macos_fcntl` (1); `fs_prims.xsh::test_copy_file_clone_reports_the_kernel_errno_across_volumes_and_off_apfs` (1); `git.xsh::test_git_{ancestry_and_revisions_tell_no_from_failure,ignores_variables_that_name_another_repository,lists_worktrees_with_their_state,objects_are_named_by_full_ids_and_have_the_expected_kind,output_passes_input_and_chosen_variables_and_reports_failure,reads_a_partial_clone_without_fetching_until_asked,trees_keep_every_name_and_kind_in_both_object_formats,untrusted_reads_a_repository_without_its_monitor}` (8); `process_command_env.xsh::test_command_argv_can_replace_or_empty_the_environment` (1); `unix_listen.xsh::test_unix_listener_{descriptors_stay_out_of_children_and_do_not_leak,exchanges_bytes_and_leaves_its_file_to_the_caller,leaves_a_stale_socket_to_the_caller,reports_a_missing_or_forbidden_directory}` (4); `unix_process.xsh::test_unix_exec_inherits_unsearchable_working_directory` (1) | guest toolchain/git/cc, compat `execenv.c`/`clone.c`, Darling `sockaddr_fixup` long-path, unsearchable-cwd stack overflow (`never_replaces_an_existing_path` is not in this run's failed IDs; F4-20 records its dangling-symlink bind issue) |
| `xsh.suite.crate.xsh.v1` (2) | `modules::fs::tests::an_atomic_write_reaches_a_name_whose_cut_would_split_a_character`; `runtime::process::tests::child_close_preserves_redirection_order_and_parent_stdio` | host ext4 255-byte name limit vs APFS 255-character limit; guest `/usr/bin/python3` absent |
| `swift.foundation.v1` (1 case) | oracle `{"a":1,"b":"x"}` vs candidate `{"b":"x","a":1}` | Darling Foundation `JSONSerialization` drops `.sortedKeys` for `jsonObject(with:)` (F4-20) |
| `usr.suite.hook_release.v1` (1 case) | `mail::session::platform::tests::matches_ps_for_every_readable_process` (58/59) | process population / per-user launchd policy (F4-15 §4.2) |
| observed F4-14 flake class in 52802285367 (26.04 only) | `xsh.suite.crate.xsht.v1::integration::cli::isolated_files::ordinary_selections_report_the_same_with_and_without_isolation` (fixed in fork by F4-21, main `14fb8c4`); `xsh.suite.rust.integration.v1::integration::runtime::process::sigterm_cancels_live_spawned_process_handles`; `xsh.suite.scripts.top.v1::tests/xsh/run.xsh::test_run_targets_that_cannot_execute_fail_with_distinct_kinds`; `tests/xsh/small-eval-stack.xsh::test_a_script_is_prepared_under_a_small_main_stack_limit` | F4-14 §2.6–2.7 load/timing-sensitive; F4-21 fixed handler-reset TOCTOU |
| open F4-14 classes (not in every gate) | 24.04 `xsh-root` `journal::an_interrupted_replacement_*` SIGSEGV (exfat `renameatx_np` suspect); `integration::signal_storm` / `sigterm_after_stream` teardown stalls; `scripts.top` load-driven scalar-routes pump; `xshi_parity` catchup/editor load/timing | recorded in `F4-14-flaky-class.md` §2.5–2.7 |
| `usr.suite.sync_fresh_home.v1` (host-provisioning, HP, non-blocking) | both incorrect | F4-08 host provisioning |

Note: the remaining IDs are dominated by guest-image/tooling and compat/Darling fidelity
differences, not by gaps in the ikernel-family projects' own feature set. The donor review below
therefore mostly yields **methodology and new independent adversarial tests** (section B), plus a
few candidate fixes worth reviewing only after the licensing gate.

## A — Donor pinning and review (P0)

Method: GitHub API metadata, default-branch head at 2026-12-30T20:10Z UTC, repository trees and
README/docs/license files read at the pinned commit. No donor build, test run, benchmark or
binary was executed or copied; **upstream test/benchmark counts are the projects' own claims, not
independently reproduced here** (the owner's verdict was a source-documentation assessment).

### A.1 Pinned repositories

| donor | repository / URL | pinned commit (UTC date, subject) | license evidence (SPDX / files) | scope |
|---|---|---|---|---|
| **Carryseed** | `everettjf/carryseed` — https://github.com/everettjf/carryseed | `8e52a2226c26be9e93735753b41cbc1db4beff14` (2026-12-30T19:52:14Z, "Release Carryseed 0.18.1 (157) with the kernel regression lab and two-way iDroid tooling") | **GPL-3.0-or-later**. `LICENSE` 35,149 B sha256 `3972dc97…` (GPL-3.0 text; blob `f288702d…`); `README.md` 258–283 and `CONTRIBUTING.md` 3–20 declare GPL-3.0-or-later, per-file SPDX (`kernel/kevent.cpp` line 1 `GPL-3.0-or-later`). Exceptions per `CONTRIBUTING.md`: `gpu/patches/`, `gpu/bundle/compat/` = `GPL-2.0-or-later OR LGPL-3.0-or-later`; `tools/fwprep/aea/` MIT (own `LICENSE`); inherits iDroid GPL-3.0 §7(e) rename/no-iDroid-name obligation | Independent fork of iDroid's `ikernel` (iDroid-derived history kept per commit) for unmodified iOS user space on Apple Silicon macOS via a small arm64 Linux VM; clean-room policy forbids Apple open-source (APSL) code mixing. Strongest donor for XNU-vs-ikernel recorded ABI tests |
| **iDroid** | `tiann/iDroid` — https://github.com/tiann/iDroid | `1a7bdada05131e92e64c99215f5cbeb6381c6528` (2026-12-26T13:43:43Z, "kernel: scale suspended user-app retention by RAM and separate helper .apps (#5226)"). Already pinned in `campaign/provenance/donors.tsv` and `evidence/license-files.tsv`. Default head at review: `a3cceb6e0b761d7899363f46a7b4b23e3116329b` (2026-12-30T14:25:49Z) — pin intentionally unchanged | **GPL-3.0-or-later** with exceptions (previously audited): `LICENSE` sha256 `3972dc97…`; exceptions `gpu/patches/` + `gpu/bundle/compat/` `GPL-2.0-or-later OR LGPL-3.0-or-later`, `tools/fwprep/aea/` MIT, `tools/fwprep/lzraven/` `GPL-2.0-or-later`; GPL §7(e) reserves the "iDroid" name and picture; changed versions must rename and re-icon | Original ikernel project (Android app + arm64 Linux `ikernel` + `fwprep`); BSD calls, Mach IPC/traps, kqueue/kevent, threads/workqueues, signals, VM/IOKit. 82 ABI-record tests in `tests/abi` with XNU-recorded `expected/*.txt` and `deviations.txt`; 118 self-checking guest tests in `tests/guest`; CI `test.yml` runs `scripts/test-abi.sh` under `ikernel` and on a Mac XNU |
| **Tabphone** | `youcci/Tabphone` — https://github.com/youcci/Tabphone | `a90286e5c47828225547cf15557ae2ea14d18589` (2026-12-30T14:44:53Z, "Add public README with Tabphone v31 logo, screenshots, benchmarks, and disclaimers") | **Mixed, no top-level LICENSE file; GitHub API license `null`.** `work/LICENSE` 34,523 B sha256 `0d96a4ff…` (AGPL-3.0 text; blob `be3f7b28…`) covers browser host/UI/workers/Wisp relay/Metal→WebGPU (README: AGPL-3.0-only); `work/unkernel-lab/kw-v*.py` + `jit-emitter.zig` GPL-2.0-only/GPL-2.0-or-later; `work/unkernel-lab/v*-ikernel.py` + `work/virtual-metal/` GPL-3.0-or-later (see `work/virtual-metal/NOTICE.md` sha256 `b0886bd9…`, blob `bf27b159…`; reims-vgpu GPL-2.0-or-later OR LGPL-3.0-or-later); third-party Apache-2.0/MIT/BSD in `outputs/.../NOTICES.txt`. **No top-level grant → unmarked files default to all rights reserved; reference only until legal review** | Browser-hosted unmodified ARM64 iOS 26 user space: 16-vCPU WebAssembly ARM64 emulator/JIT on `unkernel` Linux + Carryseed `ikernel-0.3.1` fork; WebGPU Metal translation; `work/unkernel-lab` carries `v31-ikernel.py` with `V31_KEVENT_WORKLOOP` (lost-knote re-registration on `kevent_id` workloops), `V31_VOUCHER_PERSONA` (canonical persona Mach vouchers + `mach_voucher_extract_attr_recipe_trap`), `V31_CHRONOD_SHIELD`, `V31_BINPARSER_ZEROCOPY`, `V31_GPU_LOCK_AUDIT`; `test-v31-ikernel.cpp` 28 native ARM64 C++ tests (ASan/UBSan); SMP/lockstep and 500-cycle snapshot-restore tests in `work/unkernel-lab/test-v30-smp.mjs` etc.; `outputs/Tabphone-v31-report.md` + `-results.json` structured methodology |
| **x86Sim** | `x86sim/x86sim` — https://github.com/x86sim/x86sim | `1820bd73deb081062b68ef209e8775ca8ff3f1e1` (2026-12-30T20:03:00Z, "Merge pull request #1127 from x86sim/t3/retail-standby…") | **GPL-3.0-or-later (own code) with mixed submodules.** `LICENSE` 35,147 B sha256 `8ceb4b9e…` (GPL-3.0 text; blob `94a9ed02…`); `NOTICE` 6,987 B sha256 `812a1ba0…` (blob `c4c4d369…`) says own code outside `external/`/`third_party/` is GPL-3.0-or-later; exceptions: `linux/mtlvk` GPL-2.0-or-later OR LGPL-3.0-or-later, `linux/dsc-builder` dyld patch sources APSL-2.0 beside GPL code, dynarmic fork 0BSD, metal2vulkan dual, iDroid GPL-3.0-or-later + §7(e) term, Darling fork GPL-3.0 with APSL-2.0/BSD/MIT parts. It **downloads Apple's simulator runtime from Apple (~8 GB download, ~30 GB unpacked)** at runtime; no Apple runtime in the repository | arm64 iOS/iPadOS/tvOS/watchOS/visionOS simulator runtimes on x86-64 Linux through `external/darling` (x86sim branch) + `libarm64jit` (dynarmic JIT/AOT translation) + fork `external/idroid` (x86-64 port); docs `ARCHITECTURE.md`, `CI.md`, `TESTING.md`, `PARITY.md`, `WORKAROUNDS.md`; x86sim forks of Darling `xnu`, `darlingserver`, `libkqueue`, `libplatform`, `libpthread`, `dyld`, `libunwind`, `objc4`, `foundation`, `corefoundation`, `swift`, `libxpc`; differential `sdkcov`/`webcov` verification against a Mac mini |
| **unkernel** (context only) | `pithings/unkernel` — https://github.com/pithings/unkernel | `9cf4f1834b9931959ac8a1cebe45d831fe9ec38d` (2026-12-30T18:34:47Z, "graphics: port the open Vulkan and virtio-gpu pull requests onto graphics/…") | `LICENSE` 18,002 B sha256 `231f7edc…` (GPL-2.0 text; blob `623b6258…`) + `LICENSE-MIT` 1,083 B sha256 `e2aa219a…` (MIT; blob `410aa1d8…`); GitHub API `GPL-2.0` | Linux kernel compiled to WebAssembly; CPU/kernel substrate of Tabphone's browser stack. **Not a Darwin ABI donor**; no code transfer; context for the separability of CPU emulation from Darling |
| dekavit/CarrySeeds (not the Carryseed project) | `dekavit/CarrySeeds` — https://github.com/dekavit/CarrySeeds | `250bf6907957aa15e1084a2ac0bfb5e1b7a7a07e` (2023-01-29T11:46:49Z, "firstcommit") | GitHub API license `null`; repository content is a Unity game project (`Assets/`, `.unity`, `.cs`), not the Carryseed runtime; no LICENSE file found in tree metadata | **Mismatch recorded:** this is not `everettjf/carryseed` (the project Tabphone's README links as Carryseed). Reference only, no code transfer, not a donor |

### A.2 Donor review table (required shape)

| donor | pinned rev | license | area covered | map to our case IDs (or "no matching case") | candidate transfer/fix or new independent test | risk |
|---|---|---|---|---|---|---|
| **Carryseed** | `8e52a222` (2026-12-30) | GPL-3.0-or-later (LICENSE `3972dc97…`; per-file SPDX; exceptions GPL-2.0-or-later OR LGPL-3.0-or-later / MIT) | `tests/abi` (68 `.c` record-only tests + `expected/*.txt` recorded on MAC XNU + `deviations.txt`; CI runs both `xnu` and `ikernel`), `tests/guest` (78 C/ObjC self-checking tests), `tests/host` (29 C++/C host-side unit tests: `taskthreadstest`, `workqtest`, `workqretiretest`, `msgtest`, `signtest`, `sigwaittest`, `fdtest`, `fileporttest`, `memobjtest`, `regiontest`, `suspendtest`, `waittest`, `locktest`, …). `docs/kernel-regression-plan.md`, `docs/testing/kernel-lab.md` (kernel A/B switching, bisection, differential XNU checks) | ABI records cover kqueue/kevent (`kqdup`, `kqreadable`, `kqrearm`, `kqtimer`), VM (`munmap`, `mmapeof`, `mmapgrow`, `madvise`, `mincore`, `prealloc`, `vmclaim`, `vmcopy_eof`, `memory_entry_ownership`), threads/tasks/ports (`portsets`, `originator`, `pidfdinfo`, `pidinfo`, `taskinfo`, `thread*`, `pthread_*`, `willshutdown`), signals (`nosigpipe`, `nosenders`, `faultsignal`), process spawn (`spawn_group`, `spawnheld`), vouchers/personas (`voucher`, `personafind`), filesystem (`seekdata`, `renamenofollow`, `nofollow`, `xattr*`, `volattr`). Guest tests include `kqaliases`, `kqclear`, `machexc`, `machnotify`, `manyports`, `portchurn`, `mementry`, `mutexhandoff`, `condtarget`, `rwlock`, `spawn`, `cloexec`, `fork`, `workloops`, `workloop_sync`, `workgroup`, `ttyname`, `mincore` | **No matching current failing case ID.** Our remaining IDs are guest-image/compat/tooling and Foundation/tty/devfs/waitid differences; Carryseed covers kqueue/VM/thread/Mach areas where our frozen suite passes. Method maps to the F4-14/F4-19/F4-21/F4-22 concurrency classes and F4-23 VM convergence as *new independent tests* | (**licensing-gated**) Derive independent reproducers for: kqueue dup/rearm/timer semantics (`kqdup`, `kqrearm`, `kqtimer`), zero-length `munmap` and `mmapeof`/`mmapgrow`, `memory_entry_ownership`, `spawn_group`/`spawnheld`, zero-length pipe/FIFO SIGPIPE; adopt the record-only differential harness pattern for native-Mac-vs-Darling parity. Review `kevent.cpp`/`signals.cpp`/`proc.cpp`/`threads.cpp` only after licensing review | Copyleft GPL-3.0-or-later; iDroid-derived history + §7(e) trademark (rename/icon on modification); its clean-room policy forbids mixing Apple APSL code, which collides with Darling's APSL-2.0 parts — legal compatibility is the open question already recorded for Darling; fresh fork `0.18.1`, fast-moving head; ABI records are XNU-macOS vs ikernel-iOS firmware, not Darwin 27 macOS vs Darling |
| **iDroid** | `1a7bada` (2026-12-26; head `a3cceb6` ahead) | GPL-3.0-or-later with exceptions + §7(e) name/picture term | `kernel/` (BSD, Mach IPC `ipc.cpp`/`mach.cpp`/`mig.cpp`, `kevent.cpp`, `signals.cpp`, `proc.cpp`, `memobj.cpp`, threads/workqueues, IOKit, fileports, sandbox); `tests/abi` (82 tests with `expected/*.txt` + `deviations.txt`, `scripts/test-abi.sh` `record`/`xnu`/ikernel modes), `tests/guest` (118 tests incl. `kqclear`, `kqexec`, `kqfault`, `kqkill`, `kqproc`, `kqwatch`, `workloops`, `workloop_sync`, `mutexhandoff`, `rwlock`, `condtarget`, `vmreclaim`, `terminate`, `appfork`, `auditsession`, `threadfault`, `sigfault`, `sigstackfault`), `scripts/test-guest.sh`, `scripts/test-host.sh` (`locktest`), `docs/development.md` | Same areas as Carryseed (Carryseed is a fork of it) but with the upstream `test-abi.sh` record/compare discipline and richer guest tests (kqueue fault/kill/exec/watch, vmreclaim, terminate, threadfault). No matching current failing ID; the F4-20 remaining gap areas named by the owner (Mach IPC/bootstrap, thread lifecycle/teardown, kqueue/kevent, VM/page geometry, ObjC/dyld, SMP concurrency) are covered by its test catalogue | **No matching case ID.** Candidate independent tests from its guest catalogue: `kqwatch`/`kqkill`/`kqexec`/`kqfault` kqueue process/exec/fault semantics, `vmreclaim` memory reclamation, `terminate`/`threadfault` process/thread teardown, `mutexhandoff`/`rwlock`/`condtarget` lockstep mutex/condvar/rwlock handoff; keep its record-only `tests/abi` pattern as a model for new differential probes | Same GPL/trademark/APSL-mixing risk as Carryseed; Android app path irrelevant; macOS firmware path blocked absent owner authorization (already in provenance); pinned commit is behind current head (`a3cceb6`) |
| **Tabphone** | `a90286e` (2026-12-30) | **Mixed; no top-level LICENSE (API null).** `work/LICENSE` AGPL-3.0-only; engine scripts GPL-2.0-only/or-later; ikernel patches GPL-3.0-or-later; reims-vgpu GPL-2.0-or-later OR LGPL-3.0-or-later; third-party Apache/MIT/BSD | `work/unkernel-lab/v31-ikernel.py` patches to Carryseed/ikernel (`V31_KEVENT_WORKLOOP` lost-knote re-registration on `kevent_id` workloops; `V31_VOUCHER_PERSONA` canonical persona Mach vouchers + recipe extract trap; `V31_CHRONOD_SHIELD`; `V31_BINPARSER_ZEROCOPY`; `V31_GPU_LOCK_AUDIT` two `gpu.cpp` lock bugs), `test-v31-ikernel.cpp` (28 tests), `test-v30-smp.mjs`/`test-v29-smp.mjs`/`test-v27-smp.c` (SMP barriers, fork/spawn rates, 500 consecutive 4-CPU snapshot-restore park cycles), WebGPU fallback boots (`!astc`, `!shader-f16`, `!float32-blendable`, storage-buffer cap), structured `results.json` + cooled ABBA report, `work/app/metal-tests.mjs`, `work/unkernel-lab/test*.mjs` (467 tests claimed) | **No matching current failing case ID.** `V31_KEVENT_WORKLOOP`/`V31_VOUCHER_PERSONA`/GPU lock audit are adjacent to our F4-14/F4-21 concurrency classes and future kqueue/Mach-voucher probes; the 500-cycle lifecycle and capability-fallback methodology directly informs section B; snapshots/restore and browser/WebGPU stack are not our backend | **No code transfer** (reference only pending legal review). Candidate independent tests: `kevent_id` workloop knote re-registration, persona Mach voucher attribute extraction, repeated restore/fork/spawn lifecycle soak, host capability fallback matrix, structured correctness receipt schema. Review `v31-ikernel.py` patch intent only after licensing review | **Highest licensing risk:** no top-level LICENSE; AGPL-3.0-only host code is network copyleft and mixing with GPL-2.0-only engine patches and/or GPL-3.0-only Darling/APSL sources is unresolved; repository is mostly prebuilt WASM/HTML outputs with patch scripts; Apple-firmware/browser dependencies are not redistributable here; benchmark claims not independently reproduced |
| **x86Sim** | `1820bd7` (2026-12-30) | GPL-3.0-or-later own code + mixed forks (Darling GPL-3.0/APSL-2.0, dynarmic 0BSD, metal2vulkan dual, iDroid GPL-3.0-or-later); Apple simulator runtime downloaded at runtime | `docs/ARCHITECTURE.md` (Darling `x86sim` fork + `libarm64jit` dynarmic translation + arm64host; simulator support: workloops, cooperative thread pools, ulock, Mach memory entries, guarded fds, getattrlist/fsctl/chflags, PF_ROUTE, csops, `mach_msg2` aux buffers, EVFILT_SOCK; `DARLING_RPC_SPIN`, `DARLING_LAZY_PORT_SETS` notes), `docs/CI.md` (x86-64 Linux requirements, self-hosted/hosted CI flow, Apple runtime download), `docs/TESTING.md`, `docs/PARITY.md` (sdkcov/webcov differential vs Apple simulator on Mac mini), `docs/WORKAROUNDS.md`, `docs/REPOS.md` (fork list and upstream bases), `NOTICE` | **No matching current failing case ID**; x86sim is x86-64 translation of arm64 simulator/retail runtimes, not our ARM64 backend. Its Darling fork fixes touch areas named by the owner (workloops, ulock, Mach memory entries, `mach_msg2` aux buffers, kqueue/EVFILT_SOCK, Foundation/CF/Swift forks) and could include a `JSONSerialization` sortedKeys fix for `swift.foundation.v1` (not verified; fork commits not pinned in this pass) | **No code transfer before licensing review and fork pinning** (F4-29). Candidate: diff-review x86sim's `darling-foundation`/`darling-xnu`/`darling-libkqueue`/`darling-objc4` forks against our `laputa-systems/darling` fork for `swift.foundation.v1` sortedKeys and Mach/ulock/kqueue fixes; derive independent reproducers for any gap; **do not adopt its x86-64 translation or Apple simulator runtime path** (section C) | GPL-3.0-or-later + APSL-2.0 dyld patches; forks are independent of our fork and upstream Darling; Apple simulator runtime is proprietary Apple software downloaded from Apple — outside the campaign distribution gate and Apple hardware license; x86sim's benchmarks/differential claims not independently reproduced |
| **unkernel** (context) | `9cf4f18` (2026-12-30) | GPL-2.0 + MIT | Linux kernel compiled to WebAssembly (CPU/kernel layer used by Tabphone) | No matching case; **not a Darwin donor** | No code transfer; context only for keeping CPU emulation separate from Darling | GPL-2.0; different OS layer; not applicable |

### A.3 Licensing review step (required before any code transfer)

Recorded as **F4-25**; no donor source may be copied into `runtime/`, the fork patch series,
`qualification/` or tests until it is resolved on the owner/legal side, in writing.

Review questions:
1. **Campaign repository licensing.** The campaign repository itself has no top-level LICENSE
   file; its redistribution terms are not established in-tree. A donor-derived copy would be
   distributed through this repository's compat dylib, fork patches, fixtures or docs.
2. **Copyleft compatibility.** Carryseed and iDroid are `GPL-3.0-or-later`; the Darling tree is
   mixed `GPL-3.0-only` (majority) with APSL-1.1/2.0 files and APSL-2.0 submodules, and the APSL/GPL
   closure question is already recorded as open in `campaign/provenance/README.md` §2. Tabphone's
   `work/LICENSE` is AGPL-3.0-only, with GPL-2.0-only engine patches and GPL-3.0-or-later ikernel
   patches — combining those with GPL-3.0-only/APSL code needs explicit legal disposition.
   x86sim is GPL-3.0-or-later plus APSL-2.0 dyld patch sources.
3. **Trademarks/notices.** iDroid's GPL §7(e) term forbids using the "iDroid" name/picture for
   changed versions; Carryseed is already renamed; any derived file must keep copyright/license
   notices and the corresponding-source/SBOM obligations.
4. **Apple restrictions / proprietary material.** None of the donor repositories' Apple-dependent
   paths (iOS firmware, simulator runtime, Xcode SDKs, Metal libraries) may be fetched, cached or
   redistributed; Carryseed/Tabphone/x86sim user-supplied or Apple-downloaded firmware/runtime
   remains reference-only and outside the campaign's distribution gate.
5. **No top-level grant.** Tabphone has no top-level LICENSE and GitHub API license null;
   unmarked files are all-rights-reserved by default. Treat Tabphone as **reference only, no
   code transfer** unless the owner explicitly clears a named file under `work/`.
6. **Provenance evidence.** New license evidence is appended to
   `campaign/provenance/evidence/license-files.tsv`; the donor table above is the review record.
   Outcome must be a dated owner/legal entry in `owner-decisions.md`; only then may a ticket
   below be claimed.

### A.4 Tickets (A) — all `blocked` in `campaign/queue.tsv` (owner licensing decision / plan approval)

| ID | scope paths | deliverable / closing evidence | depends |
|---|---|---|---|
| **F4-25** | `campaign/provenance/`, `campaign/preflight/owner-decisions.md` | Licensing review disposition for Carryseed, iDroid, Tabphone, x86sim (and unkernel context), covering the six questions in A.3; update donor provenance rows; record owner decision. Closing: dated disposition entry in `owner-decisions.md` + provenance ledger update + `make preflight` OK | — (blocked on owner/legal decision) |
| **F4-26** | `qualification/repro/`, `qualification/repro/README.md`, `.github/workflows/f4-repro.yml` (coordinator-owned changes via PR) | Derive independent, original guest reproducers (not copied donor files) from Carryseed/iDroid `tests/abi` + `tests/guest` behaviour descriptions: kqueue dup/rearm/timer semantics, zero-length `munmap` and `mmapeof`, `memory_entry_ownership`, `spawn_group`/`spawnheld`, zero-length pipe/FIFO SIGPIPE. Closing: reproducers print deterministic PASS/FAIL, are registered in `f4-repro.yml`, and `gh workflow run f4-repro.yml -f repro=<names>` exits 0 on both runners (or a Darling defect is recorded with a fork patch proposal) | F4-25 |
| **F4-27** | `runtime/process/darling-patch/` (proposals), `qualification/repro/` | Review Carryseed/iDroid/Tabphone `kevent.cpp` + `V31_KEVENT_WORKLOOP` and kqueue tests against Darling's `libsystem_kernel`/`libkqueue`; write an independent reproducer for `kevent_id` workloop knote re-registration and kqueue close/dup semantics; if it exposes a Darling defect, record a scoped fork patch proposal with native-Mac oracle evidence (no matching frozen ID; new test candidate only). Closing: review note mapping each candidate to "no matching case" / new reproducer; reproducer output recorded on both runners; `make preflight` OK | F4-25 |
| **F4-28** | `runtime/mach/darling-patch/`, `runtime/process/darling-patch/`, `qualification/repro/` | Review Carryseed/iDroid/Tabphone Mach IPC/voucher (`V31_VOUCHER_PERSONA`, `ipc.cpp`, `mach.cpp`) and thread/process lifecycle host tests (`taskthreadstest`, `workqtest`, `workqretiretest`, `waittest`, `signtest`, `sigwaittest`, `suspendtest`) for transferable fixes vs our owner-named gaps (Mach IPC/bootstrap, thread lifecycle/process teardown, SMP concurrency). Candidate independent tests: persona voucher attribute extraction/recipe, workqueue retirement, thread/task info and wait/suspend transitions. Closing: review note + reproducer run on both runners (or fork patch proposal with oracle evidence); no code transfer without F4-25 | F4-25 |
| **F4-29** | `runtime/*/darling-patch/` (proposals), `qualification/repro/`, `campaign/provenance/` | Pin x86sim's Darling fork commits (`x86sim/darling`, `darling-xnu`, `darling-libkqueue`, `darling-objc4`, `darling-foundation`, `darling-corefoundation`) with a provenance delta, then diff-review against `laputa-systems/darling` for: `JSONSerialization` `.sortedKeys` (`swift.foundation.v1`), Mach/ulock/workloop/kevent fixes, `mach_msg2` aux buffers, guarded fds/EVFILT_SOCK. Closing: pinned commits recorded; per-gap review note; where a fix transfers, a proposed fork patch tested against the frozen case ID (e.g. `make check CASES=swift.foundation.v1 ...` or both-runner gate) — otherwise "no transferable fix" recorded | F4-25 |

## B — Expanded concurrency and lifecycle regression coverage (P0)

### B.1 Gaps relative to the verification methodology in Tabphone and the F4 record

Tabphone's methodology (source-documentation assessment, not reproduced) combines: repeated
lifecycle cycles (500 consecutive 4-CPU snapshot-restore park cycles), SMP lockstep/chaos tests
with full barriers, native-Mac-or-XNU-oracle differential comparisons, capability-fallback boots
(`!astc`, `!shader-f16`, storage-buffer caps) and structured JSON result/baseline receipts. Our
campaign already has parts of this (`qualification/semantics/` differential with
`.github/workflows/f4-semantics.yml`, `f4-flake-probe.yml`, `f4-repro.yml`, `make gate` exact-ID
baseline checks), but lacks:

1. **Committed page-size interposer SMP/fork stress.** F4-22's `lock_stress.c`, `probe_atfork.c`
   and `rawpid_probe.c` live only in the lane's scratch container, not in `qualification/repro/`.
   The owner flagged `runtime/compat/src/pagesize.c` (the F4-22 fork protocol, lock stress) and
   the signal/fork/posix_spawn paths in `darling-xnu` `libsystem_kernel` as the priority.
2. **Signal/fork/posix_spawn TOCTOU adversarial concurrency tests.** F4-19 (CLOEXEC sweep with
   `PSFA_CHDIR` stale union) and F4-21 (`sigexc_handler`/`handler_linux_to_bsd` handler-reset TOCTOU)
   were found by gate failures, not by standing adversarial tests.
3. **Repeated lifecycle soak.** No committed test does hundreds of consecutive
   restore/fork/spawn/teardown cycles and checks orphan/fd/lock leaks each cycle.
4. **Native-Mac-vs-Darling differential parity for concurrency probes.** `f4-semantics` covers
   signals/debugger/rlimit differentials; there is no standing parity run for new concurrency
   probes (`comparison by admissible traces/invariants`, not one schedule).
5. **Host capability matrix / feature fallback receipt.** `probes/host/probe.py` records runner
   capabilities once at F0; there is no explicit capability-matrix test proving which optional
   behaviours fall back (or fail closed) on a host with different page size / kernel features,
   and no fallback count in receipts for the compat layer.
6. **Structured correctness-stress receipts tied to the frozen baseline.** Stress results are
   free-form stdout today; promotion gates (`make ratchet`, `make gate PHASE=F4`) compare frozen
   baselines by exact IDs, but there is no structured stress receipt (candidate SHA, runtime
   digest, compat SHA-256, oracle epoch, corpus digest, seeds/cycles, invariant counters) that a
   promotion gate can attach. Note: **timing/benchmark receipts belong to F6/F7** after the F5-03
   correctness gate; no performance measurement or gate is proposed here. Tabphone's structured
   benchmark receipts (ABBA 3/3 `valid: true`, `results.json`) are recorded as an F6 methodology
   input only; F6 remains unapproved.

### B.2 How each fits the frozen-corpus rules

- **No frozen ID, fixture, manifest, oracle, evaluator or baseline is edited by these tickets.**
  Reproducers are new files under `qualification/repro/` (or `qualification/semantics/` for
  differential programs) and are evidence, not accepted corpus cases.
- **To become gated cases**, a reproducer must be proposed as a **new case ID in a future
  owner-approved corpus epoch** (coordinator owns `campaign/cases/`, `campaign/baseline/`,
  `tools/eval`; separate review, new oracle receipts, regenerated baseline). Until then they never
  affect denominators or accepted IDs.
- **Promotion gates compare frozen baselines by exact IDs** (`make ratchet`, `make gate
  PHASE=F4`, `make preflight`), never totals; no accepted ID may regress or disappear. New
  adversarial results are attached as reproducer/stress evidence until an epoch freezes them.
- **Concurrency results are compared by admissible invariants/traces**, not a single schedule
  (ROADMAP qualification contract): lock depth never > 1, table invariant intact, no torn
  snapshot, zero orphan/leaked fds, deterministic outcome classes; any hidden fallback, silent
  skip or swallowed error fails the reproducer.
- **Structured receipts** carry candidate SHA, runtime digest, compat SHA-256, oracle epoch,
  corpus digest, fixed seeds, cycle/iteration counts, per-invariant counters and exit status; they
  are correctness receipts, not timing/benchmark claims.

### B.3 Tickets (B) — 5 tickets, each provable by a command (all `blocked`; unblock requires the owner's licensing or epoch decision)

| ID | scope paths | coverage added | closing evidence / command | depends |
|---|---|---|---|---|
| **F4-30** | `qualification/repro/` (new `pagesize_lock_stress.c`, `pagesize_atfork_probe.c`, `pagesize_rawpid_probe.c`), `qualification/repro/README.md`, `.github/workflows/f4-repro.yml` (coordinator) | Commit and harden the F4-22 page-size table lock protocol stress: 4 writer threads doing tracked 16 KiB `mmap`/`mprotect`/`munmap` on a 1024-entry table, monitor thread verifying canary page semantics and table invariant, fork thread rotating plain `fork()`, `vfork()`, raw `__fork()` and `posix_spawn` with file actions; **500 consecutive fork/spawn cycles**; atfork/rawpid probes; instrumented lock-depth counters (`max_depth == 1`, `bad_post == 0`, `inv_bad == 0`, `child_hard_fail == 0`) | `gh workflow run f4-repro.yml --repo laputa-systems/action-macos-27-emulated --ref main -f repro=pagesize_lock_stress -f timeout=180` exits 0 on both runners with 500 cycles and all invariant counters clean; plus native-Mac control where portable; `make preflight` OK | owner approval (no donor code) |
| **F4-31** | `qualification/repro/`, `qualification/repro/README.md`, `.github/workflows/f4-repro.yml`, `runtime/process/darling-patch/` (proposals) | Adversarial concurrency for `darling-xnu` `libsystem_kernel` signal/fork/posix_spawn paths: (a) signal-handler install/dispatch/restore race analogous to F4-21 (SIGURG-style probe, 1,000+ iterations); (b) page-size table lock + fork under concurrent signal delivery; (c) multi-thread concurrent `posix_spawn` with `PSFA_CHDIR` stale-union and unlisted non-CLOEXEC fds (F4-19 class); (d) fork/exec signal disposition and blocked-mask inheritance races; each compared against native Mac oracle where deterministic | New reproducers registered; `gh workflow run f4-repro.yml -f repro=<names> -f timeout=180` exits 0 both runners (`failures=0`); differential where applicable via `gh workflow run f4-semantics.yml -f semantics=<name>`; `make preflight` OK | owner approval |
| **F4-32** | `qualification/repro/`, `qualification/repro/README.md`, `.github/workflows/f4-repro.yml` | Repeated lifecycle soak: **500 consecutive restore/fork/spawn cycles** (define the restore primitive for our runtime — fresh loader/guest start on a warm prefix plus fork/spawn/teardown, since we have no snapshot restore; documented in `qualification/repro/README.md` before implementation), after each cycle checking zero orphan processes, zero leaked internal descriptors (`fd_isolation` invariants), zero lock leaks in `pagesize.c`, and clean exit; emits structured JSON receipt (candidate SHA, runtime digest, compat SHA-256, oracle epoch, corpus digest, cycles=500, invariant counters) | `gh workflow run f4-repro.yml -f repro=lifecycle_soak -f timeout=300` exits 0 both runners; receipt uploaded and its fields validated; `make preflight` OK | owner approval |
| **F4-33** | `qualification/semantics/` (add concurrency differential probes), `.github/workflows/f4-semantics.yml`, `campaign/preflight/` | Native-Mac-vs-Darling differential parity for concurrency probes, comparing admissible traces/invariants (not one schedule), and the exact-ID frozen-baseline comparison path for the future epoch: record oracle outputs on the macOS 27.3.1 oracle host, run the same hashes under Darling on both runners, report per-invariant differences; new case IDs only via a future owner-approved epoch and regenerated baseline, gated with `make gate PHASE=F4` (no totals, no weakened oracle) | `gh workflow run f4-semantics.yml -f semantics=all` exits 0 both runners; new oracle receipts recorded on the oracle host; for the epoch step, `make preflight` and `make gate PHASE=F4 RESULTS=<results.json>` compare exact IDs against the frozen baseline | owner approval (+ new epoch for case IDs) |
| **F4-34** | `probes/host/` (extend capability receipt/report), `campaign/preflight/` | Host capability matrix and feature-fallback tests: record host page size (4K vs 16K), kernel version/features, seccomp/user namespaces, inotify/process limits, disk/RSS; define expected fallback/fail-closed behaviour for each capability (e.g. page-size scope `partial-tracked-mappings-v1` fallback counters, guest-tool staging availability, namespace mode) and verify no silent fallback; host receipts report fallback count explicitly | `gh workflow run f0-host-probe.yml -f runner=ubuntu-26.04-arm` (and `ubuntu-24.04-arm`) records extended capability receipt; `python3 probes/host/probe.py --runner-label <label> --out <file>` runs clean; `make preflight` OK and existing host cases pass (`make check SUITE=host`) | owner approval |

## C — x86-64 translation as an optional local qualification backend (P2, bounded note, no tickets)

x86Sim's `docs/ARCHITECTURE.md` shows how arm64 Darwin workloads can run on x86-64 Linux: its
Darling fork plus `arm64host`/`libarm64jit` translate guest arm64 code to x86-64 with dynarmic
(JIT and pre-translated AOT images, with placement tables, ObjC TLS shortcuts, dyld patches and
interpreter→JIT tiering); `docs/CI.md` states the host needs (x86-64 Linux with glibc ≥ 2.39,
Linux ≥ 6.11 for `PROCMAP_QUERY`, SSE4.1/POPCNT/CX16, ~2.5–3 GB per booted device, ~45 GB free
disk, ≥70 inotify instances per device) and that the workflow downloads **Apple's simulator
runtime from Apple (~8 GB download, ~30 GB unpacked)** plus pre-translated code caches. On the
x86-64 threadripper host this would add a second, translated execution path for our ARM64
Darwin test workloads: it changes instruction execution and memory/ABI edge behaviour (PAC/arm64e
folding, atomics/ulock, thread stacks, timing), so translated results could neither be recorded
as `pass_native` nor compared against the existing frozen ARM64 oracle receipts without a new
owner-approved epoch and a translation-specific oracle; it would also require Apple's proprietary
simulator runtime (outside the campaign's distribution gate and Apple's hardware terms) or a
separate redistributable guest payload. Given native ARM64 GitHub Actions runners remain the
priority and translation adds correctness and performance burden (plus a second Darling fork to
track), **recommendation: do not adopt x86-64 translation as a qualification backend now.**
Keep it reference-only (subject to the F4-25 licensing review for x86sim's documentation/source
review); revisit only if local heavy differential testing on the threadripper becomes a named
need, in which case it requires a separately owner-approved qualification profile with
redistributable guest binaries, a new oracle/epoch and explicit translation-limitations
receipts. No tickets are raised for C.

## What could not be located or verified

- `dekavit/CarrySeeds` (named in the brief as a candidate) is a Unity game project, not the
  Carryseed runtime; the real Carryseed is `everettjf/carryseed` (linked from Tabphone's README)
  and was pinned instead. The mismatch is recorded above.
- Tabphone has **no top-level LICENSE file** (GitHub API license null) and no release tags in the
  API response at review; per-directory SPDX/README notices are the only license evidence.
- No donor source was built, executed or benchmarked; upstream test/benchmark counts (Tabphone
  467/467, 28/28, 500 cycles; Carryseed 68 XNU checks; iDroid 82 ABI tests) are project claims
  read from source/docs, not independently reproduced.
- x86sim's individual fork repositories and commit pins were not resolved beyond `x86sim/x86sim`
  `1820bd73`; `docs/REPOS.md` gives upstream bases but no SHAs for the forks. F4-29 pins them
  before any diff review.
- unkernel's source was not audited beyond its LICENSE/LICENSE-MIT/README/description (context
  only).
- No Apple firmware, simulator runtime, Xcode, SDK or donor binary was downloaded or inspected.
- The both-runner gate on main `533f2a6` (run 52821820751) was still in progress; the failing-ID
  roster above is from run 52802285367 at main `22a79da`. F4-21/F4-22 fixes on main `14fb8c4`
  are not yet re-gated here.
