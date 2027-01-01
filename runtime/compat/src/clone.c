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

/* Darling's fclonefileat uses Linux FICLONE, which ext4/overlay/tmpfs hosts
   reject with EOPNOTSUPP; and even a working FICLONE does not carry the
   resource fork (Darling stores it as an extended attribute, and xsh-root
   skips its own resource-fork copy when the file reports cloned). Provide a
   faithful fallback: copy data, then copy the resource fork chunks, so a
   clone keeps the metadata the caller captures and reapplies. */

#include "compat_once.h"
#include "linuxsys.h"

#define COMPAT_RESOURCE_FORK "com.apple.ResourceFork"
#define COMPAT_CHUNK 262144
#define COMPAT_EXFAT_XATTR "com.apple.compat.exfat"
#define COMPAT_VOLUME_TYPE_XATTR "com.apple.compat.volume.type"
#define COMPAT_VOLUME_ID_MAX 1024
#define COMPAT_VOLUME_FS_MAX 64
#define COMPAT_VOLUME_PATH_MAX 4096
#define COMPAT_F_GETPATH 50

typedef int (*fclonefileat_fn)(int, int, const char *, uint32_t);
typedef int (*clonefileat_fn)(int, const char *, int, const char *, uint32_t);
typedef int (*unlinkat_fn)(int, const char *, int);
typedef ssize_t (*fgetxattr_fn)(int, const char *, void *, size_t, uint32_t, int);
typedef int (*fsetxattr_fn)(int, const char *, const void *, size_t, uint32_t, int);
typedef ssize_t (*pread_fn)(int, void *, size_t, off_t);
typedef int (*ftruncate_fn)(int, off_t);
typedef int (*openat_fn)(int, const char *, int, ...);

static fclonefileat_fn real_fclonefileat;
static clonefileat_fn real_clonefileat;
static unlinkat_fn real_unlinkat;
static fgetxattr_fn real_fgetxattr;
static fsetxattr_fn real_fsetxattr;
static pread_fn real_pread;
static ftruncate_fn real_ftruncate;
static openat_fn real_openat;

/* Closed set of emulated volume filesystem kinds the clone path decides on. */
enum compat_clone_fs {
    COMPAT_CLONE_FS_OTHER,
    COMPAT_CLONE_FS_APFS,
};

struct compat_clone_volume {
    int marked;
    enum compat_clone_fs fs;
    char id[COMPAT_VOLUME_ID_MAX];
};

static enum compat_clone_fs compat_clone_parse_fs(const char *name) {
    if (name == NULL || name[0] == '\0')
        return COMPAT_CLONE_FS_OTHER;
    char lower[COMPAT_VOLUME_FS_MAX];
    size_t length = strlen(name);
    if (length >= sizeof lower)
        return COMPAT_CLONE_FS_OTHER;
    for (size_t i = 0; i < length; i++) {
        char c = name[i];
        lower[i] = (c >= 'A' && c <= 'Z') ? (char)(c - 'A' + 'a') : c;
    }
    lower[length] = '\0';
    return strcmp(lower, "apfs") == 0 ? COMPAT_CLONE_FS_APFS : COMPAT_CLONE_FS_OTHER;
}

static struct compat_once compat_clone_once = COMPAT_ONCE_INIT;

static int compat_clone_resolve(void) {
    if (compat_once_ready(&compat_clone_once))
        return 0;
    fclonefileat_fn fclonefileat_symbol = (fclonefileat_fn)dlsym(RTLD_NEXT, "fclonefileat");
    clonefileat_fn clonefileat_symbol = (clonefileat_fn)dlsym(RTLD_NEXT, "clonefileat");
    unlinkat_fn unlinkat_symbol = (unlinkat_fn)dlsym(RTLD_NEXT, "unlinkat");
    fgetxattr_fn fgetxattr_symbol = (fgetxattr_fn)dlsym(RTLD_NEXT, "fgetxattr");
    fsetxattr_fn fsetxattr_symbol = (fsetxattr_fn)dlsym(RTLD_NEXT, "fsetxattr");
    pread_fn pread_symbol = (pread_fn)dlsym(RTLD_NEXT, "pread");
    ftruncate_fn ftruncate_symbol = (ftruncate_fn)dlsym(RTLD_NEXT, "ftruncate");
    openat_fn openat_symbol = (openat_fn)dlsym(RTLD_NEXT, "openat");
    if (fclonefileat_symbol == NULL || clonefileat_symbol == NULL ||
        unlinkat_symbol == NULL || fgetxattr_symbol == NULL || fsetxattr_symbol == NULL ||
        pread_symbol == NULL || ftruncate_symbol == NULL || openat_symbol == NULL) {
        errno = ENOSYS;
        return -1;
    }
    if (compat_once_begin(&compat_clone_once)) {
        real_fclonefileat = fclonefileat_symbol;
        real_clonefileat = clonefileat_symbol;
        real_unlinkat = unlinkat_symbol;
        real_fgetxattr = fgetxattr_symbol;
        real_fsetxattr = fsetxattr_symbol;
        real_pread = pread_symbol;
        real_ftruncate = ftruncate_symbol;
        real_openat = openat_symbol;
        compat_once_publish(&compat_clone_once);
    }
    return 0;
}

/* Darwin clonefile(2) refuses a clone across volumes with EXDEV and on a
   filesystem without clone support with ENOTSUP. The compat hdiutil emulates
   a mounted volume as a directory marked by src/exfat.c; unmarked paths keep
   the emulated-APFS behavior (FICLONE where supported, copy fallback). */
static int compat_clone_volume_mark(int start_fd, struct compat_clone_volume *out) {
    memset(out, 0, sizeof *out);
    int cur = start_fd;
    int owned = 0;
    int marked = 0;
    for (int depth = 0; depth < 256; depth++) {
        char value[COMPAT_VOLUME_ID_MAX];
        ssize_t got = real_fgetxattr(cur, COMPAT_EXFAT_XATTR, value, sizeof value - 1, 0, 0);
        if (got >= 0) {
            value[got] = '\0';
            size_t copy = strlen(value);
            if (copy >= sizeof out->id)
                copy = sizeof out->id - 1;
            memcpy(out->id, value, copy);
            out->id[copy] = '\0';
            char filesystem[COMPAT_VOLUME_FS_MAX];
            ssize_t fs_length =
                real_fgetxattr(cur, COMPAT_VOLUME_TYPE_XATTR, filesystem, sizeof filesystem - 1, 0, 0);
            filesystem[fs_length > 0 ? fs_length : 0] = '\0';
            out->fs = compat_clone_parse_fs(filesystem);
            out->marked = 1;
            marked = 1;
            break;
        }
        struct stat here;
        if (fstat(cur, &here) != 0)
            break;
        int up = real_openat(cur, "..", O_RDONLY | O_DIRECTORY | O_CLOEXEC, 0);
        if (up < 0)
            up = compat_linux_openat(cur, "..", O_RDONLY | O_DIRECTORY | O_CLOEXEC, 0);
        if (up < 0)
            break;
        struct stat parent;
        if (fstat(up, &parent) == 0 && parent.st_dev == here.st_dev && parent.st_ino == here.st_ino) {
            close(up);
            break;
        }
        if (owned)
            close(cur);
        cur = up;
        owned = 1;
    }
    if (owned)
        close(cur);
    return marked;
}

static void compat_clone_volume_from_parent(int parent, struct compat_clone_volume *out) {
    if (parent < 0) {
        memset(out, 0, sizeof *out);
        return;
    }
    compat_clone_volume_mark(parent, out);
    close(parent);
}

static int compat_clone_parent_dir(int dst_dir, const char *dst_path) {
    if (dst_path == NULL || dst_path[0] == '\0')
        return -1;
    size_t length = strlen(dst_path);
    while (length > 1 && dst_path[length - 1] == '/')
        length--;
    size_t slash = length;
    while (slash > 0 && dst_path[slash - 1] != '/')
        slash--;
    if (slash == 0)
        return real_openat(dst_dir, ".", O_RDONLY | O_DIRECTORY | O_CLOEXEC, 0);
    char parent[COMPAT_VOLUME_PATH_MAX];
    size_t parent_length = slash - 1;
    if (parent_length == 0) {
        parent[0] = '/';
        parent[1] = '\0';
    } else {
        if (parent_length >= sizeof parent)
            return -1;
        memcpy(parent, dst_path, parent_length);
        parent[parent_length] = '\0';
    }
    if (parent[0] == '/')
        return real_openat(AT_FDCWD, parent, O_RDONLY | O_DIRECTORY | O_CLOEXEC, 0);
    return real_openat(dst_dir, parent, O_RDONLY | O_DIRECTORY | O_CLOEXEC, 0);
}

static int compat_clone_fd_parent(int fd) {
    char path[COMPAT_VOLUME_PATH_MAX];
    path[0] = '\0';
    if (fcntl(fd, COMPAT_F_GETPATH, path) != 0 || path[0] != '/') {
        char proc[48];
        int length = snprintf(proc, sizeof proc, "/proc/self/fd/%d", fd);
        if (length <= 0 || (size_t)length >= sizeof proc)
            return -1;
        ssize_t got = readlink(proc, path, sizeof path - 1);
        if (got <= 0 || (size_t)got >= sizeof path || path[0] != '/')
            return -1;
        path[got] = '\0';
    }
    path[sizeof path - 1] = '\0';
    size_t length = strlen(path);
    while (length > 1 && path[length - 1] == '/')
        length--;
    size_t slash = length;
    while (slash > 0 && path[slash - 1] != '/')
        slash--;
    if (slash == 0)
        return -1;
    path[slash - 1] = '\0';
    const char *parent = slash == 1 ? "/" : path;
    int dir = real_openat(AT_FDCWD, parent, O_RDONLY | O_DIRECTORY | O_CLOEXEC, 0);
    if (dir < 0)
        dir = compat_linux_openat(AT_FDCWD, parent, O_RDONLY | O_DIRECTORY | O_CLOEXEC, 0);
    return dir;
}

static int compat_copy_fork(int src, int dst) {
    ssize_t length = real_fgetxattr(src, COMPAT_RESOURCE_FORK, NULL, 0, 0, 0);
    if (length < 0)
        return (errno == ENOATTR || errno == ENOENT || errno == ENOTSUP || errno == EOPNOTSUPP)
                   ? 0
                   : -1;
    if (real_fsetxattr(dst, COMPAT_RESOURCE_FORK, "", 0, 0, 0) != 0)
        return -1;
    char *buffer = malloc(COMPAT_CHUNK);
    if (buffer == NULL) {
        errno = ENOMEM;
        return -1;
    }
    ssize_t offset = 0;
    while (offset < length) {
        size_t wanted = (size_t)(length - offset);
        if (wanted > COMPAT_CHUNK)
            wanted = COMPAT_CHUNK;
        ssize_t got = real_fgetxattr(src, COMPAT_RESOURCE_FORK, buffer, wanted, (uint32_t)offset, 0);
        if (got <= 0) {
            int saved = errno != 0 ? errno : EIO;
            free(buffer);
            errno = saved;
            return -1;
        }
        if (real_fsetxattr(dst, COMPAT_RESOURCE_FORK, buffer, (size_t)got, (uint32_t)offset, 0) != 0) {
            int saved = errno;
            free(buffer);
            errno = saved;
            return -1;
        }
        offset += got;
    }
    free(buffer);
    return 0;
}

static int compat_copy_data(int src, int dst, off_t length) {
    char *buffer = malloc(COMPAT_CHUNK);
    if (buffer == NULL) {
        errno = ENOMEM;
        return -1;
    }
    off_t offset = 0;
    while (offset < length) {
        size_t wanted = COMPAT_CHUNK;
        if ((off_t)wanted > length - offset)
            wanted = (size_t)(length - offset);
        ssize_t got = real_pread(src, buffer, wanted, offset);
        if (got <= 0) {
            int saved = got < 0 ? errno : EIO;
            free(buffer);
            errno = saved;
            return -1;
        }
        ssize_t written = 0;
        while (written < got) {
            ssize_t put = write(dst, buffer + written, (size_t)(got - written));
            if (put < 0) {
                if (errno == EINTR)
                    continue;
                int saved = errno;
                free(buffer);
                errno = saved;
                return -1;
            }
            written += put;
        }
        offset += got;
    }
    free(buffer);
    if (real_ftruncate(dst, length) != 0)
        return -1;
    return 0;
}

static int compat_clone_file(int src, int dst_dir, const char *dst_path, uint32_t flags) {
    if (compat_clone_resolve() != 0)
        return -1;
    struct stat status;
    if (fstat(src, &status) != 0)
        return -1;
    if (S_ISDIR(status.st_mode)) {
        errno = ENOTSUP;
        return -1;
    }
    if (!S_ISREG(status.st_mode)) {
        errno = EINVAL;
        return -1;
    }
    struct compat_clone_volume src_volume;
    struct compat_clone_volume dst_volume;
    compat_clone_volume_from_parent(compat_clone_fd_parent(src), &src_volume);
    compat_clone_volume_from_parent(compat_clone_parent_dir(dst_dir, dst_path), &dst_volume);
    if (src_volume.marked || dst_volume.marked) {
        if (!src_volume.marked || !dst_volume.marked ||
            strcmp(src_volume.id, dst_volume.id) != 0) {
            errno = EXDEV;
            return -1;
        }
        if (src_volume.fs != COMPAT_CLONE_FS_APFS) {
            errno = ENOTSUP;
            return -1;
        }
    }
    int dst = -1;
    int cloned = real_fclonefileat(src, dst_dir, dst_path, flags);
    if (cloned == 0) {
        dst = openat(dst_dir, dst_path, O_RDWR | O_CLOEXEC, 0);
        if (dst < 0) {
            int saved = errno;
            real_unlinkat(dst_dir, dst_path, 0);
            errno = saved;
            return -1;
        }
    } else {
        int saved = errno;
        if (saved != ENOTSUP && saved != EOPNOTSUPP && saved != ENOSYS && saved != EXDEV &&
            saved != ENAMETOOLONG && saved != ENOENT)
            return -1;
        dst = openat(dst_dir, dst_path, O_RDWR | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
        if (dst < 0)
            return -1;
        if (compat_copy_data(src, dst, status.st_size) != 0) {
            int fail = errno;
            close(dst);
            real_unlinkat(dst_dir, dst_path, 0);
            errno = fail;
            return -1;
        }
    }
    if (compat_copy_fork(src, dst) != 0) {
        int fail = errno;
        close(dst);
        real_unlinkat(dst_dir, dst_path, 0);
        errno = fail;
        return -1;
    }
    close(dst);
    return 0;
}

int fclonefileat(int src, int dst_dir, const char *dst_path, uint32_t flags) {
    return compat_clone_file(src, dst_dir, dst_path, flags);
}

int clonefileat(int src_dir, const char *src_path, int dst_dir, const char *dst_path, uint32_t flags) {
    if (compat_clone_resolve() != 0)
        return -1;
    int open_flags = O_RDONLY | O_CLOEXEC | (flags & 0x0002 ? O_NOFOLLOW : 0);
    int src = openat(src_dir, src_path, open_flags, 0);
    if (src < 0)
        return -1;
    int result = compat_clone_file(src, dst_dir, dst_path, flags);
    int saved = errno;
    close(src);
    errno = saved;
    return result;
}

int clonefile(const char *src, const char *dst, uint32_t flags) {
    return clonefileat(AT_FDCWD, src, AT_FDCWD, dst, flags);
}
