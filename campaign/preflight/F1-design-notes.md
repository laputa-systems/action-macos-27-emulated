# F1 design notes (planning only — F1 is not approved and no F1 work has started)

These notes collect F1 design constraints and contract details from F0 evidence so the owner checkpoint
and F1 workers do not have to rediscover them. This is not a rival plan: `ROADMAP.md` stays canonical,
`campaign/queue.tsv` stays the queue, and F1 starts only after the owner approves F1 and its closing
set (see `F0-closing-set.md`, question 7). Nothing here authorizes F1 work.

## What F1 must prove (gate)

F1-01 runtime manifest/provenance/host capability tests; F1-02 Mach-O loader/dylib/TLS/exit and
invalid-binary probes; F1-03 sandbox/workspace/env/cleanup/cancellation; F1-04 composite action +
launcher contract and repeated invocation on hosted ARM. Closing set: the 14 `host.*` cases plus the
20 F1-gated runtime cases listed in `F0-closing-set.md` (12 `cli.macho.*`, 5 `cli.signal.*`,
3 `packaging.macho_validate_*`), checked on `ubuntu-26.04-arm` and `ubuntu-24.04-arm`, with receipts,
negative controls and a full `make ratchet` sweep. All other runtime cases (F2 18, F3 1, F5 3) stay
failing visibly until their gates.

## Launcher and action contract implied by the frozen host cases

`tools/eval/host_cases.py` and `campaign/cases/host.tsv` pin the exact surface a candidate launcher
must implement; the evaluator invokes `<LAUNCHER> run [--env K=V]... [--timeout <sec>] -- ./<fixture>
argv...` (see `candidate_command` in `tools/eval/run.py:662`, `fixture_command` in
`host_cases.py:120`):

- `--help` exits 0 and lists `run`, `doctor`, `capabilities`, `receipt`
  (`host.cli.help_surface.v1`).
- `capabilities` exits 0 and mentions `arm64` and a page size (`host.cli.capabilities_report.v1`).
- `doctor` exits 0 with non-empty stdout (`host.cli.doctor_ok.v1`).
- `receipt` prints one JSON object with `action_sha`, `backend_sha`, `runtime_digest`, `target`,
  `fallback_count` and `fallback_count == 0` (`host.receipt.fields.v1`); ROADMAP also requires host,
  kernel, CPU and page-size facts, SDK/sysroot identity, toolchain digests, artifact hashes and
  timings when available.
- `run` passes the guest exit code through unchanged (`host.run.exit_status.v1`) and maps a child
  killed by signal N to exit 128+N (`host.run.signal_status.v1`: SIGTERM → 143, not a shell-style
  negative status).
- Malformed inputs (`malformed/truncated.macho`), Linux ELF (`malformed/elf_stub.bin`) and missing
  paths must exit non-zero without being signaled, and must never be executed as a substitute
  (`host.run.malformed_truncated.v1`, `host.run.linux_elf_rejected.v1`,
  `host.run.missing_fixture.v1`). The fixture files must not be modified by a run (the evaluator
  re-hashes the main fixture and all aux files such as `bin/libprobe.dylib` after every run).
- `--timeout 1` on `bin/hang_probe` must terminate the guest, exit non-zero within the bound, and
  leave no lingering process (`host.run.timeout_cleanup.v1`).
- Environment is allowlisted: only `--env K=V` entries and a minimal base (`PATH`, `HOME`, `TMPDIR`,
  `LANG`) reach the guest. The evaluator injects sentinel `GITHUB_TOKEN`, `ACTIONS_RUNTIME_TOKEN`
  and `SSH_AUTH_SOCK`; `bin/argv_env` must report all three absent
  (`host.env.no_secret_passthrough.v1`).
- Workspace: `getcwd` is a non-empty absolute path; relative paths and `chdir` within it behave
  normally (`host.workspace.cwd_files.v1`, `cli.macho.cwd.v1`).
- Isolation: a host sentinel file outside the workspace must not be readable by the guest
  (`host.sandbox.no_host_path.v1` runs `pkg_probe macho <host sentinel>` and requires non-zero exit
  with the sentinel content absent).
- Repeated invocations in the same workspace preserve independent exit status and outputs
  (`host.cleanup.repeated_invocation.v1`).
- Dylib cases: `cli.macho.dylib_dlopen.v1` (`dlopen`/`dlsym`/`dlclose` on `bin/libprobe.dylib`) and
  `cli.macho.dylib_rpath.v1` (`@executable_path` rpath to `bin/libprobe.dylib`).
- `bin/self_hash` reads its own executable and must match the fixture SHA-256 (guest sees the real
  binary bytes; no substituted Linux binary).
- Signals: SIGTERM/SIGINT termination and handler/child-kill/SIGPIPE cases (`cli.signal.*`), with
  stdout/stderr compared byte-for-byte against the oracle receipts.

## Host facts that constrain the design (F0-03/F0-05)

- `ubuntu-26.04-arm` (run 51984669813) and `ubuntu-24.04-arm` (51985285898): 4 vCPU Neoverse-N2,
  ~16.7 GB RAM, 4K host page, no `/dev/kvm`, glibc 2.43/2.39, kernel 7.0.0-azure (Hyper-V), ~104 GiB
  free disk, network reaches GitHub/Apple CDN/PyPI; `sudo -n` works and `sudo mount -t tmpfs` works;
  AppArmor (`kernel.apparmor_restrict_unprivileged_userns=1`) blocks writing `uid_map`, so
  unprivileged `unshare --user --map-root-user` and unprivileged mount/PID/net namespaces fail.
- No host toolchains are deleted (the owngoal action's `free-disk-space` deletion is contrary to the
  contract); do not delete unrelated preinstalled toolchains.
- The oracle epoch is `darwin27.3-26C62` on a 16K-page Mac; the Linux runners are 4K. Page-size
  behavior is compared, never normalized away.
- Default execution must be unprivileged; any sudo exception must be explicit, narrow, reviewed and
  tested. F1-03/F1-04 must choose among `DARLING_NONROOT=1` (copy prefix, no namespaces/mounts),
  `DARLING_ROOTLESS=1` (needs user namespaces; currently blocked by AppArmor), or a narrow explicit
  sudo exception if neither passes the corpus. The F0-05 trial's setuid-root install was a trial,
  not an accepted F1 design.

## Runtime provenance and distribution constraints

- Public default runtime must be redistributable: Darling/open runtime under GPL-3.0 (owner question
  2 and 5 in `F0-closing-set.md`), no Apple proprietary firmware/SDK/Xcode, no owngoal code or assets,
  no iDroid + Apple-firmware path unless the owner authorizes it.
- F1-01 must pin the runtime source at the owner-re-pinned `darlinghq/darling@bc9200ec…` (see
  `campaign/references.tsv` and `campaign/provenance/repin-delta.md`); the F0-05 nightly
  `20261225-4f16480bc4` was an explicitly non-pinned trial artifact (checksums recorded in
  `donors/README.md`). No mutable main/tag/latest dependency in the
  action path; cache immutable, content-addressed, scoped by runtime digest/arch/profile and trust
  domain; never cache secrets or accept PR-written runtime caches for trusted jobs.
- GPL obligations: ship LICENSE and THIRD-PARTY-NOTICES, corresponding-source offer for Darling and
  its submodules, keep third-party notices; legal review of APSL/GPL compatibility is an open owner
  item and must not be claimed closed.
- Manifest/receipt must expose fallback count (zero for native execution); native execution means
  guest Mach-O instructions executed by the compatibility implementation, not Linux cross-build or
  host substitutes (those are recorded separately and never counted as native runtime passes).

## Known gaps F1 must keep visible

- Identity divergence: Darling nightly reports `kern.osproductversion=26.4`, `kern.osversion=25E246`,
  `release=25.4.0`, `hw.pagesize=4096`, Swift major 26, against oracle 27.3/26C62/27.3.0/16384/27.
  `cli.identity.uname_sysctl.v1` (F2) and `swift.hello.v1` (F5) must fail until runtime matches the
  oracle or the owner records a new epoch policy.
- Darling's PAC handling for arm64e relaxes/disables PAC keys (F0-02 evidence); `cli.macho.arm64e_pac.v1`
  (F2) is expected to expose this — do not count relaxed PAC as hardening and do not normalize it.
- F0-05 loopback network works; guest external egress is not exercised and must be opt-in.
- Harness 4K page vs oracle 16K page: alignment/TLS/mmap edge behavior may differ and must be
  compared through cases, not patched away.

## Suggested F1 lane split (for the coordinator after approval)

- F1-01 `runtime/manifest/`: immutable manifest + receipt schema, verified acquisition, cache/digest
  rules, `doctor`/`capabilities`/`receipt` fields feeding `host.cli.*` and `host.receipt.fields.v1`.
- F1-02 `runtime/loader/`: launcher execution of original Mach-O fixtures (`cli.macho.*`,
  `host.run.*` for loader/exit/signal/malformed errors); no F2 ABI/syscall work claimed here.
- F1-03 `runtime/sandbox/`: workspace, env allowlist, host-path isolation, timeout cleanup, repeated
  invocation (`host.env.*`, `host.workspace.*`, `host.sandbox.*`, `host.cleanup.*`,
  `host.run.timeout_cleanup.v1`).
- F1-04 `action.yml, launcher/`: composite setup action plus explicit `macos27` wrapper, contract and
  repeated invocation on hosted ARM (`host.cli.*`, `action.yml` outputs for absolute launcher path
  and immutable runtime/toolchain IDs; `ubuntu-26.04-arm` first, `ubuntu-24.04-arm` compatibility).
- Workers never edit the evaluator, baseline, `campaign/cases/**`, `campaign/inventory/**`,
  `campaign/provenance/**`, `campaign/queue.tsv`, `campaign/references.tsv` or another lane's paths.
  Coordinator integrates by running `make check LAUNCHER=... SUITE=all` and `make ratchet
  LAUNCHER=... CANDIDATE_SHA=<40-hex> SUITE=all UPDATE=1` on the exact candidate commit; any pass
  regression or digest mismatch rejects the candidate and leaves main/baseline intact. A worker who
  cannot run a gate says so.
