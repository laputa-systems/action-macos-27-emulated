#define _XOPEN_SOURCE 600
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <termios.h>
#include <unistd.h>

static void report(const char *label, int fd) {
    int v = -1;
    errno = 0;
    int r = ioctl(fd, FIODTYPE, &v);
    int e1 = errno;
    struct termios t;
    errno = 0;
    int tg = tcgetattr(fd, &t);
    int e2 = errno;
    struct stat st;
    int ischr = (fstat(fd, &st) == 0 && S_ISCHR(st.st_mode)) ? 1 : 0;
    printf("%s fiodtype_r=%d fiodtype_errno=%d fiodtype_v=%d tcgetattr_r=%d tcgetattr_errno=%d ischr=%d isatty=%d\n",
           label, r, e1, v, tg, e2, ischr, isatty(fd));
}

int main(void) {
    int m = posix_openpt(O_RDWR | O_NOCTTY);
    grantpt(m);
    unlockpt(m);
    report("master", m);
    const char *sn = ptsname(m);
    int s = open(sn, O_RDWR | O_NOCTTY);
    report("slave", s);
    int nul = open("/dev/null", O_RDONLY);
    report("devnull", nul);
    int f = open("/etc/hosts", O_RDONLY);
    report("file", f);
    int p[2];
    pipe(p);
    report("pipe", p[0]);
    return 0;
}
