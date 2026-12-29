# Deterministic reproducers (F4 determinism work)

Small guest-side C programs that turn the intermittent F4 failures into recorded, deterministic
observations. They run inside the pinned Darling runtime through `runtime/loader/loader.py`
(see `.github/workflows/f4-repro.yml`): GitHub-hosted only, light local work.

| reproducer | frozen case(s) | what it shows |
|---|---|---|
| `unix_backlog.c` | `xsh.suite.rust.integration.v1::…::unix_connect_stream_full_backlog_is_refused_at_once` | `listen(fd, 0)` then blocking `connect()`: Darwin returns `ECONNREFUSED` at once on the full backlog; Linux/Darling today blocks (SIGALRM watchdog or loader timeout) |
| `unix_job_control.c` | `xsh.suite.rust.integration.v1::…::pipeline_job_stops_and_resumes_{two,three}_stages`, `pipeline_job_stop_of_one_stage_stops_its_running_peer`, `pipeline_job_reports_exit_while_another_stage_stays_stopped`; `xsh.suite.rust.xshi_parity.v1` pipeline/job-control IDs | two stages in one process group: SIGTSTP to `-pgid` must be reported as `WIFSTOPPED`/`SIGTSTP` by `waitpid(WUNTRACED)` for each stage; SIGCONT resumes them to exit 0 |
| `fifo_poll.c` | `xsh.suite.rust.integration.v1::…::unix_pid1_wake_descriptor_preserves_bytes_and_validates_readiness` | `poll()` on a named FIFO: Darwin reports no `POLLHUP`/`POLLERR` after the last writer or reader closes (the reader times out, an orphaned writer is `POLLOUT`); an anonymous pipe keeps `POLLHUP` on both systems |
