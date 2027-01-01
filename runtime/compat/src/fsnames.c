#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stddef.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

/* Darwin's APFS stores file names as UTF-8 and refuses to create a component
   whose bytes are not valid UTF-8 with EILSEQ (92); a lookup of an invalid
   name that does not exist reports ENOENT, which Linux also reports for the
   same path. Linux ext4/overlay accepts arbitrary bytes as long as the name
   is at most 255 bytes, so creation calls must validate the final component
   themselves. The validation is strict RFC 3629: no overlong encodings, no
   UTF-16 surrogate halves and nothing above U+10FFFF, matching the names
   macOS accepts when probed through open(O_CREAT), mkdir, symlink, link,
   rename and mkfifo. */

static int compat_fsname_utf8_valid(const unsigned char *bytes, size_t length) {
    size_t index = 0;
    while (index < length) {
        unsigned char lead = bytes[index];
        if (lead < 0x80) {
            index++;
            continue;
        }
        if (lead >= 0xc2 && lead <= 0xdf) {
            if (index + 1 >= length || (bytes[index + 1] & 0xc0) != 0x80)
                return 0;
            index += 2;
            continue;
        }
        if (lead >= 0xe0 && lead <= 0xef) {
            if (index + 2 >= length)
                return 0;
            unsigned char second = bytes[index + 1];
            unsigned char third = bytes[index + 2];
            if ((second & 0xc0) != 0x80 || (third & 0xc0) != 0x80)
                return 0;
            if (lead == 0xe0 && second < 0xa0)
                return 0;
            if (lead == 0xed && second >= 0xa0)
                return 0;
            index += 3;
            continue;
        }
        if (lead >= 0xf0 && lead <= 0xf4) {
            if (index + 3 >= length)
                return 0;
            unsigned char second = bytes[index + 1];
            unsigned char third = bytes[index + 2];
            unsigned char fourth = bytes[index + 3];
            if ((second & 0xc0) != 0x80 || (third & 0xc0) != 0x80 ||
                (fourth & 0xc0) != 0x80)
                return 0;
            if (lead == 0xf0 && second < 0x90)
                return 0;
            if (lead == 0xf4 && second > 0x8f)
                return 0;
            index += 4;
            continue;
        }
        return 0;
    }
    return 1;
}

/* Returns 1 with the final non-empty component of `path` when that component
   is the name a creation call would add, 0 when the path has no such
   component (it ends with '/', as Darwin treats as a lookup of "." and
   reports ENOENT for open(O_CREAT), or is empty/root). mkdir validates the
   component before a trailing slash (Darwin mkdir("d/") creates d; an
   invalid component there reports EILSEQ), so callers that create a
   directory pass strip_trailing_slash = 1. */
static int compat_fsname_component(const char *path, int strip_trailing_slash,
                                   const unsigned char **name, size_t *length) {
    if (path == NULL)
        return 0;
    size_t end = strlen(path);
    if (end == 0)
        return 0;
    if (strip_trailing_slash) {
        while (end > 1 && path[end - 1] == '/')
            end--;
    } else if (path[end - 1] == '/') {
        return 0;
    }
    size_t begin = end;
    while (begin > 0 && path[begin - 1] != '/')
        begin--;
    if (begin == end)
        return 0;
    *name = (const unsigned char *)path + begin;
    *length = end - begin;
    return 1;
}

/* Returns 0 when the creation name is valid or no creation name is present,
   and -1 with errno = EILSEQ when Darwin's filesystem would refuse it. */
int compat_fsname_check_create(const char *path, int strip_trailing_slash) {
    const unsigned char *name = NULL;
    size_t length = 0;
    if (!compat_fsname_component(path, strip_trailing_slash, &name, &length))
        return 0;
    if (compat_fsname_utf8_valid(name, length))
        return 0;
    errno = EILSEQ;
    return -1;
}

/* Returns 1 when the final component of `path` is a name that Darwin's
   filesystem refuses, 0 otherwise. */
int compat_fsname_path_refused(const char *path, int strip_trailing_slash) {
    const unsigned char *name = NULL;
    size_t length = 0;
    if (!compat_fsname_component(path, strip_trailing_slash, &name, &length))
        return 0;
    return !compat_fsname_utf8_valid(name, length);
}

/* Darwin resolves the existing source before validating a new name: rename
   or link of a missing source reports ENOENT even when the destination name
   is invalid, while an existing source and an invalid destination reports
   EILSEQ. Callers pass the source lookup flags of the operation (rename and
   link act on the link; linkat follows only with AT_SYMLINK_FOLLOW) and keep
   the caller's errno intact when the source lookup does not resolve. */
int compat_fsname_check_target(const char *source, int source_dirfd, const char *target,
                               int source_lookup_flags) {
    if (!compat_fsname_path_refused(target, 0))
        return 0;
    int saved_errno = errno;
    struct stat status;
    if (fstatat(source_dirfd, source, &status, source_lookup_flags) != 0) {
        errno = saved_errno;
        return 0;
    }
    errno = EILSEQ;
    return -1;
}

typedef int (*compat_creat_fn)(const char *, mode_t);
typedef int (*compat_mkfifo_fn)(const char *, mode_t);
typedef int (*compat_mkfifoat_fn)(int, const char *, mode_t);
typedef int (*compat_symlink_fn)(const char *, const char *);
typedef int (*compat_symlinkat_fn)(const char *, int, const char *);
typedef int (*compat_link_fn)(const char *, const char *);
typedef int (*compat_linkat_fn)(int, const char *, int, const char *, int);

int creat(const char *path, mode_t mode) {
    static compat_creat_fn real;
    if (real == NULL) {
        real = (compat_creat_fn)dlsym(RTLD_NEXT, "creat");
        if (real == NULL) {
            errno = ENOSYS;
            return -1;
        }
    }
    if (compat_fsname_check_create(path, 0) != 0)
        return -1;
    return real(path, mode);
}

int mkfifo(const char *path, mode_t mode) {
    static compat_mkfifo_fn real;
    if (real == NULL) {
        real = (compat_mkfifo_fn)dlsym(RTLD_NEXT, "mkfifo");
        if (real == NULL) {
            errno = ENOSYS;
            return -1;
        }
    }
    if (compat_fsname_check_create(path, 0) != 0)
        return -1;
    return real(path, mode);
}

int mkfifoat(int dirfd, const char *path, mode_t mode) {
    static compat_mkfifoat_fn real;
    if (real == NULL) {
        real = (compat_mkfifoat_fn)dlsym(RTLD_NEXT, "mkfifoat");
        if (real == NULL) {
            errno = ENOSYS;
            return -1;
        }
    }
    if (compat_fsname_check_create(path, 0) != 0)
        return -1;
    return real(dirfd, path, mode);
}

int symlink(const char *target, const char *linkpath) {
    static compat_symlink_fn real;
    if (real == NULL) {
        real = (compat_symlink_fn)dlsym(RTLD_NEXT, "symlink");
        if (real == NULL) {
            errno = ENOSYS;
            return -1;
        }
    }
    if (compat_fsname_check_create(linkpath, 0) != 0)
        return -1;
    return real(target, linkpath);
}

int symlinkat(const char *target, int dirfd, const char *linkpath) {
    static compat_symlinkat_fn real;
    if (real == NULL) {
        real = (compat_symlinkat_fn)dlsym(RTLD_NEXT, "symlinkat");
        if (real == NULL) {
            errno = ENOSYS;
            return -1;
        }
    }
    if (compat_fsname_check_create(linkpath, 0) != 0)
        return -1;
    return real(target, dirfd, linkpath);
}

int link(const char *from, const char *to) {
    static compat_link_fn real;
    if (real == NULL) {
        real = (compat_link_fn)dlsym(RTLD_NEXT, "link");
        if (real == NULL) {
            errno = ENOSYS;
            return -1;
        }
    }
    if (compat_fsname_check_target(from, AT_FDCWD, to, AT_SYMLINK_NOFOLLOW) != 0)
        return -1;
    return real(from, to);
}

int linkat(int fromfd, const char *from, int tofd, const char *to, int flags) {
    static compat_linkat_fn real;
    if (real == NULL) {
        real = (compat_linkat_fn)dlsym(RTLD_NEXT, "linkat");
        if (real == NULL) {
            errno = ENOSYS;
            return -1;
        }
    }
    if (compat_fsname_check_target(from, fromfd, to,
                                   (flags & AT_SYMLINK_FOLLOW) != 0 ? 0 : AT_SYMLINK_NOFOLLOW) != 0)
        return -1;
    return real(fromfd, from, tofd, to, flags);
}
