#include <errno.h>
#include <libproc.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <unistd.h>
#define GIB (1ULL << 30)
#ifndef MAP_NORESERVE
#define MAP_NORESERVE 0
#endif
static unsigned long long vmsize(void) {
    struct proc_taskinfo ti;
    int rc = proc_pidinfo(getpid(), PROC_PIDTASKINFO, 0, &ti, sizeof ti);
    return rc == (int)sizeof ti ? (unsigned long long)ti.pti_virtual_size : 0;
}
#if defined(__aarch64__)
static long raw_syscall(long nr, long a0, long a1, long a2, long a3, long a4, long a5) {
    register long x0 __asm__("x0") = a0;
    register long x1 __asm__("x1") = a1;
    register long x2 __asm__("x2") = a2;
    register long x3 __asm__("x3") = a3;
    register long x4 __asm__("x4") = a4;
    register long x5 __asm__("x5") = a5;
    register long x8 __asm__("x8") = nr;
    __asm__ volatile("svc #0" : "+r"(x0) : "r"(x1), "r"(x2), "r"(x3), "r"(x4), "r"(x5), "r"(x8) : "memory");
    return x0;
}
static unsigned long long raw_stat_vsize(void) {
    static const char path[] = "/proc/self/stat";
    long fd = raw_syscall(56 /* openat */, -100, (long)path, 0x80000 /* O_CLOEXEC */, 0, 0);
    if (fd < 0) { printf("raw_openat fd=%ld\n", fd); return 0; }
    char buf[1024];
    long n = raw_syscall(63 /* read */, fd, (long)buf, sizeof(buf) - 1, 0, 0);
    raw_syscall(57 /* close */, fd, 0, 0, 0, 0);
    if (n <= 0) { printf("raw_read n=%ld\n", n); return 0; }
    buf[n] = 0;
    printf("raw_stat_line=%.60s...\n", buf);
    char *close = NULL; for (char *p = buf; *p; p++) if (*p == ')') close = p;
    if (!close) return 0;
    char *p = close + 1;
    for (int field = 3; field < 23; field++) {
        while (*p == ' ') p++;
        while (*p && *p != ' ' && *p != '\n') p++;
    }
    while (*p == ' ') p++;
    unsigned long long v = 0;
    while (*p >= '0' && *p <= '9') { v = v * 10 + (*p - '0'); p++; }
    return v;
}
#else
static unsigned long long raw_stat_vsize(void) { return 0; }
#endif
int main(void) {
    setvbuf(stdout, NULL, _IONBF, 0);
    unsigned long long pv = vmsize();
    unsigned long long rv = raw_stat_vsize();
    printf("proc_pidinfo=%llu raw_stat_vsize=%llu\n", pv, rv);
    for (int trial = 0; trial < 2; trial++) {
        unsigned long long v = pv;
        unsigned long long lim = ((v + 16383) & ~16383ULL) + 20ULL * GIB;
        struct rlimit set = {lim, lim};
        errno = 0; int rc = setrlimit(RLIMIT_DATA, &set);
        printf("trial=%d set rc=%d errno=%d lim=%llu raw_now=%llu\n", trial, rc, errno, lim, raw_stat_vsize());
        for (unsigned long long gib = 9; gib <= 12; gib++) {
            errno = 0;
            void *p = mmap(NULL, gib * GIB, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON | MAP_NORESERVE, -1, 0);
            int e = errno;
            printf("trial=%d map %llu GiB ok=%d errno=%d ptr=%p raw_after=%llu\n", trial, gib,
                   p != MAP_FAILED, p == MAP_FAILED ? e : 0, p, p != MAP_FAILED ? raw_stat_vsize() : 0);
            if (p != MAP_FAILED) munmap(p, gib * GIB);
        }
        // reset limit to infinity for next trial
        struct rlimit inf = {RLIM_INFINITY, RLIM_INFINITY};
        setrlimit(RLIMIT_DATA, &inf);
    }
    return 0;
}
