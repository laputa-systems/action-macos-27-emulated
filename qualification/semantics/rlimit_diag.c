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
static void status_vmsize(const char *tag) {
    FILE *f = fopen("/proc/self/status", "r");
    if (!f) { printf("%s status=none\n", tag); return; }
    char line[256];
    while (fgets(line, sizeof line, f)) {
        if (strncmp(line, "VmSize:", 7) == 0) { printf("%s status_%s", tag, line); break; }
    }
    fclose(f);
}
static void show(const char *tag) {
    struct rlimit rl = {0, 0};
    int rc = getrlimit(RLIMIT_DATA, &rl);
    printf("%s vmsize=%llu get_rc=%d cur=%llu max=%llu\n", tag, vmsize(), rc,
           (unsigned long long)rl.rlim_cur, (unsigned long long)rl.rlim_max);
}
int main(void) {
    setvbuf(stdout, NULL, _IONBF, 0);
    unsigned long long v = vmsize();
    unsigned long long lim = ((v + 16383) & ~16383ULL) + 16ULL * GIB;
    printf("v=%llu lim=%llu\n", v, lim);
    show("start");
    struct rlimit set = {lim, lim};
    errno = 0; int rc = setrlimit(RLIMIT_DATA, &set);
    printf("set rc=%d errno=%d\n", rc, errno);
    show("after_set");
    errno = 0; void *m8 = mmap(NULL, 8ULL * GIB, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON | MAP_NORESERVE, -1, 0);
    printf("mmap8 ok=%d errno=%d ptr=%p\n", m8 != MAP_FAILED, m8 == MAP_FAILED ? errno : 0, m8);
    show("after_mmap8");
    status_vmsize("after_mmap8");
    errno = 0; int ur = munmap(m8, 8ULL * GIB);
    printf("munmap8 rc=%d errno=%d\n", ur, errno);
    show("after_munmap8");
    status_vmsize("after_munmap8");
    errno = 0; void *m15 = mmap(NULL, 15ULL * GIB, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON | MAP_NORESERVE, -1, 0);
    printf("mmap15 ok=%d errno=%d ptr=%p\n", m15 != MAP_FAILED, m15 == MAP_FAILED ? errno : 0, m15);
    show("after_mmap15");
    return 0;
}
