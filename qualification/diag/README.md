# Hosted fd diagnostics (F2-02 investigation)

`mactty_probe` is a Darwin ARM64 diagnostic binary (not a corpus case) used to compare fd-type
semantics between the macOS oracle and the hosted ARM64 runners: for a PTY master, PTY slave,
`/dev/null`, a regular file and a pipe it prints `ioctl(FIODTYPE)` result/value, `tcgetattr` result,
`S_ISCHR(fstat)` and `isatty`. On the macOS oracle (`darwin27.3-26C62`) a PTY master reports
`fiodtype_v=3` and `isatty=1` while `tcgetattr` returns `-1/ENOTTY`.

`.github/workflows/f1-qualify.yml` runs it through the candidate launcher when dispatched with
`diag=true` and uploads `diag-<runner>.txt`. Build with `sh qualification/diag/build.sh` on the macOS
oracle host; the checked-in binary is committed for the hosted run.
