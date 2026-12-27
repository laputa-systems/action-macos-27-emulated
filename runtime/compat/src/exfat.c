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
#define COMPAT_RENAME_SWAP 0x00000002
#define COMPAT_RENAME_EXCL 0x00000004
#define COMPAT_PATH_MAX 1024

typedef int (*renameatx_np_fn)(int, const char *, int, const char *, unsigned int);
typedef int (*spawn_fn)(pid_t *, const char *, const posix_spawn_file_actions_t *,
                        const posix_spawnattr_t *, char *const[], char *const[]);
typedef int (*execv_fn)(const char *, char *const[]);
typedef int (*execvp_fn)(const char *, char *const[]);
typedef int (*execve_fn)(const char *, char *const[], char *const[]);
typedef ssize_t (*fgetxattr_fn)(int, const char *, void *, size_t, uint32_t, int);
typedef int (*setxattr_fn)(const char *, const char *, const void *, size_t, uint32_t, int);
typedef int (*removexattr_fn)(const char *, const char *, int);
typedef int (*openat_fn)(int, const char *, int, ...);

static renameatx_np_fn real_renameatx_np;
static spawn_fn real_posix_spawn;
static spawn_fn real_posix_spawnp;
static execv_fn real_execv;
static execvp_fn real_execvp;
static execve_fn real_execve;

extern unsigned long compat_ignored_signals(void);
extern char **environ;

/* Guest children must keep the compat layer and any inherited ignored-signal
   state when a caller replaces the environment. ptytest spawns shells with a
   hermetic environment; without these entries the child runs without the
   launchd shim and hangs on startup. */
#define COMPAT_ENV_CAPACITY 256
#define COMPAT_ENV_ENTRIES 4
#define COMPAT_ENV_ENTRY_SIZE 1024

struct compat_env_buffer {
    char *storage[COMPAT_ENV_CAPACITY];
    char entries[COMPAT_ENV_ENTRIES][COMPAT_ENV_ENTRY_SIZE];
    int used;
};

static char compat_library_path[1024];
static int compat_flat_namespace;

__attribute__((constructor)) static void compat_env_capture(void) {
    const char *inserted = getenv("DYLD_INSERT_LIBRARIES");
    if (inserted != NULL && inserted[0] != '\0' && inserted[0] != '.' &&
        strlen(inserted) < sizeof compat_library_path) {
        strcpy(compat_library_path, inserted);
        const char *flat = getenv("DYLD_FORCE_FLAT_NAMESPACE");
        compat_flat_namespace = flat != NULL && strcmp(flat, "1") == 0;
    }
}

static int compat_env_has(char *const envp[], int count, const char *prefix) {
    size_t length = strlen(prefix);
    for (int i = 0; i < count; i++) {
        if (strncmp(envp[i], prefix, length) == 0)
            return 1;
    }
    return 0;
}

static char *const *compat_env_with_ignored(char *const envp[], struct compat_env_buffer *buffer) {
    if (envp == NULL)
        return envp;
    int count = 0;
    while (envp[count] != NULL && count < COMPAT_ENV_CAPACITY - COMPAT_ENV_ENTRIES - 1)
        count++;
    if (envp[count] != NULL)
        return envp;
    unsigned long mask = compat_ignored_signals();
    int need_ignored = mask != 0 && !compat_env_has(envp, count, "DARLING_COMPAT_IGNORED_SIGNALS=");
    int need_library = compat_library_path[0] != '\0' &&
                       !compat_env_has(envp, count, "DYLD_INSERT_LIBRARIES=");
    int need_flat = compat_library_path[0] != '\0' && compat_flat_namespace &&
                    !compat_env_has(envp, count, "DYLD_FORCE_FLAT_NAMESPACE=");
    int extra = need_ignored + need_library + need_flat;
    if (extra == 0)
        return envp;
    for (int i = 0; i < count; i++)
        buffer->storage[i] = (char *)envp[i];
    int at = count;
    buffer->used = 0;
    if (need_ignored) {
        snprintf(buffer->entries[buffer->used], COMPAT_ENV_ENTRY_SIZE,
                 "DARLING_COMPAT_IGNORED_SIGNALS=%lx", mask);
        buffer->storage[at++] = buffer->entries[buffer->used++];
    }
    if (need_library) {
        snprintf(buffer->entries[buffer->used], COMPAT_ENV_ENTRY_SIZE,
                 "DYLD_INSERT_LIBRARIES=%s", compat_library_path);
        buffer->storage[at++] = buffer->entries[buffer->used++];
    }
    if (need_flat) {
        snprintf(buffer->entries[buffer->used], COMPAT_ENV_ENTRY_SIZE,
                 "DYLD_FORCE_FLAT_NAMESPACE=1");
        buffer->storage[at++] = buffer->entries[buffer->used++];
    }
    buffer->storage[at] = NULL;
    return (char *const *)buffer->storage;
}
static fgetxattr_fn real_fgetxattr;
static setxattr_fn real_setxattr;
static removexattr_fn real_removexattr;
static openat_fn real_openat;

static int compat_exfat_resolve(void) {
    if (real_renameatx_np != NULL)
        return 0;
    real_renameatx_np = (renameatx_np_fn)dlsym(RTLD_NEXT, "renameatx_np");
    real_posix_spawn = (spawn_fn)dlsym(RTLD_NEXT, "posix_spawn");
    real_posix_spawnp = (spawn_fn)dlsym(RTLD_NEXT, "posix_spawnp");
    real_execv = (execv_fn)dlsym(RTLD_NEXT, "execv");
    real_execvp = (execvp_fn)dlsym(RTLD_NEXT, "execvp");
    real_execve = (execve_fn)dlsym(RTLD_NEXT, "execve");
    real_fgetxattr = (fgetxattr_fn)dlsym(RTLD_NEXT, "fgetxattr");
    real_setxattr = (setxattr_fn)dlsym(RTLD_NEXT, "setxattr");
    real_removexattr = (removexattr_fn)dlsym(RTLD_NEXT, "removexattr");
    real_openat = (openat_fn)dlsym(RTLD_NEXT, "openat");
    if (real_renameatx_np == NULL || real_posix_spawn == NULL || real_posix_spawnp == NULL ||
        real_execv == NULL || real_execvp == NULL || real_execve == NULL ||
        real_fgetxattr == NULL || real_setxattr == NULL || real_removexattr == NULL ||
        real_openat == NULL) {
        errno = ENOSYS;
        return -1;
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
    return real_renameatx_np(fromfd, from, tofd, to, flags);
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
    if (argc < 2)
        return 1;
    const char *action = argv[1];
    if (strcmp(action, "create") == 0) {
        uint64_t size = 0;
        const char *image = NULL;
        for (int i = 2; i < argc; i++) {
            if (strcmp(argv[i], "-size") == 0 && i + 1 < argc) {
                size = compat_parse_size(argv[++i]);
            } else if ((strcmp(argv[i], "-fs") == 0 || strcmp(argv[i], "-volname") == 0 ||
                        strcmp(argv[i], "-type") == 0 || strcmp(argv[i], "-layout") == 0 ||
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

int posix_spawn(pid_t *pid, const char *path, const posix_spawn_file_actions_t *file_actions,
                const posix_spawnattr_t *attrp, char *const argv[], char *const envp[]) {
    if (compat_exfat_resolve() != 0)
        return ENOSYS;
    if (compat_is_hdiutil(path))
        return compat_spawn_emulated(pid, argv);
    struct compat_env_buffer buffer;
    char *const *env = compat_env_with_ignored(envp, &buffer);
    return real_posix_spawn(pid, path, file_actions, attrp, argv, env);
}

int posix_spawnp(pid_t *pid, const char *file, const posix_spawn_file_actions_t *file_actions,
                 const posix_spawnattr_t *attrp, char *const argv[], char *const envp[]) {
    if (compat_exfat_resolve() != 0)
        return ENOSYS;
    if (compat_is_hdiutil(file))
        return compat_spawn_emulated(pid, argv);
    struct compat_env_buffer buffer;
    char *const *env = compat_env_with_ignored(envp, &buffer);
    return real_posix_spawnp(pid, file, file_actions, attrp, argv, env);
}

int execv(const char *path, char *const argv[]) {
    if (compat_exfat_resolve() != 0)
        return -1;
    if (compat_is_hdiutil(path)) {
        int argc = 0;
        while (argv != NULL && argv[argc] != NULL && argc < 128)
            argc++;
        _exit(compat_hdiutil_run(argc, argv));
    }
    struct compat_env_buffer buffer;
    char *const *env = compat_env_with_ignored((char *const *)environ, &buffer);
    if (env != (char *const *)environ)
        return real_execve(path, argv, env);
    return real_execv(path, argv);
}

int execvp(const char *file, char *const argv[]) {
    if (compat_exfat_resolve() != 0)
        return -1;
    if (compat_is_hdiutil(file)) {
        int argc = 0;
        while (argv != NULL && argv[argc] != NULL && argc < 128)
            argc++;
        _exit(compat_hdiutil_run(argc, argv));
    }
    struct compat_env_buffer buffer;
    char *const *env = compat_env_with_ignored((char *const *)environ, &buffer);
    if (env == (char *const *)environ)
        return real_execvp(file, argv);
    if (strchr(file, '/') != NULL)
        return real_execve(file, argv, env);
    const char *path = getenv("PATH");
    if (path == NULL)
        path = "/usr/bin:/bin";
    int saved = ENOENT;
    const char *segment = path;
    while (1) {
        const char *colon = strchr(segment, ':');
        size_t length = colon != NULL ? (size_t)(colon - segment) : strlen(segment);
        char candidate[1024];
        if (length == 0) {
            if (strlen(file) < sizeof candidate) {
                strcpy(candidate, file);
                real_execve(candidate, argv, env);
                saved = errno;
            }
        } else if (length + 1 + strlen(file) < sizeof candidate) {
            memcpy(candidate, segment, length);
            candidate[length] = '/';
            strcpy(candidate + length + 1, file);
            real_execve(candidate, argv, env);
            saved = errno;
        }
        if (colon == NULL)
            break;
        segment = colon + 1;
    }
    errno = saved;
    return -1;
}

int execve(const char *path, char *const argv[], char *const envp[]) {
    if (compat_exfat_resolve() != 0)
        return -1;
    if (compat_is_hdiutil(path)) {
        int argc = 0;
        while (argv != NULL && argv[argc] != NULL && argc < 128)
            argc++;
        _exit(compat_hdiutil_run(argc, argv));
    }
    struct compat_env_buffer buffer;
    char *const *env = compat_env_with_ignored(envp, &buffer);
    return real_execve(path, argv, env);
}
