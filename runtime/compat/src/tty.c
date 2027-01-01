#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

/* Darwin's /dev is devfs: PTY slaves are named /dev/ttysNNN, and the Linux
   devtmpfs nodes that devfs does not carry (/dev/full, /dev/shm, /dev/mqueue,
   /dev/core) and /dev/pts do not exist. Darling exposes the host Linux /dev
   instead, so present the Darwin PTY names and report the Linux-only nodes as
   Darwin's devfs does: absent (ENOENT), with node creation refused (EPERM).
   The PTY number is the Linux devpts index zero-padded to three digits, the
   shape of Darwin's /dev/ttysNNN names. */

#define COMPAT_TTY_NAME_MAX 128

typedef int (*ptsname_r_fn)(int, char *, size_t);
typedef int (*ttyname_r_fn)(int, char *, size_t);

static ptsname_r_fn compat_raw_ptsname_r;
static ttyname_r_fn compat_raw_ttyname_r;

static int compat_tty_resolve_ptsname(void) {
    if (compat_raw_ptsname_r == NULL) {
        compat_raw_ptsname_r = (ptsname_r_fn)dlsym(RTLD_NEXT, "ptsname_r");
        if (compat_raw_ptsname_r == NULL) {
            errno = ENOSYS;
            return -1;
        }
    }
    return 0;
}

static int compat_tty_resolve_ttyname(void) {
    if (compat_raw_ttyname_r == NULL) {
        compat_raw_ttyname_r = (ttyname_r_fn)dlsym(RTLD_NEXT, "ttyname_r");
        if (compat_raw_ttyname_r == NULL) {
            errno = ENOSYS;
            return -1;
        }
    }
    return 0;
}

/* Parses the decimal digits after a fixed prefix, rejecting anything else. */
static int compat_tty_number(const char *digits, unsigned long *number) {
    size_t length = strlen(digits);
    if (length == 0 || length > 9)
        return 0;
    unsigned long value = 0;
    for (size_t i = 0; i < length; i++) {
        if (digits[i] < '0' || digits[i] > '9')
            return 0;
        value = value * 10 + (unsigned long)(digits[i] - '0');
    }
    *number = value;
    return 1;
}

/* "/dev/pts/<n>" (the Linux devpts name) becomes Darwin's "/dev/ttysNNN". */
static int compat_ttys_from_pts(const char *source, char *destination, size_t size) {
    static const char prefix[] = "/dev/pts/";
    if (source == NULL || strncmp(source, prefix, sizeof prefix - 1) != 0)
        return 0;
    unsigned long number;
    if (!compat_tty_number(source + sizeof prefix - 1, &number))
        return 0;
    int written = snprintf(destination, size, "/dev/ttys%03lu", number);
    if (written < 0 || (size_t)written >= size)
        return 0;
    return 1;
}

/* "/dev/ttysNNN" becomes the Linux devpts name "/dev/pts/<n>". */
static int compat_pts_from_ttys(const char *path, char *out, size_t size) {
    static const char prefix[] = "/dev/ttys";
    if (path == NULL || strncmp(path, prefix, sizeof prefix - 1) != 0)
        return 0;
    unsigned long number;
    if (!compat_tty_number(path + sizeof prefix - 1, &number))
        return 0;
    int written = snprintf(out, size, "/dev/pts/%lu", number);
    if (written < 0 || (size_t)written >= size)
        return 0;
    return 1;
}

/* Checks an open path against the Darwin /dev view. Returns 0 to pass the path
   through, 1 when `out` holds the translated path, and -1 with errno set when
   Darwin's devfs would refuse the open. */
int compat_devfs_check_open(const char *path, int flags, char *out, size_t out_size) {
    static const char *const absent_nodes[] = {"full", "shm", "mqueue", "core"};
    if (path == NULL || strncmp(path, "/dev/", 5) != 0)
        return 0;
    if (compat_pts_from_ttys(path, out, out_size))
        return 1;
    const char *name = path + 5;
    const char *slash = strchr(name, '/');
    size_t name_length = slash != NULL ? (size_t)(slash - name) : strlen(name);
    for (size_t i = 0; i < sizeof absent_nodes / sizeof absent_nodes[0]; i++) {
        const char *node = absent_nodes[i];
        if (strlen(node) != name_length || memcmp(name, node, name_length) != 0)
            continue;
        if (slash == NULL && (flags & O_CREAT) != 0) {
            errno = EPERM;
            return -1;
        }
        errno = ENOENT;
        return -1;
    }
    return 0;
}

/* Checks a metadata path (stat, lstat, fstatat, access) against the same
   Darwin /dev view: the Linux-only nodes are absent (ENOENT) and
   /dev/ttysNNN resolves to the devpts node like open() does. Returns 0 to
   pass the path through, 1 with the translated path in `out`, and -1 with
   errno set when devfs reports the node absent. */
int compat_devfs_check_meta(const char *path, char *out, size_t out_size) {
    static const char *const absent_nodes[] = {"full", "shm", "mqueue", "core"};
    if (path == NULL || strncmp(path, "/dev/", 5) != 0)
        return 0;
    if (compat_pts_from_ttys(path, out, out_size))
        return 1;
    const char *name = path + 5;
    const char *slash = strchr(name, '/');
    size_t name_length = slash != NULL ? (size_t)(slash - name) : strlen(name);
    for (size_t i = 0; i < sizeof absent_nodes / sizeof absent_nodes[0]; i++) {
        const char *node = absent_nodes[i];
        if (strlen(node) != name_length || memcmp(name, node, name_length) != 0)
            continue;
        errno = ENOENT;
        return -1;
    }
    return 0;
}

/* Raw devpts name for the compat PTY tracking in termios.c, which keys open
   slaves by the Linux name regardless of the Darwin name presented above. */
int compat_tty_raw_ptsname(int fildes, char *buffer, size_t size) {
    if (compat_tty_resolve_ptsname() != 0)
        return -1;
    return compat_raw_ptsname_r(fildes, buffer, size);
}

char *ttyname(int fildes) {
    static __thread char name[COMPAT_TTY_NAME_MAX];
    if (compat_tty_resolve_ttyname() != 0)
        return NULL;
    char raw[COMPAT_TTY_NAME_MAX];
    int rc = compat_raw_ttyname_r(fildes, raw, sizeof raw);
    if (rc != 0) {
        if (rc > 0)
            errno = rc;
        return NULL;
    }
    if (!compat_ttys_from_pts(raw, name, sizeof name)) {
        if (strlen(raw) >= sizeof name) {
            errno = ERANGE;
            return NULL;
        }
        memcpy(name, raw, strlen(raw) + 1);
    }
    return name;
}

int ttyname_r(int fildes, char *buffer, size_t size) {
    if (compat_tty_resolve_ttyname() != 0)
        return errno;
    int rc = compat_raw_ttyname_r(fildes, buffer, size);
    if (rc != 0)
        return rc;
    char converted[COMPAT_TTY_NAME_MAX];
    if (compat_ttys_from_pts(buffer, converted, sizeof converted)) {
        if (strlen(converted) >= size)
            return ERANGE;
        memcpy(buffer, converted, strlen(converted) + 1);
    }
    return 0;
}

char *ptsname(int fildes) {
    static __thread char name[COMPAT_TTY_NAME_MAX];
    if (compat_tty_resolve_ptsname() != 0)
        return NULL;
    char raw[COMPAT_TTY_NAME_MAX];
    int rc = compat_raw_ptsname_r(fildes, raw, sizeof raw);
    if (rc != 0) {
        if (rc > 0)
            errno = rc;
        return NULL;
    }
    if (!compat_ttys_from_pts(raw, name, sizeof name)) {
        if (strlen(raw) >= sizeof name) {
            errno = ERANGE;
            return NULL;
        }
        memcpy(name, raw, strlen(raw) + 1);
    }
    return name;
}

int ptsname_r(int fildes, char *buffer, size_t size) {
    if (compat_tty_resolve_ptsname() != 0)
        return errno;
    char raw[COMPAT_TTY_NAME_MAX];
    int rc = compat_raw_ptsname_r(fildes, raw, sizeof raw);
    if (rc != 0)
        return rc;
    char converted[COMPAT_TTY_NAME_MAX];
    if (!compat_ttys_from_pts(raw, converted, sizeof converted)) {
        if (strlen(raw) >= size)
            return ERANGE;
        memcpy(buffer, raw, strlen(raw) + 1);
        return 0;
    }
    if (strlen(converted) >= size)
        return ERANGE;
    memcpy(buffer, converted, strlen(converted) + 1);
    return 0;
}
