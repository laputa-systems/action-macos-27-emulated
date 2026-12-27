#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stddef.h>
#include <string.h>
#include <unistd.h>

/* Darwin exposes /dev/fd as a directory of the process's open descriptors;
   Darling maps /dev and leaves /dev/fd as a symlink, so opening that directory
   with O_NOFOLLOW fails with ENOTDIR instead of listing the descriptors. */
static int compat_is_dev_fd_directory(const char *path) {
    if (path == NULL || strncmp(path, "/dev/fd", 7) != 0)
        return 0;
    return path[7] == '\0' || (path[7] == '/' && path[8] == '\0');
}

int open(const char *path, int flags, ...) {
    static int (*real_open)(const char *, int, ...) = NULL;
    if (real_open == NULL) {
        real_open = (int (*)(const char *, int, ...))dlsym(RTLD_NEXT, "open");
        if (real_open == NULL) {
            errno = ENOSYS;
            return -1;
        }
    }
    int has_mode = (flags & O_CREAT) != 0;
    mode_t mode = 0;
    if (has_mode) {
        va_list args;
        va_start(args, flags);
        mode = (mode_t)va_arg(args, int);
        va_end(args);
    }
    if (compat_is_dev_fd_directory(path))
        flags &= ~O_NOFOLLOW;
    if (has_mode)
        return real_open(path, flags, mode);
    return real_open(path, flags);
}

int openat(int dirfd, const char *path, int flags, ...) {
    static int (*real_openat)(int, const char *, int, ...) = NULL;
    if (real_openat == NULL) {
        real_openat = (int (*)(int, const char *, int, ...))dlsym(RTLD_NEXT, "openat");
        if (real_openat == NULL) {
            errno = ENOSYS;
            return -1;
        }
    }
    int has_mode = (flags & O_CREAT) != 0;
    mode_t mode = 0;
    if (has_mode) {
        va_list args;
        va_start(args, flags);
        mode = (mode_t)va_arg(args, int);
        va_end(args);
    }
    if (compat_is_dev_fd_directory(path))
        flags &= ~O_NOFOLLOW;
    if (has_mode)
        return real_openat(dirfd, path, flags, mode);
    return real_openat(dirfd, path, flags);
}
