#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static void absolutize_compat(void) {
    char cwd[PATH_MAX];
    const char *inserted = getenv("DYLD_INSERT_LIBRARIES");
    if (inserted == NULL || strncmp(inserted, "./", 2) != 0) return;
    if (getcwd(cwd, sizeof cwd) == NULL) return;
    char path[PATH_MAX * 2];
    int written = snprintf(path, sizeof path, "%s/%s", cwd, inserted + 2);
    if (written <= 0 || (size_t)written >= sizeof path) return;
    setenv("DYLD_INSERT_LIBRARIES", path, 1);
    setenv("DYLD_FORCE_FLAT_NAMESPACE", "1", 1);
}

int main(int argc, char **argv) {
    if (argc < 2) return 64;
    absolutize_compat();
    mkdir("/tmp/f4-01", 0755);
    symlink("/Volumes/SystemRoot/tmp/f4-01/xsh-src", "/tmp/f4-01/xsh-src");
    if (chdir("/tmp/f4-01/xsh-src") != 0) return 65;
    execv(argv[1], &argv[1]);
    return 127;
}
