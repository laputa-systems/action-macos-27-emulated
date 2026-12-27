# runtime/mach-bootstrap — non-root Darling bootstrap lookups (F4-03)

Scope: `runtime/compat/src/launchd.c`, `runtime/mach-bootstrap/` and the evidence in
`dev-evidence.md`. The recorded runtime image is Darling nightly `darling-20261225-4f16480bc4`
(`darlinghq/darling` commit `4f16480bc4fa79c2dc51d000c416348980712863`), run unprivileged as
uid 1000 through `/opt/darling-user` and the loader's `--mode nonroot`.

## Problem

In the non-root guest every Mach bootstrap lookup that takes the per-user path never returns:

- `libsystem_notify` `notify_register_check` → `notify_lib_init_locked` → `dispatch_once` →
  `bootstrap_look_up2("com.apple.system.notification_center")`;
- everything that calls it: `libsystem_c` time conversion (`gmt_init` / `localtime_key_init`),
  TLS certificate validation (via time functions), `libsystem_info` Directory Services
  (`getpwuid_r` → `_si_module_static_ds` → `notify_register_check`), CoreFoundation/Foundation
  initialization, and Darling's own `getaddrinfo` (whose resolver setup notifies on DNS
  configuration changes). F2-07 (`src/tls.c`, `src/xsh.c`) and F3-03 (`src/dns.c`) interposed
  these callers instead of fixing the lookup.

## Root cause

The hang is a missing check-in by the per-user launchd, caused by `DARLING_NONROOT=1` being
inherited by it:

1. darlingserver runs the system launchd with `DARLING_NONROOT=1` in its environment. In launchd
   (`4f16480b`), `do_file_init()` (`src/launchd/src/runtime.c:1393`) sets `pid1_magic = true`
   when `getpid() == 1` **or** `DARLING_NONROOT == "1"`.
2. A guest process started with `darling exec` is an anonymous job of the system launchd with
   uid/euid 1000. `job_mig_look_up2()` (`core.c:9397`) returns `VPROC_ERR_TRY_PER_USER` (1099)
   for `pid1_magic && j->anonymous && j->mgr->parentmgr == NULL && ldc->uid != 0 && ldc->euid != 0`.
3. `liblaunch` `bootstrap_look_up3()` sees 1099 and calls
   `vproc_mig_lookup_per_user_context(bp, 0, &puc)` (`libbootstrap.c:208`), then repeats the
   lookup with `vproc_mig_look_up2(puc, ...)`. The system launchd's
   `jobmgr_lookup_per_user_context_internal()` (`core.c:9090`) creates the job
   `com.apple.launchd.peruser.1000` (`/sbin/launchd`, uid 1000), creates its machservice with
   `machservice_new()` (receive right stays in the system launchd, `upfront`/`hidden`, no MIG
   demux) and dispatches `/sbin/launchd`.
4. `job_start_child()` executes the job with launchd's own `environ`
   (`posix_spawn(..., environ)`, `core.c:4978`), so the per-user launchd inherits
   `DARLING_NONROOT=1` (verified: `/proc/<pid>/environ` of the child `/sbin/launchd` contains it).
   `do_file_init()` therefore sets `pid1_magic = true` in the per-user launchd too, and `main()`
   takes the **system-launchd branch**: `pid1_magic_init()`, its own `root_jobmgr` created with
   `launchd_mport_create_recv()` instead of the per-user branch's
   `bootstrap_check_in(bootstrap_port, "com.apple.launchd.peruser.<uid>")` (`core.c:7115-7142`).
5. The per-user service port `puc` therefore never checks in: nobody serves lookups sent to it,
   and the caller's `vproc_mig_look_up2(puc, ...)` message and reply port wait in `mach_msg`
   forever.
6. The misidentified per-user launchd also runs the full LaunchDaemons set a second time and
   spawns further `/sbin/launchd` children (observed: one `vproc_mig_lookup_per_user_context`
   probe led to `system launchd → per-user launchd → another /sbin/launchd → ~14 more
   /sbin/launchd` within seconds), perturbing every daemon sharing the prefix.

`job_mig_look_up2`'s `VPROC_ERR_TRY_PER_USER` is upstream macOS behaviour for an anonymous
non-root caller; on macOS the per-user launchd checks in and forwards lookups to the system
launchd. Only the non-root Darling mode's inherited `DARLING_NONROOT` breaks that.

## Fix

Two parts.

### 1. Darling patch (root cause; proposal for the runtime image)

`darling-patch/0001-launchd-per-user-launchd-in-non-root-mode.patch` (diff against the recorded
commit `4f16480bc4`):

- `src/launchd/src/core.c` `job_setup_attributes()`: for `j->per_user`, `unsetenv("DARLING_NONROOT")`
  and `setenv("DARLING_PERUSER_LAUNCHD", "1", 1)` before `posix_spawn(..., environ)`.
- `src/launchd/src/runtime.c` `do_file_init()`: do not set `pid1_magic` for a per-user launchd.
- `src/launchd/src/launchd.c` `main()`: allow a per-user launchd to run without a PID namespace
  in the non-root mode (otherwise the "not meant to be run directly" guard would exit it).

With that patch the per-user launchd checks in on `com.apple.launchd.peruser.1000` and answers
lookups (forwarding to the system launchd through `vproc_mig_look_up2_forward`). The patch is a
source proposal: it was not built or run in this container (the recorded runtime image is fixed
and owned by the coordinator; building Darling's launchd needs the full Darling build tree). Its
mechanism is proven by the recorded source and the observed child environment/process tree above.

Known limit even with the patch: in non-root mode the system launchd runs as uid 1000, so a
`BOOTSTRAP_PRIVILEGED_SERVER` lookup (flags `1 << 3`, used by `libsystem_notify`) answered by
the system launchd carries `server euid = 1000` in the reply audit token and `liblaunch` returns
`BOOTSTRAP_NOT_PRIVILEGED` (as it does for any non-root server). That is a clean error instead
of a hang and is recorded here as a separate non-root divergence.

### 2. Transitional compat shim (works on the recorded runtime)

`runtime/compat/src/launchd.c` interposes `bootstrap_look_up`, `bootstrap_look_up2` and
`bootstrap_look_up3` and makes the same first MIG call liblaunch makes
(`vproc_mig_look_up2`, resolved from liblaunch with `dlsym(RTLD_NEXT, ...)`), then:

- when the reply is `VPROC_ERR_TRY_PER_USER` (1099) it returns `BOOTSTRAP_UNKNOWN_SERVICE`
  (1102) with `*sp = MACH_PORT_NULL` instead of entering liblaunch's hanging per-user retry;
- on success with `BOOTSTRAP_PRIVILEGED_SERVER` it applies liblaunch's audit-token check
  (server euid from `val[1]`), so the pass-through matches liblaunch;
- all other replies pass through unchanged.

On macOS a lookup of a missing bootstrap service returns `BOOTSTRAP_UNKNOWN_SERVICE` and the
callers tolerate it: with a dyld-interposed `bootstrap_look_up2` returning 1102 on the native Mac
oracle, `notify_register_check` returns `status=9` with no hang, `gmtime`/`localtime_r`,
`getpwuid` and `getpwuid_r` still succeed. The shim reproduces that error path in the non-root
guest.

## Runtime configuration examined

A prefix-level (option (a)) fix is not available: the per-user launchd job is created internally
by `jobmgr_lookup_per_user_context_internal()` (`job_new(root_jobmgr, lbuf, "/sbin/launchd", NULL)`)
— it has no plist, launchd.db entry or other prefix file to edit — and its environment is the
system launchd's `environ`. The prefix's `.home/.darling` has no per-user launchd registration
(`private/var/db/launchd.db/com.apple.launchd.peruser.1000` and
`private/var/log/com.apple.launchd.peruser.1000` are empty directories from `prefix create`).
Nothing in the prefix changes `pid1_magic` or the inherited `DARLING_NONROOT`.

## What it retires

Retiring the workarounds is proven by rebuilding the dylib without them and replaying the ledger
(see `dev-evidence.md` for hashes, commands and case results):

- `src/xsh.c`: the `getpwuid`, `getpwuid_r`, `getpwnam`, `getpwnam_r` flat-passwd hooks can be
  deleted (keep the `/dev/fd` `open`/`openat` hook). Native `libsystem_info` returns
  `getpwuid(0)=root`, `getpwuid(1000)=ubuntu` (uid/gid 1000, `/Users/ubuntu`, `/bin/zsh`),
  `getpwnam("root")=root`, `NULL` for missing names/uids, `getpwuid_r` `rc=0 found=1`.
- `src/tls.c`: the whole file (`gmtime`, `gmtime_r`, `localtime`, `localtime_r`, `timegm`,
  `tzset`) can be deleted; native `libsystem_c` conversion works (`gmtime`,
  `gmtime_r`, `localtime_r`, `timegm`; `TZ=UTC` and unset `/etc/localtime` both UTC).
- `src/dns.c` (`getaddrinfo`): also obviated — the resolver's hang was the same bootstrap lookup
  (`cli.net.dns_localhost.v1` and `cli.net.dns_public.v1` pass with the interposer removed).
  Listed as a candidate retirement with the same evidence; the F2-05/F3-03 edge semantics it also
  covers (`AI_*` flags, numeric rejection, search list) should be confirmed by the coordinator
  before deleting it.
- CoreFoundation init (`CFStringCreateWithCString`) returns for the first time without a hook
  (F2-07 documented that it hung; no compat hook existed for it).

## Verification

`runtime/mach-bootstrap/dev-evidence.md` records:

- probes in `probes/` (`mb1`…`mb7`) and their before/after outputs in the non-root guest
  (warm prefix `/tmp/t1`, darlingserver + system launchd already booted);
- the live process-tree evidence of the misidentified per-user launchd and the recorded source
  lines;
- rebuilds of the compat dylib (`full`, `nohooks`, `nodns`) with sha256 digests and the ledger
  cases replayed through `runtime/loader/loader.py` with `--compat-lib` against the oracle.

Gate status: the reproduction no longer hangs with the shim and without the retired hooks; the
17 exercised F2/F3 cases (all five `cli.xsh.*`, all seven `cli.net.*`, `cli.macho.hello.v1`,
`cli.fs.basic.v1`, `cli.mach.vm_ports_messages.v1`, `cli.identity.alias_policy.v1`,
`cli.process.pty.v1`) match the oracle byte-for-byte in the dev container with both the `nohooks`
(no passwd/time hooks) and the `nodns` (also no `getaddrinfo`) builds; the full `cli` ledger
sweep with `nodns` is 49/49 (47 exact, 2 signal-exit normalized, all stdout/stderr exact).
`mb7` matches the native macOS oracle for `localtime_r` under `TZ=UTC/America/New_York/Asia/Tokyo`
and for `timegm` normalization.

## Limits

- The shim does not stop the recorded runtime from spawning a misidentified per-user launchd
  (the system launchd re-dispatches the per-user job when its process dies, with the duplicate
  daemon set; an injected guest process no longer triggers or blocks on it). Removing that is
  the Darling patch's job.
- Dev container only (unprivileged non-root mode, warm prefix); root/rootless and hosted
  `ubuntu-24.04-arm`/`ubuntu-26.04-arm` qualification are the coordinator's gate, not claimed
  here. The F1/F2 baseline and `campaign/baseline/**` were not touched.
- The shim makes blocked lookups fail fast (`BOOTSTRAP_UNKNOWN_SERVICE`) rather than succeed:
  `notify_register_check` returns `status=9`, so notification state is not available (time and
  certificate code paths do not need it). A fixed per-user launchd would let non-privileged
  lookups succeed; privileged lookups would still fail because the system launchd runs as
  uid 1000 in non-root mode.
- The shim does not intercept `bootstrap_look_up_per_user` or direct `vproc_mig_look_up2` calls
  (only liblaunch's own internal retry path, which the public `bootstrap_look_up*` entry points
  reach).
- The Darling patch was not compiled or executed in this container (see above); the runtime image
  remains the recorded nightly, with the shim as the transitional fix.
- `runtime/compat/bin/**` and `runtime/compat/binary.sha256` are coordinator-owned and were not
  modified; the dylib digests below are from scratch builds of `runtime/compat/build.sh`
  (`sha256` on the macOS host, target `arm64-apple-macos27.0`).
