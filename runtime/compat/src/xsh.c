#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <pwd.h>
#include <stdarg.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define COMPAT_PASSWD_PATH "/etc/passwd"
#define COMPAT_PASSWD_LINE 1024
#define COMPAT_PASSWD_BUFFER 4096

/* Darling's libsystem_info answers getpwuid/getpwnam through Directory Services,
   whose initialization asks launchd for the notification center; a non-root guest
   process waits forever on that Mach bootstrap lookup. Darwin's libinfo also
   serves these calls from the flat files, which is what this does. */
static int compat_next_field(char **cursor, char **field) {
    char *start = *cursor;
    if (start == NULL)
        return 0;
    char *sep = strchr(start, ':');
    if (sep == NULL) {
        *field = start;
        *cursor = NULL;
        return 1;
    }
    *sep = '\0';
    *field = start;
    *cursor = sep + 1;
    return 1;
}

static int compat_passwd_line(const char *line, struct passwd *pwd, char *buf, size_t buflen) {
    char copy[COMPAT_PASSWD_LINE];
    if (strlen(line) >= sizeof(copy))
        return 0;
    strcpy(copy, line);
    char *cursor = copy;
    char *name, *passwd, *uid, *gid, *gecos, *dir, *shell;
    if (!compat_next_field(&cursor, &name) || !compat_next_field(&cursor, &passwd) ||
        !compat_next_field(&cursor, &uid) || !compat_next_field(&cursor, &gid) ||
        !compat_next_field(&cursor, &gecos) || !compat_next_field(&cursor, &dir) ||
        !compat_next_field(&cursor, &shell))
        return 0;
    char *end = NULL;
    errno = 0;
    unsigned long uid_value = strtoul(uid, &end, 10);
    if (errno != 0 || end == uid || *end != '\0')
        return 0;
    errno = 0;
    unsigned long gid_value = strtoul(gid, &end, 10);
    if (errno != 0 || end == gid || *end != '\0')
        return 0;

    const char *fields[6] = { name, passwd, gecos, dir, shell, "" };
    size_t offset = 0;
    size_t offsets[6];
    for (size_t i = 0; i < 6; i++) {
        size_t len = strlen(fields[i]) + 1;
        if (offset + len > buflen) {
            errno = ERANGE;
            return -1;
        }
        memcpy(buf + offset, fields[i], len);
        offsets[i] = offset;
        offset += len;
    }
    pwd->pw_name = buf + offsets[0];
    pwd->pw_passwd = buf + offsets[1];
    pwd->pw_uid = (uid_t)uid_value;
    pwd->pw_gid = (gid_t)gid_value;
    pwd->pw_gecos = buf + offsets[2];
    pwd->pw_dir = buf + offsets[3];
    pwd->pw_shell = buf + offsets[4];
    pwd->pw_change = 0;
    pwd->pw_expire = 0;
    pwd->pw_class = buf + offsets[5];
    return 1;
}

static int compat_passwd_lookup(int by_uid, uid_t uid, const char *name, struct passwd *pwd,
                                char *buf, size_t buflen, struct passwd **result) {
    if (result == NULL)
        return EINVAL;
    *result = NULL;
    if (pwd == NULL || buf == NULL)
        return EINVAL;
    FILE *handle = fopen(COMPAT_PASSWD_PATH, "r");
    if (handle == NULL)
        return errno != 0 ? errno : ENOENT;
    char line[COMPAT_PASSWD_LINE];
    int status = 0;
    while (fgets(line, sizeof(line), handle) != NULL) {
        line[strcspn(line, "\r\n")] = '\0';
        if (line[0] == '\0' || line[0] == '#')
            continue;
        char parse[COMPAT_PASSWD_LINE];
        strcpy(parse, line);
        char *colon = strchr(parse, ':');
        if (colon != NULL)
            *colon = '\0';
        if (by_uid) {
            char *c1 = strchr(line, ':');
            if (c1 == NULL)
                continue;
            char *c2 = strchr(c1 + 1, ':');
            if (c2 == NULL)
                continue;
            char *c3 = strchr(c2 + 1, ':');
            if (c3 == NULL)
                continue;
            char *end = NULL;
            unsigned long entry_uid = strtoul(c2 + 1, &end, 10);
            if (end == c2 + 1 || end != c3 || entry_uid != (unsigned long)uid)
                continue;
        } else if (name == NULL || strcmp(parse, name) != 0) {
            continue;
        }
        int parsed = compat_passwd_line(line, pwd, buf, buflen);
        if (parsed < 0) {
            status = errno;
        } else if (parsed > 0) {
            *result = pwd;
        }
        break;
    }
    fclose(handle);
    return status;
}

int getpwuid_r(uid_t uid, struct passwd *pwd, char *buf, size_t buflen, struct passwd **result) {
    return compat_passwd_lookup(1, uid, NULL, pwd, buf, buflen, result);
}

int getpwnam_r(const char *name, struct passwd *pwd, char *buf, size_t buflen, struct passwd **result) {
    if (name == NULL) {
        if (result != NULL)
            *result = NULL;
        return EINVAL;
    }
    return compat_passwd_lookup(0, 0, name, pwd, buf, buflen, result);
}

static __thread struct passwd compat_passwd_static;
static __thread char compat_passwd_storage[COMPAT_PASSWD_BUFFER];

struct passwd *getpwuid(uid_t uid) {
    struct passwd *result = NULL;
    int status = getpwuid_r(uid, &compat_passwd_static, compat_passwd_storage,
                            sizeof(compat_passwd_storage), &result);
    if (status != 0) {
        errno = status;
        return NULL;
    }
    return result;
}

struct passwd *getpwnam(const char *name) {
    struct passwd *result = NULL;
    int status = getpwnam_r(name, &compat_passwd_static, compat_passwd_storage,
                            sizeof(compat_passwd_storage), &result);
    if (status != 0) {
        errno = status;
        return NULL;
    }
    return result;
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
    if (compat_is_dev_fd_directory(path))
        flags &= ~O_NOFOLLOW;
    if (has_mode)
        return real_open(path, flags, mode);
    return real_open(path, flags);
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
    if (compat_is_dev_fd_directory(path))
        flags &= ~O_NOFOLLOW;
    if (has_mode)
        return real_openat(dirfd, path, flags, mode);
    return real_openat(dirfd, path, flags);
}
