#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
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

static void prepend_tools_bin(void) {
    char cwd[PATH_MAX];
    if (getcwd(cwd, sizeof cwd) == NULL) return;
    const char *old = getenv("PATH");
    char path[PATH_MAX * 2 + 64];
    int written = snprintf(path, sizeof path, "%s/tools-bin%s%s", cwd, old && old[0] ? ":" : "", old ? old : "");
    if (written <= 0 || (size_t)written >= sizeof path) return;
    setenv("PATH", path, 1);
}

int main(int argc, char **argv) {
    absolutize_compat();
    prepend_tools_bin();
    if (argc >= 3 && argv[1][0] == '-' && argv[1][1] == 'c' && argv[1][2] == '\0') {
        char *args[] = {"/bin/sh", "-c", argv[2], NULL};
        execv("/bin/sh", args);
    } else {
        char *args[] = {"/bin/sh", NULL};
        execv("/bin/sh", args);
    }
    perror("guest_shell: execv /bin/sh");
    return 127;
}
