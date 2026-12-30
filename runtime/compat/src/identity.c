#include <dlfcn.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <sys/sysctl.h>
#include <sys/utsname.h>
#include <unistd.h>

#define DARWIN27_RELEASE "27.3.0"
#define DARWIN27_OSPRODUCT "27.3.1"
#define DARWIN27_OSVERSION "26C91"
#define DARWIN27_PAGE_SIZE 16384

typedef int (*uname_fn)(struct utsname *);
typedef int (*sysctlbyname_fn)(const char *, void *, size_t *, const void *, size_t);
typedef int (*sysctl_fn)(int *, u_int, void *, size_t *, void *, size_t);
typedef int (*sysctlnametomib_fn)(const char *, int *, size_t *);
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
        if (strcmp(name, "kern.osrelease") == 0)
            return compat_text_sysctl(DARWIN27_RELEASE, oldp, oldlenp);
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

/* The BSD sysctl(3) MIB interface returns the same aliased identity values as
   sysctlbyname; programs that resolve MIBs (the Go runtime for hw.pagesize,
   /usr/bin/sysctl, uname) otherwise read Darling's 4 KiB / 26.4 values and
   disagree with the 16 KiB compat mmap alignment. */
struct compat_sysctl_entry {
    const char *name;
    int is_integer;
    const char *text_value;
    int integer_value;
    int mib[CTL_MAXNAME];
    size_t mib_length;
    int state;
};

static struct compat_sysctl_entry compat_sysctls[] = {
    { "kern.ostype", 0, "Darwin", 0, { 0 }, 0, 0 },
    { "kern.osproductversion", 0, DARWIN27_OSPRODUCT, 0, { 0 }, 0, 0 },
    { "kern.osversion", 0, DARWIN27_OSVERSION, 0, { 0 }, 0, 0 },
    { "kern.osrelease", 0, DARWIN27_RELEASE, 0, { 0 }, 0, 0 },
    { "hw.pagesize", 1, NULL, DARWIN27_PAGE_SIZE, { 0 }, 0, 0 },
};

static int compat_resolve_mib(struct compat_sysctl_entry *entry, sysctlnametomib_fn real) {
    int state = __atomic_load_n(&entry->state, __ATOMIC_ACQUIRE);
    if (state != 0)
        return state == 1;
    if (real == NULL) {
        __atomic_store_n(&entry->state, -1, __ATOMIC_RELEASE);
        return 0;
    }
    int mib[CTL_MAXNAME];
    size_t length = CTL_MAXNAME;
    if (real(entry->name, mib, &length) != 0 || length == 0 || length > CTL_MAXNAME) {
        __atomic_store_n(&entry->state, -1, __ATOMIC_RELEASE);
        return 0;
    }
    memcpy(entry->mib, mib, length * sizeof(int));
    entry->mib_length = length;
    __atomic_store_n(&entry->state, 1, __ATOMIC_RELEASE);
    return 1;
}

int sysctl(int *name, u_int namelen, void *oldp, size_t *oldlenp, void *newp, size_t newlen) {
    if (name != NULL && namelen > 0 && newp == NULL) {
        sysctlnametomib_fn nametomib = (sysctlnametomib_fn)dlsym(RTLD_NEXT, "sysctlnametomib");
        for (size_t i = 0; i < sizeof(compat_sysctls) / sizeof(compat_sysctls[0]); i++) {
            struct compat_sysctl_entry *entry = &compat_sysctls[i];
            if (!compat_resolve_mib(entry, nametomib))
                continue;
            if ((size_t)namelen != entry->mib_length ||
                memcmp(name, entry->mib, entry->mib_length * sizeof(int)) != 0)
                continue;
            if (entry->is_integer)
                return compat_int_sysctl(entry->integer_value, oldp, oldlenp);
            return compat_text_sysctl(entry->text_value, oldp, oldlenp);
        }
    }
    sysctl_fn real = (sysctl_fn)dlsym(RTLD_NEXT, "sysctl");
    if (real == NULL) {
        errno = ENOSYS;
        return -1;
    }
    return real(name, namelen, oldp, oldlenp, newp, newlen);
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
