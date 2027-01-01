#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <sched.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>

/* Darwin's `/.vol/<device>/<inode>` names an existing file by its identity, so
   AF_UNIX addresses longer than sockaddr_un.sun_path can name a socket through
   the directory that holds it. Darling's vchroot has no `/.vol` namespace and
   Linux socket addresses stop at 108 bytes. Emulate the namespace by
   remembering the path of each file whose stat the program performed and
   translating `/.vol` paths through that table; socket addresses that remain
   longer than sun_path go through /proc/self/fd, the same short name XSH's
   Linux path uses. */

#define COMPAT_VOL_PREFIX "/.vol/"
#define COMPAT_VOL_CACHE 512
#define COMPAT_VOL_PATH_MAX 4096
#define COMPAT_O_SYMLINK 0x200000

extern int compat_fsname_check_target(const char *source, int source_dirfd, const char *target,
                                      int source_lookup_flags);

struct compat_vol_entry {
    uint64_t device;
    uint64_t inode;
    char path[COMPAT_VOL_PATH_MAX];
};

static struct compat_vol_entry compat_vol_cache[COMPAT_VOL_CACHE];
static volatile int compat_vol_lock;
static volatile pid_t compat_vol_lock_owner;

typedef int (*compat_fstatat_fn)(int, const char *, struct stat *, int);
typedef int (*compat_chmod_fn)(const char *, mode_t);
typedef int (*compat_fchmodat_fn)(int, const char *, mode_t, int);
typedef int (*compat_rename_fn)(const char *, const char *);
typedef int (*compat_renameat_fn)(int, const char *, int, const char *);
typedef int (*compat_renamex_np_fn)(const char *, const char *, unsigned int);
typedef int (*compat_unlink_fn)(const char *);
typedef int (*compat_unlinkat_fn)(int, const char *, int);
typedef int (*compat_bind_fn)(int, const struct sockaddr *, socklen_t);
typedef int (*compat_connect_fn)(int, const struct sockaddr *, socklen_t);
typedef int (*compat_lstat_fn)(const char *, struct stat *);
typedef int (*compat_open_fn)(const char *, int, ...);
typedef int (*compat_access_fn)(const char *, int);

static void compat_vol_lock_acquire(void) {
    pid_t self = getpid();
    for (;;) {
        if (__atomic_exchange_n(&compat_vol_lock, 1, __ATOMIC_ACQUIRE) == 0) {
            compat_vol_lock_owner = self;
            return;
        }
        if (compat_vol_lock_owner != self) {
            compat_vol_lock_owner = self;
            return;
        }
        sched_yield();
    }
}

static void compat_vol_lock_release(void) {
    compat_vol_lock_owner = 0;
    __atomic_store_n(&compat_vol_lock, 0, __ATOMIC_RELEASE);
}

/* macOS has no procfs; Darling forwards `/proc` to the Linux host's procfs.
   Tests that probe it to choose Linux-only behavior then observe the Linux
   host in a Darwin guest. Report the Darwin surface: no `/proc` entries. */
static int compat_path_hidden(const char *path) {
    return path != NULL &&
           (strcmp(path, "/proc") == 0 || strncmp(path, "/proc/", 6) == 0);
}

static size_t compat_vol_slot(uint64_t device, uint64_t inode) {
    uint64_t mixed = (device * 0x9e3779b97f4a7c15ULL) ^ (inode * 0xbf58476d1ce4e5b9ULL);
    return (size_t)((mixed ^ (mixed >> 29)) % COMPAT_VOL_CACHE);
}

/* libsystem_c's getcwd fallback for an unsearchable working directory stats
   relative path components through the compat stat wrappers, whose
   compat_vol_note calls getcwd again and re-enters the fallback until the
   stack overflows. The thread-local guard keeps a compat getcwd from
   re-entering itself: while one runs, relative paths are not recorded and a
   nested getcwd fails like an unavailable path. */
static __thread int compat_vol_getcwd_active;

char *compat_vol_getcwd(char *buffer, size_t size) {
    if (compat_vol_getcwd_active != 0) {
        errno = ERANGE;
        return NULL;
    }
    compat_vol_getcwd_active = 1;
    char *result = getcwd(buffer, size);
    compat_vol_getcwd_active = 0;
    return result;
}

static void compat_vol_record(const char *path, uint64_t device, uint64_t inode) {
    if (path == NULL || path[0] == '\0' || strncmp(path, COMPAT_VOL_PREFIX, 6) == 0 ||
        compat_path_hidden(path))
        return;
    char absolute[COMPAT_VOL_PATH_MAX];
    if (path[0] == '/') {
        if (strlen(path) >= sizeof absolute)
            return;
        strcpy(absolute, path);
    } else {
        char cwd[COMPAT_VOL_PATH_MAX];
        if (compat_vol_getcwd(cwd, sizeof cwd) == NULL)
            return;
        int written = snprintf(absolute, sizeof absolute, "%s/%s", cwd, path);
        if (written <= 0 || (size_t)written >= sizeof absolute)
            return;
    }
    compat_vol_lock_acquire();
    size_t slot = compat_vol_slot(device, inode);
    for (size_t probes = 0; probes < COMPAT_VOL_CACHE; probes++) {
        size_t index = (slot + probes) % COMPAT_VOL_CACHE;
        if (!compat_vol_cache[index].path[0] ||
            (compat_vol_cache[index].device == device && compat_vol_cache[index].inode == inode)) {
            slot = index;
            break;
        }
    }
    compat_vol_cache[slot].device = device;
    compat_vol_cache[slot].inode = inode;
    strcpy(compat_vol_cache[slot].path, absolute);
    compat_vol_lock_release();
}

/* Returns 1 when `path` was a `/.vol` name and was resolved into `out`,
   -1 when it was a `/.vol` name that names nothing known, and 0 otherwise. */
static int compat_vol_resolve(const char *path, char *out, size_t capacity) {
    if (path == NULL || strncmp(path, COMPAT_VOL_PREFIX, 6) != 0)
        return 0;
    const char *cursor = path + 6;
    char *end = NULL;
    unsigned long long device = strtoull(cursor, &end, 10);
    if (end == cursor || *end != '/')
        return -1;
    cursor = end + 1;
    unsigned long long inode = strtoull(cursor, &end, 10);
    if (end == cursor || (*end != '/' && *end != '\0'))
        return -1;
    const char *rest = end;
    size_t rest_length = strlen(rest);
    char found[COMPAT_VOL_PATH_MAX];
    int hit = 0;
    compat_vol_lock_acquire();
    size_t slot = compat_vol_slot(device, inode);
    for (size_t probes = 0; probes < COMPAT_VOL_CACHE; probes++) {
        struct compat_vol_entry *entry = &compat_vol_cache[(slot + probes) % COMPAT_VOL_CACHE];
        if (!entry->path[0])
            break;
        if (entry->device == device && entry->inode == inode) {
            strcpy(found, entry->path);
            hit = 1;
            break;
        }
    }
    compat_vol_lock_release();
    if (!hit) {
        errno = ENOENT;
        return -1;
    }
    size_t base = strlen(found);
    if (base + rest_length >= capacity) {
        errno = ENAMETOOLONG;
        return -1;
    }
    memcpy(out, found, base);
    memcpy(out + base, rest, rest_length + 1);
    return 1;
}

/* Resolves a path into `scratch` when it is a `/.vol` name; returns NULL on an
   unknown `/.vol` path (errno set), the original pointer otherwise. */
static const char *compat_vol_translate(const char *path, char *scratch, size_t capacity,
                                        int *resolved) {
    *resolved = 0;
    int state = compat_vol_resolve(path, scratch, capacity);
    if (state < 0)
        return NULL;
    if (state > 0) {
        *resolved = 1;
        return scratch;
    }
    return path;
}

/* F4-05 fsmeta.c owns stat/lstat/fstatat (it also applies Darwin birthtime);
   it calls these helpers to translate /.vol paths and hide /proc first. */
int compat_vol_hidden(const char *path) { return compat_path_hidden(path); }

const char *compat_vol_wrap(const char *path, char *scratch, size_t capacity, int *resolved) {
    if (compat_path_hidden(path)) {
        errno = ENOENT;
        return NULL;
    }
    return compat_vol_translate(path, scratch, capacity, resolved);
}

void compat_vol_note(const char *path, uint64_t device, uint64_t inode) {
    compat_vol_record(path, device, inode);
}

int access(const char *path, int mode) {
    static compat_access_fn fn;
    extern int compat_devfs_check_meta(const char *path, char *out, size_t out_size);
    char dev_scratch[256];
    int dev = compat_devfs_check_meta(path, dev_scratch, sizeof dev_scratch);
    if (dev < 0)
        return -1;
    if (dev > 0)
        path = dev_scratch;
    if (compat_path_hidden(path)) {
        errno = ENOENT;
        return -1;
    }
    if (fn == NULL) {
        fn = (compat_access_fn)dlsym(RTLD_NEXT, "access");
        if (fn == NULL) {
            errno = ENOSYS;
            return -1;
        }
    }
    char scratch[COMPAT_VOL_PATH_MAX];
    int resolved = 0;
    const char *target = compat_vol_translate(path, scratch, sizeof scratch, &resolved);
    if (target == NULL)
        return -1;
    return fn(target, mode);
}

int chmod(const char *path, mode_t mode) {
    static compat_chmod_fn fn;
    if (fn == NULL) {
        fn = (compat_chmod_fn)dlsym(RTLD_NEXT, "chmod");
        if (fn == NULL) {
            errno = ENOSYS;
            return -1;
        }
    }
    char scratch[COMPAT_VOL_PATH_MAX];
    int resolved = 0;
    const char *target = compat_vol_translate(path, scratch, sizeof scratch, &resolved);
    if (target == NULL)
        return -1;
    return fn(target, mode);
}

int fchmodat(int fd, const char *path, mode_t mode, int flags) {
    static compat_fchmodat_fn fn;
    if (fn == NULL) {
        fn = (compat_fchmodat_fn)dlsym(RTLD_NEXT, "fchmodat");
        if (fn == NULL) {
            errno = ENOSYS;
            return -1;
        }
    }
    char scratch[COMPAT_VOL_PATH_MAX];
    int resolved = 0;
    const char *target = compat_vol_translate(path, scratch, sizeof scratch, &resolved);
    if (target == NULL)
        return -1;
    return fn(fd, target, mode, flags);
}

static int compat_two_path_call(const char *name, const char *from, const char *to, int dirfd_mode,
                                int fromfd, int tofd, unsigned int flags) {
    char from_scratch[COMPAT_VOL_PATH_MAX];
    char to_scratch[COMPAT_VOL_PATH_MAX];
    int from_resolved = 0;
    int to_resolved = 0;
    const char *from_target = compat_vol_translate(from, from_scratch, sizeof from_scratch,
                                                   &from_resolved);
    if (from_target == NULL)
        return -1;
    const char *to_target = compat_vol_translate(to, to_scratch, sizeof to_scratch, &to_resolved);
    if (to_target == NULL)
        return -1;
    if (compat_fsname_check_target(from_target, dirfd_mode != 0 ? fromfd : AT_FDCWD, to_target,
                                   AT_SYMLINK_NOFOLLOW) != 0)
        return -1;
    if (strcmp(name, "rename") == 0) {
        static compat_rename_fn fn;
        if (fn == NULL) {
            fn = (compat_rename_fn)dlsym(RTLD_NEXT, "rename");
            if (fn == NULL) {
                errno = ENOSYS;
                return -1;
            }
        }
        return fn(from_target, to_target);
    }
    if (strcmp(name, "renameat") == 0) {
        static compat_renameat_fn fn;
        if (fn == NULL) {
            fn = (compat_renameat_fn)dlsym(RTLD_NEXT, "renameat");
            if (fn == NULL) {
                errno = ENOSYS;
                return -1;
            }
        }
        return fn(fromfd, from_target, tofd, to_target);
    }
    static compat_renamex_np_fn fn;
    if (fn == NULL) {
        fn = (compat_renamex_np_fn)dlsym(RTLD_NEXT, "renamex_np");
        if (fn == NULL) {
            errno = ENOSYS;
            return -1;
        }
    }
    (void)dirfd_mode;
    return fn(from_target, to_target, flags);
}

int rename(const char *from, const char *to) {
    return compat_two_path_call("rename", from, to, 0, 0, 0, 0);
}

int renameat(int fromfd, const char *from, int tofd, const char *to) {
    return compat_two_path_call("renameat", from, to, 1, fromfd, tofd, 0);
}

int renamex_np(const char *from, const char *to, unsigned int flags) {
    return compat_two_path_call("renamex_np", from, to, 0, 0, 0, flags);
}

int unlink(const char *path) {
    static compat_unlink_fn fn;
    if (fn == NULL) {
        fn = (compat_unlink_fn)dlsym(RTLD_NEXT, "unlink");
        if (fn == NULL) {
            errno = ENOSYS;
            return -1;
        }
    }
    char scratch[COMPAT_VOL_PATH_MAX];
    int resolved = 0;
    const char *target = compat_vol_translate(path, scratch, sizeof scratch, &resolved);
    if (target == NULL)
        return -1;
    return fn(target);
}

int unlinkat(int fd, const char *path, int flags) {
    static compat_unlinkat_fn fn;
    if (fn == NULL) {
        fn = (compat_unlinkat_fn)dlsym(RTLD_NEXT, "unlinkat");
        if (fn == NULL) {
            errno = ENOSYS;
            return -1;
        }
    }
    char scratch[COMPAT_VOL_PATH_MAX];
    int resolved = 0;
    const char *target = compat_vol_translate(path, scratch, sizeof scratch, &resolved);
    if (target == NULL)
        return -1;
    return fn(fd, target, flags);
}

static int compat_socket_address(const struct sockaddr *address, socklen_t length, int for_bind,
                                 struct sockaddr_un *translated, socklen_t *translated_length,
                                 int *held_descriptor) {
    *held_descriptor = -1;
    if (address == NULL || (size_t)length < offsetof(struct sockaddr_un, sun_path) + 1)
        return 0;
    if (address->sa_family != AF_UNIX)
        return 0;
    const struct sockaddr_un *original = (const struct sockaddr_un *)address;
    size_t path_capacity = (size_t)length - offsetof(struct sockaddr_un, sun_path);
    if (path_capacity > sizeof original->sun_path)
        path_capacity = sizeof original->sun_path;
    char path[sizeof original->sun_path + 1];
    memcpy(path, original->sun_path, path_capacity);
    path[path_capacity] = '\0';
    if (strncmp(path, COMPAT_VOL_PREFIX, 6) != 0)
        return 0;
    char resolved[COMPAT_VOL_PATH_MAX];
    if (compat_vol_resolve(path, resolved, sizeof resolved) < 0)
        return -1;
    char short_path[sizeof translated->sun_path];
    if (strlen(resolved) < sizeof short_path) {
        strcpy(short_path, resolved);
    } else if (for_bind) {
        const char *slash = strrchr(resolved, '/');
        if (slash == NULL || slash == resolved) {
            errno = ENAMETOOLONG;
            return -1;
        }
        size_t parent_length = (size_t)(slash - resolved);
        char parent[COMPAT_VOL_PATH_MAX];
        memcpy(parent, resolved, parent_length);
        parent[parent_length] = '\0';
        static compat_open_fn compat_open;
        if (compat_open == NULL)
            compat_open = (compat_open_fn)dlsym(RTLD_NEXT, "open");
        if (compat_open == NULL) {
            errno = ENOSYS;
            return -1;
        }
        int directory = compat_open(parent, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
        if (directory < 0)
            return -1;
        int written = snprintf(short_path, sizeof short_path, "/proc/self/fd/%d%s", directory, slash);
        if (written <= 0 || (size_t)written >= sizeof short_path) {
            close(directory);
            errno = ENAMETOOLONG;
            return -1;
        }
        *held_descriptor = directory;
    } else {
        static compat_open_fn compat_open;
        if (compat_open == NULL)
            compat_open = (compat_open_fn)dlsym(RTLD_NEXT, "open");
        if (compat_open == NULL) {
            errno = ENOSYS;
            return -1;
        }
        int descriptor = compat_open(resolved, COMPAT_O_SYMLINK | O_CLOEXEC);
        if (descriptor < 0)
            return -1;
        int written = snprintf(short_path, sizeof short_path, "/proc/self/fd/%d", descriptor);
        if (written <= 0 || (size_t)written >= sizeof short_path) {
            close(descriptor);
            errno = ENAMETOOLONG;
            return -1;
        }
        *held_descriptor = descriptor;
    }
    memset(translated, 0, sizeof *translated);
    translated->sun_family = AF_UNIX;
    size_t path_length = strlen(short_path) + 1;
    translated->sun_len = (uint8_t)(offsetof(struct sockaddr_un, sun_path) + path_length);
    memcpy(translated->sun_path, short_path, path_length);
    *translated_length = (socklen_t)(offsetof(struct sockaddr_un, sun_path) + path_length);
    return 1;
}

/* Darwin bind(2) reports EADDRINUSE for an existing path; Linux follows a
   final dangling symbolic link and creates the socket at its target. Linux
   bind has no no-follow mode, so an entry created between this check and the
   bind can still be followed. */
static int compat_bind_path_exists(const struct sockaddr *address, socklen_t length) {
    if (address == NULL || (size_t)length < offsetof(struct sockaddr_un, sun_path) + 1)
        return 0;
    if (address->sa_family != AF_UNIX)
        return 0;
    const struct sockaddr_un *original = (const struct sockaddr_un *)address;
    size_t path_capacity = (size_t)length - offsetof(struct sockaddr_un, sun_path);
    if (path_capacity > sizeof original->sun_path)
        path_capacity = sizeof original->sun_path;
    char path[sizeof original->sun_path + 1];
    memcpy(path, original->sun_path, path_capacity);
    path[path_capacity] = '\0';
    if (path[0] == '\0')
        return 0;
    char resolved[COMPAT_VOL_PATH_MAX];
    const char *target = path;
    if (strncmp(path, COMPAT_VOL_PREFIX, 6) == 0) {
        if (compat_vol_resolve(path, resolved, sizeof resolved) < 0)
            return 0;
        target = resolved;
    }
    static compat_lstat_fn compat_lstat;
    if (compat_lstat == NULL)
        compat_lstat = (compat_lstat_fn)dlsym(RTLD_NEXT, "lstat");
    if (compat_lstat == NULL)
        return 0;
    struct stat status;
    return compat_lstat(target, &status) == 0;
}

int bind(int fd, const struct sockaddr *address, socklen_t length) {
    static compat_bind_fn fn;
    if (fn == NULL) {
        fn = (compat_bind_fn)dlsym(RTLD_NEXT, "bind");
        if (fn == NULL) {
            errno = ENOSYS;
            return -1;
        }
    }
    struct sockaddr_un translated;
    socklen_t translated_length = 0;
    int held = -1;
    int state = compat_socket_address(address, length, 1, &translated, &translated_length, &held);
    if (state < 0)
        return -1;
    int saved = errno;
    if (compat_bind_path_exists(address, length)) {
        if (held >= 0)
            close(held);
        errno = EADDRINUSE;
        return -1;
    }
    errno = saved;
    int result = state > 0 ? fn(fd, (const struct sockaddr *)&translated, translated_length)
                           : fn(fd, address, length);
    saved = errno;
    if (held >= 0)
        close(held);
    errno = saved;
    return result;
}

int connect(int fd, const struct sockaddr *address, socklen_t length) {
    static compat_connect_fn fn;
    if (fn == NULL) {
        fn = (compat_connect_fn)dlsym(RTLD_NEXT, "connect");
        if (fn == NULL) {
            errno = ENOSYS;
            return -1;
        }
    }
    struct sockaddr_un translated;
    socklen_t translated_length = 0;
    int held = -1;
    int state = compat_socket_address(address, length, 0, &translated, &translated_length, &held);
    if (state < 0)
        return -1;
    int result = state > 0 ? fn(fd, (const struct sockaddr *)&translated, translated_length)
                           : fn(fd, address, length);
    int saved = errno;
    if (held >= 0)
        close(held);
    errno = saved;
    return result;
}
