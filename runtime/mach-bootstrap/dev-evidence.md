# runtime/mach-bootstrap — F4-03 development evidence

Development-only evidence collected on 2026-12-27 in local Docker context `ctrs` (container
`f2-dev`, Ubuntu 26.04 arm64, uid 1000, `DARLING_NONROOT=1`, runtime `/opt/darling-user`,
nightly `darling-20261225-4f16480bc4`, commit `4f16480bc4fa79c2dc51d000c416348980712863`). It is
not GitHub-hosted runner qualification, does not touch `campaign/**`, `runtime/compat/bin/**`,
`runtime/compat/binary.sha256` or any fixture, and makes no `pass_native` claim.

Host load during this work was 93–170 (container `nproc` 17). A fresh non-root prefix boot took
about 14 minutes under that load (`/tmp/t1` boot started 05:58Z, shellspawn accepted
`darling exec` at 06:12Z); the evidence below uses the warm `/tmp/t1` prefix (darlingserver pid
95391, system launchd pid 95730) so guest runs take 1–3 s each.

## Probes

`probes/mb1.c` … `probes/mb7.c`, compiled on the macOS host with
`clang -O1 -Wl,-undefined,dynamic_lookup -o mbN mbN.c` (`mb6.c` adds
`-framework CoreFoundation`), copied into `/tmp/t1/bin2/` inside the container:

| probe | resolves | prints |
|---|---|---|
| `mb1` | `task_get_special_port(TASK_BOOTSTRAP_PORT)`, `bootstrap_look_up2`, `notify_register_check`, `getpwuid`, `gmtime` | `bootstrap` / `global` / `notify` / `getpwuid` / `gmtime` |
| `mb2` | `task`/`global`/`root` bootstrap port lookups, `notify_register_check` | `task` / `global` / `root` / `notify` / `priv` |
| `mb3` | `vproc_mig_lookup_per_user_context`, `vproc_mig_look_up2`, `bootstrap_look_up2` | `task_port` / `lookup_task` / `peruser` / `mig` |
| `mb4` | `bootstrap_port` address, `dlopen` of libSystem/liblaunch/libsystem_*, `bootstrap_init` | — |
| `mb5` | `setaudit_addr`, `getaudit_addr`, `audit_session_self` | — |
| `mb6` | `CFStringCreateWithCString`, `getpwuid`/`getpwnam`/`getpwuid_r`, `gmtime`/`localtime_r`/`timegm` | — |
| `mb7` | `localtime_r` and `timegm` normalization under `TZ` | — |

Warm-prefix invocation shape (equivalent to what `runtime/loader/loader.py` does when it has
compat env entries):

```sh
cd /tmp/t1
env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin LANG=C.UTF-8 \
  HOME=/tmp/t1/.home TMPDIR=/tmp/t1/.tmp DARLING_NONROOT=1 DARLING_CLEAN_ENV=1 \
  timeout -s KILL 15 /opt/darling-user/bin/darling exec \
    /opt/darling-user/libexec/darling/usr/bin/env \
    DYLD_FORCE_FLAT_NAMESPACE=1 DYLD_INSERT_LIBRARIES=./bin2/<compat>.dylib \
    ./bin2/<probe> <arg>
```

## Diagnosis

### Before (no compat dylib)

```
$ ... ./bin2/mb4
uid=1000 task_bp=1799(kr=0)
&bootstrap_port: addr=0x1bbcfc113e28 value=1799 defined_in=/usr/lib/system/libsystem_kernel.dylib(bootstrap_port)
dlopen(/usr/lib/system/liblaunch.dylib)=0x1000150370 bootstrap_port=0x1bbcfc113e28 value=1799
calling bootstrap_init()
after bootstrap_init: bootstrap_port=1799 task_bp_get:
task_bp=1799 kr=0
```

`TASK_BOOTSTRAP_PORT` is 4; the global `bootstrap_port` is defined in `libsystem_kernel.dylib`
and equals the task bootstrap port (1799).

```
$ ... ./bin2/mb3 task_port
start what=task_port uid=1000 task_bp=1799(kr=0) global_bp=1799
no lookup
done                       # rc=0, ~1 s

$ ... ./bin2/mb2 global
start what=global uid=1000 euid=1000 task_bp=1799(kr=0) global_bp=1799
look_up2(global_bp)
                           # LOADER_ERROR timeout / killed at 8 s — hangs in mach_msg

$ ... ./bin2/mb2 notify
                           # no output — hangs in notify_register_check → bootstrap_look_up2

$ ... ./bin2/mb1 getpwuid
                           # no output — hangs in getpwuid → libsystem_info DS → notify_register_check

$ ... ./bin2/mb1 gmtime
                           # no output — hangs in gmtime → gmt_init → notify_register_check

$ ... ./bin2/mb3 peruser
start what=peruser uid=1000 task_bp=1799(kr=0) global_bp=1799
vproc_mig_lookup_per_user_context=0x1a711800d4f0
calling lookup_per_user_context(bp=1799)
lookup_per_user_context kr=0 puc=5123
calling look_up2(puc)
ALARM fired                # SIGALRM after 6 s, exit 77 — the per-user port never replies
```

(`mb5`: `setaudit_addr` returns 0 with `asid=4294967295`, `getaudit_addr` returns 0 with
`asid=1548470932`, `audit_session_self()` returns 0 on this recorded runtime.)

`vproc_mig_lookup_per_user_context` succeeds (`kr=0`, `puc=5123`) and the lookup through `puc`
never returns. This is the hang F2-07/F3-03 worked around.

### What the per-user launchd is (live evidence in the same prefix)

After `mb3 peruser`, the t1 process list showed the spawned per-user launchd and its recursion:

```
 95391   1      darlingserver /tmp/t1/.home/.darling 1000 1000 6 0
 95730   95391  /sbin/launchd                        # system launchd
 96504   95730  /sbin/launchd                        # com.apple.launchd.peruser.1000 (spawned at boot)
 98026   96504  /sbin/launchd                        # another /sbin/launchd spawned by it
 98026 → 16+ children: /sbin/launchd, eventmonitor, configd, ...
```

also observed for the concurrently running `/tmp/f402/probe` prefix (system launchd 72607, child
72720) and `/tmp/f402/p4` (98379 → 98556). `/proc/<pid>/environ` of the per-user launchd (child
of the system launchd, uid 1000) contains `DARLING_NONROOT=1`:

```
== 98240 (child of system launchd 95730, uid 1000)
/sbin/launchd
__mldr_sockpath=/tmp/t1/.home/.darling/.darlingserver.sock DARLING_CLEAN_ENV=1 DARLING_NONROOT=1
Name: mldr  State: S  PPid: 95730  Uid: 1000 1000 1000 1000
```

and it behaves as a **second system launchd**: it has 11–12 own daemon children
(`eventmonitor`, `diskarbitrationd`, `mediaremoted`, `configd`, `settingsd`, `shellspawn`,
`launchservicesd`, `syslogd`, `opendirectoryd`, `locationd`, `usernoted`, …), and after the
probe the count of `/sbin/launchd` processes grew from 3 to 17 in seconds. `system.log` showed
`launchctl[98028]: assertion failed: 25E246: launchctl + ... 0x1 / 0x2` during the cascade.
The cascade is spawned at boot too (some boot daemon calls the per-user lookup without any
compat dylib: 96504 started at 06:10Z, before the first guest probe at 06:15Z) and again when
we killed the rogue subtree (98240 started at 06:16Z).

Killing the rogue subtree (kept the system launchd 95730 and its daemons) restored the prefix:
`shellspawn.sock` was recreated and `darling exec /bin/echo hi-from-guest` returned.

### Root cause in the recorded source (4f16480b)

- `src/launchd/src/core.c:9397` `job_mig_look_up2()`: returns `VPROC_ERR_TRY_PER_USER` (1099)
  when `pid1_magic && j->anonymous && j->mgr->parentmgr == NULL && ldc->uid != 0 && ldc->euid != 0`.
  `pid1_magic` is set in `runtime.c:1393` `do_file_init()` (a constructor) for
  `getpid() == 1 || getenv("DARLING_NONROOT") == "1"`.
- `src/launchd/liblaunch/libbootstrap.c:204-213` `bootstrap_look_up3()`: on 1099 calls
  `vproc_mig_lookup_per_user_context(bp, 0, &puc)` then retries `vproc_mig_look_up2(puc, ...)`.
- `src/launchd/src/core.c:9090` `jobmgr_lookup_per_user_context_internal()`: creates the job
  `com.apple.launchd.peruser.<uid>` (`/sbin/launchd`), creates its machservice with
  `machservice_new()` (receive right kept by the system launchd; `upfront`/`per_user_hack`/
  `hide`, no MIG demux until check-in), then `job_dispatch()`.
- `core.c:4978` `job_start_child()`: `posix_spawn(..., environ)` — launchd's own environment is
  passed to every job, so the per-user launchd inherits `DARLING_NONROOT=1`.
- `launchd.c:167-172` and `runtime.c:1393`: the per-user launchd therefore sets `pid1_magic`
  and runs the `pid1_magic` branch in `main()` (system launchd: `pid1_magic_init()`, own
  `root_jobmgr` from `launchd_mport_create_recv()`), instead of the `else` branch that would
  `bootstrap_check_in(bootstrap_port, "com.apple.launchd.peruser.<uid>")`
  (`core.c:7115-7142`).
- So the service port returned to the caller (`puc`) is never checked in and nobody serves the
  caller's `vproc_mig_look_up2(puc, ...)`; the reply port waits in `mach_msg` forever. The
  misidentified per-user launchd also runs the LaunchDaemons set a second time (recursively).

### macOS oracle for a missing service (host)

`hosttest/shim2.c` (dyld `__DATA,__interpose` of `bootstrap_look_up2/3` and `bootstrap_look_up`
returning 1102) run on the native Mac oracle against `hosttest/probe.c`:

```
uid=502
[shim] bootstrap_look_up2(com.apple.system.notification_center, flags=0x8) -> 1102
notify_register_check status=9 token=-1
gmtime=ok year=126 hour=3
localtime_r=ok hour=19
[shim] bootstrap_look_up2(com.apple.logd, flags=0x8) -> 1102
getpwuid=josh uid=502 dir=/Users/josh
getpwuid_r rc=0 found=1 name=josh
done
```

Without the shim the same probe gives `notify_register_check status=0 token=2` and the same time
and passwd results. macOS thus tolerates `BOOTSTRAP_UNKNOWN_SERVICE` for these lookups: notify
returns `status=9` immediately; time conversion and passwd lookups continue.

## Fix verification

`runtime/compat/src/launchd.c` added; scratch builds of `runtime/compat/build.sh` (Apple clang
`-target arm64-apple-macos27.0` on the host, run from copies of `runtime/compat` in `.work/tmp`
so `runtime/compat/bin/**` and `binary.sha256` stay untouched):

| build | sources | dylib sha256 |
|---|---|---|
| `full` | existing `src/*.c` + `launchd.c` | `4d88937877a0e3dfd680853fbc49d8a7379409d8b1847ce060d50dd49461abef` |
| `nohooks` | `launchd.c`, `dns.c`, `identity.c`, `pagesize.c`, `termios.c`, `xsh.c` minus the `getpwuid*`/`getpwnam*` hooks (kept the `/dev/fd` `open`/`openat` hooks); no `tls.c` | `26f2d40f514854cdc84137ff4ef6edd6d57b9bbc7e2679a5b5b4f43395091c70` |
| `nodns` | `launchd.c`, `identity.c`, `pagesize.c`, `termios.c`, `xsh.c` minus the passwd hooks; no `tls.c`, no `dns.c` | `c830db7b18f3a7bba45ca7bd9e1c37e591d07e0147070e73f872f7f29e13b263` |

Exported symbols checked with `nm -g`: the `full` build exports `_bootstrap_look_up`,
`_bootstrap_look_up2`, `_bootstrap_look_up3`; `nohooks` has none of `getpwuid`/`getpwnam`/
`gmtime`/`localtime`/`timegm`/`tzset`; `nodns` also lacks `getaddrinfo`.

### Probes with the shim

`full` build (`./bin2/libcompat-new.dylib`):

```
$ ... mb2 notify
start what=notify uid=1000 euid=1000 task_bp=1799(kr=0) global_bp=1799
notify_register_check
notify_register_check status=9 token=-1
done rc=0

$ ... mb2 global
start what=global uid=1000 euid=1000 task_bp=1799(kr=0) global_bp=1799
look_up2(global_bp)
look_up2(global_bp) kr=1102 sp=0
done rc=0

$ ... mb1 gmtime        → gmtime ok year=126 hour=3 (via tls.c hooks in this build)
$ ... mb1 getpwuid      → getpwuid=ubuntu uid=1000 (via xsh.c hooks in this build)
```

`nohooks` build (`./bin2/libcompat-nohooks.dylib`, no passwd/time hooks):

```
$ ... mb2 notify
notify_register_check status=9 token=-1      (rc=0)

$ ... mb1 getpwuid
getpwuid=ubuntu uid=1000                      (rc=0)

$ ... mb1 gmtime
gmtime ok year=126 hour=3                     (rc=0)

$ ... mb2 global
look_up2(global_bp) kr=1102 sp=0              (rc=0)

$ ... mb6 (TZ=UTC and TZ unset)
cf_created=1
cf_len=5 cf_ok=1 cf_str=hello
pw_uid0=root uid=0 gid=0 dir=/var/root shell=/bin/sh
pw_uid1000=ubuntu uid=1000 gid=1000 dir=/Users/ubuntu shell=/bin/zsh
pw_root=root uid=0 gid=0 dir=/var/root shell=/bin/sh
pw_missing=(null)
pw_uid4242=(null)
getpwuid_r rc=0 found=1 name=ubuntu dir=/Users/ubuntu shell=/bin/zsh
gmtime=2026-12-27T03:00:47 wday=0 yday=360 zone=UTC off=0 isdst=0
localtime_r=2026-12-27T03:00:47 wday=0 yday=360 zone=UTC off=0 isdst=0
timegm=1798340400
gmtime_r=2026-12-27T03:00:47 wday=0 yday=360 zone=UTC off=0 isdst=0
```

(For comparison the native macOS host oracle for `mb6` prints `pw_uid0=root uid=0 gid=0
dir=/var/root shell=/bin/sh`, `pw_uid1000=(null)` on its own account database,
`gmtime=2026-12-27T03:00:47 … zone=UTC off=0`, `timegm=1798340400`; guest passwd entries come
from the guest's `/etc/passwd`.)

`mb7` timezone/normalization against the host oracle:

| TZ | host oracle `localtime_r` | guest (`nodns` dylib) |
|---|---|---|
| `UTC` | `2026-12-27T03:00:47 zone=UTC off=0 isdst=0` | `2026-12-27T03:00:47 zone=UTC off=0 isdst=0` |
| `America/New_York` | `2026-12-26T22:00:47 zone=EST off=-18000 isdst=0` | `2026-12-26T22:00:47 zone=EST off=-18000 isdst=0` |
| `Asia/Tokyo` | `2026-12-27T12:00:47 zone=JST off=32400 isdst=0` | `2026-12-27T12:00:47 zone=JST off=32400 isdst=0` |
| `timegm` normalization (`2026-12-32T25:61:70Z`) | `1798855330 fields=2027-01-02T02:02:10` | `1798855330 fields=2027-01-02T02:02:10` |

For contrast, the same `mb7` run without the shim (the dylib path did not exist yet, so dyld ran
it without compat) printed `dyld: warning: could not load inserted library
'./bin2/libcompat-nodns.dylib' into hardened process because image not found` and then hung
(`rc=124` after the 15 s kill) in `localtime_r`.

### Ledger cases through the loader

`/tmp/f403/run_cases.py` replays each case's oracle `argv` through
`/work/runtime/loader/loader.py --runtime-root /opt/darling-user --case-dir /tmp/t1 --timeout 60
--keep-running --mode nonroot --compat-lib <stage>/bin/libdarwin27compat.dylib -- <argv>`, with
the stage directory holding the built dylib and its digest in `<stage>/binary.sha256` (loader
layout), comparing exit code, stdout sha256 and stderr sha256 with
`/work/campaign/cases/oracle/<case>.json`.

`nohooks` build (`26f2d40f…`; no `getpwuid*`/`getpwnam*`, no `tls.c`):

```
CASE cli.xsh.prebuilt_smoke.v1 rc=0 oracle_exit=0 stdout_match=True stderr_match=True ALL_MATCH=True
CASE cli.xsh.fs_workload.v1 rc=0 oracle_exit=0 stdout_match=True stderr_match=True ALL_MATCH=True
CASE cli.xsh.subprocess.v1 rc=0 oracle_exit=0 stdout_match=True stderr_match=True ALL_MATCH=True
CASE cli.xsh.concurrency.v1 rc=0 oracle_exit=0 stdout_match=True stderr_match=True ALL_MATCH=True
CASE cli.xsh.network.v1 rc=0 oracle_exit=0 stdout_match=True stderr_match=True ALL_MATCH=True
CASE cli.net.dns_localhost.v1 rc=0 oracle_exit=0 stdout_match=True stderr_match=True ALL_MATCH=True
CASE cli.net.dns_public.v1 rc=0 oracle_exit=0 stdout_match=True stderr_match=True ALL_MATCH=True
CASE cli.net.https_cert.v1 rc=0 oracle_exit=0 stdout_match=True stderr_match=True ALL_MATCH=True
CASE cli.net.https_badcert.v1 rc=0 oracle_exit=0 stdout_match=True stderr_match=True ALL_MATCH=True
CASE cli.net.download_pinned.v1 rc=0 oracle_exit=0 stdout_match=True stderr_match=True ALL_MATCH=True
CASE cli.net.tcp_loopback.v1 rc=0 oracle_exit=0 stdout_match=True stderr_match=True ALL_MATCH=True
CASE cli.net.unix_socket.v1 rc=0 oracle_exit=0 stdout_match=True stderr_match=True ALL_MATCH=True
CASE cli.macho.hello.v1 rc=0 oracle_exit=0 stdout_match=True stderr_match=True ALL_MATCH=True
CASE cli.fs.basic.v1 rc=0 oracle_exit=0 stdout_match=True stderr_match=True ALL_MATCH=True
CASE cli.mach.vm_ports_messages.v1 rc=0 oracle_exit=0 stdout_match=True stderr_match=True ALL_MATCH=True
CASE cli.identity.alias_policy.v1 rc=0 oracle_exit=0 stdout_match=True stderr_match=True ALL_MATCH=True
CASE cli.process.pty.v1 rc=0 oracle_exit=0 stdout_match=True stderr_match=True ALL_MATCH=True
```

`nodns` build (`c830db7b…`; additionally no `dns.c`/`getaddrinfo`): the same 17 cases re-run
(5 net + 12 more) all `ALL_MATCH=True`.

`full` build (`4d889378…`; shim plus the unchanged F2/F3 hooks): `cli.xsh.prebuilt_smoke.v1`,
`fs_workload`, `subprocess`, `concurrency`, `network`, `cli.net.dns_public.v1`,
`cli.net.https_cert.v1` all `ALL_MATCH=True`.

Full `cli` ledger sweep with the `nodns` build (`c830db7b…`: no passwd hooks, no `tls.c`, no
`dns.c`; only the launchd shim, `identity.c`, `pagesize.c`, `termios.c` and the `/dev/fd`
`open`/`openat` hook), 49 cases via `/tmp/f403/run_full.py` (`runtime.tsv` stdin/env/timeout,
`/work/runtime/loader/loader.py --compat-lib /tmp/f403-compat/nodns/bin/libdarwin27compat.dylib
--keep-running`):

- 47/49 `ALL_MATCH=True` (exit code, stdout sha256, stderr sha256) — every `cli.concurrency.*`,
  `cli.fs.*`, `cli.identity.*`, `cli.mach.*`, `cli.macho.*`, `cli.net.*`, `cli.pagesize.*`,
  `cli.process.*`, `cli.signal.child_kill_wait`, `cli.signal.handler_usr1`,
  `cli.signal.sigpipe_ignored`, `cli.time.clocks`, `cli.xsh.*` case.
- `cli.signal.sigint.v1` and `cli.signal.sigterm.v1`: stdout and stderr match the oracle and
  the loader returned `rc=130` / `rc=143` (128+SIGINT / 128+SIGTERM); the runner's `ALL_MATCH`
  was false only because the oracle's `exit_code` is null for signal death (the evaluator
  normalizes the `128 + N` exits for `cli.signal.*`, so these are passes).
- The sweep ran with the duplicated per-user launchd present in the prefix (a system launchd
  tree plus the misidentified per-user launchd tree), so the results are valid in that state.

`runtime/compat/src/launchd.c` compiles without warnings with Apple clang (`-O2 -Wall -Wextra
-target arm64-apple-macos27.0`) and with `zig cc -target aarch64-macos.27.0 -O2 -Wall -Wextra`.

### Before the fix with the shipped dylib

Probes with the shipped compat dylib `/work/runtime/compat/bin/libdarwin27compat.dylib` (sha256
`6ecdcf6cca1e922a85e01712a61b80655179684b95cba413c85dd836fda5af43`, F2/F3 hooks only):

```
-- mb2 notify      notify_register_check → hangs (rc=124 after 10 s; no status line)
-- mb2 global      look_up2(global_bp) → hangs (rc=124 after 10 s)
-- mb1 getpwuid    getpwuid=ubuntu uid=1000 (rc=0; via the xsh.c flat-passwd hook)
-- mb1 gmtime      gmtime ok year=126 hour=3 (rc=0; via the tls.c time hook)
```

The shipped hooks masked the hang only for callers they replaced; `notify_register_check` and
direct bootstrap lookups still blocked. (Orphaned hung guest processes keep the `docker exec`
stdout pipe open, so dev probes should kill timed-out guest pids; the loader's own timeout
cleanup already sweeps the case directory's processes.)

### Rogue per-user launchd respawn

Killing the misidentified per-user launchd (98240) did not remove the condition: the system
launchd re-dispatched the same `com.apple.launchd.peruser.1000` job as pid 99910 within
seconds (13 own daemon children again). The recorded runtime therefore keeps one system launchd
daemon set plus a duplicated per-user set; the Darling patch removes that, while the shim only
prevents the injected guest processes from blocking on it or spawning more of them.

## Retirements proposed to the coordinator

`runtime/compat/src/xsh.c` and `runtime/compat/src/tls.c` (and `dns.c`) are not in this lane's
owned paths and were not edited. Evidence for removing them:

- Delete the passwd block of `src/xsh.c` (`compat_next_field`, `compat_passwd_line`,
  `compat_passwd_lookup`, `getpwuid_r`, `getpwnam_r`, `getpwuid`, `getpwnam` and the
  `#include <pwd.h>`): `nohooks` and `nodns` builds pass the five `cli.xsh.*` cases, and `mb6`
  shows native `getpwuid`/`getpwnam`/`getpwuid_r` returning the guest's `/etc/passwd` entries
  and `NULL` for missing ones.
- Delete `src/tls.c` entirely (`gmtime`, `gmtime_r`, `localtime`, `localtime_r`, `timegm`,
  `tzset`): `nohooks` passes `cli.net.https_cert.v1`, `https_badcert.v1`, `download_pinned.v1`
  and `mb6`/`mb7` show native conversion with the same zone results as the macOS oracle.
- Candidate: delete `src/dns.c` (`getaddrinfo`): the `nodns` build passes `dns_localhost`,
  `dns_public`, `tcp_loopback`, `unix_socket`, `https_cert`, `https_badcert`, `download_pinned`,
  `cli.xsh.network.v1`. The resolver's hang was the same bootstrap lookup. The F2-05/F3-03 edge
  contract (numeric/hosts/services/`AI_*` flags) is exercised by the same cases; coordinator to
  confirm before deleting.

## Limits

- One warm non-root prefix, unprivileged container; no root/rootless/hosted runs here.
- `bootstrap_look_up_per_user` and direct `vproc_mig_look_up2` calls are not interposed; only
  `bootstrap_look_up`, `bootstrap_look_up2`, `bootstrap_look_up3` (liblaunch's internal retry
  for external callers).
- The success path of the shim (a lookup that returns a port to `*sp`) was not exercised from
  an anonymous guest process (those always receive `VPROC_ERR_TRY_PER_USER` in the non-root
  mode); it is the unchanged liblaunch call plus its `BOOTSTRAP_PRIVILEGED_SERVER` audit check.
- The Darling launchd patch was not built/run (see `darling-patch/README.md`).
