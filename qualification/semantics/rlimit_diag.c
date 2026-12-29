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
static int do_map(const char *tag, unsigned long long len) {
    errno = 0;
    void *p = mmap(NULL, len, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON | MAP_NORESERVE, -1, 0);
    int e = errno;
    printf("%s gib=%llu ok=%d errno=%d ptr=%p vmsize=%llu\n", tag, len >> 30, p != MAP_FAILED, p == MAP_FAILED ? e : 0, p, vmsize());
    if (p != MAP_FAILED) {
        int r = munmap(p, len);
        printf("%s munmap rc=%d errno=%d vmsize=%llu\n", tag, r, r == 0 ? 0 : errno, vmsize());
    }
    return p != MAP_FAILED;
}
static void maps_between(unsigned long long lo, unsigned long long hi) {
    FILE *f = fopen("/proc/self/maps", "r");
    if (!f) return;
    char line[512];
    while (fgets(line, sizeof line, f)) {
        unsigned long long a = 0, b = 0;
        if (sscanf(line, "%llx-%llx", &a, &b) == 2 && b > lo && a < hi) printf("hit %s", line);
    }
    fclose(f);
}
int main(void) {
    setvbuf(stdout, NULL, _IONBF, 0);
    printf("unlimited vmsize=%llu\n", vmsize());
    do_map("u3", 3ULL * GIB);
    do_map("u6", 6ULL * GIB);
    do_map("u9", 9ULL * GIB);
    do_map("u12", 12ULL * GIB);
    do_map("u15", 15ULL * GIB);
    do_map("u20", 20ULL * GIB);
    unsigned long long v = vmsize();
    unsigned long long lim = ((v + 16383) & ~16383ULL) + 20ULL * GIB;
    struct rlimit set = {lim, lim};
    errno = 0; int rc = setrlimit(RLIMIT_DATA, &set);
    printf("set rc=%d errno=%d vmsize=%llu\n", rc, errno, vmsize());
    maps_between(0x500000000ULL, 0x20000000000ULL);
    do_map("l15", 15ULL * GIB);
    maps_between(0x500000000ULL, 0x20000000000ULL);
    do_map("l12", 12ULL * GIB);
    do_map("l9", 9ULL * GIB);
    return 0;
}
