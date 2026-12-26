#include <limits.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

int main(void) {
    char buf[PATH_MAX];
    if (!getcwd(buf, sizeof(buf))) {
        perror("getcwd");
        return 1;
    }
    printf("cwd_nonempty=%d\n", (buf[0] == '/' && strlen(buf) > 1) ? 1 : 0);
    if (mkdir("sub", 0755) != 0) {
        perror("mkdir");
        return 1;
    }
    if (chdir("sub") != 0) {
        perror("chdir");
        return 1;
    }
    if (!getcwd(buf, sizeof(buf)))
        return 1;
    size_t len = strlen(buf);
    printf("cwd_ends_with_sub=%d\n", (len >= 4 && strcmp(buf + len - 4, "/sub") == 0) ? 1 : 0);
    FILE *f = fopen("here.txt", "w");
    if (!f)
        return 1;
    fputs("x", f);
    fclose(f);
    if (chdir("/") != 0)
        return 1;
    if (!getcwd(buf, sizeof(buf)))
        return 1;
    printf("cwd_root=%s\n", buf);
    printf("relative_file_after_root_chdir_absent=%d\n", access("here.txt", F_OK) == -1 ? 1 : 0);
    return 0;
}
