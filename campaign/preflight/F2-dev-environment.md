# F2 development environment (Docker `ctrs`, local; not hosted qualification)

Containers on this host run as user `1000` with a nonroot copy of the recorded Darling nightly
runtime. This is development evidence only; hosted qualification is the coordinator's
`.github/workflows/f1-qualify.yml` run on `ubuntu-26.04-arm` and `ubuntu-24.04-arm`.

## Container

```sh
DC="docker --context ctrs"
$DC rm -f f2-dev
$DC run -d --name f2-dev --platform linux/arm64 ubuntu:26.04 sleep infinity
$DC exec f2-dev sh -c 'apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends python3 xz-utils ca-certificates file procps'
# archives are cached in .work/tmp/f1-02-cache on the host:
$DC exec f2-dev mkdir -p /archives /work
$DC cp .work/tmp/f1-02-cache/darling-macho.tar.xz f2-dev:/archives/darling-macho.tar.xz
$DC cp .work/tmp/f1-02-cache/darling-host-arm64.tar.xz f2-dev:/archives/darling-host-arm64.tar.xz
$DC exec f2-dev sh -c 'tar -xJf /archives/darling-macho.tar.xz -C / && tar -xJf /archives/darling-host-arm64.tar.xz -C /'
$DC exec f2-dev sh -c 'cp -a /opt/darling /opt/darling-user && chmod -R a-s /opt/darling-user && chown -R 1000:1000 /opt/darling-user'
```

## Repo files staged into the container

```sh
$DC exec f2-dev mkdir -p /work/runtime/loader /work/runtime/compat/bin /work/fixtures /work/oracle
$DC cp runtime/loader/loader.py f2-dev:/work/runtime/loader/loader.py
$DC cp runtime/compat/bin/libdarwin27compat.dylib f2-dev:/work/runtime/compat/bin/
$DC cp campaign/cases/fixtures/bin/. -f2-dev:/work/fixtures/bin/   # use: mkdir first, then cp -r
$DC cp campaign/cases/oracle/. f2-dev:/work/oracle/
$DC exec f2-dev chown -R 1000:1000 /work
```

Use one container per worker lane (`f2-01-dev`, `f2-02-dev`, ...) so runs do not collide.

## Running one case through the candidate loader

```sh
$DC exec -u 1000:1000 f2-01-dev sh -c '
case_dir=/tmp/case-$$; mkdir -p $case_dir/.home $case_dir/.tmp
cp -a /work/fixtures/bin $case_dir/bin
cp -a /work/fixtures/malformed $case_dir/malformed
cd $case_dir
HOME=$case_dir/.home TMPDIR=$case_dir/.tmp DARLING_NONROOT=1 /opt/darling-user/bin/darling prefix create >/dev/null 2>&1 || true
env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin LANG=C.UTF-8 HOME=$case_dir/.home TMPDIR=$case_dir/.tmp \
  python3 /work/runtime/loader/loader.py --runtime-root /opt/darling-user --case-dir $case_dir --timeout 20 --mode nonroot -- ./bin/pagesize_probe query
'
```

The loader stages `runtime/compat/bin/libdarwin27compat.dylib` into `<case>/.compat/` and runs the
guest through Darling's guest `/usr/bin/env` with `DYLD_FORCE_FLAT_NAMESPACE=1` and
`DYLD_INSERT_LIBRARIES=/Volumes/SystemRoot<case>/.compat/libdarwin27compat.dylib`. A fresh prefix copy costs ~5-10 s; a
timeout is 20 s. Compare the loader's stdout/stderr/exit with `campaign/cases/oracle/<case>.json`
(`stdout_b64`); `make check TARGET=oracle CASES=<case>` replays on the Mac oracle.

Rebuild the compat dylib on the macOS host after editing `runtime/compat/src/*.c`:
`sh runtime/compat/build.sh` (writes `runtime/compat/bin/libdarwin27compat.dylib` and
`runtime/compat/binary.sha256`), then copy it into your container. Workers commit only their
scope sources/tests; the coordinator rebuilds and commits `bin/` and `binary.sha256` on integration.
