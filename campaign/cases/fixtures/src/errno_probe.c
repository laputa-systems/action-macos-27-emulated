#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static void report(const char *name, int failed) {
    int e = errno;
    printf("%s=%s\n", name, failed ? "error" : "ok");
    printf("%s.errno=%d\n", name, failed ? e : 0);
}

int main(void) {
    umask(0);
    int fd;
    errno = 0;
    fd = open("missing-file", O_RDONLY);
    report("open_missing", fd < 0);
    if (fd >= 0)
        close(fd);

    if (mkdir("exists", 0755) != 0)
        return 1;
    errno = 0;
    report("mkdir_existing", mkdir("exists", 0755) != 0);

    if (mkdir("nonempty", 0755) != 0)
        return 1;
    FILE *f = fopen("nonempty/f", "w");
    if (!f)
        return 1;
    fputs("x", f);
    fclose(f);
    errno = 0;
    report("rmdir_nonempty", rmdir("nonempty") != 0);

    errno = 0;
    fd = open(".", O_RDWR);
    report("open_dir_write", fd < 0);
    if (fd >= 0)
        close(fd);

    f = fopen("plain", "w");
    if (!f)
        return 1;
    fputs("p", f);
    fclose(f);
    errno = 0;
    fd = open("plain/x", O_RDONLY);
    report("open_not_dir", fd < 0);
    if (fd >= 0)
        close(fd);

    if (symlink("loop_b", "loop_a") != 0)
        return 1;
    if (symlink("loop_a", "loop_b") != 0)
        return 1;
    errno = 0;
    fd = open("loop_a", O_RDONLY);
    report("open_symlink_loop", fd < 0);
    if (fd >= 0)
        close(fd);

    char longname[301];
    memset(longname, 'n', 300);
    longname[300] = '\0';
    errno = 0;
    fd = open(longname, O_RDONLY);
    report("open_name_too_long", fd < 0);
    if (fd >= 0)
        close(fd);

    errno = 0;
    ssize_t w = write(999, "x", 1);
    report("write_bad_fd", w < 0);

    errno = 0;
    report("unlink_dir", unlink("exists") != 0);

    errno = 0;
    struct stat st;
    report("stat_missing", stat("missing-stat", &st) != 0);

    errno = 0;
    report("chdir_missing", chdir("missing-dir") != 0);

    errno = 0;
    report("rename_missing", rename("missing-src", "dst") != 0);

    errno = 0;
    fd = open(".", O_RDONLY);
    char b[8];
    ssize_t n = fd >= 0 ? read(fd, b, 8) : -1;
    report("read_dir", n < 0);
    if (fd >= 0)
        close(fd);

    errno = 0;
    report("rmdir_missing", rmdir("no-such-dir") != 0);
    return 0;
}
