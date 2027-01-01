#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/attr.h>
#include <sys/stat.h>
#include <sys/xattr.h>
#include <time.h>
#include <unistd.h>

#include "compat_once.h"
#include "linuxsys.h"

/* Two Darwin metadata behaviors Darling does not emulate on a Linux host:
   1. st_birthtime follows an mtime set earlier than the current creation
      time, and fsetattrlist(ATTR_CMN_CRTIME) stores the creation time.
   2. A symlink carries BSD flags (st_flags, chflags -h / lchflags). Darwin
      stores them in the symlink's vnode; Linux user xattrs cannot be set on
      a symlink, so the flags live in a private attribute on the link's
      parent directory, keyed by the link name. */

#define COMPAT_BIRTHTIME_XATTR "com.apple.compat.birthtime"
#define COMPAT_SYMFLAGS_PREFIX "com.apple.compat.symflags."
#define COMPAT_XATTR_NOFOLLOW 0x0001
#define COMPAT_F_GETPATH 50
#define COMPAT_PATH_MAX 1024
#define COMPAT_ALLOWED_LOWER_CRTIME 0x1ffu

struct compat_birthtime_record {
    int64_t seconds;
    int32_t nanoseconds;
    int32_t reserved;
};

typedef int (*stat_fn)(const char *, struct stat *);
typedef int (*lstat_fn)(const char *, struct stat *);
typedef int (*fstat_fn)(int, struct stat *);
typedef int (*fstatat_fn)(int, const char *, struct stat *, int);
typedef int (*futimens_fn)(int, const struct timespec *);
typedef int (*utimensat_fn)(int, const char *, const struct timespec *, int);
typedef int (*fsetattrlist_fn)(int, void *, void *, size_t, unsigned int);
typedef int (*lchflags_fn)(const char *, unsigned int);
typedef int (*fchflags_fn)(int, unsigned int);
typedef ssize_t (*fgetxattr_fn)(int, const char *, void *, size_t, uint32_t, int);
typedef int (*fsetxattr_fn)(int, const char *, const void *, size_t, uint32_t, int);
typedef ssize_t (*getxattr_fn)(const char *, const char *, void *, size_t, uint32_t, int);
typedef int (*setxattr_fn)(const char *, const char *, const void *, size_t, uint32_t, int);
typedef int (*removexattr_fn)(const char *, const char *, int);
typedef ssize_t (*readlink_fn)(const char *, char *, size_t);

static stat_fn real_stat;
static lstat_fn real_lstat;
static fstat_fn real_fstat;
static fstatat_fn real_fstatat;
static futimens_fn real_futimens;
static utimensat_fn real_utimensat;
static fsetattrlist_fn real_fsetattrlist;
static lchflags_fn real_lchflags;
static fchflags_fn real_fchflags;
static fgetxattr_fn real_fgetxattr;
static fsetxattr_fn real_fsetxattr;
static getxattr_fn real_getxattr;
static setxattr_fn real_setxattr;
static removexattr_fn real_removexattr;
static readlink_fn real_readlink;

static struct compat_once compat_meta_once = COMPAT_ONCE_INIT;

static int compat_meta_resolve(void) {
    if (compat_once_ready(&compat_meta_once))
        return 0;
    stat_fn stat_symbol = (stat_fn)dlsym(RTLD_NEXT, "stat");
    lstat_fn lstat_symbol = (lstat_fn)dlsym(RTLD_NEXT, "lstat");
    fstat_fn fstat_symbol = (fstat_fn)dlsym(RTLD_NEXT, "fstat");
    fstatat_fn fstatat_symbol = (fstatat_fn)dlsym(RTLD_NEXT, "fstatat");
    futimens_fn futimens_symbol = (futimens_fn)dlsym(RTLD_NEXT, "futimens");
    utimensat_fn utimensat_symbol = (utimensat_fn)dlsym(RTLD_NEXT, "utimensat");
    fsetattrlist_fn fsetattrlist_symbol = (fsetattrlist_fn)dlsym(RTLD_NEXT, "fsetattrlist");
    lchflags_fn lchflags_symbol = (lchflags_fn)dlsym(RTLD_NEXT, "lchflags");
    fchflags_fn fchflags_symbol = (fchflags_fn)dlsym(RTLD_NEXT, "fchflags");
    fgetxattr_fn fgetxattr_symbol = (fgetxattr_fn)dlsym(RTLD_NEXT, "fgetxattr");
    fsetxattr_fn fsetxattr_symbol = (fsetxattr_fn)dlsym(RTLD_NEXT, "fsetxattr");
    getxattr_fn getxattr_symbol = (getxattr_fn)dlsym(RTLD_NEXT, "getxattr");
    setxattr_fn setxattr_symbol = (setxattr_fn)dlsym(RTLD_NEXT, "setxattr");
    removexattr_fn removexattr_symbol = (removexattr_fn)dlsym(RTLD_NEXT, "removexattr");
    readlink_fn readlink_symbol = (readlink_fn)dlsym(RTLD_NEXT, "readlink");
    if (stat_symbol == NULL || lstat_symbol == NULL || fstat_symbol == NULL ||
        fstatat_symbol == NULL || futimens_symbol == NULL || utimensat_symbol == NULL ||
        fsetattrlist_symbol == NULL || lchflags_symbol == NULL || fchflags_symbol == NULL ||
        fgetxattr_symbol == NULL || fsetxattr_symbol == NULL || getxattr_symbol == NULL ||
        setxattr_symbol == NULL || removexattr_symbol == NULL || readlink_symbol == NULL) {
        errno = ENOSYS;
        return -1;
    }
    if (compat_once_begin(&compat_meta_once)) {
        real_stat = stat_symbol;
        real_lstat = lstat_symbol;
        real_fstat = fstat_symbol;
        real_fstatat = fstatat_symbol;
        real_futimens = futimens_symbol;
        real_utimensat = utimensat_symbol;
        real_fsetattrlist = fsetattrlist_symbol;
        real_lchflags = lchflags_symbol;
        real_fchflags = fchflags_symbol;
        real_fgetxattr = fgetxattr_symbol;
        real_fsetxattr = fsetxattr_symbol;
        real_getxattr = getxattr_symbol;
        real_setxattr = setxattr_symbol;
        real_removexattr = removexattr_symbol;
        real_readlink = readlink_symbol;
        compat_once_publish(&compat_meta_once);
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
    char proc[48];
    int length = snprintf(proc, sizeof proc, "/proc/self/fd/%d", fildes);
    if (length > 0 && (size_t)length < sizeof proc) {
        ssize_t got = real_readlink(proc, path, size - 1);
        if (got > 0 && (size_t)got < size) {
            path[got] = '\0';
            return 0;
        }
    }
    return -1;
}

static int compat_split_path(const char *path, char *parent, size_t psize, char *name,
                             size_t nsize) {
    if (path == NULL || path[0] == '\0')
        return -1;
    size_t length = strlen(path);
    while (length > 1 && path[length - 1] == '/')
        length--;
    const char *slash = NULL;
    for (size_t i = length; i > 0; i--) {
        if (path[i - 1] == '/') {
            slash = path + (i - 1);
            break;
        }
    }
    const char *base = slash != NULL ? slash + 1 : path;
    size_t name_len = (size_t)(path + length - base);
    if (name_len == 0 || name_len >= nsize)
        return -1;
    memcpy(name, base, name_len);
    name[name_len] = '\0';
    if (slash == NULL) {
        if (psize < 2)
            return -1;
        parent[0] = '.';
        parent[1] = '\0';
    } else {
        size_t parent_len = (size_t)(slash - path);
        if (parent_len == 0)
            parent_len = 1;
        if (parent_len >= psize)
            return -1;
        memcpy(parent, path, parent_len);
        parent[parent_len] = '\0';
    }
    return 0;
}

static int compat_symflags_key(const char *name, char *key, size_t size) {
    static const char hex[] = "0123456789abcdef";
    size_t prefix = sizeof(COMPAT_SYMFLAGS_PREFIX) - 1;
    if (size <= prefix + 2)
        return -1;
    memcpy(key, COMPAT_SYMFLAGS_PREFIX, prefix);
    size_t name_len = strlen(name);
    if (prefix + name_len * 2 + 1 > size) {
        uint64_t hash = 1469598103934665603ULL;
        for (size_t i = 0; i < name_len; i++) {
            hash ^= (unsigned char)name[i];
            hash *= 1099511628211ULL;
        }
        int written = snprintf(key + prefix, size - prefix, "h%016llx",
                               (unsigned long long)hash);
        return written > 0 ? 0 : -1;
    }
    for (size_t i = 0; i < name_len; i++) {
        unsigned char byte = (unsigned char)name[i];
        key[prefix + i * 2] = hex[byte >> 4];
        key[prefix + i * 2 + 1] = hex[byte & 0xf];
    }
    key[prefix + name_len * 2] = '\0';
    return 0;
}

static int compat_symflags_path_set(const char *path, uint32_t flags) {
    if (compat_meta_resolve() != 0)
        return -1;
    char parent[COMPAT_PATH_MAX];
    char name[256];
    char key[256];
    if (compat_split_path(path, parent, sizeof parent, name, sizeof name) != 0 ||
        compat_symflags_key(name, key, sizeof key) != 0) {
        errno = ENAMETOOLONG;
        return -1;
    }
    if (flags == 0) {
        if (real_removexattr(parent, key, 0) == 0)
            return 0;
        if (errno == ENOATTR || errno == ENOENT || errno == ENODATA || errno == ENOTSUP ||
            errno == EOPNOTSUPP)
            return 0;
        return -1;
    }
    return real_setxattr(parent, key, &flags, sizeof flags, 0, 0);
}

static uint32_t compat_symflags_path_get(const char *path) {
    if (compat_meta_resolve() != 0)
        return 0;
    char parent[COMPAT_PATH_MAX];
    char name[256];
    char key[256];
    if (compat_split_path(path, parent, sizeof parent, name, sizeof name) != 0 ||
        compat_symflags_key(name, key, sizeof key) != 0)
        return 0;
    uint32_t flags = 0;
    ssize_t got = real_getxattr(parent, key, &flags, sizeof flags, 0, 0);
    if (got != (ssize_t)sizeof flags)
        return 0;
    return flags;
}

static int compat_symflags_fd_set(int fildes, uint32_t flags) {
    char path[COMPAT_PATH_MAX];
    if (compat_fd_path(fildes, path, sizeof path) != 0)
        return -1;
    return compat_symflags_path_set(path, flags);
}

static uint32_t compat_symflags_fd_get(int fildes) {
    char path[COMPAT_PATH_MAX];
    if (compat_fd_path(fildes, path, sizeof path) != 0)
        return 0;
    return compat_symflags_path_get(path);
}

static void compat_birthtime_apply_fd(int fildes, struct stat *buffer) {
    if (compat_meta_resolve() != 0)
        return;
    struct compat_birthtime_record record;
    ssize_t got = real_fgetxattr(fildes, COMPAT_BIRTHTIME_XATTR, &record, sizeof record, 0, 0);
    if (got == (ssize_t)sizeof record)
        buffer->st_birthtimespec.tv_sec = record.seconds;
    if (got == (ssize_t)sizeof record)
        buffer->st_birthtimespec.tv_nsec = record.nanoseconds;
    if (S_ISLNK(buffer->st_mode))
        buffer->st_flags = compat_symflags_fd_get(fildes);
}

static void compat_birthtime_apply_path(const char *path, int nofollow, struct stat *buffer) {
    if (compat_meta_resolve() != 0)
        return;
    int options = nofollow ? COMPAT_XATTR_NOFOLLOW : 0;
    struct compat_birthtime_record record;
    ssize_t got = real_getxattr(path, COMPAT_BIRTHTIME_XATTR, &record, sizeof record, 0, options);
    if (got == (ssize_t)sizeof record) {
        buffer->st_birthtimespec.tv_sec = record.seconds;
        buffer->st_birthtimespec.tv_nsec = record.nanoseconds;
    }
    if (S_ISLNK(buffer->st_mode))
        buffer->st_flags = compat_symflags_path_get(path);
}

static int compat_birthtime_set_fd(int fildes, const struct timespec *birth) {
    if (compat_meta_resolve() != 0)
        return -1;
    struct stat status;
    if (real_fstat != NULL && real_fstat(fildes, &status) == 0 && S_ISLNK(status.st_mode))
        return 0;
    struct compat_birthtime_record record;
    record.seconds = birth->tv_sec;
    record.nanoseconds = (int32_t)birth->tv_nsec;
    record.reserved = 0;
    int result = real_fsetxattr(fildes, COMPAT_BIRTHTIME_XATTR, &record, sizeof record, 0, 0);
    if (result != 0 && errno == EBADF) {
        char path[COMPAT_PATH_MAX];
        if (compat_fd_path(fildes, path, sizeof path) == 0)
            result = real_setxattr(path, COMPAT_BIRTHTIME_XATTR, &record, sizeof record, 0,
                                   COMPAT_XATTR_NOFOLLOW);
    }
    return result;
}

static int compat_birthtime_set_path(const char *path, const struct timespec *birth, int nofollow) {
    if (compat_meta_resolve() != 0)
        return -1;
    struct compat_birthtime_record record;
    record.seconds = birth->tv_sec;
    record.nanoseconds = (int32_t)birth->tv_nsec;
    record.reserved = 0;
    return real_setxattr(path, COMPAT_BIRTHTIME_XATTR, &record, sizeof record, 0,
                         nofollow ? COMPAT_XATTR_NOFOLLOW : 0);
}

static struct timespec compat_birthtime_current_fd(int fildes, int *known) {
    struct timespec result = {0, 0};
    *known = 0;
    struct compat_birthtime_record record;
    if (real_fgetxattr(fildes, COMPAT_BIRTHTIME_XATTR, &record, sizeof record, 0, 0) ==
        (ssize_t)sizeof record) {
        result.tv_sec = record.seconds;
        result.tv_nsec = record.nanoseconds;
        *known = 1;
        return result;
    }
    struct stat status;
    if (real_fstat(fildes, &status) == 0 && status.st_birthtimespec.tv_sec != 0) {
        result = status.st_birthtimespec;
        *known = 1;
    }
    return result;
}

int futimens(int fildes, const struct timespec times[2]) {
    if (compat_meta_resolve() != 0) {
        errno = ENOSYS;
        return -1;
    }
    int saved_errno = errno;
    int result = real_futimens(fildes, times);
    if (result != 0 && errno == EBADF) {
        char path[COMPAT_PATH_MAX];
        if (compat_fd_path(fildes, path, sizeof path) == 0)
            result = real_utimensat(AT_FDCWD, path, times, AT_SYMLINK_NOFOLLOW);
    }
    if (result != 0 || times == NULL) {
        if (result == 0)
            errno = saved_errno;
        return result;
    }
    if (times[1].tv_nsec == UTIME_OMIT || times[1].tv_nsec == UTIME_NOW) {
        errno = saved_errno;
        return result;
    }
    struct stat status;
    if (real_fstat(fildes, &status) == 0 && S_ISLNK(status.st_mode)) {
        errno = saved_errno;
        return result;
    }
    int known = 0;
    struct timespec current = compat_birthtime_current_fd(fildes, &known);
    int earlier = !known || times[1].tv_sec < current.tv_sec ||
                  (times[1].tv_sec == current.tv_sec && times[1].tv_nsec < current.tv_nsec);
    if (earlier) {
        if (compat_birthtime_set_fd(fildes, &times[1]) != 0) {
            char path[COMPAT_PATH_MAX];
            if (compat_fd_path(fildes, path, sizeof path) == 0)
                (void)compat_birthtime_set_path(path, &times[1], 1);
        }
    }
    errno = saved_errno;
    return result;
}

int fsetattrlist(int fildes, void *attrlist, void *attributebuf, size_t attrsize,
                 unsigned int options) {
    if (compat_meta_resolve() != 0) {
        errno = ENOSYS;
        return -1;
    }
    int saved_errno = errno;
    struct attrlist *list = (struct attrlist *)attrlist;
    int sets_birth = list != NULL && (list->commonattr & ATTR_CMN_CRTIME) != 0 &&
                     (list->commonattr & COMPAT_ALLOWED_LOWER_CRTIME) == 0 &&
                     attributebuf != NULL && attrsize >= sizeof(struct timespec);
    struct timespec birth = {0, 0};
    if (sets_birth)
        memcpy(&birth, attributebuf, sizeof birth);
    int result = real_fsetattrlist(fildes, attrlist, attributebuf, attrsize, options);
    int call_errno = result != 0 ? errno : 0;
    if (!sets_birth) {
        if (result == 0)
            errno = saved_errno;
        return result;
    }
    struct stat status;
    if (real_fstat(fildes, &status) == 0 && S_ISLNK(status.st_mode)) {
        if (result == 0)
            errno = saved_errno;
        return result;
    }
    if (compat_birthtime_set_fd(fildes, &birth) != 0) {
        char path[COMPAT_PATH_MAX];
        if (compat_fd_path(fildes, path, sizeof path) == 0)
            (void)compat_birthtime_set_path(path, &birth, 1);
    }
    if (result != 0 && call_errno == EBADF)
        result = 0;
    errno = result != 0 ? call_errno : saved_errno;
    return result;
}

extern int compat_vol_hidden(const char *path);
extern const char *compat_vol_wrap(const char *path, char *scratch, size_t capacity, int *resolved);
extern void compat_vol_note(const char *path, uint64_t device, uint64_t inode);
extern char *compat_vol_getcwd(char *buffer, size_t size);
extern int compat_devfs_check_meta(const char *path, char *out, size_t out_size);

int stat(const char *path, struct stat *buffer) {
    if (compat_meta_resolve() != 0) {
        errno = ENOSYS;
        return -1;
    }
    int saved_errno = errno;
    char dev_scratch[256];
    int dev = compat_devfs_check_meta(path, dev_scratch, sizeof dev_scratch);
    if (dev < 0)
        return -1;
    if (dev > 0)
        path = dev_scratch;
    char vol_scratch[1024];
    int vol_resolved = 0;
    const char *target = compat_vol_wrap(path, vol_scratch, sizeof vol_scratch, &vol_resolved);
    if (target == NULL)
        return -1;
    int result = real_stat(target, buffer);
    if (result == 0) {
        compat_birthtime_apply_path(target, 0, buffer);
        if (!vol_resolved)
            compat_vol_note(path, (uint64_t)buffer->st_dev, (uint64_t)buffer->st_ino);
        // The birthtime and symlink-flags probes read private xattrs whose
        // ENOATTR would otherwise leak out of a successful stat.
        errno = saved_errno;
    }
    return result;
}

int lstat(const char *path, struct stat *buffer) {
    if (compat_meta_resolve() != 0) {
        errno = ENOSYS;
        return -1;
    }
    int saved_errno = errno;
    char dev_scratch[256];
    int dev = compat_devfs_check_meta(path, dev_scratch, sizeof dev_scratch);
    if (dev < 0)
        return -1;
    if (dev > 0)
        path = dev_scratch;
    char vol_scratch[1024];
    int vol_resolved = 0;
    const char *target = compat_vol_wrap(path, vol_scratch, sizeof vol_scratch, &vol_resolved);
    if (target == NULL)
        return -1;
    int result = real_lstat(target, buffer);
    if (result == 0) {
        compat_birthtime_apply_path(target, 1, buffer);
        if (!vol_resolved)
            compat_vol_note(path, (uint64_t)buffer->st_dev, (uint64_t)buffer->st_ino);
        errno = saved_errno;
    }
    return result;
}

int fstat(int fildes, struct stat *buffer) {
    if (compat_meta_resolve() != 0) {
        errno = ENOSYS;
        return -1;
    }
    int saved_errno = errno;
    int result = real_fstat(fildes, buffer);
    if (result == 0) {
        compat_birthtime_apply_fd(fildes, buffer);
        errno = saved_errno;
    }
    return result;
}

int fstatat(int dirfd, const char *path, struct stat *buffer, int flags) {
    if (compat_meta_resolve() != 0) {
        errno = ENOSYS;
        return -1;
    }
    int saved_errno = errno;
    char dev_scratch[256];
    if (path != NULL) {
        int dev = compat_devfs_check_meta(path, dev_scratch, sizeof dev_scratch);
        if (dev < 0)
            return -1;
        if (dev > 0)
            path = dev_scratch;
    }
    char vol_scratch[1024];
    int vol_resolved = 0;
    const char *vol_target = path;
    if (path != NULL && (path[0] == '/' || dirfd == AT_FDCWD || dirfd == -2)) {
        vol_target = compat_vol_wrap(path, vol_scratch, sizeof vol_scratch, &vol_resolved);
        if (vol_target == NULL)
            return -1;
        path = vol_target;
    } else if (path != NULL && compat_vol_hidden(path)) {
        errno = ENOENT;
        return -1;
    }
    int result = real_fstatat(dirfd, path, buffer, flags);
    if (result == 0 && !vol_resolved && (path[0] == '/' || dirfd == AT_FDCWD || dirfd == -2))
        compat_vol_note(path, (uint64_t)buffer->st_dev, (uint64_t)buffer->st_ino);
    if (result != 0 && dirfd >= 0 && path != NULL && path[0] != '/' &&
        (errno == ENOENT || errno == ENAMETOOLONG)) {
        int saved = errno;
#if defined(__aarch64__) || defined(__arm64__)
        long linux_flags = COMPAT_LINUX_O_PATH | COMPAT_LINUX_O_CLOEXEC;
        if ((flags & AT_SYMLINK_NOFOLLOW) != 0)
            linux_flags |= COMPAT_LINUX_O_NOFOLLOW;
        long raw = compat_linux_syscall4(COMPAT_LINUX_NR_OPENAT, dirfd, (long)path,
                                         linux_flags, 0);
        if (raw >= 0) {
            int opened = (int)raw;
            int rc = real_fstat(opened, buffer);
            if (rc == 0) {
                compat_birthtime_apply_fd(opened, buffer);
                close(opened);
                errno = saved_errno;
                return 0;
            }
            close(opened);
        }
#endif
        errno = saved;
    }
    if (result != 0)
        return result;
    char full[COMPAT_PATH_MAX * 2];
    if (path[0] == '/') {
        if (strlen(path) < sizeof full) {
            strcpy(full, path);
            compat_birthtime_apply_path(full, (flags & AT_SYMLINK_NOFOLLOW) != 0, buffer);
        }
        errno = saved_errno;
        return result;
    }
    char base[COMPAT_PATH_MAX];
    int got_base = 0;
    if (dirfd == AT_FDCWD) {
        got_base = compat_vol_getcwd(base, sizeof base) != NULL;
    } else if (fcntl(dirfd, COMPAT_F_GETPATH, base) == 0) {
        got_base = 1;
    }
    if (got_base) {
        int written = snprintf(full, sizeof full, "%s/%s", base, path);
        if (written > 0 && (size_t)written < sizeof full)
            compat_birthtime_apply_path(full, (flags & AT_SYMLINK_NOFOLLOW) != 0, buffer);
    } else if (S_ISLNK(buffer->st_mode)) {
        buffer->st_flags = 0;
    }
    errno = saved_errno;
    return result;
}

int fchflags(int fildes, unsigned int flags) {
    if (compat_meta_resolve() != 0) {
        errno = ENOSYS;
        return -1;
    }
    int saved_errno = errno;
    struct stat status;
    int result;
    if (real_fstat != NULL && real_fstat(fildes, &status) == 0 && S_ISLNK(status.st_mode))
        result = compat_symflags_fd_set(fildes, (uint32_t)flags);
    else
        result = real_fchflags(fildes, flags);
    if (result == 0)
        errno = saved_errno;
    return result;
}

int lchflags(const char *path, unsigned int flags) {
    if (compat_meta_resolve() != 0) {
        errno = ENOSYS;
        return -1;
    }
    int saved_errno = errno;
    struct stat status;
    int result;
    if (real_lstat(path, &status) == 0 && S_ISLNK(status.st_mode))
        result = compat_symflags_path_set(path, (uint32_t)flags);
    else
        result = real_lchflags(path, flags);
    if (result == 0)
        errno = saved_errno;
    return result;
}

/* Darwin 27 provides getumask; reading the Linux process status reports the
   same process mask without changing it, even when several threads set one. */
mode_t getumask(void) {
    FILE *status = fopen("/proc/self/status", "r");
    if (status != NULL) {
        char line[256];
        while (fgets(line, sizeof line, status) != NULL) {
            if (strncmp(line, "Umask:", 6) == 0) {
                char *field = line + 6;
                while (*field == ' ' || *field == '\t')
                    field++;
                fclose(status);
                unsigned value = 0;
                int digits = 0;
                while (*field >= '0' && *field <= '7') {
                    value = (value << 3) | (unsigned)(*field - '0');
                    field++;
                    digits++;
                }
                if (digits > 0)
                    return (mode_t)value;
                break;
            }
        }
        if (status != NULL)
            fclose(status);
    }
    mode_t current = umask(0777);
    umask(current);
    return current;
}
