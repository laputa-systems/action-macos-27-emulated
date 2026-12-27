# F2 independent review

Reviewer: fresh-context reviewer thread `0e372341-2a24-4b6e-acf0-14af0965e80f` (role reviewer,
worktree `.work/wt/reviewer-f2`, branch `review/f2`) at candidate `7a4bb93c3d454bbe47fb21e03154ec477475feba`
(2026-12-26T23:37Z). The reviewer ran `make preflight`, read the F2 corpus/evaluator/workflow/compat
changes and the hosted run artifacts, and did not modify files.

**Verdict: PASS WITH CONDITIONS** — the F2 closing set passes host-side qualification and the
workflow gate fails closed, but F2 was not closed until the conditions below were met.

## Findings as reported

1. **major — identity/page-size policy record contradicted the implemented state.** The record said
   page size stays the real 4K host page and `cli.pagesize.*` fail until 16 KiB semantics exist,
   and excluded `cli.identity.uname_sysctl.v1` on a page-size divergence basis; in fact
   `identity.c` aliases `hw.pagesize`/`getpagesize`/`sysconf` to 16384 and `pagesize.c` implements
   16 KiB mmap/mprotect/munmap/tail semantics, so the combined case would now pass. Required:
   correct the record to the implemented (partial) state and record the owner's revisit of the
   identity disposition.
2. **major — ten added corpus cases lacked a recorded approval basis.** Owner answer 2 approved only
   `cli.xsh.prebuilt_smoke.v1`; the 4 XSH workloads + 5 pagesize + `alias_policy` rested on
   principal review steering, not recorded as an approval basis in `approved.tsv`/epoch record.
3. **major — `pagesize.c` SIGBUS translation ignores guest signal handlers** (`signal(SIGBUS,
   SIG_DFL); raise(SIGBUS)` overrides guest handlers; `si_code` not translated).
4. **major — compat dylib digest never enforced**: `binary.sha256` only checked by eye; loader
   checked existence + Mach-O magic; evaluator dropped `compat_sha256`; preflight had no check.
5. **minor — dylib embeds coordinator scratch path** in `LC_ID_DYLIB` (linked to `$out.tmp` with no
   `-install_name`).
6. **minor — fork-epoch lock can deadlock** on a failed/odd fork path; `TRACK_MAX` full → mmap ENOMEM.
7. **minor — termios inconsistency and unwired sanity probe**: `tcgetattr` used `ptsname` while
   `isatty` used `ptsname_r`; `runtime/process/tcgetattr_sanity.c` cited but not wired/recorded.
8. **minor — stale/missing docs and ledgers**: missing `F2-independent-review.md`;
   `campaign/cases/README.md` F0 counts; `owner-decisions.md` pointed to a missing epoch record;
   `compat/README.md` omitted `src/xsh.c` (fixed in `e3627df`) and `pagesize.c` comment inaccurate;
   `F2-closing-set.md` pre-approval gate conditions not marked superseded; duplicate F2 rows in
   `campaign/ledger/unlocks.tsv`; `Makefile PRESERVE_ACCEPTED` undocumented; retained identity
   oracle receipt sha256 not recorded in the exclusion row.
9. **minor — negative controls**: `gate_rejects_failing_closing_set` did not assert `missing`
   contains F2 cases; `enosys_as_success_rejected` was only an appended stdout line; loader now
   hard-requires the Darling guest env utility (doctor should cover it).
10. **note — accepted compat limitations to track**: `/dev/fd` exposes `mldr` host descriptors;
    flat-file passwd only; `getaddrinfo` delegates non-hosts/non-localhost names to Darling (which
    hangs in this image); unsynchronized `open/openat` dlsym cache; partial 16K virtualization plus
    global 16K reporting can mislead code using untracked/pre-init mappings.

## Coordinator disposition (applied before F2 was reported closed)

| # | disposition | evidence |
|---|---|---|
| 1 | Record corrected: `campaign/preflight/owner-decisions.md` identity policy section now states the implemented partial 16 KiB virtualization and that the identity exclusion's page-size-divergence basis is superseded; `campaign/cases/exclusions.tsv` reason/notes rewritten and the retained oracle receipt sha256 (`9bddd7b9dc712a0fb8dfa6cd21c02b186b45fc80fe23acc88e11e0b7d4773d4e`) recorded. Re-admission of `cli.identity.uname_sysctl.v1` is a denominator change and is referred to the owner at the F2 checkpoint (not self-approved). | owner-decisions.md; exclusions.tsv; case ID unchanged; oracle file untouched |
| 2 | Approval basis recorded in `campaign/approved.tsv` (F2 row) and in the F2 epoch record (`owner-decisions.md`, `campaign/cases/README.md`): owner answers `f06e3468…` plus the owner-directed principal review relayed in `7f510fc4…` ("Proceed with F2 including opinions 1–4"). | approved.tsv; owner-decisions.md; cases/README.md |
| 3 | Fixed in `runtime/compat/src/pagesize.c` by F2-01: guest SIGBUS/SIGSEGV dispositions recorded via `sigaction` interposition and chained; translated protection-fault SIGBUS delivered with Darwin-observed `si_code`; probe/test added in `runtime/fs/`. | runtime/fs/README.md, runtime/fs/dev-evidence.md; commit in F2 history |
| 4 | Enforced: loader verifies `runtime/compat/binary.sha256` before staging (`compat_unavailable`, exit 8); evaluator records and validates `compat_sha256` in candidate results (`valid_pass_for_result`, used by ratchet and gate); preflight checks the digest; negative control `swapped_compat_dylib_rejected` added; loader test added. | runtime/loader/loader.py; tools/eval/run.py; tools/eval/negative_controls.py |
| 5 | Fixed in `runtime/compat/build.sh`: `-install_name @rpath/libdarwin27compat.dylib`; rebuilt dylib committed. | runtime/compat/build.sh; `otool -L` output in the dylib commit message/notes |
| 6 | Fixed in `runtime/compat/src/pagesize.c` by F2-01: lock holder pid/tid recovery, bounded spin, table-full behavior documented; probe/test added. | runtime/fs/dev-evidence.md |
| 7 | `termios.c` unified on the `ptsname_r` helper for both `tcgetattr` and `isatty`; `runtime/process/README.md` records the sanity-probe build and run output. | runtime/compat/src/termios.c; runtime/process/README.md |
| 8 | `F2-independent-review.md` added (this file); `campaign/cases/README.md` F2 epoch record and counts updated; `owner-decisions.md` epoch record restored; `runtime/compat/README.md` lists all five sources (in `e3627df`); `pagesize.c` comments corrected by F2-01; `F2-closing-set.md` pre-approval conditions marked superseded; `unlocks.tsv` de-duplicated; `Makefile`/`campaign/README.md` document `PRESERVE_ACCEPTED`; exclusion row carries the receipt sha256. | those files |
| 9 | `gate_rejects_failing_closing_set` now asserts `missing` includes F2 cases; `enosys_as_success_rejected` now simulates ENOSYS-as-success by turning failing errno results into success; loader's guest env utility requirement covered by the loader `runtime_unavailable` test and the manifest/doctor host check is queued as an F3-adjacent improvement (recorded in the F2 checkpoint report). | tools/eval/negative_controls.py; runtime/loader/test_loader.py |
| 10 | Limitations kept visible in `runtime/compat/README.md`, `runtime/fs/README.md`, `qualification/xsh/README.md`, `runtime/network/README.md`; they are not waived and are inputs to F4/F5 workload qualification. | those READMEs |

## Conditions to close F2 (from the reviewer) and status

1. Correct the identity/page-size policy record and exclusion rationale; request owner revisit of the
   identity disposition — **done** (record corrected; revisit requested at the F2 checkpoint).
2. Record the approval basis for the 10 added cases/exclusion — **done**.
3. Enforce the compat dylib digest in preflight/gate/results/receipts; fix the dylib install name —
   **done**.
4. Fix or explicitly accept-with-rationale the SIGBUS handler gap and fork-lock deadlock; add this
   file — **done** (both fixed in `pagesize.c`; this file added).

After these fixes the baseline was regenerated and hosted qualification was re-run; see
`F2-qualification.md` for the closing candidate and run.
