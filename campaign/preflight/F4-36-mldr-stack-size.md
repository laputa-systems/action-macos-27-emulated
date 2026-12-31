# F4-36 — mldr main-thread stack sizing from LC_MAIN (lane F4-36, opened 2026-12-31)

Scope: fix Darling's `mldr` so a main executable with an explicit `LC_MAIN` stack size keeps
that stack when the inherited `RLIMIT_STACK` soft limit is small, matching XNU. This addresses
`xsh.suite.scripts.top.v1::tests/xsh/small-eval-stack.xsh::test_a_script_is_prepared_under_a_small_main_stack_limit`
(F4-15 §4.4). The same root cause was suspected for
`xsh.suite.scripts.stdlib.v1::tests/xsh/stdlib/unix_process.xsh::test_unix_exec_inherits_unsearchable_working_directory`;
that ID is **not** fixed by this change and is a separate compat-dylib recursion defect
(§5.3).

Frozen manifests, fixtures, oracles, the evaluator and `tools/eval` are unchanged.

## 1. Root cause

`mldr` maps the main thread stack in `setup_space()`, called from `loader.c` `load64()` /
`load32()` as soon as the Mach-O header is read, before the load commands are parsed:

- `src/startup/mldr/loader.c` calls `setup_space(lr, ...)` at the top of `load()` (after the
  header `pread` and the cputype checks);
- the `LC_MAIN` handler in the load-command loop only records the requested size
  (`if (ee->stacksize > lr->stack_size) lr->stack_size = ee->stacksize;`), after the stack
  mapping has been created.

`setup_space()` in `src/startup/mldr/mldr.c` sized the mapping from the inherited
`RLIMIT_STACK` soft limit (or `PAGE_SIZE * 16` for the native 64-bit path, grown on demand by
`MAP_GROWSDOWN`; `emu_arm64` maps the soft limit or 8 MiB; the emulated 32-bit path maps the
soft limit, at most 8 MiB, with a guard page). With `ulimit -S -s 256` the Linux
`MAP_GROWSDOWN` stack cannot grow past the 256 KiB soft limit, so a 512 KiB frame in
`stack_probe.c` — and xsh's preparation stack use in the frozen `small-eval-stack` test — faults
with SIGSEGV (exit 139). The `-Wl,-stack_size,0x1000000` copy also faulted because the 16 MiB
`LC_MAIN.stacksize` was recorded only after the mapping existed.

Baseline reproduction in container `f436` (Ubuntu 26.04 arm64, kernel 7.3.7, runtime
`runtime-dev-af248d07` at `/opt/base`, loader `--mode nonroot`, compat dylib `e38c15a2`):

| probe (512 KiB frame, 128 offsets) | soft limit | baseline `af248d07` |
|---|---|---|
| `default_stack` (`stacksize 0`) | inherited 8 MiB | `touched=128` rc 0 |
| `default_stack` | 16 MiB | `touched=128` rc 0 |
| `explicit_stack` (`-Wl,-stack_size,0x1000000`) | 16 MiB | `touched=128` rc 0 |
| `default_stack` | 256 KiB | rc 139 |
| `explicit_stack` | 256 KiB | rc 139 |
| release xsh df05e890 nested 40-paren script | 256 KiB | rc 139 |
| focused `xsht` `small-eval-stack...small_main_stack_limit` | inherited | `FAILED` (out.status.ok) |

`stack_maps` probe on the baseline: `explicit_stack` mapped `ffffec000-fffffc000` (64 KiB, the
native `PAGE_SIZE * 16` default) — the 16 MiB `LC_MAIN` request was ignored.

## 2. XNU semantics

Public XNU [mach_loader.c](https://github.com/apple-oss-distributions/xnu/blob/f6217f891ac0bb64f3d375211650a4c1ff8ca1ea/bsd/kern/mach_loader.c#L2786-L2806)
`load_main()`:

- a nonzero `LC_MAIN.stacksize` sets `user_stack_size = epc->stacksize`,
  `user_stack_alloc_size = epc->stacksize + PAGE_SIZE` (one guard page) and
  `custom_stack = TRUE`;
- with no explicit size `user_stack_size` stays 0 and `user_stack_alloc_size = MAXSSIZ`.

[kern_exec.c](https://github.com/apple-oss-distributions/xnu/blob/f6217f891ac0bb64f3d375211650a4c1ff8ca1ea/bsd/kern/kern_exec.c#L7170-L7215)
`create_unix_stack()`:

- rounds `user_stack_alloc_size` to the page size, allocates it below the stack top, and for a
  custom stack protects one `PAGE_SIZE` guard at the low end (`prot_size = PAGE_SIZE`);
- for a default stack (`user_stack_size == 0`) sets the usable size from
  `proc_limitgetcur(p, RLIMIT_STACK)` and protects the part above that limit `PROT_NONE`.

So an explicit `LC_MAIN` stack size is the usable main-stack size, overrides the inherited soft
limit and gets a guard page below it; without an explicit size the inherited soft limit is the
default. The Darling-XNU fork (`laputa-systems/darling-xnu` `c03b1cb1`) keeps the same
`create_unix_stack` logic (`user_stack_size == 0` → `RLIMIT_STACK`; else `prot_size = PAGE_SIZE`).

## 3. Change

`laputa-systems/darling` branch `fix/f4-36-mldr-stack-size` off master
`af248d074a2530bc9780edc629a79494b89b616f`:

- commit `c02c15360cc61908db8b8146690294d6aa12135b`
  `fix(mldr): use LC_MAIN stack size for the main stack`
- `src/startup/mldr/loader.c`:
  - added `mldr_lc_main_stack_size()` (reads the load commands with `pread` from the Mach-O
    slice, bounded to `sizeofcmds`; handles the 32-bit big-endian command byte order) and calls
    it in both `load64()` and `load32()` before `setup_space()`, recording the largest nonzero
    `LC_MAIN.stacksize` in `lr->stack_size`;
  - the existing `LC_MAIN` case in the load-command loop stays (it sets the same maximum after
    the stack exists and is now idempotent).
- `src/startup/mldr/mldr.c` `setup_space()`:
  - when `lr->stack_size != 0`, rounds the requested size up to the host page size, uses it as
    the usable stack size (`lr->stack_map_size`), maps one extra `PROT_NONE` guard page below
    it, and includes the guard page in the `ensure_top_range_free()` probe. The mapping is
    independent of the inherited soft limit; an overflowing request is rejected;
  - the emulated arm64 path registers the guard (`PROT_NONE`) and the stack (read/write) in the
    guest VM map; the emulated 32-bit path receives the total allocation size so
    `emu_space32_setup()` leaves at least the explicit usable size after its guard page;
  - the default path (no explicit `LC_MAIN` size) is unchanged: the inherited soft limit (or
    `PAGE_SIZE * 16` native / 8 MiB emulated-arm64 default) still sizes the mapping, and
    `emu_space32` keeps its guard page.
- `setup_stack64()` / `setup_stack32()` (`stack.c`) keep using `lr->stack_top` and
  `lr->stack_map_size`; the guard page is outside the writable stack range.
- Spawn path checked: fork `laputa-systems/darling-xnu` `c03b1cb1` `posix_spawn.c` forks and
  calls `sys_execve_with_spawn_options()` → `execve()` → `mldr`; `POSIX_SPAWN_SETEXEC` and a
  regular spawn share the same `mldr` load path and inherit `RLIMIT_STACK`; there is no separate
  spawn stack-sizing code to change.

## 4. Build and artifact

Incremental fork runtime build `.github/workflows/fork-runtime-build.yml` run
**53029180679** (ubuntu-26.04-arm), inputs: `fork_sha`
`c02c15360cc61908db8b8146690294d6aa12135b`, `baseline_sha`
`af248d074a2530bc9780edc629a79494b89b616f`, `baseline_run_id` `52849102149`, `build_targets`
`src/startup/mldr/all`. Artifact
`darling-runtime-arm64-c02c15360cc61908db8b8146690294d6aa12135b` (30-day retention):

- `incremental.json`: `changed_files` = `libexec/darling/usr/libexec/darling/mldr`,
  `libexec/darling/bin/mldr` only;
- `darling-macho.tar.xz` 171,407,264 B sha256
  `c899e2b8f3f054b14089ec70004301b800716da2e52bc1ee03a28869171f6016`; `darling-host-arm64.tar.xz`
  5,344,916 B sha256 `b0fc057cbb850e4d4895bd24560517f58b638f331c45dcf3b253143b24adbee9`;
  `sha256sum -c artifacts.sha256` OK;
- installed `mldr` sha256 `f58d1cee377ad6469c88bf8c787a32ebfea442283bc661795e2183a76f95bbf6`
  (baseline `af248d07` `mldr` `64e316d45d513c154bfb4c1b57a7917f38c7215b502173076c252c6454ced68e`),
  same in `libexec/darling/bin/mldr` and `libexec/darling/usr/libexec/darling/mldr` and in
  the fresh prefixes created with the fixed runtime.

These are incremental-candidate artifacts for iteration; promotion still needs a full clean
build on the merged fork head.

## 5. Verification (container `f436`, Ubuntu 26.04 arm64)

Fixed runtime extracted at `/opt/fix`; fresh prefixes under `/home/ubuntu/fixcase/.home/.darling`
and `/home/ubuntu/cratecase` both copied the fixed `mldr` (`f58d1cee…`). Loader
`runtime/loader/loader.py --mode nonroot`, compat dylib `e38c15a2`, one guest process at a time.

### 5.1 Stack probes and nested script

| check | baseline `af248d07` | fixed `c02c1536` |
|---|---|---|
| `default_stack` (soft 8 MiB) | `touched=128` rc 0 | `touched=128` rc 0 |
| `limit_stack 16777216 default_stack` | `touched=128` rc 0 | `touched=128` rc 0 |
| `limit_stack 16777216 explicit_stack` | `touched=128` rc 0 | `touched=128` rc 0 |
| `limit_stack 262144 default_stack` | rc 139 | **rc 139** (default = inherited limit respected) |
| `limit_stack 262144 explicit_stack` | rc 139 | **`touched=128` rc 0** (all 128 offsets, 512 KiB frame) |
| `/bin/sh` `ulimit -S -s 256` + `default_stack` | — | rc 139 |
| `/bin/sh` `ulimit -S -s 256` + `explicit_stack` | — | `touched=128` rc 0 |
| release xsh df05e890 `nested.xsh` under 256 KiB (`limit_stack` and `/bin/sh` `ulimit`) | rc 139 | **`42` rc 0** (both) |
| `stack_maps_explicit` (`/proc/self/maps`) | `ffffec000-fffffc000` 64 KiB rw-p | `ffeffc000-fffffc000` 16 MiB rw-p with `ffeffb000-ffeffc000` `---p` guard page below it |
| `stack_maps_default` | 64 KiB rw-p | 64 KiB rw-p (unchanged) |
| loader `/bin/sh -c 'echo fixed-sh-ok'` | rc 0 | rc 0, `fixed-sh-ok` |

### 5.2 Re-run reproducers and focused XSH tests (fixed runtime)

- `fd_isolation` (qualification/repro): **90 PASS / 0 FAIL**, `failures=0`, loader rc 0.
- `spawn_cloexec_chdir`: control and stale `-1` rounds PASS (`child cwd=/ fd8=open,fd9=closed,cloexec9=-1`),
  `failures=0`, rc 0.
- `xsht test --exact-id tests/xsh/small-eval-stack.xsh::test_a_script_is_prepared_under_a_small_main_stack_limit --jobs 1`:
  **`ok 109ms`, 1 passed / 0 failed** (baseline `FAILED`, `assertion failed: out.status.ok`).
- `crate_xsh` (`xsh.suite.crate.xsh.v1` libtest binary, `--test-threads 4`): **3776 passed /
  2 failed / 17 ignored** in 20.81 s — the two known non-stack IDs remain
  (`modules::fs::tests::an_atomic_write_reaches_a_name_whose_cut_would_split_a_character` —
  host fs 255-byte limit; `runtime::process::tests::child_close_preserves_redirection_order_and_parent_stdio`
  — `/usr/bin/python3` absent), no regression and no stack-related failure.
- `xsht test --exact-id tests/xsh/stdlib/unix_process.xsh::test_unix_exec_inherits_unsearchable_working_directory`:
  **still FAILED** (`thread 'main' has overflowed its stack`). Not mldr stack sizing — see §5.3.

The focused `xsht` and crate runs used the verification-profile binaries built from the frozen
source (`campaign/cases/fixtures/buildxsh/xsh-src.tar.gz`, pin `df05e890`) on the host with the
pinned nightly-2026-11-09 toolchain (xsh sha256 `4c8971a9…`, xsht `c8896889…`, crate libtest
`7315f42c…`), staged into the container's `/tmp/f4-01/xsh-src` as on CI.

### 5.3 `unix_exec_inherits_unsearchable_working_directory` — compat `getcwd` recursion, not mldr

The failure reproduces on the fixed runtime (rc 134, stack overflow) and does not depend on
the stack-size fix:

- `xsh --startup` from a chmod-000 cwd, started through a `chdir`+`chmod 000`+`execv` wrapper:
  rc 134 with the shipped compat dylib, **rc 0 with the same runtime and a stub compat dylib**;
  also rc 134 with `limit_stack 16777216` (the explicit 16 MiB stack is in effect, so the
  recursion overflows even 16 MiB).
- Minimal probes in the chmod-000 cwd: `getcwd()` alone SIGSEGVs with the shipped compat and
  returns the path with the stub compat; `stat(".")`/`lstat(".")` SIGSEGV with the shipped
  compat and succeed with the stub; `stat("/")` and `getxattr("/")` succeed with the shipped
  compat.
- gdb frame walk at the SIGSEGV: repeating cycle
  `compat lstat/stat` (`0x300007810`/`0x3000075e0`) → `compat_vol_note` (`0x30000c130`) →
  libsystem_c `___private_getcwd` (`0x15d9940211fc`/`0x15d994021104`) → `lstat` of a relative
  path → compat `lstat` …; libsystem_c's `getcwd` fallback calls `lstat` on relative
  components, and the compat wrappers' `compat_vol_record()` (`runtime/compat/src/vol.c`) calls
  libc `getcwd()` for relative paths, re-entering the fallback until the stack ends.
- With the shipped compat, `xsh --startup` in an accessible cwd is rc 0, so xsh itself starts.

This is an open compat-dylib defect (`runtime/compat/src/vol.c` / `fsmeta.c`): the fix is a
per-thread recursion guard around `compat_vol_record`'s `getcwd` (or reading
`/proc/self/cwd` with a raw syscall), tracked in F4-20's triage table; it is outside F4-36's
mldr stack change.

## 6. Re-gate inputs

- Fork branch: `laputa-systems/darling` `fix/f4-36-mldr-stack-size` =
  `c02c15360cc61908db8b8146690294d6aa12135b` (off `af248d07`; only `src/startup/mldr/loader.c`
  and `src/startup/mldr/mldr.c`).
- Incremental artifact: build run **53029180679**, artifact
  `darling-runtime-arm64-c02c15360cc61908db8b8146690294d6aa12135b` (baseline `af248d07` /
  `52849102149`, target `src/startup/mldr/all`). A promotion still needs a clean full build on
  the merged fork head.
- Suggested both-runner dispatch:
  `gh workflow run f4-qualify.yml -R laputa-systems/action-macos-27-emulated --ref main -f
  fork_runtime_run_id=53029180679 -f
  fork_runtime_sha=c02c15360cc61908db8b8146690294d6aa12135b` (both runners). Expected fixed
  ID: `xsh.suite.scripts.top.v1::tests/xsh/small-eval-stack.xsh::test_a_script_is_prepared_under_a_small_main_stack_limit`
  (probe-verified; the nested script prints 42 under 256 KiB). `unix_exec_inherits_unsearchable_working_directory`
  remains failed until the compat recursion (§5.3) is fixed in a compat lane; all other
  existing triage rows are unchanged.
- Deterministic reproducers: `fd_isolation` 90 PASS / 0 FAIL and `spawn_cloexec_chdir`
  `failures=0` pass on the fixed artifact (§5.2); no corpus, fixture, manifest, oracle or
  evaluator change.
