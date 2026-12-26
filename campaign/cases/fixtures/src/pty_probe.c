#define _XOPEN_SOURCE 600
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <termios.h>
#include <unistd.h>

int main(void) {
    alarm(10);
    errno = 0;
    int m = posix_openpt(O_RDWR | O_NOCTTY);
    printf("posix_openpt=%d\n", m >= 0 ? 0 : -1);
    if (m < 0) {
        printf("posix_openpt_errno=%d\n", errno);
        return 1;
    }
    printf("grantpt=%d\n", grantpt(m));
    printf("unlockpt=%d\n", unlockpt(m));
    char *sn = ptsname(m);
    printf("ptsname_ok=%d\n", sn != NULL ? 1 : 0);
    if (!sn)
        return 1;
    struct termios tio;
    printf("tcgetattr_master=%d\n", tcgetattr(m, &tio));
    printf("isatty_master=%d\n", isatty(m));
    fflush(NULL);
    pid_t p = fork();
    if (p < 0)
        return 1;
    if (p == 0) {
        close(m);
        setsid();
        int s = open(sn, O_RDWR | O_NOCTTY);
        if (s < 0)
            _exit(2);
        dup2(s, 0);
        dup2(s, 1);
        dup2(s, 2);
        if (s > 2)
            close(s);
        struct termios ct;
        int tr = tcgetattr(0, &ct);
        printf("child_isatty=%d\n", isatty(0));
        printf("child_tcgetattr=%d\n", tr);
        printf("child_tty_output\n");
        fflush(stdout);
        _exit(0);
    }
    char buf[512];
    size_t got = 0;
    for (;;) {
        ssize_t n = read(m, buf + got, sizeof(buf) - 1 - got);
        if (n <= 0)
            break;
        got += (size_t)n;
        buf[got] = '\0';
        if (strstr(buf, "child_tty_output\n") != NULL)
            break;
        if (got >= sizeof(buf) - 1)
            break;
    }
    int st = 0;
    waitpid(p, &st, 0);
    buf[got] = '\0';
    printf("pty_read_positive=%d\n", got > 0 ? 1 : 0);
    printf("pty_contains_child_output=%d\n", strstr(buf, "child_tty_output") != NULL ? 1 : 0);
    printf("pty_child_exited=%d\n", WIFEXITED(st) ? 1 : 0);
    printf("pty_child_status=%d\n", WIFEXITED(st) ? WEXITSTATUS(st) : -1);
    close(m);
    return 0;
}
