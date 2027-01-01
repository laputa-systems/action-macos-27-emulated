#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/xattr.h>
#include <unistd.h>

#include "compat_once.h"
#include "linuxsys.h"

extern void compat_pty_note_open(const char *path);
extern int compat_devfs_check_open(const char *path, int flags, char *out, size_t out_size);
extern int compat_fsname_check_create(const char *path, int strip_trailing_slash);

#define COMPAT_DEV_PATH_MAX 128

#define COMPAT_NAMEDFORK "/..namedfork/rsrc"
#define COMPAT_RESOURCE_FORK "com.apple.ResourceFork"
#define COMPAT_RSRC_CHUNK 262144

typedef int (*compat_openat_fn)(int, const char *, int, ...);
typedef ssize_t (*compat_fgetxattr_fn)(int, const char *, void *, size_t, uint32_t, int);

static compat_openat_fn real_openat_for_rsrc;
static compat_fgetxattr_fn real_fgetxattr_for_rsrc;
static struct compat_once compat_rsrc_once = COMPAT_ONCE_INIT;

static int compat_resource_fork_symbols(void) {
    if (compat_once_ready(&compat_rsrc_once))
        return 0;
    compat_openat_fn openat_symbol = (compat_openat_fn)dlsym(RTLD_NEXT, "openat");
    compat_fgetxattr_fn fgetxattr_symbol = (compat_fgetxattr_fn)dlsym(RTLD_NEXT, "fgetxattr");
    if (openat_symbol == NULL || fgetxattr_symbol == NULL) {
        errno = ENOSYS;
        return -1;
    }
    if (compat_once_begin(&compat_rsrc_once)) {
        real_openat_for_rsrc = openat_symbol;
        real_fgetxattr_for_rsrc = fgetxattr_symbol;
        compat_once_publish(&compat_rsrc_once);
    }
    return 0;
}

static int compat_open_resource_fork(int dirfd, const char *prefix) {
    if (compat_resource_fork_symbols() != 0)
        return -1;
    int source = real_openat_for_rsrc(dirfd, prefix, O_RDONLY | O_CLOEXEC, 0);
    if (source < 0)
        return -1;
    ssize_t length = real_fgetxattr_for_rsrc(source, COMPAT_RESOURCE_FORK, NULL, 0, 0, 0);
    if (length < 0) {
        int saved = errno;
        close(source);
        errno = saved;
        return -1;
    }
    char scratch[] = "/tmp/.compat-rsrc-XXXXXX";
    int out = mkstemp(scratch);
    if (out < 0) {
        int saved = errno;
        close(source);
        errno = saved;
        return -1;
    }
    unlink(scratch);
    char *buffer = malloc(COMPAT_RSRC_CHUNK);
    if (buffer == NULL) {
        close(source);
        close(out);
        errno = ENOMEM;
        return -1;
    }
    ssize_t offset = 0;
    int ok = 1;
    while (offset < length) {
        size_t wanted = (size_t)(length - offset);
        if (wanted > COMPAT_RSRC_CHUNK)
            wanted = COMPAT_RSRC_CHUNK;
        ssize_t got = real_fgetxattr_for_rsrc(source, COMPAT_RESOURCE_FORK, buffer, wanted,
                                              (uint32_t)offset, 0);
        if (got <= 0) {
            if (got == 0)
                errno = EIO;
            ok = 0;
            break;
        }
        ssize_t written = 0;
        while (written < got) {
            ssize_t put = write(out, buffer + written, (size_t)(got - written));
            if (put < 0) {
                if (errno == EINTR)
                    continue;
                ok = 0;
                break;
            }
            written += put;
        }
        if (!ok)
            break;
        offset += got;
    }
    int saved = errno;
    free(buffer);
    close(source);
    if (!ok) {
        close(out);
        errno = saved;
        return -1;
    }
    if (lseek(out, 0, SEEK_SET) < 0) {
        saved = errno;
        close(out);
        errno = saved;
        return -1;
    }
    return out;
}

static int compat_namedfork_split(const char *path, size_t suffix_length, char *prefix,
                                  size_t size) {
    if (path == NULL)
        return 0;
    size_t length = strlen(path);
    if (length <= suffix_length)
        return 0;
    if (memcmp(path + length - suffix_length, COMPAT_NAMEDFORK, suffix_length) != 0)
        return 0;
    size_t prefix_length = length - suffix_length;
    if (prefix_length == 0 || prefix_length >= size)
        return 0;
    memcpy(prefix, path, prefix_length);
    prefix[prefix_length] = '\0';
    return 1;
}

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
    if ((flags & (O_CREAT | O_DIRECTORY)) == O_CREAT &&
        compat_fsname_check_create(path, 0) != 0)
        return -1;
    char rsrc_prefix[1024];
    if (compat_namedfork_split(path, sizeof COMPAT_NAMEDFORK - 1, rsrc_prefix,
                               sizeof rsrc_prefix))
        return compat_open_resource_fork(AT_FDCWD, rsrc_prefix);
    char dev_path[COMPAT_DEV_PATH_MAX];
    int dev = compat_devfs_check_open(path, flags, dev_path, sizeof dev_path);
    if (dev < 0)
        return -1;
    const char *target = dev > 0 ? dev_path : path;
    compat_pty_note_open(target);
    if (compat_is_dev_fd_directory(target))
        flags &= ~O_NOFOLLOW;
    if (has_mode)
        return real_open(target, flags, mode);
    return real_open(target, flags);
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
    if ((flags & (O_CREAT | O_DIRECTORY)) == O_CREAT &&
        compat_fsname_check_create(path, 0) != 0)
        return -1;
    char rsrc_prefix[1024];
    if (compat_namedfork_split(path, sizeof COMPAT_NAMEDFORK - 1, rsrc_prefix,
                               sizeof rsrc_prefix))
        return compat_open_resource_fork(dirfd, rsrc_prefix);
    char dev_path[COMPAT_DEV_PATH_MAX];
    int dev = compat_devfs_check_open(path, flags, dev_path, sizeof dev_path);
    if (dev < 0)
        return -1;
    const char *target = dev > 0 ? dev_path : path;
    compat_pty_note_open(target);
    if (compat_is_dev_fd_directory(target))
        flags &= ~O_NOFOLLOW;
    int result = has_mode ? real_openat(dirfd, target, flags, mode)
                          : real_openat(dirfd, target, flags);
    if (result < 0 && dirfd >= 0 && target != NULL && target[0] != '/' &&
        (errno == ENOENT || errno == ENAMETOOLONG)) {
        int saved = errno;
#if defined(__aarch64__) || defined(__arm64__)
        int fallback = compat_linux_openat(dirfd, target, flags, has_mode ? (int)mode : 0);
        if (fallback >= 0)
            return fallback;
#endif
        errno = saved;
    }
    return result;
}

int mkdir(const char *path, mode_t mode) {
    static int (*real_mkdir)(const char *, mode_t) = NULL;
    if (real_mkdir == NULL) {
        real_mkdir = (int (*)(const char *, mode_t))dlsym(RTLD_NEXT, "mkdir");
        if (real_mkdir == NULL) {
            errno = ENOSYS;
            return -1;
        }
    }
    if (compat_fsname_check_create(path, 1) != 0)
        return -1;
    return real_mkdir(path, mode);
}

int mkdirat(int dirfd, const char *path, mode_t mode) {
    static int (*real_mkdirat)(int, const char *, mode_t) = NULL;
    if (real_mkdirat == NULL) {
        real_mkdirat = (int (*)(int, const char *, mode_t))dlsym(RTLD_NEXT, "mkdirat");
        if (real_mkdirat == NULL) {
            errno = ENOSYS;
            return -1;
        }
    }
    if (compat_fsname_check_create(path, 1) != 0)
        return -1;
    int result = real_mkdirat(dirfd, path, mode);
    if (result < 0 && dirfd >= 0 && path != NULL && path[0] != '/' &&
        (errno == ENOENT || errno == ENAMETOOLONG)) {
        int saved = errno;
#if defined(__aarch64__) || defined(__arm64__)
        int fallback = compat_linux_mkdirat(dirfd, path, (int)mode);
        if (fallback == 0)
            return 0;
#endif
        errno = saved;
    }
    return result;
}
