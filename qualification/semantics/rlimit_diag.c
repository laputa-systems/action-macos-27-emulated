#include <errno.h>
#include <libproc.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <unistd.h>
#define GIB (1ULL << 30)
static unsigned long long vmsize(void) {
    struct proc_taskinfo ti;
    int rc = proc_pidinfo(getpid(), PROC_PIDTASKINFO, 0, &ti, sizeof ti);
    return rc == (int)sizeof ti ? (unsigned long long)ti.pti_virtual_size : 0;
}
static void dump_maps(unsigned long long lo, unsigned long long hi) {
    FILE *f = fopen("/proc/self/maps", "r");
    if (!f) return;
    char line[512];
    while (fgets(line, sizeof line, f)) {
        unsigned long long a = 0, b = 0;
        if (sscanf(line, "%llx-%llx", &a, &b) == 2 && b > lo && a < hi) printf("map %s", line);
    }
    fclose(f);
}
static void try_map(const char *tag, unsigned long long len) {
    errno = 0;
    void *p = mmap(NULL, len, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON | MAP_NORESERVE, -1, 0);
    printf("%s gib=%llu ok=%d errno=%d ptr=%p vmsize=%llu\n", tag, len >> 30,
           p != MAP_FAILED, p == MAP_FAILED ? errno : 0, p, vmsize());
    if (p != MAP_FAILED) {
        errno = 0;
        int r = munmap(p, len);
        printf("%s munmap rc=%d errno=%d vmsize=%llu\n", tag, r, r == 0 ? 0 : errno, vmsize());
    }
}
int main(void) {
    setvbuf(stdout, NULL, _IONBF, 0);
    unsigned long long v = vmsize();
    unsigned long long lim = ((v + 16383) & ~16383ULL) + 16ULL * GIB;
    printf("v=%llu lim=%llu\n", v, lim);
    struct rlimit set = {lim, lim};
    errno = 0; int rc = setrlimit(RLIMIT_DATA, &set);
    printf("set rc=%d errno=%d\n", rc, errno);
    try_map("a8", 8ULL * GIB);
    try_map("b8", 8ULL * GIB);
    try_map("c4", 4ULL * GIB);
    try_map("d1", 1ULL * GIB);
    try_map("e15", 15ULL * GIB);
    try_map("f2", 2ULL * GIB);
    try_map("g8", 8ULL * GIB);
    dump_maps(0x500000000ULL, 0x1000000000ULL);
    return 0;
}
