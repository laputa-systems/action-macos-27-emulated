#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stddef.h>
#include <string.h>
#include <termios.h>
#include <unistd.h>

typedef int (*tcgetattr_fn)(int, struct termios *);
typedef int (*isatty_fn)(int);
typedef int (*openpty_fn)(int *, int *, char *, const struct termios *, const struct winsize *);

extern int compat_tty_raw_ptsname(int, char *, size_t);

#define COMPAT_TRACK_MAX 256
#define COMPAT_NAME_MAX 64

/* Darwin reports a PTY master as a terminal, but its termios and isatty
   answers depend on whether the peer slave has been opened: before the
   first slave open the master reports ENOTTY from tcgetattr, while
   isatty(master) is 1. Darling's master always answers tcgetattr
   successfully. Track the slave devices opened in this process, including
   the pair created by openpty(). */
static char compat_opened[COMPAT_TRACK_MAX][COMPAT_NAME_MAX];
static int compat_opened_count;
static int compat_opened_lock;

static void compat_lock(void) {
    while (__atomic_exchange_n(&compat_opened_lock, 1, __ATOMIC_ACQUIRE) != 0) {
    }
}

static void compat_unlock(void) { __atomic_store_n(&compat_opened_lock, 0, __ATOMIC_RELEASE); }

static void compat_basename(const char *path, char *out, size_t size) {
    if (path == NULL || size == 0) {
        if (size > 0)
            out[0] = '\0';
        return;
    }
    const char *slash = strrchr(path, '/');
    const char *base = slash != NULL ? slash + 1 : path;
    size_t length = strlen(base);
    if (length >= size)
        length = size - 1;
    memcpy(out, base, length);
    out[length] = '\0';
}

static int compat_is_slave_path(const char *path) {
    if (path == NULL || strncmp(path, "/dev/", 5) != 0)
        return 0;
    const char *rest = path + 5;
    return strncmp(rest, "ttys", 4) == 0 || strncmp(rest, "tty", 3) == 0 ||
           strncmp(rest, "pts/", 4) == 0;
}

void compat_pty_note_open(const char *path) {
    if (!compat_is_slave_path(path))
        return;
    char name[COMPAT_NAME_MAX];
    compat_basename(path, name, sizeof name);
    if (name[0] == '\0')
        return;
    compat_lock();
    for (int i = 0; i < compat_opened_count; i++) {
        if (strcmp(compat_opened[i], name) == 0) {
            compat_unlock();
            return;
        }
    }
    if (compat_opened_count < COMPAT_TRACK_MAX) {
        memcpy(compat_opened[compat_opened_count], name, sizeof name);
        compat_opened_count++;
    }
    compat_unlock();
}

static int compat_slave_opened(const char *name) {
    if (name[0] == '\0')
        return 0;
    int found = 0;
    compat_lock();
    for (int i = 0; i < compat_opened_count; i++) {
        if (strcmp(compat_opened[i], name) == 0) {
            found = 1;
            break;
        }
    }
    compat_unlock();
    return found;
}

/* ptsname_r() answers from a stack buffer with the same ioctl; ptsname() allocates a
   per-thread buffer and creates a pthread key on first use, which is not safe when
   isatty() runs during process startup. */
static int compat_is_pty_master(int fildes, char *name, size_t size) {
    char buffer[128];
    int saved = errno;
    int rc = compat_tty_raw_ptsname(fildes, buffer, sizeof(buffer));
    errno = saved;
    if (rc != 0)
        return 0;
    if (name != NULL)
        compat_basename(buffer, name, size);
    return 1;
}

int tcgetattr(int fildes, struct termios *termios_p) {
    char name[COMPAT_NAME_MAX];
    if (compat_is_pty_master(fildes, name, sizeof name) && !compat_slave_opened(name)) {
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

int isatty(int fildes) {
    if (compat_is_pty_master(fildes, NULL, 0))
        return 1;
    isatty_fn real = (isatty_fn)dlsym(RTLD_NEXT, "isatty");
    if (real == NULL) {
        errno = ENOSYS;
        return 0;
    }
    return real(fildes);
}

int openpty(int *aprimary, int *areplica, char *name, const struct termios *termp,
            const struct winsize *winp) {
    static openpty_fn real_openpty;
    if (real_openpty == NULL) {
        real_openpty = (openpty_fn)dlsym(RTLD_NEXT, "openpty");
        if (real_openpty == NULL) {
            errno = ENOSYS;
            return -1;
        }
    }
    int rc = real_openpty(aprimary, areplica, name, termp, winp);
    if (rc == 0 && aprimary != NULL) {
        char slave[COMPAT_NAME_MAX];
        if (compat_is_pty_master(*aprimary, slave, sizeof slave) && slave[0] != '\0') {
            compat_lock();
            int present = 0;
            for (int i = 0; i < compat_opened_count; i++) {
                if (strcmp(compat_opened[i], slave) == 0) {
                    present = 1;
                    break;
                }
            }
            if (!present && compat_opened_count < COMPAT_TRACK_MAX) {
                memcpy(compat_opened[compat_opened_count], slave, sizeof slave);
                compat_opened_count++;
            }
            compat_unlock();
        }
    }
    return rc;
}
