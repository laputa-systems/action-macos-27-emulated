#include <dlfcn.h>
#include <errno.h>
#include <stdlib.h>
#include <termios.h>
#include <unistd.h>

typedef int (*tcgetattr_fn)(int, struct termios *);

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
