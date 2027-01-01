#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <spawn.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/xattr.h>
#include <unistd.h>

#include "compat_once.h"

/* Darwin's hdiutil creates and mounts an exFAT volume that cannot hold the
   XSH transfer journal (renameatx_np with RENAME_EXCL returns ENOTSUP on
   exFAT, so Session::start reports Unsupported and xshi falls back to a
   direct copy or asks before a lossy move). Darling's hdiutil only provides
   attach/detach and Linux hosts cannot mount an image as an unprivileged
   user. Emulate the volume as a directory marked with a private attribute:
   attach marks the mountpoint, hdiutil create writes a sparse image,
   renameatx_np reports EXDEV across the emulated mount boundary and
   ENOTSUP for exchange/exclusive flags inside it. */

#define COMPAT_EXFAT_XATTR "com.apple.compat.exfat"
#define COMPAT_VOLUME_TYPE_XATTR "com.apple.compat.volume.type"
#define COMPAT_RENAME_SWAP 0x00000002
#define COMPAT_RENAME_EXCL 0x00000004
#define COMPAT_PATH_MAX 1024
#define COMPAT_VOL_PATH_MAX 4096
#define COMPAT_VOLUME_FS_MAX 64

typedef int (*renameatx_np_fn)(int, const char *, int, const char *, unsigned int);
typedef ssize_t (*fgetxattr_fn)(int, const char *, void *, size_t, uint32_t, int);
typedef int (*setxattr_fn)(const char *, const char *, const void *, size_t, uint32_t, int);
typedef int (*removexattr_fn)(const char *, const char *, int);
typedef int (*openat_fn)(int, const char *, int, ...);

static renameatx_np_fn real_renameatx_np;

static fgetxattr_fn real_fgetxattr;
static setxattr_fn real_setxattr;
static removexattr_fn real_removexattr;
static openat_fn real_openat;

static struct compat_once compat_exfat_once = COMPAT_ONCE_INIT;

static int compat_exfat_resolve(void) {
    if (compat_once_ready(&compat_exfat_once))
        return 0;
    renameatx_np_fn renameatx_symbol = (renameatx_np_fn)dlsym(RTLD_NEXT, "renameatx_np");
    fgetxattr_fn fgetxattr_symbol = (fgetxattr_fn)dlsym(RTLD_NEXT, "fgetxattr");
    setxattr_fn setxattr_symbol = (setxattr_fn)dlsym(RTLD_NEXT, "setxattr");
    removexattr_fn removexattr_symbol = (removexattr_fn)dlsym(RTLD_NEXT, "removexattr");
    openat_fn openat_symbol = (openat_fn)dlsym(RTLD_NEXT, "openat");
    if (renameatx_symbol == NULL || fgetxattr_symbol == NULL || setxattr_symbol == NULL ||
        removexattr_symbol == NULL || openat_symbol == NULL) {
        errno = ENOSYS;
        return -1;
    }
    if (compat_once_begin(&compat_exfat_once)) {
        real_renameatx_np = renameatx_symbol;
        real_fgetxattr = fgetxattr_symbol;
        real_setxattr = setxattr_symbol;
        real_removexattr = removexattr_symbol;
        real_openat = openat_symbol;
        compat_once_publish(&compat_exfat_once);
    }
    return 0;
}

static int compat_volume_id(int fd, char *id, size_t size) {
    if (compat_exfat_resolve() != 0)
        return 0;
    int cur = fd;
    int owned = 0;
    if (fd < 0) {
        cur = real_openat(AT_FDCWD, ".", O_RDONLY | O_DIRECTORY | O_CLOEXEC, 0);
        if (cur < 0)
            return 0;
        owned = 1;
    }
    for (int depth = 0; depth < 256; depth++) {
        char value[COMPAT_PATH_MAX];
        ssize_t got = real_fgetxattr(cur, COMPAT_EXFAT_XATTR, value, sizeof value - 1, 0, 0);
        if (got >= 0) {
            value[got] = '\0';
            if ((size_t)got >= size)
                got = (ssize_t)(size - 1);
            memcpy(id, value, (size_t)got);
            id[got] = '\0';
            if (owned)
                close(cur);
            return 1;
        }
        if (got < 0 && errno == EBADF) {
            int dup_fd = real_openat(cur, ".", O_RDONLY | O_DIRECTORY | O_CLOEXEC, 0);
            if (dup_fd >= 0) {
                if (owned)
                    close(cur);
                cur = dup_fd;
                owned = 1;
                continue;
            }
        }
        struct stat here;
        struct stat parent;
        if (fstat(cur, &here) != 0)
            break;
        int up = real_openat(cur, "..", O_RDONLY | O_DIRECTORY | O_CLOEXEC, 0);
        if (up < 0)
            break;
        if (fstat(up, &parent) == 0 && parent.st_dev == here.st_dev &&
            parent.st_ino == here.st_ino) {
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
    return 0;
}

extern const char *compat_vol_wrap(const char *path, char *scratch, size_t capacity, int *resolved);
extern int compat_fsname_check_target(const char *source, int source_dirfd, const char *target,
                                      int source_lookup_flags);

int renameatx_np(int fromfd, const char *from, int tofd, const char *to, unsigned int flags) {
    if (compat_exfat_resolve() != 0) {
        errno = ENOSYS;
        return -1;
    }
    char from_volume[COMPAT_PATH_MAX];
    char to_volume[COMPAT_PATH_MAX];
    int from_exfat = compat_volume_id(fromfd, from_volume, sizeof from_volume);
    int to_exfat = compat_volume_id(tofd, to_volume, sizeof to_volume);
    if (from_exfat != to_exfat ||
        (from_exfat && to_exfat && strcmp(from_volume, to_volume) != 0)) {
        errno = EXDEV;
        return -1;
    }
    if (from_exfat && (flags & (COMPAT_RENAME_SWAP | COMPAT_RENAME_EXCL)) != 0) {
        errno = ENOTSUP;
        return -1;
    }
    if (from == NULL || to == NULL)
        return real_renameatx_np(fromfd, from, tofd, to, flags);
    char from_scratch[COMPAT_VOL_PATH_MAX];
    char to_scratch[COMPAT_VOL_PATH_MAX];
    int from_resolved = 0;
    int to_resolved = 0;
    const char *from_target = compat_vol_wrap(from, from_scratch, sizeof from_scratch,
                                              &from_resolved);
    if (from_target == NULL)
        return -1;
    const char *to_target = compat_vol_wrap(to, to_scratch, sizeof to_scratch, &to_resolved);
    if (to_target == NULL)
        return -1;
    if (compat_fsname_check_target(from_target, fromfd, to_target, AT_SYMLINK_NOFOLLOW) != 0)
        return -1;
    return real_renameatx_np(fromfd, from_target, tofd, to_target, flags);
}

static uint64_t compat_parse_size(const char *text) {
    if (text == NULL)
        return 0;
    char *end = NULL;
    unsigned long long value = strtoull(text, &end, 10);
    if (end != NULL) {
        if (*end == 'k' || *end == 'K')
            value <<= 10;
        else if (*end == 'm' || *end == 'M')
            value <<= 20;
        else if (*end == 'g' || *end == 'G')
            value <<= 30;
    }
    return value;
}

static int compat_hdiutil_run(int argc, char *const argv[]) {
    if (compat_exfat_resolve() != 0)
        return 1;
    if (argc < 2)
        return 1;
    const char *action = argv[1];
    if (strcmp(action, "create") == 0) {
        uint64_t size = 0;
        const char *image = NULL;
        const char *filesystem = NULL;
        for (int i = 2; i < argc; i++) {
            if (strcmp(argv[i], "-size") == 0 && i + 1 < argc) {
                size = compat_parse_size(argv[++i]);
            } else if (strcmp(argv[i], "-fs") == 0 && i + 1 < argc) {
                filesystem = argv[++i];
            } else if ((strcmp(argv[i], "-volname") == 0 || strcmp(argv[i], "-type") == 0 ||
                        strcmp(argv[i], "-layout") == 0 ||
                        strcmp(argv[i], "-partitionType") == 0) &&
                       i + 1 < argc) {
                i++;
            } else if (argv[i][0] != '-') {
                image = argv[i];
            }
        }
        if (image == NULL)
            return 1;
        int fd = open(image, O_CREAT | O_TRUNC | O_RDWR, 0644);
        if (fd < 0)
            return 1;
        if (size > 0 && ftruncate(fd, (off_t)size) != 0) {
            close(fd);
            return 1;
        }
        close(fd);
        const char *volume_fs = filesystem != NULL ? filesystem : "HFS+";
        if (real_setxattr(image, COMPAT_VOLUME_TYPE_XATTR, volume_fs, strlen(volume_fs), 0, 0) != 0)
            return 1;
        return 0;
    }
    if (strcmp(action, "attach") == 0) {
        const char *mountpoint = NULL;
        const char *image = NULL;
        const char *volume_name = NULL;
        for (int i = 2; i < argc; i++) {
            if (strcmp(argv[i], "-mountpoint") == 0 && i + 1 < argc) {
                mountpoint = argv[++i];
            } else if (strcmp(argv[i], "-volname") == 0 && i + 1 < argc) {
                volume_name = argv[++i];
            } else if ((strcmp(argv[i], "-imagekey") == 0 || strcmp(argv[i], "-imageval") == 0 ||
                        strcmp(argv[i], "-shadow") == 0) &&
                       i + 1 < argc) {
                i++;
            } else if (argv[i][0] != '-') {
                image = argv[i];
            }
        }
        if (image == NULL)
            return 1;
        struct stat status;
        if (stat(image, &status) != 0)
            return 1;
        char filesystem[COMPAT_VOLUME_FS_MAX];
        snprintf(filesystem, sizeof filesystem, "HFS+");
        int image_fd = real_openat(AT_FDCWD, image, O_RDONLY | O_CLOEXEC, 0);
        if (image_fd >= 0) {
            ssize_t fs_length = real_fgetxattr(image_fd, COMPAT_VOLUME_TYPE_XATTR, filesystem,
                                               sizeof filesystem - 1, 0, 0);
            if (fs_length > 0)
                filesystem[fs_length] = '\0';
            close(image_fd);
        }
        char default_point[COMPAT_PATH_MAX];
        if (mountpoint == NULL) {
            if (volume_name == NULL)
                return 1;
            snprintf(default_point, sizeof default_point, "/Volumes/%s", volume_name);
            mountpoint = default_point;
        }
        if (stat(mountpoint, &status) != 0)
            return 1;
        size_t length = strlen(mountpoint);
        if (real_setxattr(mountpoint, COMPAT_EXFAT_XATTR, mountpoint, length, 0, 0) != 0)
            return 1;
        if (real_setxattr(mountpoint, COMPAT_VOLUME_TYPE_XATTR, filesystem, strlen(filesystem), 0,
                          0) != 0) {
            real_removexattr(mountpoint, COMPAT_EXFAT_XATTR, 0);
            return 1;
        }
        return 0;
    }
    if (strcmp(action, "detach") == 0) {
        const char *target = NULL;
        for (int i = 2; i < argc; i++) {
            if (argv[i][0] != '-')
                target = argv[i];
        }
        if (target == NULL)
            return 1;
        if (real_removexattr(target, COMPAT_EXFAT_XATTR, 0) != 0 &&
            errno != ENOATTR && errno != ENOENT && errno != ENODATA)
            return 1;
        if (real_removexattr(target, COMPAT_VOLUME_TYPE_XATTR, 0) != 0 &&
            errno != ENOATTR && errno != ENOENT && errno != ENODATA)
            return 1;
        return 0;
    }
    return 1;
}

static int compat_is_hdiutil(const char *path) {
    if (path == NULL)
        return 0;
    const char *slash = strrchr(path, '/');
    const char *base = slash != NULL ? slash + 1 : path;
    return strcmp(base, "hdiutil") == 0;
}

static int compat_spawn_emulated(pid_t *pid, char *const argv[]) {
    int argc = 0;
    if (argv != NULL) {
        while (argv[argc] != NULL && argc < 128)
            argc++;
    }
    int status = compat_hdiutil_run(argc, argv);
    pid_t child = fork();
    if (child < 0)
        return errno;
    if (child == 0)
        _exit(status);
    *pid = child;
    return 0;
}

/* The exec/posix_spawn interposition lives in src/execenv.c; the emulated
   hdiutil volume is reached through these helpers from src/execenv.c. */
int compat_exfat_is_volume_tool(const char *path) { return compat_is_hdiutil(path); }

int compat_exfat_run_volume_tool(int argc, char *const argv[]) {
    if (compat_exfat_resolve() != 0)
        return 1;
    return compat_hdiutil_run(argc, argv);
}

int compat_exfat_spawn_volume_tool(pid_t *pid, char *const argv[]) {
    if (compat_exfat_resolve() != 0)
        return ENOSYS;
    return compat_spawn_emulated(pid, argv);
}
