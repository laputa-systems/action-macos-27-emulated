/* Guest launcher shim for the xsht cancellation reproducer.
 *
 * Run through runtime/loader/loader.py inside the Darling guest with
 * REPRO_GUEST_CWD set to the directory the scenario works in and, for the
 * frozen isolated_files fixtures, REPRO_GUEST_TMPDIR set to the fixture's
 * tmp directory (the tests set TMPDIR=root/tmp for the xsht child). Like
 * qualification/xsh/scripts/guest_shim.c it creates the guest-visible
 * /tmp/f4-01/xsh-src -> /Volumes/SystemRoot/tmp/f4-01/xsh-src link the XSH
 * fixtures expect, then chdirs and execs the staged Mach-O binary.
 *
 * Built with toolchain/zigcc (aarch64-macos.27.0).
 */
#include <stdio.h>
#include <stdlib.h>
#include <sys/stat.h>
#include <unistd.h>

int main(int argc, char **argv) {
    if (argc < 2) return 64;
    mkdir("/tmp/f4-01", 0755);
    symlink("/Volumes/SystemRoot/tmp/f4-01/xsh-src", "/tmp/f4-01/xsh-src");
    const char *tmpdir = getenv("REPRO_GUEST_TMPDIR");
    if (tmpdir != NULL && tmpdir[0] != '\0') {
        if (setenv("TMPDIR", tmpdir, 1) != 0) {
            perror("REPRO_GUEST_TMPDIR");
            return 65;
        }
    }
    const char *cwd = getenv("REPRO_GUEST_CWD");
    if (cwd != NULL && cwd[0] != '\0') {
        if (chdir(cwd) != 0) {
            perror("REPRO_GUEST_CWD");
            return 65;
        }
    }
    execv(argv[1], &argv[1]);
    perror(argv[1]);
    return 127;
}
