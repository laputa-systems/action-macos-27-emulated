#include <dlfcn.h>
#include <errno.h>
#include <stdlib.h>
#include <termios.h>
#include <unistd.h>

typedef int (*tcgetattr_fn)(int, struct termios *);
typedef int (*isatty_fn)(int);

static int compat_is_pty_master(int fildes) {
    int saved = errno;
    char *slave = ptsname(fildes);
    errno = saved;
    return slave != NULL;
}

int tcgetattr(int fildes, struct termios *termios_p) {
    if (compat_is_pty_master(fildes)) {
        errno = ENOTTY;
        return -1;
    }
    tcgetattr_fn real = (tcgetattr_fn)dlsym(RTLD_NEXT, "tcgetattr");
    if (real == NULL) {
        errno = ENOSYS;
        return -1;
    }
    return real(fildes, termios_p);
}

/* Darwin reports a PTY master as a tty (isatty(master) == 1) while rejecting termios
   requests on the master side. Darling's isatty depends on the guest ioctl(FIODTYPE)
   answer, which was observed to disagree with the host on GitHub-hosted runners; the
   master fd is identified directly the same way as for tcgetattr. */
int isatty(int fildes) {
    if (compat_is_pty_master(fildes))
        return 1;
    isatty_fn real = (isatty_fn)dlsym(RTLD_NEXT, "isatty");
    if (real == NULL) {
        errno = ENOSYS;
        return 0;
    }
    return real(fildes);
}
