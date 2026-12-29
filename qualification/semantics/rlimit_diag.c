/* Temporary diagnostic: sbrk/brk/malloc/mmap behavior in the guest. */
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <unistd.h>
#include <libproc.h>
#ifdef __APPLE__
#include <mach/mach.h>
#endif

static void show(const char *tag) {
    struct rlimit rl = {0, 0};
    errno = 0;
    int rc = getrlimit(RLIMIT_DATA, &rl);
    printf("%s rc=%d errno=%d cur=%llu max=%llu\n", tag, rc, errno,
           (unsigned long long)rl.rlim_cur, (unsigned long long)rl.rlim_max);
}

int main(int argc, char **argv) {
    (void)argc; (void)argv;
    setvbuf(stdout, NULL, _IONBF, 0);
    struct proc_taskinfo ti;
    int r = proc_pidinfo(getpid(), PROC_PIDTASKINFO, 0, &ti, sizeof ti);
    printf("pti_virtual_size=%llu\n", (unsigned long long)ti.pti_virtual_size);
    show("default");
    void *s0 = sbrk(0);
    printf("sbrk0=%p\n", s0);
    for (int i = 0; i < 6; i++) {
        errno = 0;
        void *p = sbrk(1 << 20);
        printf("sbrk+1M #%d -> %s errno=%d\n", i, p == (void *)-1 ? "FAIL" : "ok", errno);
    }
    errno = 0;
    void *b = (void *)(long)brk(0);
    printf("brk0 -> %p errno=%d\n", b, errno);
    errno = 0;
    int br = (int)(long)brk((char *)s0 + (1 << 20));
    printf("brk+1M rc=%d errno=%d\n", br, errno);
    errno = 0;
    void *m = malloc(128ULL << 20);
    printf("malloc128M ok=%d errno=%d\n", m != NULL, m == NULL ? errno : 0);
    if (m != NULL) free(m);
    errno = 0;
    void *a = mmap(NULL, 4ULL << 30, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON | MAP_NORESERVE, -1, 0);
    printf("mmap4G ok=%d errno=%d\n", a != MAP_FAILED, a == MAP_FAILED ? errno : 0);
    if (a != MAP_FAILED) munmap(a, 4ULL << 30);
    // sbrk under a small (currently accepted) limit
    struct rlimit oneg = {1ULL << 30, 1ULL << 30};
    errno = 0;
    int rc = setrlimit(RLIMIT_DATA, &oneg);
    printf("set 1G rc=%d errno=%d\n", rc, errno);
    errno = 0;
    void *p = sbrk(1 << 20);
    printf("after-limit sbrk+1M -> %s errno=%d\n", p == (void *)-1 ? "FAIL" : "ok", errno);
    errno = 0;
    void *mm = mmap(NULL, 512ULL << 20, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON | MAP_NORESERVE, -1, 0);
    printf("after-limit mmap512M ok=%d errno=%d\n", mm != MAP_FAILED, mm == MAP_FAILED ? errno : 0);
    show("end");
    return 0;
}
