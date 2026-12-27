#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
src="$here/src"
bin="$here/bin"
mal="$here/malformed"
cc=${CC:-clang}
target=${TARGET:-arm64-apple-macos27.0}
mkdir -p "$bin" "$mal"

compile() {
    name=$1
    shift
    "$cc" -target "$target" -O2 -Wall -Wextra -o "$bin/$name" "$src/$name.c" "$@"
}

compile hello
compile exitcode
compile signals
compile stdio
compile stdin_hash
compile argv_env
compile cwd
compile self_hash
compile errno_probe
compile fs_basic
compile dir_iter
compile mmap_probe
compile locks_shm
compile process_probe
compile pty_probe
compile poll_kqueue
compile threads_probe -pthread
compile gcd_probe -fblocks
compile abi_probe
compile mach_probe
compile net_probe
compile identity_probe
compile clock_probe
compile pkg_probe
compile dylib_dlopen
compile svc_probe
compile identity_alias_probe
compile pagesize_probe
compile net_public_probe
compile hang_probe

"$cc" -target "$target" -O2 -Wall -Wextra -dynamiclib \
    -install_name @rpath/libprobe.dylib \
    -current_version 1.0 -compatibility_version 1.0 \
    -o "$bin/libprobe.dylib" "$src/libprobe.c"

"$cc" -target "$target" -O2 -Wall -Wextra \
    -o "$bin/dylib_direct" "$src/dylib_direct.c" \
    -L"$bin" -lprobe -Wl,-rpath,@executable_path

swiftc -target "$target" -O -o "$bin/swift_hello" "$src/swift_hello.swift"
swiftc -target "$target" -O -o "$bin/swift_foundation" "$src/swift_foundation.swift"

"$cc" -target arm64e-apple-macos27.0 -O2 -Wall -Wextra -o "$bin/hello_arm64e" "$src/hello.c"

dd if="$bin/hello" of="$mal/truncated.macho" bs=16 count=1 2>/dev/null
: > "$mal/empty.bin"
printf 'not a mach-o file\n' > "$mal/text.bin"
printf '\177ELF\002\001\001\000\000\000\000\000\000\000\000\000' > "$mal/elf_stub.bin"
dd if=/dev/zero bs=1 count=48 2>/dev/null >> "$mal/elf_stub.bin"

cp "$src/xsh_smoke.xsh" "$bin/xsh_smoke.xsh"
for script in xsh_fs_workload.xsh xsh_subprocess.xsh xsh_concurrency.xsh xsh_network.xsh; do
    cp "$src/$script" "$bin/$script"
done

echo "built fixtures in $bin"
