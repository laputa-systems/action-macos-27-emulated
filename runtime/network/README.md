# runtime/network — guest hostname and service resolution (F2-05)

Scope: `runtime/compat/src/dns.c` and this record. The compat dylib is injected into every guest
process through Darling's flat namespace (`DYLD_FORCE_FLAT_NAMESPACE=1`,
`DYLD_INSERT_LIBRARIES=./.compat/libdarwin27compat.dylib`), so `dns.c`'s `getaddrinfo` interposes the
guest's resolver calls.

## Observed gap

In the Darling nightly `20261225-4f16480bc4` guest image, `/etc/hosts` is a regular file containing
`127.0.0.1 localhost` and `::1 localhost`, but `/etc/nsswitch.conf` and `/etc/resolv.conf` are dangling
symlinks to `/Volumes/SystemRoot/etc/...`, which does not exist in the image. Calling Darling's
`libsystem_info` `getaddrinfo` blocks indefinitely for every input, including `AI_NUMERICHOST` numeric
lookups (`getaddrinfo("127.0.0.1", "0", AI_NUMERICHOST)` timed out in the dev container). That is why
`cli.net.dns_localhost.v1` previously hit the evaluator's 20 s timeout with empty stdout.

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
- Any other hostname is delegated to the runtime's next `getaddrinfo` via
  `dlsym(RTLD_NEXT, "getaddrinfo")`; it does not recurse into the interposer. No DNS query path is
  added, so external names retain Darling's behavior in this image (which blocks).
- Returned nodes are ordinary `malloc`-allocated `struct addrinfo`/sockaddr records so Darling's
  `freeaddrinfo` can release them.

## Verification

Oracle stdout for the four F2-05 cases (from `campaign/cases/oracle/*.json`):

| case | exit | stdout sha256 | stderr |
|---|---|---|---|
| `cli.net.unix_socket.v1` | 0 | `b64afa3eca3082791740c9669affb4f5f2814177f94ee1d441f9282c9f518a0a` | empty |
| `cli.net.tcp_loopback.v1` | 0 | `e4cafdbc63e66f0fa55913485c1d3e96bb698c6d2a4d88935f6cd03c0ecce0e5` | empty |
| `cli.net.dns_localhost.v1` | 0 | `b9eb5e4c44e957289214c6904497ed1eac5b394f3429422696c9cd0fbe982a44` | empty |
| `cli.identity.alias_policy.v1` | 0 | `4239d95d73dcf2df5d9368a66d5e9b29ce06f496e405ed27802bf1ccb29026b2` | empty |

Dev container flow (f2-05-dev, uid 1000, `DARLING_NONROOT=1`, fresh case dir per case):

```sh
# macOS host: the coordinator-owned sh runtime/compat/build.sh builds the shipped
# dylib from every src/*.c; for the F2-05 resolver check the dylib was built from
# identity.c and dns.c
clang -target arm64-apple-macos27.0 -O2 -Wall -Wextra -dynamiclib \
  -o /tmp/libdarwin27compat.dylib runtime/compat/src/identity.c runtime/compat/src/dns.c
# copy it to the container's /work/runtime/compat/bin/libdarwin27compat.dylib, then
case_dir=/tmp/case-dns; mkdir -p "$case_dir/.home" "$case_dir/.tmp"
cp -a /work/fixtures/bin "$case_dir/bin"
cd "$case_dir"
HOME=$case_dir/.home TMPDIR=$case_dir/.tmp DARLING_NONROOT=1 /opt/darling-user/bin/darling prefix create >/dev/null 2>&1 || true
env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin LANG=C.UTF-8 \
  HOME=$case_dir/.home TMPDIR=$case_dir/.tmp \
  python3 /work/runtime/loader/loader.py --runtime-root /opt/darling-user --case-dir "$case_dir" \
  --timeout 120 --mode nonroot -- ./bin/net_probe dns
```

The guest `/etc/hosts` path is exercised directly by querying `broadcasthost` (returns
`255.255.255.255` from the guest hosts file), and numeric semantics match the macOS oracle probes:
`127.0.0.1`/`::1` with `AF_INET`/`AF_INET6`, `AI_PASSIVE` wildcard, `AI_CANONNAME`, socktype `0`
(two entries per address), invalid numeric strings and family mismatches (`EAI_NONAME`).
