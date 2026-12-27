# F4 coordination decisions (Chief of Staff, 2026-12-27)

Relayed in Chief of Staff work request `070188b2-65fd-495b-8b74-157a67f06e05` (acts for the owner):

(a) **Genuine Darling capability gaps** (clonefile/resource forks/ACLs/immutable flags, PTY termios
    for `terminal_storm`, `hdiutil` volume, plus whatever the remaining 20 xsh cases surface):
    **no gate adjustment, do not edit or skip frozen suites.** Open a new lane **F4-05 "fs/PTY
    capability"** (Darling-side fixes where possible, or compat interposers each with a convergence
    row and an upstream patch proposal), targeting those IDs. Report the full per-case matrix from
    the sharded qualification first so the lane has the exact list.
(b) **`usr.suite.library_bootstrap.v1` hang after download**: diagnose in its own lane (**F4-06**;
    likely a Darling/socket/fork issue in the driver — check against the known `sun_path` 107-byte /
    socket issues; record blocker if it needs Darling-side work).
(c) Darling license closure remains the owner's open item (no redistribution claim).

Also: keep the release-pipeline facts recorded (strictcc `-Wl,-undefined,error`, 0 dynamic-lookup,
363 imports, exact Linux-produced artifact executed natively, non-bit-reproducible pinned
artifacts) and F4-03/F4-04 accepted. Continue; report F4 matrix + F4-05 progress.
