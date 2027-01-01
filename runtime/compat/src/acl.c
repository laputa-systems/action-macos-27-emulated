#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/acl.h>
#include <sys/fcntl.h>
#include <sys/stat.h>
#include <sys/xattr.h>
#include <unistd.h>

#include "compat_once.h"

/* Darling's libc carries the ACL codecs, but the extended chmod/stat
   syscalls behind filesec carry no ACL data and __chmod_extended rejects the
   KAUTH_UID_NONE/KAUTH_GID_NONE sentinel pair with EPERM. Store the kernel
   filesec representation of the ACL in a private extended attribute and
   rebuild the acl_t from it, so the public ACL API, chmod(1) and ls(1) agree
   on entries. The attribute is hidden from the guest xattr list. */

#define COMPAT_ACL_XATTR "com.apple.compat.acl"
#define COMPAT_XATTR_NOFOLLOW 0x0001

typedef ssize_t (*acl_size_fn)(acl_t);
typedef ssize_t (*acl_copy_ext_native_fn)(void *, acl_t, ssize_t);
typedef acl_t (*acl_copy_int_native_fn)(const void *);
typedef int (*getxattr_fn)(const char *, const char *, void *, size_t, uint32_t, int);
typedef int (*setxattr_fn)(const char *, const char *, const void *, size_t, uint32_t, int);
typedef int (*removexattr_fn)(const char *, const char *, int);
typedef ssize_t (*fgetxattr_fn)(int, const char *, void *, size_t, uint32_t, int);
typedef int (*fsetxattr_fn)(int, const char *, const void *, size_t, uint32_t, int);
typedef int (*fremovexattr_fn)(int, const char *, int);
typedef int (*chmodx_np_fn)(const char *, filesec_t);
typedef int (*fchmodx_np_fn)(int, filesec_t);

static acl_size_fn compat_acl_size;
static acl_copy_ext_native_fn compat_acl_copy_ext_native;
static acl_copy_int_native_fn compat_acl_copy_int_native;
static getxattr_fn compat_real_getxattr;
static setxattr_fn compat_real_setxattr;
static removexattr_fn compat_real_removexattr;
static fgetxattr_fn compat_real_fgetxattr;
static fsetxattr_fn compat_real_fsetxattr;
static fremovexattr_fn compat_real_fremovexattr;

static struct compat_once compat_acl_once = COMPAT_ONCE_INIT;

static int compat_acl_resolve(void) {
    if (compat_once_ready(&compat_acl_once))
        return 0;
    acl_size_fn acl_size_symbol = (acl_size_fn)dlsym(RTLD_NEXT, "acl_size");
    acl_copy_ext_native_fn copy_ext_symbol =
        (acl_copy_ext_native_fn)dlsym(RTLD_NEXT, "acl_copy_ext_native");
    acl_copy_int_native_fn copy_int_symbol =
        (acl_copy_int_native_fn)dlsym(RTLD_NEXT, "acl_copy_int_native");
    getxattr_fn getxattr_symbol = (getxattr_fn)dlsym(RTLD_NEXT, "getxattr");
    setxattr_fn setxattr_symbol = (setxattr_fn)dlsym(RTLD_NEXT, "setxattr");
    removexattr_fn removexattr_symbol = (removexattr_fn)dlsym(RTLD_NEXT, "removexattr");
    fgetxattr_fn fgetxattr_symbol = (fgetxattr_fn)dlsym(RTLD_NEXT, "fgetxattr");
    fsetxattr_fn fsetxattr_symbol = (fsetxattr_fn)dlsym(RTLD_NEXT, "fsetxattr");
    fremovexattr_fn fremovexattr_symbol = (fremovexattr_fn)dlsym(RTLD_NEXT, "fremovexattr");
    if (acl_size_symbol == NULL || copy_ext_symbol == NULL || copy_int_symbol == NULL ||
        getxattr_symbol == NULL || setxattr_symbol == NULL || removexattr_symbol == NULL ||
        fgetxattr_symbol == NULL || fsetxattr_symbol == NULL || fremovexattr_symbol == NULL) {
        errno = ENOSYS;
        return -1;
    }
    if (compat_once_begin(&compat_acl_once)) {
        compat_acl_size = acl_size_symbol;
        compat_acl_copy_ext_native = copy_ext_symbol;
        compat_acl_copy_int_native = copy_int_symbol;
        compat_real_getxattr = getxattr_symbol;
        compat_real_setxattr = setxattr_symbol;
        compat_real_removexattr = removexattr_symbol;
        compat_real_fgetxattr = fgetxattr_symbol;
        compat_real_fsetxattr = fsetxattr_symbol;
        compat_real_fremovexattr = fremovexattr_symbol;
        compat_once_publish(&compat_acl_once);
    }
    return 0;
}

static int compat_acl_missing(int error) {
    return error == ENOATTR || error == ENOENT || error == ENOTSUP || error == EOPNOTSUPP;
}

static int compat_acl_has_entries(acl_t acl) {
    acl_entry_t entry = NULL;
    return acl != NULL && acl_get_entry(acl, ACL_FIRST_ENTRY, &entry) == 0;
}

static acl_t compat_acl_decode(const void *data, size_t length) {
    if (length < 4)
        return NULL;
    acl_t acl = compat_acl_copy_int_native(data);
    if (acl == NULL) {
        errno = EINVAL;
        return NULL;
    }
    return acl;
}

static acl_t compat_acl_read_fd(int fildes) {
    if (compat_acl_resolve() != 0)
        return NULL;
    errno = 0;
    ssize_t size = compat_real_fgetxattr(fildes, COMPAT_ACL_XATTR, NULL, 0, 0, 0);
    if (size < 0) {
        if (compat_acl_missing(errno))
            errno = ENOENT;
        return NULL;
    }
    if (size == 0) {
        errno = ENOENT;
        return NULL;
    }
    void *data = malloc((size_t)size);
    if (data == NULL)
        return NULL;
    ssize_t got = compat_real_fgetxattr(fildes, COMPAT_ACL_XATTR, data, (size_t)size, 0, 0);
    if (got < 0) {
        int saved = errno;
        free(data);
        errno = compat_acl_missing(saved) ? ENOENT : saved;
        return NULL;
    }
    acl_t acl = compat_acl_decode(data, (size_t)got);
    int saved = errno;
    free(data);
    errno = saved;
    return acl;
}

static acl_t compat_acl_read_path(const char *path, int options) {
    if (compat_acl_resolve() != 0)
        return NULL;
    errno = 0;
    ssize_t size = compat_real_getxattr(path, COMPAT_ACL_XATTR, NULL, 0, 0, options);
    if (size < 0) {
        if (compat_acl_missing(errno))
            errno = ENOENT;
        return NULL;
    }
    if (size == 0) {
        errno = ENOENT;
        return NULL;
    }
    void *data = malloc((size_t)size);
    if (data == NULL)
        return NULL;
    ssize_t got = compat_real_getxattr(path, COMPAT_ACL_XATTR, data, (size_t)size, 0, options);
    if (got < 0) {
        int saved = errno;
        free(data);
        errno = compat_acl_missing(saved) ? ENOENT : saved;
        return NULL;
    }
    acl_t acl = compat_acl_decode(data, (size_t)got);
    int saved = errno;
    free(data);
    errno = saved;
    return acl;
}

static int compat_acl_encode(acl_t acl, void **data_out, size_t *length_out) {
    if (compat_acl_resolve() != 0)
        return -1;
    ssize_t size = compat_acl_size(acl);
    if (size <= 0) {
        errno = EINVAL;
        return -1;
    }
    void *data = malloc((size_t)size);
    if (data == NULL)
        return -1;
    ssize_t written = compat_acl_copy_ext_native(data, acl, size);
    if (written <= 0) {
        int saved = errno;
        free(data);
        errno = saved != 0 ? saved : EINVAL;
        return -1;
    }
    *data_out = data;
    *length_out = (size_t)written;
    return 0;
}

static int compat_acl_fd_path(int fildes, char *path, size_t size) {
    if (size < 2) {
        errno = ENAMETOOLONG;
        return -1;
    }
    if (fcntl(fildes, F_GETPATH, path) == 0)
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

static int compat_acl_write_fd(int fildes, acl_t acl) {
    if (compat_acl_resolve() != 0)
        return -1;
    if (!compat_acl_has_entries(acl)) {
        if (compat_real_fgetxattr(fildes, COMPAT_ACL_XATTR, NULL, 0, 0, 0) < 0) {
            int probe = errno;
            if (compat_acl_missing(probe) || probe == EACCES || probe == EPERM || probe == EBADF) {
                errno = 0;
                return 0;
            }
        }
        if (compat_real_fremovexattr(fildes, COMPAT_ACL_XATTR, 0) == 0) {
            errno = 0;
            return 0;
        }
        if (compat_acl_missing(errno)) {
            errno = 0;
            return 0;
        }
        if (errno == EBADF) {
            char path[1024];
            if (compat_acl_fd_path(fildes, path, sizeof path) != 0)
                return -1;
            if (compat_real_removexattr(path, COMPAT_ACL_XATTR, COMPAT_XATTR_NOFOLLOW) == 0 ||
                compat_acl_missing(errno)) {
                errno = 0;
                return 0;
            }
        }
        return -1;
    }
    void *data = NULL;
    size_t length = 0;
    if (compat_acl_encode(acl, &data, &length) != 0)
        return -1;
    int result = compat_real_fsetxattr(fildes, COMPAT_ACL_XATTR, data, length, 0, 0);
    int saved = errno;
    if (result != 0 && saved == EBADF) {
        char path[1024];
        if (compat_acl_fd_path(fildes, path, sizeof path) == 0) {
            result = compat_real_setxattr(path, COMPAT_ACL_XATTR, data, length, 0,
                                          COMPAT_XATTR_NOFOLLOW);
            saved = errno;
        }
    }
    free(data);
    errno = saved;
    return result;
}

static int compat_acl_write_path(const char *path, int options, acl_t acl) {
    if (compat_acl_resolve() != 0)
        return -1;
    if (!compat_acl_has_entries(acl)) {
        if (compat_real_getxattr(path, COMPAT_ACL_XATTR, NULL, 0, 0, options) < 0) {
            int probe = errno;
            if (compat_acl_missing(probe) || probe == EACCES || probe == EPERM) {
                errno = 0;
                return 0;
            }
        }
        if (compat_real_removexattr(path, COMPAT_ACL_XATTR, options) == 0 ||
            compat_acl_missing(errno)) {
            errno = 0;
            return 0;
        }
        return -1;
    }
    void *data = NULL;
    size_t length = 0;
    if (compat_acl_encode(acl, &data, &length) != 0)
        return -1;
    int result = compat_real_setxattr(path, COMPAT_ACL_XATTR, data, length, 0, options);
    int saved = errno;
    free(data);
    errno = saved;
    return result;
}

acl_t acl_get_fd(int fildes) {
    return acl_get_fd_np(fildes, ACL_TYPE_EXTENDED);
}

acl_t acl_get_fd_np(int fildes, acl_type_t type) {
    if (type != ACL_TYPE_EXTENDED) {
        errno = EINVAL;
        return NULL;
    }
    return compat_acl_read_fd(fildes);
}

acl_t acl_get_file(const char *path, acl_type_t type) {
    if (type != ACL_TYPE_EXTENDED) {
        errno = EINVAL;
        return NULL;
    }
    return compat_acl_read_path(path, 0);
}

acl_t acl_get_link_np(const char *path, acl_type_t type) {
    if (type != ACL_TYPE_EXTENDED) {
        errno = EINVAL;
        return NULL;
    }
    return compat_acl_read_path(path, COMPAT_XATTR_NOFOLLOW);
}

int acl_set_fd(int fildes, acl_t acl) {
    return acl_set_fd_np(fildes, acl, ACL_TYPE_EXTENDED);
}

int acl_set_fd_np(int fildes, acl_t acl, acl_type_t type) {
    if (type != ACL_TYPE_EXTENDED) {
        errno = EINVAL;
        return -1;
    }
    return compat_acl_write_fd(fildes, acl);
}

int acl_set_file(const char *path, acl_type_t type, acl_t acl) {
    if (type != ACL_TYPE_EXTENDED) {
        errno = EINVAL;
        return -1;
    }
    return compat_acl_write_path(path, 0, acl);
}

int acl_set_link_np(const char *path, acl_type_t type, acl_t acl) {
    (void)path;
    (void)type;
    (void)acl;
    errno = ENOTSUP;
    return -1;
}

int acl_delete_fd_np(int fildes, acl_type_t type) {
    if (type != ACL_TYPE_EXTENDED) {
        errno = EINVAL;
        return -1;
    }
    return compat_acl_write_fd(fildes, acl_init(0));
}

int acl_delete_file_np(const char *path, acl_type_t type) {
    if (type != ACL_TYPE_EXTENDED) {
        errno = EINVAL;
        return -1;
    }
    return compat_acl_write_path(path, 0, acl_init(0));
}

int acl_delete_link_np(const char *path, acl_type_t type) {
    if (type != ACL_TYPE_EXTENDED) {
        errno = EINVAL;
        return -1;
    }
    return compat_acl_write_path(path, COMPAT_XATTR_NOFOLLOW, acl_init(0));
}

int acl_delete_def_file(const char *path) {
    (void)path;
    errno = ENOTSUP;
    return -1;
}

int chmodx_np(const char *path, filesec_t fsec) {
    static chmodx_np_fn real_chmodx_np;
    void *raw = NULL;
    if (filesec_get_property(fsec, FILESEC_ACL_RAW, &raw) == 0 &&
        raw == _FILESEC_REMOVE_ACL) {
        return compat_acl_write_path(path, 0, acl_init(0));
    }
    if (real_chmodx_np == NULL) {
        real_chmodx_np = (chmodx_np_fn)dlsym(RTLD_NEXT, "chmodx_np");
        if (real_chmodx_np == NULL) {
            errno = ENOSYS;
            return -1;
        }
    }
    return real_chmodx_np(path, fsec);
}

int fchmodx_np(int fildes, filesec_t fsec) {
    static fchmodx_np_fn real_fchmodx_np;
    void *raw = NULL;
    if (filesec_get_property(fsec, FILESEC_ACL_RAW, &raw) == 0 &&
        raw == _FILESEC_REMOVE_ACL) {
        return compat_acl_write_fd(fildes, acl_init(0));
    }
    if (real_fchmodx_np == NULL) {
        real_fchmodx_np = (fchmodx_np_fn)dlsym(RTLD_NEXT, "fchmodx_np");
        if (real_fchmodx_np == NULL) {
            errno = ENOSYS;
            return -1;
        }
    }
    return real_fchmodx_np(fildes, fsec);
}
