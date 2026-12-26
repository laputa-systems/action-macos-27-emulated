# F2-01 pagesize development evidence

Development-only evidence collected on 2026-12-26 in local Docker context `ctrs` on an arm64
macOS host (16 KiB host pages). It is not hosted qualification and changes no fixture, oracle,
loader, baseline or `runtime/compat/bin` digest. The coordinator rebuilds and commits
`runtime/compat/bin/libdarwin27compat.dylib` and `binary.sha256` on integration.

## Artifacts

| item | observed |
|---|---|
| container | `docker --context ctrs`, `f2-01-dev`, `ubuntu:26.04` arm64, kernel `7.3.7` |
| runtime | `/opt/darling-user` nonroot copy of nightly `darling-20261225-4f16480bc4` (cached archives) |
| dylib build | `sh runtime/compat/build.sh` from this worktree, clang target `arm64-apple-macos27.0` (host SDK 27.2) |
| dylib sha256 | `0fe16d9504c4f7efcd0924123188eb8398f07003fc3e0a8335c11100c691171a` |
| case timeout | `--timeout 80` for dev runs only; host load average was 45-90, so a fresh Darling prefix startup took 20-45 s |

## Case commands

Each case runs in its own fresh case directory under `/tmp/case-<tag>` with a pre-created prefix:

```sh
case_dir=/tmp/case-<tag>
mkdir -p "$case_dir/.home" "$case_dir/.tmp"
cp -a /work/fixtures/bin "$case_dir/bin"
cp -a /work/fixtures/malformed "$case_dir/malformed"
cd "$case_dir"
HOME="$case_dir/.home" TMPDIR="$case_dir/.tmp" DARLING_NONROOT=1 \
  /opt/darling-user/bin/darling prefix create >/dev/null 2>&1 || true
env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin LANG=C.UTF-8 \
  HOME="$case_dir/.home" TMPDIR="$case_dir/.tmp" \
  python3 /work/runtime/loader/loader.py --runtime-root /opt/darling-user \
    --case-dir "$case_dir" --timeout 80 --mode nonroot -- ./bin/pagesize_probe <mode>
```

## Results (observed vs oracle)

`oracle` digests are `stdout_sha256` from `campaign/cases/oracle/<case>.json`.

| case | loader rc | exit code | observed stdout sha256 | oracle stdout sha256 | observed stderr sha256 | match |
|---|---|---|---|---|---|---|
| `cli.pagesize.query.v1` | 0 | 0 | `90e836b78de71cc73d0a512bcd6f2322ae7a82f81efb3f46531f428f8178bd1c` | `90e836b7…` | `e3b0c442…` (empty) | byte-exact |
| `cli.pagesize.mmap_alignment.v1` | 0 | 0 | `734d36c9e68d9e8fa0e94bcb84300f3b746a2a055f7fbbfcaf70c65d70da2b18` | `734d36c9…` | `e3b0c442…` | byte-exact |
| `cli.pagesize.mprotect_boundaries.v1` | 0 | 0 | `b96e81789040cf588e21a62ab4cc3285839e8850c8e5ebae8994ed035b65482c` | `b96e8178…` | `e3b0c442…` | byte-exact |
| `cli.pagesize.munmap_rounding.v1` | 0 | 0 | `34fd7224d8c7aafda506f346dbd63eea0bf3ef7bf3209923fb1a8e866c8081e6` | `34fd7224…` | `e3b0c442…` | byte-exact |
| `cli.pagesize.file_mmap_tail.v1` | 0 | 0 | `db14e0fa2c89e66a44eac894c6a1fe4cc3e6311a66dfb037f5e05019e023b08e` | `db14e0fa…` | `e3b0c442…` | byte-exact |
| `cli.fs.mmap.v1` (regression) | 0 | 0 | `5979d69c5d75c61b773bf5bcff4f2e47bc2a4113af3caf4fc30466e988523d33` | `5979d69c…` | `e3b0c442…` | byte-exact |
| `cli.fs.basic.v1` (F2-01 closing set) | 0 | 0 | `9440fb7aba00db4a7b9aa28ea80a9dd1f9a9b705061792b6eb3d307607f712aa` | `9440fb7a…` | `e3b0c442…` | byte-exact |
| `cli.fs.dir_iter.v1` (F2-01 closing set) | 0 | 0 | `451214925d5b6211aec9f218bbaa6482a44ce9f0c126ecfb49eb6a113402dc2b` | `45121492…` | `e3b0c442…` | byte-exact |
| `cli.fs.locks_shm.v1` (F2-01 closing set) | 0 | 0 | `2eccebaf4b35438b5be42b467ee33bced5419da3bdadc33adae50fa4ac5d8c7f` | `2eccebaf…` | `e3b0c442…` | byte-exact |
| `cli.fs.errno.v1` (F2-01 closing set) | 0 | 0 | `228c8a8c4ab3185133c70d7a358a9673a86e95bdb69355cd6b5c5b92cc726b53` | `228c8a8c…` | `e3b0c442…` | byte-exact |
| `cli.macho.hello.v1` (argv `one`, `two three`, empty) | 0 | 0 | `26a4759ec4ba0104c99fb85f99cf69be761aaa5a019bfc4dd717cc184b30d439` | `26a4759e…` | `e3b0c442…` | byte-exact |

The same probe binary run natively on the 16 KiB macOS host produces byte-identical stdout for
all five modes, which cross-checks the oracle receipts.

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
   lock and adopts it. The child handler still releases the lock on runtimes that call it.

## Interposition path

`libsystem_kernel.dylib` in the Darling runtime exports both `_mmap` (the public wrapper the
guest binds) and `___mmap` (the raw syscall stub). The compat dylib interposes the public
`_mmap`/`_mprotect`/`_munmap` symbols and they do intercept guest calls through the flat
namespace; no lower-level interposition was needed. Signal translation to Darwin `SIGBUS` is
observed through the guest's `waitpid` status, which reports signal 10 for a protected write.
