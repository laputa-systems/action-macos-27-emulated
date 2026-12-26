# qualification/xsh — prebuilt XSH workloads on the Darling candidate (F2-07)

Status: F2-07 component. This directory records how the pinned prebuilt Darwin XSH release
(`bin/xsh_prebuilt`, MIT, `laputa-systems/xsh@cbfcff1791a41ceecc43db100081303af6355549`)
runs under the Darling candidate runtime for the five `cli.xsh.*` cases, the two Darling
divergences that blocked it, and the compatibility interposers in
`runtime/compat/src/xsh.c` that address them. It is rationale and record, not authority:
the contract is the oracle receipts in `campaign/cases/oracle/cli.xsh.*.json` replayed
through `runtime/loader/loader.py`. Evidence for the dev container runs is in
`dev-evidence.md`.

## Blockers observed in non-root Darling (nightly 20261225-4f16480bc4)

Neither blocker is specific to XSH; both are visible with small C probes that link
CoreFoundation or spawn a child process.

### 1. Mach bootstrap lookups from a non-root guest process never return

XSH links CoreFoundation and Security, so its startup runs CoreFoundation's user lookup:
`CFString...` → `getpwuid_r` → `libsystem_info` Directory Services module →
`notify_register_check` → `libsystem_notify` init → `bootstrap_look_up2("com.apple.system.notification_center")`.

In non-root mode the guest runs as uid 1000. Darling's system launchd answers the first
`look_up2` from an anonymous non-root caller with `VPROC_ERR_TRY_PER_USER`; liblaunch then
obtains the per-user launchd port (spawning `/sbin/launchd` for `com.apple.launchd.peruser.1000`)
and repeats the lookup against it. The per-user launchd forwards the request to the system
launchd with `vproc_mig_look_up2_forward`, and the reply never reaches the caller's reply
port: every later `bootstrap_look_up2` (and `notify_register_check`) in the guest blocks
forever in `mach_msg`. The guest process (`mldr`) is found sleeping in `recvmsg` with no
progress; `darlingserver` reports the thread stuck in `mach_msg_overwrite`.

`runtime/compat/src/xsh.c` therefore answers `getpwuid_r`, `getpwuid`, `getpwnam_r` and
`getpwnam` from the guest's flat passwd file (`/etc/passwd`), which is the behavior Darwin's
libinfo files module provides when Directory Services cannot be reached. The oracle output
of all five cases is independent of the account database; the lookup only has to succeed.

### 2. `/dev/fd` is a symlink in Darling, not a directory

XSH records the inherited descriptors of the calling process before spawning, the way
Darwin's `posix_spawn` implementations do, by opening `/dev/fd` with
`O_RDONLY|O_DIRECTORY|O_CLOEXEC|O_NOFOLLOW` and reading the descriptor entries. On Darwin
`/dev/fd` is a directory, so that open succeeds. Darling maps the guest `/dev` to the Linux
host `/dev`, where `/dev/fd` is a symlink to `/proc/self/fd`; opening it with `O_NOFOLLOW`
fails with `ENOTDIR`, and XSH reports `spawn: Not a directory (os error 20)` for
`process.run`, `run.capture` and `spawn run`. The open succeeds once `O_NOFOLLOW` is
dropped.

`runtime/compat/src/xsh.c` interposes `open` and `openat` and clears `O_NOFOLLOW` for the
path `/dev/fd` (and `/dev/fd/`) only; all other opens pass through unchanged.

## Limits kept visible

- In Darling `/dev/fd` resolves to the `mldr` process's `/proc/self/fd`, so it also lists
  `mldr`'s own internal host descriptors (dserver sockets and pipes) that are not
  close-on-exec. XSH's scan treats them as inherited descriptors and duplicates them into
  spawned children at the same numbers. Children ran correctly in all five cases; Darwin
  would list only the guest's own descriptors. Filtering directory reads was not needed
  for the cases and is not implemented.
- Flat-file passwd entries are the only account source; Directory Services records beyond
  `/etc/passwd` are not returned because the Directory Services path itself is the
  hanging lookup above.
- Verified in the dev container's non-root mode only. Rootless (user-namespace) and
  privileged root modes were not exercised; Darling's privileged root mode cannot run in
  an unprivileged Docker container.
