#include <dlfcn.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <sys/sysctl.h>
#include <sys/utsname.h>
#include <unistd.h>

#define DARWIN27_RELEASE "27.3.0"
#define DARWIN27_OSPRODUCT "27.3"
#define DARWIN27_OSVERSION "26C62"
#define DARWIN27_PAGE_SIZE 16384

typedef int (*uname_fn)(struct utsname *);
typedef int (*sysctlbyname_fn)(const char *, void *, size_t *, const void *, size_t);
typedef long (*sysconf_fn)(int);

static int compat_text_sysctl(const char *value, void *oldp, size_t *oldlenp) {
    size_t need = strlen(value) + 1;
    if (oldp == NULL) {
        if (oldlenp != NULL)
            *oldlenp = need;
        return 0;
    }
    if (oldlenp == NULL) {
        errno = EINVAL;
        return -1;
    }
    if (*oldlenp < need) {
        errno = ENOMEM;
        return -1;
    }
    memcpy(oldp, value, need);
    *oldlenp = need;
    return 0;
}

static int compat_int_sysctl(int value, void *oldp, size_t *oldlenp) {
    if (oldp == NULL) {
        if (oldlenp != NULL)
            *oldlenp = sizeof(value);
        return 0;
    }
    if (oldlenp == NULL) {
        errno = EINVAL;
        return -1;
    }
    if (*oldlenp < sizeof(value)) {
        errno = ENOMEM;
        return -1;
    }
    memcpy(oldp, &value, sizeof(value));
    *oldlenp = sizeof(value);
    return 0;
}

int uname(struct utsname *u) {
    uname_fn real = (uname_fn)dlsym(RTLD_NEXT, "uname");
    if (real == NULL) {
        errno = ENOSYS;
        return -1;
    }
    int rc = real(u);
    if (rc != 0 || u == NULL)
        return rc;
    snprintf(u->sysname, sizeof(u->sysname), "%s", "Darwin");
    snprintf(u->release, sizeof(u->release), "%s", DARWIN27_RELEASE);
    snprintf(u->machine, sizeof(u->machine), "%s", "arm64");
    return 0;
}

int compat_sysctlbyname(const char *name, void *oldp, size_t *oldlenp, const void *newp, size_t newlen) __asm("_sysctlbyname");
int compat_sysctlbyname(const char *name, void *oldp, size_t *oldlenp, const void *newp, size_t newlen) {
    if (name != NULL && newp == NULL) {
        if (strcmp(name, "kern.ostype") == 0)
            return compat_text_sysctl("Darwin", oldp, oldlenp);
        if (strcmp(name, "kern.osproductversion") == 0)
            return compat_text_sysctl(DARWIN27_OSPRODUCT, oldp, oldlenp);
        if (strcmp(name, "kern.osversion") == 0)
            return compat_text_sysctl(DARWIN27_OSVERSION, oldp, oldlenp);
        if (strcmp(name, "hw.pagesize") == 0)
            return compat_int_sysctl(DARWIN27_PAGE_SIZE, oldp, oldlenp);
    }
    sysctlbyname_fn real = (sysctlbyname_fn)dlsym(RTLD_NEXT, "sysctlbyname");
    if (real == NULL) {
        errno = ENOSYS;
        return -1;
    }
    return real(name, oldp, oldlenp, newp, newlen);
}

int getpagesize(void) { return DARWIN27_PAGE_SIZE; }

long sysconf(int name) {
#ifdef _SC_PAGESIZE
    if (name == _SC_PAGESIZE)
        return DARWIN27_PAGE_SIZE;
#endif
    sysconf_fn real = (sysconf_fn)dlsym(RTLD_NEXT, "sysconf");
    if (real == NULL) {
        errno = EINVAL;
        return -1;
    }
    return real(name);
}
