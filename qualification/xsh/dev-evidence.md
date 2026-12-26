# F2-07 XSH development evidence

Development-only evidence collected on 2026-12-26 in local Docker context `ctrs` on an
arm64 macOS host (load average 40-70 during the runs). It is not hosted qualification and
changes no fixture, oracle, loader, baseline or `runtime/compat/bin` digest. The
coordinator rebuilds and commits `runtime/compat/bin/libdarwin27compat.dylib` and
`binary.sha256` on integration.

## Artifacts

| item | observed |
|---|---|
| container | `docker --context ctrs`, `f2-07-dev`, `ubuntu:26.04` arm64 |
| runtime | `/opt/darling-user` nonroot copy of nightly `darling-20261225-4f16480bc4` (cached archives from `.work/tmp/f1-02-cache`) |
| worktree base | `origin/main` `77475fc` merged into `lane/f2-07` before building |
| dylib build | `sh runtime/compat/build.sh` from this worktree, clang target `arm64-apple-macos27.0` |
| dylib sha256 | `1de6a54b41a86e05845b0f2b8ca8c13d464676c75c8d375e112ffcaa050dbf35` |
| case timeout | `--timeout 90` for the first pass, `--timeout 20` for the second pass (ledger bound) |

## Diagnosis before the fix

Both failures reproduce with the compat dylib absent, so neither is caused by
`identity.c`, `pagesize.c`, `dns.c` or `termios.c`.

1. Hanging startup (`xsh_prebuilt -V` and `xsh_prebuilt bin/xsh_smoke.xsh`, fresh or warm
   prefix): the guest `mldr` sleeps in `recvmsg` (no CPU). Frame-pointer walk with gdb
   (`/work/tests/walk3.py`, libs copied from the prefix and symbolized against their
   symbols) gave one stack: `libsystem_kernel mach_msg_trap` ← `liblaunch bootstrap_look_up2`
   ← `libsystem_notify notify_lib_init` ← `libsystem_info _si_module_static_ds` ←
   `_getpwuid_r` ← `CoreFoundation`. A minimal `CFStringCreateWithCString` probe (`cf_probe`)
   hangs the same way; `notify_register_check` (`notify_probe`) hangs on its own.
   `darlingserver` started with `DSERVER_LOG_LEVEL=debug` shows the probe's 164-byte
   `look_up2` request forwarded from the per-user launchd to the system launchd with no
   reply ever delivered to the caller's reply port; SIGUSR1 state dumps list the probe
   thread in `activeCall=dserver_callnum_mach_msg_overwrite` for tens of seconds. A step
   probe (`step_probe`) shows `vproc_mig_lookup_per_user_context` returning 0 and a per-user
   launchd port, then `vproc_mig_look_up2` on that port never returning.
2. `spawn: Not a directory (os error 20)` for `process.run`, `run.capture` and `spawn run`
   in `xsh_subprocess.xsh` and `xsh_concurrency.xsh`. A trace interposer on
   `posix_spawn`/`posix_spawn_file_actions_*` showed no `posix_spawn` call: the error comes
   from XSH's inherited-descriptor scan, `rustix::fs::open("/dev/fd", O_RDONLY|O_DIRECTORY|
   O_CLOEXEC|O_NOFOLLOW)`. A probe (`devfd_probe`) shows guest `/dev/fd` is a symlink to
   `/proc/self/fd` in Darling, `lstat` mode 120777, and the `O_NOFOLLOW` open fails with
   errno 20 while the same open without `O_NOFOLLOW` succeeds.

## Case commands

Each case runs in its own fresh case directory under `/tmp/case-<case-id>-<pid>` with a
pre-created prefix, driven by `verify_cases.py` (`LOADER_TIMEOUT` selects `--timeout`):

```sh
docker --context ctrs cp runtime/compat/bin/libdarwin27compat.dylib \
  f2-07-dev:/work/runtime/compat/bin/libdarwin27compat.dylib
docker --context ctrs cp runtime/loader/loader.py f2-07-dev:/work/runtime/loader/loader.py
docker --context ctrs exec -u 1000:1000 f2-07-dev \
  env LOADER_TIMEOUT=90 python3 /work/verify_cases.py
```

The script creates `$case_dir/.home` and `$case_dir/.tmp`, copies `/work/fixtures/bin`
(and `malformed`), runs `darling prefix create` with `DARLING_NONROOT=1`, then

```sh
env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin LANG=C.UTF-8 \
  HOME=$case_dir/.home TMPDIR=$case_dir/.tmp \
  python3 /work/runtime/loader/loader.py --runtime-root /opt/darling-user \
    --case-dir $case_dir --timeout 90 --mode nonroot -- ./bin/xsh_prebuilt bin/xsh_smoke.xsh
```

and compares exit code, stdout and stderr byte-for-byte with
`campaign/cases/oracle/<case>.json`.

## Results (observed vs oracle, `--timeout 90`)

Wall time is the loader invocation (`darling exec` + `darling shutdown`), after prefix
creation.

| case | loader rc | elapsed | observed stdout sha256 | oracle stdout sha256 | stderr | match |
|---|---|---|---|---|---|---|
| `cli.xsh.prebuilt_smoke.v1` | 0 | 13.00 s | `81abdbaf1dbf0a66b3a6edc803f7a653f84414e6b9e5fda1893c6b20ad1ed481` | `81abdbaf1dbf0a66b3a6edc803f7a653f84414e6b9e5fda1893c6b20ad1ed481` | empty (`e3b0c442…`) | yes |
| `cli.xsh.fs_workload.v1` | 0 | 12.63 s | `6a39b667df3b57d6678e34a16922c4d48e419f88bbcb06e1b0c2470411fae82b` | `6a39b667df3b57d6678e34a16922c4d48e419f88bbcb06e1b0c2470411fae82b` | empty | yes |
| `cli.xsh.subprocess.v1` | 0 | 12.49 s | `df87b54248595b9257f7b2ce65da86cd2efc4c936749a045dbaae8323deb33f8` | `df87b54248595b9257f7b2ce65da86cd2efc4c936749a045dbaae8323deb33f8` | empty | yes |
| `cli.xsh.concurrency.v1` | 0 | 12.85 s | `25d3387639f7a9b225dc6cfd8beeb832760edcff821113506a77ae3b51f093e3` | `25d3387639f7a9b225dc6cfd8beeb832760edcff821113506a77ae3b51f093e3` | empty | yes |
| `cli.xsh.network.v1` | 0 | 14.19 s | `5348f3c687838c24b32f75531b301b4b2550e39a5b7922b80d39b3a2aaf37bcd` | `5348f3c687838c24b32f75531b301b4b2550e39a5b7922b80d39b3a2aaf37bcd` | empty | yes |
| `cli.macho.hello.v1` (accepted F1) | 0 | 11.57 s | `26a4759ec4ba0104c99fb85f99cf69be761aaa5a019bfc4dd717cc184b30d439` | `26a4759ec4ba0104c99fb85f99cf69be761aaa5a019bfc4dd717cc184b30d439` | empty | yes |
| `cli.fs.mmap.v1` (accepted F2) | 0 | 10.50 s | `5979d69c5d75c61b773bf5bcff4f2e47bc2a4113af3caf4fc30466e988523d33` | `5979d69c5d75c61b773bf5bcff4f2e47bc2a4113af3caf4fc30466e988523d33` | empty | yes |

The two accepted cases replay with argv `one`, `two three`, `` (hello) and no arguments
(mmap) from the merged compat dylib that adds `xsh.c`.

## Ledger timeout (`--timeout 20`)

Second pass at the ledger bound of 20 s, same fresh-case command with
`LOADER_TIMEOUT=20`:

| case | loader rc | elapsed | match |
|---|---|---|---|
| `cli.xsh.prebuilt_smoke.v1` | 0 | 14.48 s | yes |
| `cli.xsh.fs_workload.v1` | 0 | 14.68 s | yes |
| `cli.xsh.subprocess.v1` | 0 | 12.10 s | yes |
| `cli.xsh.concurrency.v1` | 0 | 11.45 s | yes |
| `cli.xsh.network.v1` | 0 | 17.55 s | yes |

The elapsed column includes Darling's ~5 s shutdown after the guest exits, so the guest wait
itself is ~6-13 s on this loaded host and inside the 20 s ledger bound. `cli.xsh.network.v1`
is the slowest and leaves the least margin on a loaded host; hosted runners are expected to
be faster, but the coordinator should weigh this when fixing the ledger timeout.

Two cases that exercise the other compat sources in the merged dylib were replayed with the
same `--timeout 20` build of `libdarwin27compat.dylib`:

| case | loader rc | elapsed | match |
|---|---|---|---|
| `cli.identity.alias_policy.v1` | 0 | 12.06 s | yes |
| `cli.process.pty.v1` | 0 | 9.82 s | yes |

## Notes for integration

- `runtime/compat/src/xsh.c` is the only source change. It interposes `getpwuid_r`,
  `getpwuid`, `getpwnam_r`, `getpwnam`, `open` and `openat` in the flat namespace.
- The dev container ran non-root only (`unshare --user --map-root-user` is refused by
  Docker's seccomp profile), so rootless mode was not exercised.
- Probe sources used for diagnosis lived in the scratch directory, not the repo; the
  observations above are reproducible with the commands described in each item.
