# runtime/network — guest name resolution and outbound TLS (F2-05, F3-03)

Scope: `runtime/compat/src/dns.c`, `runtime/compat/src/tls.c` (retired in F4-03, see below) and this record. The compat dylib is
injected into every guest process through Darling's flat namespace (`DYLD_FORCE_FLAT_NAMESPACE=1`,
`DYLD_INSERT_LIBRARIES=/Volumes/SystemRoot<case>/.compat/libdarwin27compat.dylib`), so `dns.c`'s `getaddrinfo` and `tls.c`'s
time functions interpose the guest's libc calls. The library is also inherited by guest children
(e.g. the `/bin/sh` and `/usr/bin/curl` processes a fixture spawns with `popen`).

## Observed gaps

In the Darling nightly `20261225-4f16480bc4` guest image, `/etc/hosts` is a regular file containing
`127.0.0.1 localhost` and `::1 localhost`; `/etc/nsswitch.conf`, `/etc/resolv.conf` and
`/etc/localtime` are symlinks into `/Volumes/SystemRoot/etc/...` (the host-root mapping; the guest
can read the host's `/etc/resolv.conf`, e.g. `nameserver 172.17.0.1` in the dev container). Two
Darling behaviours block outbound networking in this image:

1. Calling Darling's `libsystem_info` `getaddrinfo` blocks indefinitely for every input, including
   `AI_NUMERICHOST` numeric lookups. `cli.net.dns_localhost.v1` previously hit the evaluator's 20 s
   timeout with empty stdout, and external names (e.g. `github.com`) could neither resolve nor be
   reached.
2. Any Darling time conversion that goes through `gmt_init`/`localtime_key_init` blocks:
   `libsystem_c` registers a timezone-change notification via `notify_register_check` →
   `notify_lib_init_locked` → `dispatch_once` → `bootstrap_look_up2` → `vproc_mig_look_up2` →
   `mach_msg`, which never returns in the non-root guest. TLS certificate validation in the guest's
   LibreSSL/OpenSSL (`libcrypto.46.dylib`) calls `gmtime`/`gmtime_r`/`timegm` for certificate
   validity, so the TLS handshake stalls immediately after the server `Certificate` message (observed
   on both `github.com` and `example.com`, with and without `-k`).

## Behavior implemented in `runtime/compat/src/dns.c`

- Numeric nodes are parsed with `inet_pton` for `AF_INET`/`AF_INET6`; invalid numeric strings and
  literals whose family conflicts with `hints->ai_family` return `EAI_NONAME`, and
  `AI_NUMERICHOST` rejects non-numeric hostnames with `EAI_NONAME`.
- Hostnames are resolved from the guest `/etc/hosts` file (case-insensitive name and alias match, file
  order preserved). `localhost` / `localhost.` fall back to RFC 6761 loopback (`127.0.0.1`, `::1`) only
  when `/etc/hosts` has no matching entry.
- Non-numeric service names are resolved from the guest `/etc/services` file, filtered by protocol for
  `SOCK_STREAM` (`tcp`) and `SOCK_DGRAM` (`udp`); numeric ports are parsed directly, and
  `AI_NUMERICSERV` rejects non-numeric services with `EAI_NONAME`.
- `ai_family` (`AF_UNSPEC`, `AF_INET`, `AF_INET6`), `ai_socktype` (`SOCK_STREAM`, `SOCK_DGRAM`;
  `0`/other returns the `SOCK_DGRAM` and `SOCK_STREAM` entries like macOS), `ai_protocol`,
  `AI_PASSIVE` (wildcard for a null node), `AI_CANONNAME` (canonical name on the first entry), and null
  nodes are honored.
- Other hostnames are resolved by a small DNS client in the same file. It parses `/etc/resolv.conf`
  (`nameserver`, `domain`/`search`, `options timeout:n attempts:n ndots:n`, defaults 5 s / 2 attempts /
  1 dot like Darwin), builds A/AAAA queries, sends them over UDP to the configured nameservers and
  retries over TCP when the response is truncated. Responses are matched by query id, flags, question
  name/type; answer-section A/AAAA records are returned in order (deduplicated) after the search-list
  expansion rules, with `EAI_NONAME` for NXDOMAIN/no data and `EAI_AGAIN` for timeouts/server
  failures. No recursive delegation to Darling's blocking `getaddrinfo` remains.
- Returned nodes are ordinary `malloc`-allocated `struct addrinfo`/sockaddr records so Darling's
  `freeaddrinfo` can release them.

## F4-03 update (2026-12-27)

F4-03 (`runtime/mach-bootstrap/README.md`) fixed the underlying non-root Darling launchd bootstrap
hang (per-user launchd never checked in). On the recorded runtime `runtime/compat/src/launchd.c`
makes bootstrap lookups fail fast with `BOOTSTRAP_UNKNOWN_SERVICE` instead of blocking. With that
shim, the `tls.c` time-function hooks are no longer needed and were **deleted** (the `nohooks`
dylib build passes the TLS certificate cases and time probes in
`runtime/mach-bootstrap/dev-evidence.md`); the `getpwuid*` passwd hooks in `xsh.c` were retired for
the same reason. `dns.c` remains (its `/etc/resolv.conf` client is still the resolver path for
ordinary cases; see `compat-convergence.md` for the removal condition).

## Behavior implemented in `runtime/compat/src/tls.c` (F3-03; removed in F4-03)

The guest TLS stack (`/usr/bin/curl` → `libcurl.4.dylib` → `libcrypto.46.dylib`) verifies server
certificates with the system CA bundle that the nightly image already ships at `/etc/ssl/cert.pem`
(curl's default `CAfile`, 315784 bytes). Verification is never disabled or redirected.

To let that validation run without the blocked notify lookup, `tls.c` provides in-process
implementations of the Darwin time functions that would otherwise reach `notify_register_check`:

- `gmtime_r`/`gmtime` compute the UTC civil time directly from the epoch (proleptic Gregorian
  calendar, `tm_gmtoff`, `tm_zone = "UTC"`).
- `localtime_r`/`localtime` apply the zone from `TZ` (if set) or `/etc/localtime` using a TZIF v1/v2
  reader, defaulting to UTC when the file is missing or invalid.
- `timegm` converts a broken-down UTC `struct tm` to an epoch and normalizes all fields like macOS.
- `tzset` is a no-op (the zone is read on demand).

## Verification

Oracle receipts (`campaign/cases/oracle/*.json`; exit 0, stderr empty for all):

| case | exit | stdout sha256 |
|---|---|---|
| `cli.net.unix_socket.v1` | 0 | `b64afa3eca3082791740c9669affb4f5f2814177f94ee1d441f9282c9f518a0a` |
| `cli.net.tcp_loopback.v1` | 0 | `e4cafdbc63e66f0fa55913485c1d3e96bb698c6d2a4d88935f6cd03c0ecce0e5` |
| `cli.net.dns_localhost.v1` | 0 | `b9eb5e4c44e957289214c6904497ed1eac5b394f3429422696c9cd0fbe982a44` |
| `cli.identity.alias_policy.v1` | 0 | `4239d95d73dcf2df5d9368a66d5e9b29ce06f496e405ed27802bf1ccb29026b2` |
| `cli.net.dns_public.v1` | 0 | `6c4df1608eddb0e77ac310c140a3c7534447f977e4ccef74254f764cfc825887` |
| `cli.net.https_cert.v1` | 0 | `b0dd1cefdbd1422ef9882f635018300bec70e4fab0736fe2ddce53bab62b4bc9` |
| `cli.net.https_badcert.v1` | 0 | `c0bfd551e4044b3b0c4b1a59fd274d0d8af1325f5a72230fb7aebb2ea8a63dd0` |
| `cli.net.download_pinned.v1` | 0 | `e8e784a3fcf102063cd3756be662184bdd0112c8f515264099559eb9aa938b50` |
| `cli.xsh.network.v1` | 0 | see oracle receipt |

Expected stdout for the four F3 outbound cases:

```text
dns_rc=0 / dns_has_ipv4=1 / dns_has_ipv6=0 / dns_resolved=1 / numeric_hostname_rejected=1 / numeric_address_ok=1
https_curl_exit=0 / https_status=200 / https_ssl_verify_result=0 / https_ok=1
badcert_curl_exit=60 / badcert_ssl_verify_result=1 / badcert_rejected=1
download_curl_exit=0 / download_http_status=200 / download_present=1 / download_bytes=23699056 / download_sha256=0db586ff… / download_ok=1
```

(Each `/` is a newline.) `badcert` uses `https://wrong.host.badssl.com/`; the guest curl returns
exit 60 with `ssl_verify_result=1` because the certificate hostname does not match — verification is
not bypassed. `download` fetches the pinned XSH release asset over `curl -L` and computes its SHA-256
with CommonCrypto in the guest.

Dev container flow (f2-dev, uid 1000, `DARLING_NONROOT=1`):

```sh
# macOS host: the coordinator-owned sh runtime/compat/build.sh builds the shipped
# dylib from every src/*.c (identity.c, pagesize.c, termios.c, xsh.c, dns.c, tls.c)
sh runtime/compat/build.sh
# copy runtime/compat/bin/libdarwin27compat.dylib to the container's
# /work/runtime/compat/bin/libdarwin27compat.dylib and update binary.sha256 to match
# then in the container (fresh case dir per case):
case_dir=/tmp/case-dns; mkdir -p "$case_dir/.home" "$case_dir/.tmp"
cp -a /work/fixtures/bin "$case_dir/bin"
cd "$case_dir"
HOME=$case_dir/.home TMPDIR=$case_dir/.tmp DARLING_NONROOT=1 /opt/darling-user/bin/darling prefix create >/dev/null 2>&1 || true
env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin LANG=C.UTF-8 \
  HOME=$case_dir/.home TMPDIR=$case_dir/.tmp \
  python3 /work/runtime/loader/loader.py --runtime-root /opt/darling-user --case-dir "$case_dir" \
  --timeout 60 --mode nonroot -- ./bin/net_public_probe https
```

Detailed commands, observed outputs, oracle hashes, root-cause evidence and limits are recorded in
`runtime/network/dev-evidence.md`.

The guest `/etc/hosts` path is exercised directly by querying `broadcasthost` (returns
`255.255.255.255` from the guest hosts file), and numeric semantics match the macOS oracle probes:
`127.0.0.1`/`::1` with `AF_INET`/`AF_INET6`, `AI_PASSIVE` wildcard, `AI_CANONNAME`, socktype `0`
(two entries per address), invalid numeric strings and family mismatches (`EAI_NONAME`).
