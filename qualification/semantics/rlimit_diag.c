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
static unsigned long long stat_vsize(void) {
    FILE *f = fopen("/proc/self/stat", "r");
    if (!f) return 0;
    char buf[1024]; size_t n = fread(buf, 1, sizeof buf - 1, f); fclose(f); buf[n] = 0;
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
static void show_file(const char *path, const char *prefix) {
    FILE *f = fopen(path, "r");
    if (!f) { printf("%s%s: none\n", prefix, path); return; }
    char line[256];
    while (fgets(line, sizeof line, f)) {
        if (strstr(line, "Max data size") || strstr(line, "overcommit")) printf("%s%s: %s", prefix, path, line);
    }
    fclose(f);
}
static void dump_big_maps(void) {
    FILE *f = fopen("/proc/self/maps", "r");
    if (!f) return;
    char line[512];
    while (fgets(line, sizeof line, f)) {
        unsigned long long a = 0, b = 0;
        if (sscanf(line, "%llx-%llx", &a, &b) == 2 && (b - a) >= GIB) printf("bigmap %s", line);
    }
    fclose(f);
}
static void try_range(unsigned long long lo, unsigned long long hi, unsigned long long step, const char *tag) {
    for (unsigned long long gib = lo; gib <= hi; gib += step) {
        unsigned long long len = gib * GIB;
        errno = 0;
        void *p = mmap(NULL, len, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON | MAP_NORESERVE, -1, 0);
        int e = errno;
        unsigned long long vs_after = 0;
        if (p != MAP_FAILED) { vs_after = stat_vsize(); munmap(p, len); }
        printf("%s gib=%llu ok=%d errno=%d ptr=%p stat_after=%llu base_stat=%llu\n", tag, gib,
               p != MAP_FAILED, p == MAP_FAILED ? e : 0, p, vs_after, stat_vsize());
    }
}
int main(void) {
    setvbuf(stdout, NULL, _IONBF, 0);
    unsigned long long v = stat_vsize();
    printf("stat_vsize=%llu proc_pidinfo=%llu\n", v, vmsize());
    show_file("/proc/sys/vm/overcommit_memory", "guest ");
    show_file("/proc/self/limits", "guest ");
    dump_big_maps();
    try_range(9, 15, 1, "unlim");
    unsigned long long lim = ((v + 16383) & ~16383ULL) + 20ULL * GIB;
    struct rlimit set = {lim, lim};
    errno = 0; int rc = setrlimit(RLIMIT_DATA, &set);
    struct rlimit got; getrlimit(RLIMIT_DATA, &got);
    printf("set rc=%d errno=%d cur=%llu stat_vsize=%llu\n", rc, errno, (unsigned long long)got.rlim_cur, stat_vsize());
    dump_big_maps();
    try_range(9, 15, 1, "limited");
    // fixed-address probe (MAP_FIXED_NOREPLACE raw flag 0x100000), free address 0x3000000000 (192 GiB)
    for (unsigned long long gib = 9; gib <= 15; gib++) {
        errno = 0;
        void *p = mmap((void *)(0x3000000000ULL), gib * GIB, PROT_READ | PROT_WRITE,
                       MAP_PRIVATE | MAP_ANON | MAP_NORESERVE | 0x100000, -1, 0);
        int e = errno;
        printf("fixed gib=%llu ok=%d errno=%d ptr=%p\n", gib, p != MAP_FAILED, p == MAP_FAILED ? e : 0, p);
        if (p != MAP_FAILED) munmap(p, gib * GIB);
    }
    return 0;
}
