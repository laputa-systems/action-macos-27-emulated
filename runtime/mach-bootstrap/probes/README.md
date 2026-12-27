# F4-03 probes

Development probes for `runtime/mach-bootstrap`. All are ARM64 Darwin Mach-O built on the macOS
host:

```sh
clang -O1 -Wl,-undefined,dynamic_lookup -o mbN mbN.c          # mb1..mb5, mb7
clang -O1 -framework CoreFoundation -Wl,-undefined,dynamic_lookup -o mb6 mb6.c
clang -dynamiclib -O1 -o libshim2.dylib host-shim.c           # macOS oracle interposer
clang -O1 -o host-probe host-probe.c
```

| source | purpose |
|---|---|
| `mb1.c` | `bootstrap_look_up2` (task/global bootstrap port), `notify_register_check`, `getpwuid`, `gmtime` |
| `mb2.c` | `task`/`global`/`root` bootstrap lookups, `notify_register_check`, `BOOTSTRAP_PRIVILEGED_SERVER` lookup |
| `mb3.c` | `vproc_mig_lookup_per_user_context`, `vproc_mig_look_up2`, `bootstrap_look_up2` on the per-user port (SIGALRM at 6 s) |
| `mb4.c` | `bootstrap_port` address/definition, `dlopen` of the system dylibs, `bootstrap_init()` |
| `mb5.c` | `setaudit_addr` / `getaudit_addr` / `audit_session_self` |
| `mb6.c` | `CFStringCreateWithCString`, passwd lookups, time conversions |
| `mb7.c` | `localtime_r` under `TZ`, `timegm` normalization |
| `host-shim.c` | macOS oracle: dyld `__interpose` making `bootstrap_look_up*` return `BOOTSTRAP_UNKNOWN_SERVICE` (1102) |
| `host-probe.c` | macOS oracle probe for `notify_register_check`, time, passwd with/without the interposer |
| `run_cases.py` | replay ledger cases through `runtime/loader/loader.py` with `--compat-lib` against the oracle receipts |

Run a probe in a warm non-root prefix (see `../dev-evidence.md`):

```sh
cd /tmp/t1
env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin LANG=C.UTF-8 \
  HOME=/tmp/t1/.home TMPDIR=/tmp/t1/.tmp DARLING_NONROOT=1 DARLING_CLEAN_ENV=1 \
  timeout -s KILL 15 /opt/darling-user/bin/darling exec \
    /opt/darling-user/libexec/darling/usr/bin/env \
    DYLD_FORCE_FLAT_NAMESPACE=1 DYLD_INSERT_LIBRARIES=./bin2/<compat>.dylib \
    ./bin2/<probe> <arg>
```

For the ledger replay, stage a built compat dylib as `<stage>/bin/libdarwin27compat.dylib` with
its digest in `<stage>/binary.sha256`, then:

```sh
cd /tmp/t1
COMPAT_LIB=<stage>/bin/libdarwin27compat.dylib CASE_TIMEOUT=60 \
  python3 run_cases.py cli.xsh.prebuilt_smoke.v1 cli.net.dns_public.v1 ...
```

These probes are development evidence only; the gate is the oracle-compared ledger replay
recorded in `../dev-evidence.md`.
