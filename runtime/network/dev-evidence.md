# runtime/network — F3-03 outbound networking development evidence

Development-only evidence collected on 2026-12-27 in local Docker context `ctrs` (container `f2-dev`,
Ubuntu 26.04 arm64, uid 1000, `DARLING_NONROOT=1`, runtime `/opt/darling-user`, nightly image
`20261225-4f16480bc4`). It is not GitHub-hosted runner qualification, makes no `pass_native` claim,
and does not modify `campaign/**` or `runtime/compat/bin/**`. Hosted F3 qualification owns
`pass_native` on `ubuntu-26.04-arm` and `ubuntu-24.04-arm`.

Host notes: the shared macOS host and the dev container were heavily loaded during this work
(container load average 2.7–10). A fresh non-root prefix materializes the 1.8 GiB Darling image
inside the prefix; in the dev container on overlayfs this took 30–55 s, while a warm prefix
(darlingserver already running) executed guests in ~1 s. This is a dev-container disk artifact, not
guest networking time; on the hosted runners the F2 dev record measured ~12–15 s fresh cases.

## Gap observed at F3 start

- Guest `/etc/hosts` exists (`127.0.0.1 localhost`, `255.255.255.255 broadcasthost`, `::1 localhost`);
  `/etc/resolv.conf` and `/etc/nsswitch.conf` are symlinks to `/Volumes/SystemRoot/etc/...`, which the
  guest reads from the host-root mapping (`nameserver 172.17.0.1` in `f2-dev`), as verified with a
  small Darwin probe (`diag`): `fopen("/etc/resolv.conf")` returns the host container's resolv.conf
  and `fopen("/etc/nsswitch.conf")` returns the host's `hosts: files dns` file. Darling's own
  `libsystem_info` `getaddrinfo` still blocks indefinitely for every input (including numeric
  `AI_NUMERICHOST`), which is what made `cli.net.dns_localhost.v1` time out before F2-05 and what
  made all four F3 outbound cases hang (`cli.net.dns_public.v1` empty stdout at 60 s on hosted run
  52046799194, curl exit 28 on the other three).
- The guest `/usr/bin/curl` (`curl 8.7.1`, `libcurl/8.7.1 LibreSSL/3.3.6`, features `AsynchDNS … SSL`)
  links `/usr/lib/libcurl.4.dylib` → `libssl.48.dylib` + `libcrypto.46.dylib`. Its default CA file is
  `/etc/ssl/cert.pem`, which exists in the guest image (315784 bytes, OpenBSD cert bundle); no trust
  store rewrite or environment override was needed or added.
- Plain HTTP through guest curl worked once DNS resolved (e.g. `http://example.com/` → 200), but all
  HTTPS requests stalled immediately after the server `Certificate` message, with and without
  `--resolve`, `--tlsv1.2` and `-k`.

## Root cause of the HTTPS/TLS hang

A Darwin probe with interposition showed the hang is not in sockets: guest TCP connect and UDP DNS
queries work, `recv`/`select` work, `/etc/ssl/cert.pem` reads in 0 ms, and `getentropy`/`arc4random`
work. A debug interposer around `SSL_*`, `BIO_*`, `X509_*`, `time`, and then the time-related libc
calls plus an `SSL_connect`/`SIGSEGV`-free stack inspection with gdb on the hung guest process gave:

```
libsystem_kernel.dylib: _linux_syscall (svc #0)
  <- _mach_msg_trap_impl / _dserver_rpc_explicit_mach_msg_overwrite
  <- _mach_msg <- _mach_msg_trap
  <- liblaunch.dylib: _vproc_mig_look_up2 <- _bootstrap_look_up3 <- _bootstrap_look_up2
  <- libsystem_notify.dylib: ____notify_lib_init_locked_block_invoke <- _notify_lib_init_locked
  <- libdispatch.dylib: __dispatch_once_callout <- __dispatch_client_callout
  <- libsystem_notify.dylib: _notify_register_check
  <- libsystem_c.dylib: _notify_register_tz <- _gmt_init
  <- _gmtsub <- __st_time1 <- ... <- libcrypto.46.dylib
```

i.e. Darling's `libsystem_c` calls `notify_register_check` while initializing the timezone change
token in `gmt_init`/`localtime_key_init`; under the non-root launcher `notify_lib_init_locked`'s
`dispatch_once` performs a launchd bootstrap lookup that never replies. The TLS stack calls
`timegm`/`gmtime`/`gmtime_r` (and `libcurl` calls `gmtime_r`/`strftime`) while checking the
certificate validity window, so the handshake hangs at the first certificate check. This is the same
Darling launchd/notify family as the F2-07 `getpwuid` hang.

A standalone probe (`diag18`) confirmed `time()` works but `gmtime_r()` hangs in `gmt_init`; after
adding the `tls.c` time overrides it returned immediately:
`gmtime_r=ok year=126 mon=11 day=27 hour=3`, `localtime_r=ok hour=3 zone=UTC`.

## Changes

`runtime/compat/src/dns.c` (rewritten resolver path):

- Kept the F2-05 numeric/hosts/services/`AI_*` behavior unchanged.
- Replaced the `dlsym(RTLD_NEXT, "getaddrinfo")` delegation with an in-process DNS client: parses
  `/etc/resolv.conf` (`nameserver`, `domain`/`search`, `options timeout:n attempts:n ndots:n`;
  defaults 5 s / 2 attempts / 1 dot), queries A/AAAA over UDP to each server, retries over TCP on
  `TC` truncation, validates response id/flags/question/answers, follows the search-list rules and
  returns addresses in order (deduplicated). `EAI_NONAME` for NXDOMAIN/no data, `EAI_AGAIN` for
  timeout/no nameserver. No recursive call to Darling's blocking `getaddrinfo`.

`runtime/compat/src/tls.c` (new, 390 lines):

- `gmtime_r`/`gmtime`: proleptic Gregorian calendar conversion from the epoch; `tm_gmtoff=0`,
  `tm_zone="UTC"`, matching Darwin's `tm` fields.
- `localtime_r`/`localtime`: reads `TZ` or `/etc/localtime` with a TZIF v1/v2 reader (transition
  table, type lookup, abbreviation); falls back to UTC if no usable file.
- `timegm`: converts a UTC `struct tm` to epoch and normalizes all fields (month/day/hour/min/sec/
  wday/yday, `tm_zone="UTC"`) like macOS; checked against native macOS `timegm` cases (normal epoch,
  round-trip, and overflow normalization `2026-12-32T25:61:70Z` → `2027-01-02T02:02:10Z`).
- `tzset` no-op.

No TLS verification bypass: no `CURL_CA_BUNDLE`/`SSL_CERT_FILE` override, no `-k` injection, and the
certificate check still uses the guest system bundle. `badcert` still exits 60 with
`ssl_verify_result=1`.

## Build and staging

```sh
# macOS host, worktree at a5359c0 + these files
sh runtime/compat/build.sh
# writes runtime/compat/bin/libdarwin27compat.dylib (not committed by this worker)
# built dylib sha256: 6ecdcf6cca1e922a85e01712a61b80655179684b95cba413c85dd836fda5af43
# copy to dev container:
# docker --context ctrs cp <dylib> f2-dev:/work/runtime/compat/bin/libdarwin27compat.dylib
# and write the matching digest into /work/runtime/compat/binary.sha256 (loader enforces it)
```

## Oracle receipts and observed results

Oracle SHA-256 (all exit 0, stderr empty) from `campaign/cases/oracle/*.json`; observed stdout below
was compared byte-for-byte against those receipts.

| case | oracle stdout sha256 | observed stdout (warm prefix) | match |
|---|---|---|---|
| `cli.net.dns_public.v1` | `6c4df1608eddb0e77ac310c140a3c7534447f977e4ccef74254f764cfc825887` | `dns_rc=0` / `dns_has_ipv4=1` / `dns_has_ipv6=0` / `dns_resolved=1` / `numeric_hostname_rejected=1` / `numeric_address_ok=1` | exact (exit 0, stderr empty) |
| `cli.net.https_cert.v1` | `b0dd1cefdbd1422ef9882f635018300bec70e4fab0736fe2ddce53bab62b4bc9` | `https_curl_exit=0` / `https_status=200` / `https_ssl_verify_result=0` / `https_ok=1` | exact (exit 0, stderr empty) |
| `cli.net.https_badcert.v1` | `c0bfd551e4044b3b0c4b1a59fd274d0d8af1325f5a72230fb7aebb2ea8a63dd0` | `badcert_curl_exit=60` / `badcert_ssl_verify_result=1` / `badcert_rejected=1` | exact (exit 0, stderr empty) |
| `cli.net.download_pinned.v1` | `e8e784a3fcf102063cd3756be662184bdd0112c8f515264099559eb9aa938b50` | `download_curl_exit=0` / `download_http_status=200` / `download_present=1` / `download_bytes=23699056` / `download_sha256=0db586ffe6fbbbacc0f62fecd6e3d9581bf3a9fc08887db243a33e68f972595b` / `download_ok=1` | exact (exit 0, stderr empty) |
| `cli.net.dns_localhost.v1` | `b9eb5e4c44e957289214c6904497ed1eac5b394f3429422696c9cd0fbe982a44` | `dns_localhost_rc=0` / `dns_localhost_ipv4_loopback=1` / `dns_localhost_ipv6_loopback=1` / `dns_numeric_ok=1` / `dns_invalid_numeric_nonzero=1` | exact (exit 0, stderr empty) |
| `cli.net.tcp_loopback.v1` | `e4cafdbc63e66f0fa55913485c1d3e96bb698c6d2a4d88935f6cd03c0ecce0e5` | `tcp_socket=0` / `tcp_bind=0` / `tcp_listen=0` / `tcp_accept=0` / `tcp_read_n=6` / `tcp_data=tcp-ok` / `tcp_child_status=0` | exact (exit 0, stderr empty) |
| `cli.net.unix_socket.v1` | `b64afa3eca3082791740c9669affb4f5f2814177f94ee1d441f9282c9f518a0a` | `unix_socket=0` / `unix_bind=0` / `unix_listen=0` / `unix_accept=0` / `unix_read_n=7` / `unix_data=unix-ok` / `unix_child_status=0` | exact (exit 0, stderr empty) |
| `cli.xsh.network.v1` | `5348f3c687838c24b32f75531b301b4b2550e39a5b7922b80d39b3a2aaf37bcd` | `tcp_request=true` / `tcp_reply=true` / `tcp_bytes=26` / `refused_connects_fail=true` | exact (exit 0, stderr empty) |

Slash-separated values above are newline-separated in the actual stdout.

### Exact dev commands

Warm-prefix comparison (prefix `/tmp/t1` pre-booted with `darling prefix create`; case directory
contains `fixtures/bin`; darlingserver kept running with `--keep-running` so boot cost is excluded):

```sh
# in f2-dev, uid 1000:
cd /tmp/t1
env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin LANG=C.UTF-8 \
  HOME=/tmp/t1/.home TMPDIR=/tmp/t1/.tmp \
  python3 /work/runtime/loader/loader.py --runtime-root /opt/darling-user --case-dir /tmp/t1 \
  --timeout 60 --keep-running --mode nonroot -- ./bin/net_public_probe dns
# repeat for argv: https, badcert, download (bin/net_public_probe), dns|tcp|unix (bin/net_probe),
# and bin/xsh_prebuilt bin/xsh_network.xsh; stdout/stderr/exit compared to campaign/cases/oracle/<id>.json
```

All eight cases above returned `ALL_MATCH=True` (exit code, stdout SHA-256, stderr SHA-256).
Observed `download_sha256=0db586ffe6fbbbacc0f62fecd6e3d9581bf3a9fc08887db243a33e68f972595b`.

Fresh-case run (full loader+shutdown, one fresh case dir):

```sh
docker --context ctrs exec -u 1000:1000 f2-dev sh -c \
  't0=$(date +%s); sh /work/run_case.sh freshhttps 120 -- ./bin/net_public_probe https; echo RC=$? elapsed=$(( $(date +%s)-t0 ))'
# stdout: https_curl_exit=0 / https_status=200 / https_ssl_verify_result=0 / https_ok=1
# CASE_DIR=... rc=0, elapsed=62 s (fresh prefix image copy ~55 s in dev overlayfs + probe ~1 s + shutdown)
```

A fresh-case `https` run with `--timeout 60` (the ledger `timeout_sec`) prints the same four lines
but the dev container's ~55 s fresh-prefix materialization leaves insufficient headroom and the
loader kills the guest at 60 s. On the hosted F2 runners fresh cases took 12–15 s; this is a
dev-container/overlayfs limitation, not guest behaviour, and the loader timeout is unchanged.

Evaluator command for the outbound set (container `f2-dev`; `/tmp/evalwork` was assembled from the
container `/work` sync plus the repository `campaign/cases/fixtures/{bin,malformed}` because the
partial `/work` sync lacked them; `/tmp/evalwork/runtime/compat/bin/libdarwin27compat.dylib` and
`binary.sha256` were the rebuilt dylib/digest above):

```sh
cd /tmp/evalwork
python3 tools/eval/run.py check --target candidate --suite runtime \
  --cases 'cli.net.dns_public.v1,cli.net.https_cert.v1,cli.net.https_badcert.v1,cli.net.download_pinned.v1' \
  --launcher /tmp/evalwork/launcher/macos27 --out /tmp/res_net.json
```

Result: RC 0, `elapsed 199 s`, `counts: {"pass_native": 4}`, exit 0 and stderr empty for all
four, each `compat_sha256=6ecdcf6cca1e922a85e01712a61b80655179684b95cba413c85dd836fda5af43`:

| case | status | exit | duration_ms | stdout sha256 |
|---|---|---:|---:|---|
| `cli.net.dns_public.v1` | `pass_native` | 0 | 30380.311 | `6c4df1608eddb0e77ac310c140a3c7534447f977e4ccef74254f764cfc825887` |
| `cli.net.download_pinned.v1` | `pass_native` | 0 | 27336.194 | `e8e784a3fcf102063cd3756be662184bdd0112c8f515264099559eb9aa938b50` |
| `cli.net.https_badcert.v1` | `pass_native` | 0 | 50666.263 | `c0bfd551e4044b3b0c4b1a59fd274d0d8af1325f5a72230fb7aebb2ea8a63dd0` |
| `cli.net.https_cert.v1` | `pass_native` | 0 | 44279.537 | `b0dd1cefdbd1422ef9882f635018300bec70e4fab0736fe2ddce53bab62b4bc9` |

An earlier evaluator attempt on the loaded container timed out during the fresh prefix image
materialization (~55 s on overlayfs, over the 60 s row budget); with the `du`/copy load cleared the
four cases completed within the same `timeout_sec=60` budget. The fresh-prefix overhead is a
dev-container/overlayfs artifact; hosted F3 qualification remains the authoritative runner check.

## Limits and residual risks

- DNS resolution requires a readable `/etc/resolv.conf` with at least one IPv4/IPv6 nameserver; it
  follows the standard resolver search/ndots rules with UDP + TCP fallback, but does not implement
  mDNS/DNS-SD, EDNS options beyond ignoring them, DoH, or `nsswitch.conf` module selection (Darling's
  `libsystem_info` remains unable to run here). NXDOMAIN/timeout mapping follows Darwin's
  `EAI_NONAME`/`EAI_AGAIN`.
- `tls.c` time functions exist solely because Darling's notify initialization hangs in the non-root
  launcher; when Darling's `libsystem_notify`/launchd lookup path is fixed (same family as the F2-07
  `getpwuid` workaround), these overrides can be removed. `mktime`/`ctime`/`strftime` are not
  overridden; the observed guest TLS/curl paths use `gmtime`, `gmtime_r`, `localtime*`, `timegm`,
  `time`, `gettimeofday`, `clock_gettime` and `strftime` (which worked with these overrides).
- `localtime_r` reads `TZ` or `/etc/localtime` as TZIF v1/v2; if the zone file is unavailable it
  returns UTC with `tm_gmtoff=0`. Certificate validity checks compare epochs, so timezone does not
  affect verification.
- No probe-specific behaviour, canned output, hidden fallback, or skipped/weakened downstream checks.
  The four outbound cases still require real DNS, real TCP/TLS handshakes and real certificate
  validation; `wrong.host.badssl.com` still fails with curl exit 60 / `ssl_verify_result=1`.
