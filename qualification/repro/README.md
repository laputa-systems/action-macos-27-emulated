# Deterministic reproducers (F4 determinism work)

Small guest-side C programs that turn the intermittent F4 failures into recorded, deterministic
observations. They run inside the pinned Darling runtime through `runtime/loader/loader.py`
(see `.github/workflows/f4-repro.yml`): GitHub-hosted only, light local work.

| reproducer | frozen case(s) | what it shows |
|---|---|---|
| `unix_backlog.c` | `xsh.suite.rust.integration.v1::…::unix_connect_stream_full_backlog_is_refused_at_once` | `listen(fd, 0)` then blocking `connect()`: Darwin returns `ECONNREFUSED` at once on the full backlog; Linux/Darling today blocks (SIGALRM watchdog or loader timeout) |
