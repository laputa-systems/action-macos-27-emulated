#include <dlfcn.h>
#include <errno.h>
#include <stdlib.h>
#include <termios.h>
#include <unistd.h>

typedef int (*tcgetattr_fn)(int, struct termios *);

int tcgetattr(int fildes, struct termios *termios_p) {
    tcgetattr_fn real = (tcgetattr_fn)dlsym(RTLD_NEXT, "tcgetattr");
    if (real == NULL) {
        errno = ENOTTY;
        return -1;
    }
    int rc = real(fildes, termios_p);
    if (rc != 0)
        return rc;
    int saved = errno;
    char *slave = ptsname(fildes);
    errno = saved;
    if (slave != NULL) {
        errno = ENOTTY;
        return -1;
    }
    return rc;
}
