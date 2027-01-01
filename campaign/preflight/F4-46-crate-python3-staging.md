# F4-46 — guest `/usr/bin/python3` for `crate.xsh` (lane F4-46)

Role: close the stable `xsh.suite.crate.xsh.v1` failure
`xsh::runtime::process::tests::child_close_preserves_redirection_order_and_parent_stdio`
in the default-action matrices 53056824460, 53072126202 and re-gate 53084759735
(`crate.xsh` 3776 passed / 2 failed / 17 skipped on both runners; the other failure is
`modules::fs::tests::an_atomic_write_reaches_a_name_whose_cut_would_split_a_character`,
lane F4-47). Base: accepted main `cfffa52`, default runtime `runtime-dev-aa590ee8`.

## 1. Root cause

The frozen `df05e890` test (`src/runtime/process.rs` lines 6990–7014) spawns the absolute path
`/usr/bin/python3` with `-c` (`os.fstat(0)`, expecting `EBADF` when stdin is `ChildClose` and
success when `/dev/null` is opened) and checks the parent's stdin flags are unchanged. The guest
image ships no `/usr/bin/python3` (F4-20 triage row), so `Command::spawn` fails with
`run child: Os { code: 2, kind: NotFound, message: "No such file or directory" }` at line 6997.

F4-15 already stages a pinned Darwin arm64 CPython 3.15.1 tree
(`GUEST_TOOLS_PYTHON_URL`/`GUEST_TOOLS_PYTHON_SHA`, sha256 `1afacadb…`) under
`<tools>/python/bin/python3.15`, but only `--stage-guest-tools` fetched it, `candidate_run.sh`
ran that only for `integration` and `scripts.top`, and those cases reach python only through a
PATH wrapper (`<tools>/bin/python3`). `crate.xsh` is not in `GUEST_TOOLS_CASES` and its test uses
the absolute path, which PATH staging cannot satisfy.

## 2. Changes

- `qualification/xsh/scripts/run_suite.py`
  - New `stage_guest_python(tools)`: fetches/verifies the pinned CPython tree under
    `<tools>/python` and checks `bin/python3.15` is executable. `stage_guest_tools` now calls it
    instead of its inline fetch, so the integration/scripts.top staging is byte-for-byte the same
    asset and wrappers.
  - New `GUEST_PYTHON_CASES = ("xsh.suite.crate.xsh.v1",)`: `suite_environment` stages the python
    tree for that case and returns the unchanged environment (no PATH change; the guest shim
    installs the absolute `/usr/bin/python3`).
  - New `--stage-guest-python` flag (`candidate_run.sh` pre-stages the tree before the build and
    guest run).
- `qualification/xsh/scripts/candidate_run.sh`
  - `xsh.suite.crate.xsh.v1` runs `run_suite.py --stage-guest-python` alongside the existing
    `--stage-guest-tools` arm for `integration`/`scripts.top`; those two cases are untouched.
- `qualification/xsh/scripts/guest_shim.c`
  - When `/Volumes/SystemRoot/tmp/f4-01/tools/python/bin/python3.15` is executable, the shim
    installs `/usr/bin/python3` (`#!/bin/sh` + `exec /Volumes/SystemRoot/tmp/f4-01/tools/python/bin/python3.15 "$@"`,
    mode 0755) through the existing `write_file` temp+rename helper, so the installed image is
    not mutated. The other guest `/usr/bin` tools (`bg`, pinned `git`) are unchanged.
- No change to the runtime, compat dylib, frozen corpus, cases, manifests, oracles, fixtures,
  evaluator or workflow files.

The guest loader injects `DYLD_INSERT_LIBRARIES`/`DYLD_FORCE_FLAT_NAMESPACE` into the guest
environment with an absolute `/Volumes/SystemRoot...` compat path, so the `/bin/sh` wrapper and
the spawned python child inherit compat; the pinned tree is the same one `integration` and
`scripts.top` already execute through their PATH wrappers.

## 3. Verification

Local staging check (pinned tree fetched and digest-checked by `_fetch_guest_tree`):

```
mkdir -p .work/tmp/f446-toolsroot/xsh-src
python3 qualification/xsh/scripts/run_suite.py --stage-guest-python --source .work/tmp/f446-toolsroot/xsh-src
.work/tmp/f446-toolsroot/tools/python/bin/python3.15 --version   # Python 3.15.1
```

Hosted diagnostic (`f4-xsh-debug.yml` run
[53090374560](https://github.com/laputa-systems/action-macos-27-emulated/actions/runs/53090374560),
branch `lane/f4-46-crate-python3` at `7cd242c`, `ubuntu-26.04-arm`, pinned `runtime-dev-aa590ee8`,
`cases=xsh.suite.crate.xsh.v1`, no `extra_args`; the workflow runs `candidate_run.sh` for the case,
which exercised the `--stage-guest-python` arm and the shim `/usr/bin/python3` install):

- Log: `staged guest python in /tmp/f4-01/tools/python/bin`; job `Run selected XSH cases` success.
- Result JSON (`xsh.suite.crate.xsh.v1.json`): `counts` = **3777 passed / 1 failed / 17 skipped**
  (`missing 0`, `extra 0`, `timed_out 0`), `run xsh rc 101` (single failure), 73.0 s.
- `per_test["xsh::runtime::process::tests::child_close_preserves_redirection_order_and_parent_stdio"]`
  = **`passed`**.
- Only remaining `failed_ids`:
  `xsh::modules::fs::tests::an_atomic_write_reaches_a_name_whose_cut_would_split_a_character`
  (F4-47 APFS filename semantics; untouched here). Compared with the matrix baseline 3776 / 2 / 17,
  the exact ID is the only moved ID and all other 3794 manifest IDs match their previous state.

Frozen corpus/oracles untouched; no test-specific hacks.

## 4. Re-gate inputs

- Branch `lane/f4-46-crate-python3`; files `qualification/xsh/scripts/run_suite.py`,
  `qualification/xsh/scripts/candidate_run.sh`, `qualification/xsh/scripts/guest_shim.c`.
- After merge to `main`: both-runner `f4-qualify.yml` default dispatch; expected
  `xsh.suite.crate.xsh.v1` 3776/2/17 → 3777/1/17 (sole residual is F4-47's ID until that lane
  lands), `integration`/`scripts.top` unchanged.
- No blockers; next step is coordinator integration and the both-runner re-gate.
