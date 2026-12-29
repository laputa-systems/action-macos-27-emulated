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
static void maps_since(unsigned long long lo, unsigned long long hi) {
    FILE *f = fopen("/proc/self/maps", "r");
    if (!f) return;
    char line[512];
    int n = 0;
    while (fgets(line, sizeof line, f)) {
        unsigned long long a = 0, b = 0;
        if (sscanf(line, "%llx-%llx", &a, &b) == 2) {
            if (b > lo && a < hi) {
                if ((b - a) >= (16ULL << 20) || n < 5) printf("map %s", line);
                n++;
            }
        }
    }
    printf("maps in [%llu GiB,%llu GiB): %d\n", lo >> 30, hi >> 30, n);
    fclose(f);
}
static void try_map(const char *tag, unsigned long long gib) {
    unsigned long long len = gib * GIB;
    errno = 0;
    void *p = mmap(NULL, len, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON | MAP_NORESERVE, -1, 0);
    int e = errno;
    printf("%s gib=%llu ok=%d errno=%d ptr=%p vmsize=%llu\n", tag, gib, p != MAP_FAILED, p == MAP_FAILED ? e : 0, p, p == MAP_FAILED ? stat_vsize() : stat_vsize());
    if (p != MAP_FAILED) munmap(p, len);
}
int main(void) {
    setvbuf(stdout, NULL, _IONBF, 0);
    unsigned long long v = stat_vsize();
    printf("v=%llu\n", v);
    maps_since(64ULL * GIB, 1024ULL * GIB);
    // Try limit v + 40 GiB: threshold should be 20 GiB if it is half the headroom.
    struct rlimit lim40 = {((v + 16383) & ~16383ULL) + 40ULL * GIB, ((v + 16383) & ~16383ULL) + 40ULL * GIB};
    errno = 0; int rc = setrlimit(RLIMIT_DATA, &lim40);
    printf("set40 rc=%d errno=%d\n", rc, errno);
    for (unsigned long long g = 18; g <= 22; g++) try_map("lim40", g);
    // fixed-address probes at the candidates the earlier diag reached (136 GiB) and up
    unsigned long long addrs[] = {0x2216000000ULL, 0x2226000000ULL, 0x2400000000ULL, 0x2800000000ULL, 0x3000000000ULL};
    for (unsigned i = 0; i < sizeof(addrs) / sizeof(addrs[0]); i++) {
        errno = 0;
        void *p = mmap((void*)addrs[i], 11ULL * GIB, PROT_READ | PROT_WRITE,
                       MAP_PRIVATE | MAP_ANON | MAP_NORESERVE | 0x100000, -1, 0);
        printf("noreplace addr=%llx ok=%d errno=%d ptr=%p\n", addrs[i], p != MAP_FAILED, p == MAP_FAILED ? errno : 0, p);
        if (p != MAP_FAILED) munmap(p, 11ULL * GIB);
    }
    // non-fixed with a hint at 192 GiB
    errno = 0;
    void *p = mmap((void*)0x3000000000ULL, 11ULL * GIB, PROT_READ | PROT_WRITE,
                   MAP_PRIVATE | MAP_ANON | MAP_NORESERVE, -1, 0);
    printf("hint12g ok=%d errno=%d ptr=%p\n", p != MAP_FAILED, p == MAP_FAILED ? errno : 0, p);
    if (p != MAP_FAILED) munmap(p, 11ULL * GIB);
    return 0;
}
