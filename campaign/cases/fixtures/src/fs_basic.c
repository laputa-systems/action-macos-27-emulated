#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static void pr(const char *name, long v) {
    printf("%s=%ld\n", name, v);
}

int main(void) {
    umask(0);
    pr("mkdir", mkdir("d", 0755));
    int fd = open("d/f", O_CREAT | O_EXCL | O_RDWR, 0640);
    pr("open_excl", fd >= 0 ? 0 : -1);
    if (fd < 0)
        return 1;
    const char *msg = "hello\n";
    pr("write6", write(fd, msg, 6) == 6 ? 6 : -1);
    pr("fsync_file", fsync(fd));
    struct stat st;
    pr("stat_size", stat("d/f", &st) == 0 ? (long)st.st_size : -1);
    pr("stat_mode", (long)(st.st_mode & 0777));
    char buf[16] = {0};
    pr("pread6", pread(fd, buf, 6, 0) == 6 ? 6 : -1);
    printf("read_match=%d\n", memcmp(buf, msg, 6) == 0 ? 1 : 0);
    pr("ftruncate4", ftruncate(fd, 4));
    close(fd);
    pr("stat_after_trunc", stat("d/f", &st) == 0 ? (long)st.st_size : -1);
    pr("rename", rename("d/f", "d/g"));
    errno = 0;
    pr("stat_old_after_rename", stat("d/f", &st) == 0 ? 0 : -1);
    pr("stat_old_errno", errno);
    pr("symlink", symlink("g", "d/link"));
    char lb[64] = {0};
    ssize_t ln = readlink("d/link", lb, sizeof(lb) - 1);
    printf("readlink_len=%zd\n", ln);
    printf("readlink_target=%s\n", ln >= 0 ? lb : "");
    printf("lstat_is_link=%d\n", lstat("d/link", &st) == 0 && S_ISLNK(st.st_mode) ? 1 : 0);
    pr("stat_link_size", stat("d/link", &st) == 0 ? (long)st.st_size : -1);
    pr("hardlink", link("d/g", "d/hard"));
    pr("nlink_two", stat("d/g", &st) == 0 ? (long)st.st_nlink : -1);
    pr("unlink_hard", unlink("d/hard"));
    pr("nlink_one", stat("d/g", &st) == 0 ? (long)st.st_nlink : -1);
    pr("chmod", chmod("d/g", 0600));
    pr("mode_after_chmod", stat("d/g", &st) == 0 ? (long)(st.st_mode & 0777) : -1);
    int dfd = open("d", O_RDONLY | O_DIRECTORY);
    pr("open_dir", dfd >= 0 ? 0 : -1);
    if (dfd >= 0) {
        pr("fsync_dir", fsync(dfd));
        pr("mkdirat", mkdirat(dfd, "sub2", 0755));
        close(dfd);
    }
    pr("rmdir_sub2", rmdir("d/sub2"));
    pr("unlink_file", unlink("d/g"));
    pr("unlink_link", unlink("d/link"));
    pr("rmdir", rmdir("d"));
    return 0;
}
