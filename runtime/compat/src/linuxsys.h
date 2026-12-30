#ifndef COMPAT_LINUXSYS_H
#define COMPAT_LINUXSYS_H

#include <errno.h>
#include <stdint.h>

#if defined(__aarch64__) || defined(__arm64__)

#define COMPAT_LINUX_NR_MKDIRAT 34
#define COMPAT_LINUX_NR_OPENAT 56
#define COMPAT_LINUX_NR_PPOLL 73
#define COMPAT_LINUX_NR_NEWFSTATAT 79

#define COMPAT_LINUX_O_CREAT 0x40
#define COMPAT_LINUX_O_EXCL 0x80
#define COMPAT_LINUX_O_NOCTTY 0x100
#define COMPAT_LINUX_O_TRUNC 0x200
#define COMPAT_LINUX_O_APPEND 0x400
#define COMPAT_LINUX_O_NONBLOCK 0x800
#define COMPAT_LINUX_O_DSYNC 0x1000
#define COMPAT_LINUX_O_DIRECTORY 0x4000
#define COMPAT_LINUX_O_NOFOLLOW 0x8000
#define COMPAT_LINUX_O_CLOEXEC 0x80000
#define COMPAT_LINUX_O_PATH 0x200000
#define COMPAT_LINUX_O_SYNC 0x101000

static inline long compat_linux_syscall4(long nr, long a0, long a1, long a2, long a3) {
    register long x8 __asm__("x8") = nr;
    register long x0 __asm__("x0") = a0;
    register long x1 __asm__("x1") = a1;
    register long x2 __asm__("x2") = a2;
    register long x3 __asm__("x3") = a3;
    __asm__ volatile("svc #0"
                     : "+r"(x0)
                     : "r"(x8), "r"(x1), "r"(x2), "r"(x3)
                     : "memory", "cc");
    return x0;
}

static inline long compat_linux_openat_flags(int flags) {
    long linux = flags & 0x3;
    struct {
        int darwin;
        int linux;
    } map[] = {
        {0x4, COMPAT_LINUX_O_NONBLOCK},
        {0x8, COMPAT_LINUX_O_APPEND},
        {0x80, COMPAT_LINUX_O_SYNC},
        {0x100, COMPAT_LINUX_O_NOFOLLOW},
        {0x200, COMPAT_LINUX_O_CREAT},
        {0x400, COMPAT_LINUX_O_TRUNC},
        {0x800, COMPAT_LINUX_O_EXCL},
        {0x20000, COMPAT_LINUX_O_NOCTTY},
        {0x100000, COMPAT_LINUX_O_DIRECTORY},
        {0x400000, COMPAT_LINUX_O_DSYNC},
        {0x1000000, COMPAT_LINUX_O_CLOEXEC},
    };
    for (unsigned i = 0; i < sizeof map / sizeof map[0]; i++) {
        if ((flags & map[i].darwin) != 0)
            linux |= map[i].linux;
    }
    return linux;
}

static inline int compat_linux_openat(int dirfd, const char *path, int darwin_flags, int mode) {
    long linux_flags = compat_linux_openat_flags(darwin_flags);
    long ret = compat_linux_syscall4(COMPAT_LINUX_NR_OPENAT, dirfd, (long)path, linux_flags, mode);
    if (ret < 0 && ret > -4096) {
        errno = (int)-ret;
        return -1;
    }
    return (int)ret;
}

static inline int compat_linux_mkdirat(int dirfd, const char *path, int mode) {
    long ret = compat_linux_syscall4(COMPAT_LINUX_NR_MKDIRAT, dirfd, (long)path, mode, 0);
    if (ret < 0 && ret > -4096) {
        errno = (int)-ret;
        return -1;
    }
    return (int)ret;
}

#endif

#endif
