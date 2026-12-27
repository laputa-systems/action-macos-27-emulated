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

#define COMPAT_RESOURCE_FORK "com.apple.ResourceFork"
#define COMPAT_CHUNK 262144

typedef int (*fclonefileat_fn)(int, int, const char *, uint32_t);
typedef int (*clonefileat_fn)(int, const char *, int, const char *, uint32_t);
typedef int (*openat_fn)(int, const char *, int, ...);
typedef int (*unlinkat_fn)(int, const char *, int);
typedef ssize_t (*fgetxattr_fn)(int, const char *, void *, size_t, uint32_t, int);
typedef int (*fsetxattr_fn)(int, const char *, const void *, size_t, uint32_t, int);
typedef ssize_t (*pread_fn)(int, void *, size_t, off_t);
typedef int (*ftruncate_fn)(int, off_t);

static fclonefileat_fn real_fclonefileat;
static clonefileat_fn real_clonefileat;
static openat_fn real_openat;
static unlinkat_fn real_unlinkat;
static fgetxattr_fn real_fgetxattr;
static fsetxattr_fn real_fsetxattr;
static pread_fn real_pread;
static ftruncate_fn real_ftruncate;

static int compat_clone_resolve(void) {
    if (real_fclonefileat != NULL)
        return 0;
    real_fclonefileat = (fclonefileat_fn)dlsym(RTLD_NEXT, "fclonefileat");
    real_clonefileat = (clonefileat_fn)dlsym(RTLD_NEXT, "clonefileat");
    real_openat = (openat_fn)dlsym(RTLD_NEXT, "openat");
    real_unlinkat = (unlinkat_fn)dlsym(RTLD_NEXT, "unlinkat");
    real_fgetxattr = (fgetxattr_fn)dlsym(RTLD_NEXT, "fgetxattr");
    real_fsetxattr = (fsetxattr_fn)dlsym(RTLD_NEXT, "fsetxattr");
    real_pread = (pread_fn)dlsym(RTLD_NEXT, "pread");
    real_ftruncate = (ftruncate_fn)dlsym(RTLD_NEXT, "ftruncate");
    if (real_fclonefileat == NULL || real_clonefileat == NULL || real_openat == NULL ||
        real_unlinkat == NULL || real_fgetxattr == NULL || real_fsetxattr == NULL ||
        real_pread == NULL || real_ftruncate == NULL) {
        errno = ENOSYS;
        return -1;
    }
    return 0;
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
    int dst = -1;
    int cloned = real_fclonefileat(src, dst_dir, dst_path, flags);
    if (cloned == 0) {
        dst = real_openat(dst_dir, dst_path, O_RDWR | O_CLOEXEC, 0);
        if (dst < 0) {
            int saved = errno;
            real_unlinkat(dst_dir, dst_path, 0);
            errno = saved;
            return -1;
        }
    } else {
        int saved = errno;
        if (saved != ENOTSUP && saved != EOPNOTSUPP && saved != ENOSYS && saved != EXDEV)
            return -1;
        dst = real_openat(dst_dir, dst_path, O_RDWR | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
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
    int src = real_openat(src_dir, src_path, open_flags, 0);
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
