#define _XOPEN_SOURCE 600
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <termios.h>
#include <unistd.h>

static int failures;

static void check(const char *name, int ok, long observed) {
    printf("%s=%ld\n", name, observed);
    if (!ok)
        failures++;
}

int main(void) {
    int m = posix_openpt(O_RDWR | O_NOCTTY);
    check("openpt_ok", m >= 0, m >= 0 ? 1 : 0);
    if (m < 0)
        return 1;
    int gr = grantpt(m);
    check("grantpt_rc", gr == 0, gr);
    int ur = unlockpt(m);
    check("unlockpt_rc", ur == 0, ur);
    char *sn = ptsname(m);
    check("ptsname_ok", sn != NULL, sn != NULL ? 1 : 0);
    if (sn == NULL)
        return 1;

    struct termios tio;
    errno = 0;
    int mr = tcgetattr(m, &tio);
    check("master_tcgetattr_rc", mr == -1, mr);
    check("master_tcgetattr_enotty", errno == ENOTTY, errno);

    int s = open(sn, O_RDWR | O_NOCTTY);
    check("slave_open_ok", s >= 0, s >= 0 ? 1 : 0);
    if (s < 0)
        return 1;
    check("slave_isatty", isatty(s) == 1, isatty(s));
    memset(&tio, 0, sizeof(tio));
    int sr = tcgetattr(s, &tio);
    check("slave_tcgetattr_rc", sr == 0, sr);
    if (sr == 0) {
        tcflag_t want = tio.c_lflag ^ (tcflag_t)ECHO;
        tio.c_lflag = want;
        int setr = tcsetattr(s, TCSANOW, &tio);
        check("slave_tcsetattr_rc", setr == 0, setr);
        struct termios back;
        memset(&back, 0, sizeof(back));
        int getr = tcgetattr(s, &back);
        check("slave_tcgetattr_after_rc", getr == 0, getr);
        check("slave_echo_roundtrip", ((back.c_lflag & ECHO) == (want & ECHO)) ? 1 : 0,
              ((back.c_lflag & ECHO) == (want & ECHO)) ? 1 : 0);
    }

    int f = open("regular_file", O_RDONLY);
    if (f < 0) {
        check("regular_open_ok", 0, 0);
    } else {
        errno = 0;
        int fr = tcgetattr(f, &tio);
        check("regular_tcgetattr_rc", fr == -1, fr);
        check("regular_tcgetattr_enotty", errno == ENOTTY, errno);
        close(f);
    }

    int pp[2];
    if (pipe(pp) == 0) {
        errno = 0;
        int pr = tcgetattr(pp[0], &tio);
        check("pipe_tcgetattr_rc", pr == -1, pr);
        check("pipe_tcgetattr_enotty", errno == ENOTTY, errno);
        close(pp[0]);
        close(pp[1]);
    }
    int bad = dup(s);
    close(bad);
    errno = 0;
    int br = tcgetattr(bad, &tio);
    check("closed_tcgetattr_rc", br == -1, br);
    check("closed_tcgetattr_ebadf", errno == EBADF, errno);

    close(s);
    close(m);
    check("sanity_failures", failures == 0, failures);
    return failures == 0 ? 0 : 1;
}
