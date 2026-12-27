#include <dlfcn.h>
#include <errno.h>
#include <grp.h>
#include <stdint.h>
#include <sys/stat.h>
#include <unistd.h>

#define COMPAT_AT_SYMLINK_NOFOLLOW 0x0020

/* Darling accepts every chown request as a no-op even for an unprivileged
   caller changing the owner to another user. Darwin, like the Linux kernel,
   refuses a non-root caller's request to change the owner or to set a group it
   does not belong to with EPERM. Validate the request before delegating so the
   permission contract (fs.set_owner) is observable. */

typedef int (*compat_chown_fn)(const char *, uid_t, gid_t);
typedef int (*compat_fchown_fn)(int, uid_t, gid_t);
typedef int (*compat_fchownat_fn)(int, const char *, uid_t, gid_t, int);
typedef int (*compat_stat_fn)(const char *, struct stat *);
typedef int (*compat_lstat_fn)(const char *, struct stat *);
typedef int (*compat_fstat_fn)(int, struct stat *);

static int compat_group_member(gid_t group) {
    if (group == getegid())
        return 1;
    gid_t groups[256];
    int count = getgroups(256, groups);
    for (int index = 0; index < count; index++) {
        if (groups[index] == group)
            return 1;
    }
    return 0;
}

static int compat_ownership_allowed(uid_t current_uid, gid_t current_gid, uid_t uid, gid_t gid) {
    if (geteuid() == 0)
        return 1;
    if (uid != (uid_t)-1 && uid != current_uid)
        return 0;
    if (gid != (gid_t)-1 && gid != current_gid && !compat_group_member(gid))
        return 0;
    return 1;
}

int chown(const char *path, uid_t uid, gid_t gid) {
    static compat_chown_fn real;
    static compat_stat_fn query;
    if (real == NULL)
        real = (compat_chown_fn)dlsym(RTLD_NEXT, "chown");
    if (query == NULL)
        query = (compat_stat_fn)dlsym(RTLD_NEXT, "stat");
    if (real == NULL || query == NULL) {
        errno = ENOSYS;
        return -1;
    }
    struct stat status;
    if (query(path, &status) != 0)
        return real(path, uid, gid);
    if (!compat_ownership_allowed(status.st_uid, status.st_gid, uid, gid)) {
        errno = EPERM;
        return -1;
    }
    return real(path, uid, gid);
}

int lchown(const char *path, uid_t uid, gid_t gid) {
    static compat_chown_fn real;
    static compat_lstat_fn query;
    if (real == NULL)
        real = (compat_chown_fn)dlsym(RTLD_NEXT, "lchown");
    if (query == NULL)
        query = (compat_lstat_fn)dlsym(RTLD_NEXT, "lstat");
    if (real == NULL || query == NULL) {
        errno = ENOSYS;
        return -1;
    }
    struct stat status;
    if (query(path, &status) != 0)
        return real(path, uid, gid);
    if (!compat_ownership_allowed(status.st_uid, status.st_gid, uid, gid)) {
        errno = EPERM;
        return -1;
    }
    return real(path, uid, gid);
}

int fchown(int fd, uid_t uid, gid_t gid) {
    static compat_fchown_fn real;
    static compat_fstat_fn query;
    if (real == NULL)
        real = (compat_fchown_fn)dlsym(RTLD_NEXT, "fchown");
    if (query == NULL)
        query = (compat_fstat_fn)dlsym(RTLD_NEXT, "fstat");
    if (real == NULL || query == NULL) {
        errno = ENOSYS;
        return -1;
    }
    struct stat status;
    if (query(fd, &status) != 0)
        return real(fd, uid, gid);
    if (!compat_ownership_allowed(status.st_uid, status.st_gid, uid, gid)) {
        errno = EPERM;
        return -1;
    }
    return real(fd, uid, gid);
}

int fchownat(int fd, const char *path, uid_t uid, gid_t gid, int flags) {
    static compat_fchownat_fn real;
    static compat_stat_fn query_follow;
    static compat_lstat_fn query_nofollow;
    if (real == NULL)
        real = (compat_fchownat_fn)dlsym(RTLD_NEXT, "fchownat");
    if (query_follow == NULL)
        query_follow = (compat_stat_fn)dlsym(RTLD_NEXT, "stat");
    if (query_nofollow == NULL)
        query_nofollow = (compat_lstat_fn)dlsym(RTLD_NEXT, "lstat");
    if (real == NULL || query_follow == NULL || query_nofollow == NULL) {
        errno = ENOSYS;
        return -1;
    }
    struct stat status;
    int queried = (flags & COMPAT_AT_SYMLINK_NOFOLLOW) != 0 ? query_nofollow(path, &status)
                                                     : query_follow(path, &status);
    if (queried != 0)
        return real(fd, path, uid, gid, flags);
    if (!compat_ownership_allowed(status.st_uid, status.st_gid, uid, gid)) {
        errno = EPERM;
        return -1;
    }
    return real(fd, path, uid, gid, flags);
}
