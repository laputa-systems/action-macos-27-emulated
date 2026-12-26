# F2-01 pagesize development evidence

Development-only evidence collected on 2026-12-26 in local Docker context `ctrs` on an arm64
macOS host (16 KiB host pages). It is not hosted qualification and changes no fixture, oracle,
loader, baseline or `runtime/compat/bin` digest. The coordinator rebuilds and commits
`runtime/compat/bin/libdarwin27compat.dylib` and `binary.sha256` on integration.

## Artifacts

| item | observed |
|---|---|
| host | macOS 27.3 (`26C62`), arm64, 16 KiB pages: the oracle epoch |
| container | `docker --context ctrs`, `f2-01-dev`, `ubuntu:26.04` arm64, kernel `7.3.7` |
| runtime | `/opt/darling-user` nonroot copy of nightly `darling-20261225-4f16480bc4` (cached archives) |
| dylib build | `sh runtime/compat/build.sh` from this worktree, clang target `arm64-apple-macos27.0` (host SDK 27.2), all `runtime/compat/src/*.c` |
| dylib sha256 | `d0aa8dac3b819173c92ca1ab3e19e0beae05bc3ba259f79cd115b0b5d5c92f35` |
| probes | `runtime/fs/sigbus_probe.c`, `runtime/fs/lock_stress_probe.c`, compiled on the host with `clang -target arm64-apple-macos27.0 -O1 -Wall -Wextra` |
| case timeout | `--timeout 300` for dev runs only; host load average was 85-120, so a fresh Darling prefix startup took 20-45 s |

## Case commands

Each case runs in its own fresh case directory under `/tmp/case-<tag>` with a pre-created prefix:

```sh
case_dir=/tmp/case-<tag>
mkdir -p "$case_dir/.home" "$case_dir/.tmp"
cp -a /work/fixtures/bin "$case_dir/bin"
cp -a /work/fixtures/malformed "$case_dir/malformed"
mkdir -p "$case_dir/probes"; cp -a /work/fs/. "$case_dir/probes/"
cd "$case_dir"
HOME="$case_dir/.home" TMPDIR="$case_dir/.tmp" DARLING_NONROOT=1 \
  /opt/darling-user/bin/darling prefix create >/dev/null 2>&1 || true
env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin LANG=C.UTF-8 \
  HOME="$case_dir/.home" TMPDIR="$case_dir/.tmp" \
  python3 /work/runtime/loader/loader.py --runtime-root /opt/darling-user \
    --case-dir "$case_dir" --timeout 300 --mode nonroot -- <guest argv...>
```

Oracle cases are driven by `/work/runoracle.py <case_id>` in the container, which reads
`argv` from `/work/oracle/<case_id>.json` and compares stdout, stderr and exit code
byte-exact with the receipt.

## Results (observed vs oracle)

`oracle` digests are `stdout_sha256` from `campaign/cases/oracle/<case>.json`.

| case | loader rc | exit code | observed stdout sha256 | oracle stdout sha256 | observed stderr sha256 | match |
|---|---|---|---|---|---|---|
| `cli.pagesize.query.v1` | 0 | 0 | `90e836b78de71cc73d0a512bcd6f2322ae7a82f81efb3f46531f428f8178bd1c` | `90e836b7…` | `e3b0c442…` (empty) | byte-exact |
| `cli.pagesize.mmap_alignment.v1` | 0 | 0 | `734d36c9e68d9e8fa0e94bcb84300f3b746a2a055f7fbbfcaf70c65d70da2b18` | `734d36c9…` | `e3b0c442…` | byte-exact |
| `cli.pagesize.mprotect_boundaries.v1` | 0 | 0 | `b96e81789040cf588e21a62ab4cc3285839e8850c8e5ebae8994ed035b65482c` | `b96e8178…` | `e3b0c442…` | byte-exact |
| `cli.pagesize.munmap_rounding.v1` | 0 | 0 | `34fd7224d8c7aafda506f346dbd63eea0bf3ef7bf3209923fb1a8e866c8081e6` | `34fd7224…` | `e3b0c442…` | byte-exact |
| `cli.pagesize.file_mmap_tail.v1` | 0 | 0 | `db14e0fa2c89e66a44eac894c6a1fe4cc3e6311a66dfb037f5e05019e023b08e` | `db14e0fa…` | `e3b0c442…` | byte-exact |

The same probe binary run natively on the 16 KiB macOS host produces byte-identical stdout for
all five modes, which cross-checks the oracle receipts.

Non-regression cases run with the signal-disposition and lock changes (batch 2, byte-exact
against their oracle receipts: stdout, stderr and exit code):

| case | loader rc | exit code | observed stdout sha256 | oracle stdout sha256 | match |
|---|---|---|---|---|---|
| `cli.fs.mmap.v1` | 0 | 0 | `5979d69c5d75c61b773bf5bcff4f2e47bc2a4113af3caf4fc30466e988523d33` | `5979d69c…` | byte-exact |
| `cli.macho.hello.v1` | 0 | 0 | `26a4759ec4ba0104c99fb85f99cf69be761aaa5a019bfc4dd717cc184b30d439` | `26a4759e…` | byte-exact |
| `cli.process.pty.v1` | 0 | 0 | `0e674f24ca67cdd949d06cad27be0d08576ab92471ceddb01bbfb56bf8b3b078` | `0e674f24…` | byte-exact |
| `cli.net.dns_localhost.v1` | 0 | 0 | `b9eb5e4c44e957289214c6904497ed1eac5b394f3429422696c9cd0fbe982a44` | `b9eb5e4c…` | byte-exact |
| `cli.xsh.prebuilt_smoke.v1` | 0 | 0 | `81abdbaf1dbf0a66b3a6edc803f7a653f84414e6b9e5fda1893c6b20ad1ed481` | `81abdbaf…` | byte-exact |
| `cli.signal.handler_usr1.v1` | 0 | 0 | `1efb035ca75d2cdacc5c997f4922386649d97fd5c9b8cc99c801ef6ee922c89a` | `1efb035c…` | byte-exact |
| `cli.signal.child_kill_wait.v1` | 0 | 0 | `675d4ddb46691e6e2e0ba8c0d6d5751fc479ee582b4190da213f16fa6aecca66` | `675d4ddb…` | byte-exact |

The previous F2-01 landing verified `cli.fs.basic.v1` (`9440fb7a…`), `cli.fs.dir_iter.v1`
(`45121492…`), `cli.fs.locks_shm.v1` (`2eccebaf…`) and `cli.fs.errno.v1` (`228c8a8c…`)
byte-exact before the signal-disposition and lock changes; `runtime/compat/src/pagesize.c`
changes do not touch those paths.

## Fault-delivery ground truth and probe

`sigbus_probe.c` run natively on the macOS 27.3 host (stdout sha256
`d9f9e7e15f5dd9bd42f18c4e2af674e7bfbe71f925024c206ddb493474ca8d79`):

```
consts SIGBUS=10 SIGSEGV=11
query_initial_default segv=1 bus=1
query_null_act_ok=1
prot_read_write signo=10 code=1 addr_match=1 bus_called=1 segv_called=0
prot_read_write_signal_api signo=10
prot_read_write_default termsig=10
prot_none_read signo=10 code=1 addr_match=1 bus_called=1 segv_called=0
file_beyond_eof_read signo=10 code=1 addr_match=1 bus_called=1 segv_called=0
file_beyond_eof_default termsig=10
unmapped_read signo=11 code=2 addr_match=1 bus_called=0 segv_called=1
unmapped_write signo=11 code=2 addr_match=1 bus_called=0 segv_called=1
unmapped_default termsig=11
sigaction_roundtrip=1
sigaction_restore_default=1
```

The same binary run in the dev container through the loader (Darling + compat dylib
`d0aa8dac…`) produced byte-identical stdout (`rc=0`, stderr empty). This is the evidence that
a guest-installed `SIGBUS` handler receives the translated `SIGBUS` with `si_code=1` and the
faulting `si_addr` for a 16 KiB-page protection violation and for a file-mapping access past
EOF, a guest-installed `SIGSEGV` handler still receives `SIGSEGV` with `si_code=2` for an
unmapped access, the `signal()` API round-trips, and `SIG_DFL` terminates with signal 10/11.
A separate host check with `signal(SIGBUS, SIG_IGN)` and `alarm(1)` showed Darwin retries the
faulting access indefinitely under `SIG_IGN`, which the shim mirrors by returning from the
handler.

## Lock recovery probe

`lock_stress_probe.c` run natively on the macOS 27.3 host:

```
concurrent map_failures=0 fork_failures=0 fork_children_failed=0
failed_fork limit_set=1 failed=1 eagain=1 worker_started=1 worker_map_failures=0
failed_fork_child_map_ok=1
post_failed_fork_prot_ok=1
post_failed_fork_prot_termsig=10
lock_stress_done=1
```

In the dev container through the loader (`rc=0`, stderr empty, stdout sha256
`c52099d67c970f7cdabb6cffb12fc603112eef8401d8bf989cc0a9ff2aeab429`):

```
concurrent map_failures=0 fork_failures=0 fork_children_failed=0
failed_fork limit_set=1 failed=1 eagain=1 worker_started=0 worker_map_failures=0
failed_fork_child_map_ok=1
post_failed_fork_prot_ok=1
post_failed_fork_prot_termsig=10
lock_stress_done=1
```

The concurrent mapper and forker threads complete without failure; the `RLIMIT_NPROC`-forced
`fork()` failure returns `EAGAIN`, and the same process then maps, protects, unmaps and forks a
child that faults with `SIGBUS` 10. Under Darling `pthread_create` itself fails under the
zero `RLIMIT_NPROC` limit (`worker_started=0`), so the failed-fork-while-another-thread-holds-
the-lock interleaving is not exercised there; that path is covered by the bounded-spin stale
lock steal, whose logic is reviewed rather than observed under Darling.

## Diagnosis record

1. The committed draft (`pagesize.c` at `c519aa6`) made all five cases exit 138 (Darwin
   `SIGBUS`) with empty stdout: it enforced 16 KiB alignment and rounding on `mprotect` calls
   that the runtime itself makes on pre-existing 4 KiB mappings during guest startup. Fix:
   track only ranges created by the compat `mmap`; pass untracked `mprotect`/`munmap` through.
2. With tracking, `cli.pagesize.mprotect_boundaries.v1` produced correct output up to the first
   fork, then the child spun. A gdb attach to the spinning guest showed the program counter in
   the `tracked_lock` acquire loop of the compat dylib.
3. Variant builds isolated the cause: interposition without the constructor passed,
   constructor without interposition passed, both together hung after fork. A debug build
   printing from the `pthread_atfork` handlers showed `prepare` and `parent` running but the
   child handler never running in this Darling runtime; the child inherited the table lock
   held and waited forever. Fix: `tracked_fork_epoch` goes odd in `prepare` and even in
   `parent`; `tracked_lock` treats an odd epoch with a different `getpid()` as an inherited
   lock and adopts it.
4. F2 review findings 3 and 6: the original handler did `signal(SIGBUS, SIG_DFL);
   raise(SIGBUS)` on `SEGV_ACCERR`, discarding guest `SIGBUS` handlers and the Darwin
   `si_code`, and the lock could spin forever after a failed or handler-skipping fork. Fix:
   interpose `sigaction`/`signal`, record guest `SIGSEGV`/`SIGBUS` dispositions, synthesize
   the Darwin `si_signo`/`si_code`/`si_addr`, chain to the guest handler or terminate/retry,
   and make the table lock a token lock with own-token adoption, fork-child adoption and
   bounded stale-lock steal (see `runtime/fs/README.md`).

## Interposition path

`libsystem_kernel.dylib` in the Darling runtime exports both `_mmap` (the public wrapper the
guest binds) and `___mmap` (the raw syscall stub). The compat dylib interposes the public
`_mmap`/`_mprotect`/`_munmap` symbols and they do intercept guest calls through the flat
namespace; no lower-level interposition was needed. `sigaction` and `signal` are interposed the
same way and `sigbus_probe.c` observes the translated signal through them.
