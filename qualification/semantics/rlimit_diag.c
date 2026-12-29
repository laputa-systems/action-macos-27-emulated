#include <errno.h>
#include <libproc.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <unistd.h>
#define GIB (1ULL << 30)
#ifndef MAP_NORESERVE
#define MAP_NORESERVE 0
#endif
static unsigned long long proc_vsize(void) {
    struct proc_taskinfo ti; int rc = proc_pidinfo(getpid(), PROC_PIDTASKINFO, 0, &ti, sizeof ti);
    return rc == (int)sizeof ti ? (unsigned long long)ti.pti_virtual_size : 0;
}
static unsigned long long parse_stat(const char *buf) {
    const char *p, *close = NULL; unsigned long long value = 0;
    for (p = buf; *p; p++) if (*p == ')') close = p;
    if (!close) return 0;
    p = close + 1;
    for (int field = 3; field < 23; field++) {
        while (*p == ' ') p++;
        while (*p && *p != ' ' && *p != '\n') p++;
    }
    while (*p == ' ') p++;
    while (*p >= '0' && *p <= '9') { value = value * 10 + (unsigned long long)(*p - '0'); p++; }
    return value;
}
static unsigned long long libc_stat_vsize(void) {
    FILE *f = fopen("/proc/self/stat", "r"); if (!f) return 0;
    char buf[1024]; size_t n = fread(buf, 1, sizeof buf - 1, f); fclose(f); buf[n] = 0;
    return parse_stat(buf);
}
#if defined(__aarch64__) || defined(__arm64__)
static long raw_svc(long nr, long a0, long a1, long a2, long a3) {
    register long x0 __asm__("x0") = a0; register long x1 __asm__("x1") = a1;
    register long x2 __asm__("x2") = a2; register long x3 __asm__("x3") = a3;
    register long x8 __asm__("x8") = nr;
    __asm__ volatile("svc #0" : "+r"(x0) : "r"(x1), "r"(x2), "r"(x3), "r"(x8) : "memory");
    return x0;
}
static unsigned long long raw_stat_vsize(void) {
    static const char path[] = "/proc/self/stat";
    long fd = raw_svc(56 /* openat */, -100, (long)path, 0x80000 /* O_CLOEXEC */, 0);
    if (fd < 0) { printf("raw_openat=%ld\n", fd); return 0; }
    char buf[1024];
    long n = raw_svc(63 /* read */, fd, (long)buf, sizeof(buf) - 1, 0);
    raw_svc(57 /* close */, fd, 0, 0, 0);
    if (n <= 0) { printf("raw_read=%ld\n", n); return 0; }
    buf[n] = 0;
    return parse_stat(buf);
}
#else
static unsigned long long raw_stat_vsize(void) { return 0; }
#endif
static void print_vsizes(const char *tag) {
    printf("%s proc_pidinfo=%llu libc_stat=%llu raw_svc_stat=%llu\n", tag, proc_vsize(), libc_stat_vsize(), raw_stat_vsize());
}
static void try_map(const char *tag, unsigned long long gib, int *mapped_out, void **ptr_out) {
    unsigned long long len = gib * GIB;
    errno = 0;
    void *p = mmap(NULL, len, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON | MAP_NORESERVE, -1, 0);
    int e = errno;
    printf("%s gib=%llu ok=%d errno=%d ptr=%p\n", tag, gib, p != MAP_FAILED, p == MAP_FAILED ? e : 0, p);
    if (mapped_out) *mapped_out = p != MAP_FAILED;
    if (ptr_out) *ptr_out = p;
}
int main(void) {
    setvbuf(stdout, NULL, _IONBF, 0);
    print_vsizes("parent_start");
    unsigned long long v = proc_vsize();
    unsigned long long cur = ((v + 16383) & ~16383ULL) + 16ULL * GIB;
    struct rlimit set = {cur, cur};
    errno = 0; int rc = setrlimit(RLIMIT_DATA, &set);
    printf("parent set cur=%llu rc=%d errno=%d\n", cur, rc, rc == 0 ? 0 : errno);
    // the differential's child_mapping_limit sequence, with vsize readings
    int ok8 = 0; void *p8 = MAP_FAILED;
    try_map("map8", 8, &ok8, &p8);
    print_vsizes("after_map8");
    try_map("map12", 12, NULL, NULL);
    if (ok8) {
        struct rlimit below = {((v + 16383) & ~16383ULL) + 4ULL * GIB, cur};
        errno = 0; int r = setrlimit(RLIMIT_DATA, &below);
        printf("lower_below_used rc=%d errno=%d\n", r, r == 0 ? 0 : errno);
        errno = 0; int ur = munmap(p8, 8ULL * GIB);
        printf("munmap8 rc=%d errno=%d\n", ur, ur == 0 ? 0 : errno);
    }
    print_vsizes("after_munmap8");
    {
        unsigned long long rv = raw_stat_vsize();
        unsigned long long lv = libc_stat_vsize();
        printf("precheck15 raw_vsize=%llu libc_vsize=%llu cur=%llu raw_headroom=%llu libc_headroom=%llu fits15_raw=%d fits15_libc=%d\n",
               rv, lv, cur, cur - rv, cur - lv, rv <= cur && 15ULL * GIB <= cur - rv, lv <= cur && 15ULL * GIB <= cur - lv);
    }
    try_map("map15", 15, NULL, NULL);
    print_vsizes("after_map15");
    try_map("map2", 2, NULL, NULL);
    // fresh child: first big map is 15 GiB right after set
    fflush(stdout);
    pid_t pid = fork();
    if (pid == 0) {
        print_vsizes("child_start");
        unsigned long long cv = proc_vsize();
        unsigned long long ccur = ((cv + 16383) & ~16383ULL) + 16ULL * GIB;
        struct rlimit cs = {ccur, ccur};
        errno = 0; int r = setrlimit(RLIMIT_DATA, &cs);
        printf("child set cur=%llu rc=%d errno=%d\n", ccur, r, r == 0 ? 0 : errno);
        print_vsizes("child_after_set");
        {
            unsigned long long rv = raw_stat_vsize();
            printf("child_precheck15 raw_vsize=%llu headroom=%llu fits=%d\n", rv, ccur - rv, rv <= ccur && 15ULL * GIB <= ccur - rv);
        }
        try_map("child15", 15, NULL, NULL);
        try_map("child2", 2, NULL, NULL);
        _exit(0);
    }
    int st; waitpid(pid, &st, 0);
    return 0;
}
