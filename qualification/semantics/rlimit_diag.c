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
int main(void) {
    setvbuf(stdout, NULL, _IONBF, 0);
    unsigned long long v = vmsize();
    unsigned long long lim = ((v + 16383) & ~16383ULL) + 16ULL * GIB;
    printf("v=%llu lim=%llu\n", v, lim);
    struct rlimit set = {lim, lim};
    errno = 0; int rc = setrlimit(RLIMIT_DATA, &set);
    printf("set rc=%d errno=%d vmsize=%llu\n", rc, errno, vmsize());
    do_map("p15first", 15ULL * GIB);
    do_map("p14", 14ULL * GIB);
    do_map("p8", 8ULL * GIB);
    do_map("p15second", 15ULL * GIB);
    do_map("p1", 1ULL * GIB);
    printf("end vmsize=%llu\n", vmsize());
    return 0;
}
