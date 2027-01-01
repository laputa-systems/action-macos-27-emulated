#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/xattr.h>
#include <unistd.h>

#include "compat_once.h"

/* Darwin's O_SYMLINK descriptor addresses the symlink itself for f*xattr.
   Darling implements O_SYMLINK with Linux O_PATH|O_NOFOLLOW, where the
   descriptor xattr calls fail with EBADF even though the same operation
   works through the path with XATTR_NOFOLLOW. The compat private attributes
   (ACL, birth time, exFAT marker, symlink flags) are also hidden from the
   guest xattr list. */

#define COMPAT_F_GETPATH 50
#define COMPAT_XATTR_NOFOLLOW 0x0001
#define COMPAT_PATH_MAX 1024
#define COMPAT_PRIVATE_PREFIX "com.apple.compat."

typedef ssize_t (*fgetxattr_fn)(int, const char *, void *, size_t, uint32_t, int);
typedef int (*fsetxattr_fn)(int, const char *, const void *, size_t, uint32_t, int);
typedef int (*fremovexattr_fn)(int, const char *, int);
typedef ssize_t (*getxattr_fn)(const char *, const char *, void *, size_t, uint32_t, int);
typedef int (*setxattr_fn)(const char *, const char *, const void *, size_t, uint32_t, int);
typedef int (*removexattr_fn)(const char *, const char *, int);
typedef ssize_t (*flistxattr_fn)(int, char *, size_t, int);
typedef ssize_t (*listxattr_fn)(const char *, char *, size_t, int);

static fgetxattr_fn real_fgetxattr;
static fsetxattr_fn real_fsetxattr;
static fremovexattr_fn real_fremovexattr;
static getxattr_fn real_getxattr;
static setxattr_fn real_setxattr;
static removexattr_fn real_removexattr;
static flistxattr_fn real_flistxattr;
static listxattr_fn real_listxattr;

static struct compat_once compat_xattr_once = COMPAT_ONCE_INIT;

static int compat_xattr_resolve(void) {
    if (compat_once_ready(&compat_xattr_once))
        return 0;
    fgetxattr_fn fgetxattr_symbol = (fgetxattr_fn)dlsym(RTLD_NEXT, "fgetxattr");
    fsetxattr_fn fsetxattr_symbol = (fsetxattr_fn)dlsym(RTLD_NEXT, "fsetxattr");
    fremovexattr_fn fremovexattr_symbol = (fremovexattr_fn)dlsym(RTLD_NEXT, "fremovexattr");
    getxattr_fn getxattr_symbol = (getxattr_fn)dlsym(RTLD_NEXT, "getxattr");
    setxattr_fn setxattr_symbol = (setxattr_fn)dlsym(RTLD_NEXT, "setxattr");
    removexattr_fn removexattr_symbol = (removexattr_fn)dlsym(RTLD_NEXT, "removexattr");
    flistxattr_fn flistxattr_symbol = (flistxattr_fn)dlsym(RTLD_NEXT, "flistxattr");
    listxattr_fn listxattr_symbol = (listxattr_fn)dlsym(RTLD_NEXT, "listxattr");
    if (fgetxattr_symbol == NULL || fsetxattr_symbol == NULL || fremovexattr_symbol == NULL ||
        getxattr_symbol == NULL || setxattr_symbol == NULL || removexattr_symbol == NULL ||
        flistxattr_symbol == NULL || listxattr_symbol == NULL) {
        errno = ENOSYS;
        return -1;
    }
    if (compat_once_begin(&compat_xattr_once)) {
        real_fgetxattr = fgetxattr_symbol;
        real_fsetxattr = fsetxattr_symbol;
        real_fremovexattr = fremovexattr_symbol;
        real_getxattr = getxattr_symbol;
        real_setxattr = setxattr_symbol;
        real_removexattr = removexattr_symbol;
        real_flistxattr = flistxattr_symbol;
        real_listxattr = listxattr_symbol;
        compat_once_publish(&compat_xattr_once);
    }
    return 0;
}

static int compat_fd_path(int fildes, char *path, size_t size) {
    if (size < 2) {
        errno = ENAMETOOLONG;
        return -1;
    }
    if (fcntl(fildes, COMPAT_F_GETPATH, path) == 0)
        return 0;
    int saved = errno;
    char proc[48];
    int length = snprintf(proc, sizeof proc, "/proc/self/fd/%d", fildes);
    if (length > 0 && (size_t)length < sizeof proc) {
        ssize_t got = readlink(proc, path, size - 1);
        if (got > 0 && (size_t)got < size) {
            path[got] = '\0';
            return 0;
        }
    }
    errno = saved;
    return -1;
}

static size_t compat_filter_list(char *buffer, size_t size) {
    size_t out = 0;
    size_t pos = 0;
    while (pos < size) {
        char *name = buffer + pos;
        size_t length = strnlen(name, size - pos);
        if (length == 0 || pos + length >= size)
            break;
        pos += length + 1;
        size_t prefix = sizeof(COMPAT_PRIVATE_PREFIX) - 1;
        if (length >= prefix && memcmp(name, COMPAT_PRIVATE_PREFIX, prefix) == 0)
            continue;
        if (out != pos - length - 1)
            memmove(buffer + out, name, length + 1);
        out += length + 1;
    }
    return out;
}

static ssize_t compat_list_filtered(int fildes, const char *path, char *buffer, size_t size,
                                    int options) {
    if (compat_xattr_resolve() != 0)
        return -1;
    ssize_t needed = path == NULL ? real_flistxattr(fildes, NULL, 0, options)
                                  : real_listxattr(path, NULL, 0, options);
    if (needed <= 0)
        return needed;
    char *scratch = malloc((size_t)needed + 1);
    if (scratch == NULL) {
        errno = ENOMEM;
        return -1;
    }
    ssize_t got = path == NULL
                      ? real_flistxattr(fildes, scratch, (size_t)needed + 1, options)
                      : real_listxattr(path, scratch, (size_t)needed + 1, options);
    if (got < 0) {
        int saved = errno;
        free(scratch);
        errno = saved;
        return -1;
    }
    size_t filtered = compat_filter_list(scratch, (size_t)got);
    if (buffer == NULL || size == 0) {
        free(scratch);
        return (ssize_t)filtered;
    }
    if (filtered > size) {
        free(scratch);
        errno = ERANGE;
        return -1;
    }
    memcpy(buffer, scratch, filtered);
    free(scratch);
    return (ssize_t)filtered;
}

ssize_t flistxattr(int fildes, char *namebuf, size_t size, int options) {
    return compat_list_filtered(fildes, NULL, namebuf, size, options);
}

ssize_t listxattr(const char *path, char *namebuf, size_t size, int options) {
    return compat_list_filtered(0, path, namebuf, size, options);
}

ssize_t fgetxattr(int fildes, const char *name, void *value, size_t size,
                  uint32_t position, int options) {
    if (compat_xattr_resolve() != 0)
        return -1;
    ssize_t result = real_fgetxattr(fildes, name, value, size, position, options);
    if (result >= 0 || errno != EBADF)
        return result;
    char path[COMPAT_PATH_MAX];
    if (compat_fd_path(fildes, path, sizeof path) != 0)
        return -1;
    return real_getxattr(path, name, value, size, position, options | COMPAT_XATTR_NOFOLLOW);
}

int fsetxattr(int fildes, const char *name, const void *value, size_t size,
              uint32_t position, int options) {
    if (compat_xattr_resolve() != 0)
        return -1;
    int result = real_fsetxattr(fildes, name, value, size, position, options);
    if (result == 0 || errno != EBADF)
        return result;
    char path[COMPAT_PATH_MAX];
    if (compat_fd_path(fildes, path, sizeof path) != 0)
        return -1;
    return real_setxattr(path, name, value, size, position, options | COMPAT_XATTR_NOFOLLOW);
}

int fremovexattr(int fildes, const char *name, int options) {
    if (compat_xattr_resolve() != 0)
        return -1;
    int result = real_fremovexattr(fildes, name, options);
    if (result == 0 || errno != EBADF)
        return result;
    char path[COMPAT_PATH_MAX];
    if (compat_fd_path(fildes, path, sizeof path) != 0)
        return -1;
    return real_removexattr(path, name, options | COMPAT_XATTR_NOFOLLOW);
}
