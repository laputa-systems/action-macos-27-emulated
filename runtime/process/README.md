# runtime/process

F2-02 component record. The PTY behavior for `cli.process.pty.v1` lives in
`runtime/compat/src/termios.c` (built by `runtime/compat/build.sh`, staged and injected by the
loader); this directory holds a Darwin semantics sanity probe and its recorded observations.

## Probe

`tcgetattr_sanity.c` exercises the terminal behavior the compat layer changes and the
neighboring cases it must not break: `tcgetattr` on a PTY master (`-1`/`ENOTTY`), `isatty` on a
PTY master (`1`), slave `isatty`/`tcgetattr`/`tcsetattr` round-trip with `ECHO`, and pass-through
on a regular file, a pipe and a closed descriptor.

Build on the macOS oracle host:

```sh
clang -target arm64-apple-macos27.0 -O2 -Wall -Wextra -o tcgetattr_sanity runtime/process/tcgetattr_sanity.c
```

Run through the loader in a dev container (Darling nightly `20261225-4f16480bc4`, nonroot) by
staging the binary as `./bin/tcgetattr_sanity` in a fresh case directory and running
`loader.py --runtime-root /opt/darling-user --case-dir <dir> --timeout 60 --mode nonroot -- ./bin/tcgetattr_sanity`.

## Recorded output

F2-02 dev container (`f2-02-dev`), compat dylib built from `identity.c + termios.c`
(sha256 `a485df96…`), exit 0:

```text
master_tcgetattr_rc=-1
master_tcgetattr_enotty=25
slave_isatty=1
slave_tcgetattr_rc=0
slave_tcsetattr_rc=0
slave_tcgetattr_after_rc=0
slave_echo_roundtrip=1
regular_tcgetattr_rc=-1
regular_tcgetattr_enotty=25
pipe_tcgetattr_rc=-1
pipe_tcgetattr_enotty=25
closed_tcgetattr_rc=-1
closed_tcgetattr_ebadf=9
sanity_failures=0
```

The contract case `cli.process.pty.v1` reproduces its oracle stdout byte-exact with the merged
compat dylib (`0e674f24…`) on both hosted runners (run 52029317226 at `bd1bb15`); the probe
binary is not part of the frozen corpus. A later coordinator re-run of this probe in `f2-dev`
with the final dylib did not finish inside the probe window because the development host was
heavily loaded (other container runs were timing out at 60–150 s as well); the F2-02 run above
and the hosted contract case are the recorded evidence.
