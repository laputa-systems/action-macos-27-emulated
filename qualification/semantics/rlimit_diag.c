/* Temporary diagnostic: process address-space size and RLIMIT_DATA behavior. */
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

static void status_fields(void) {
    FILE *f = fopen("/proc/self/status", "r");
    if (f == NULL) { printf("status none\n"); return; }
    char line[256];
    while (fgets(line, sizeof line, f) != NULL) {
        if (strncmp(line, "VmSize:", 7) == 0 || strncmp(line, "VmData:", 7) == 0 ||
            strncmp(line, "VmRSS:", 6) == 0) {
            printf("status %s", line);
        }
    }
    fclose(f);
}

int main(int argc, char **argv) {
    (void)argc; (void)argv;
    setvbuf(stdout, NULL, _IONBF, 0);
    struct proc_taskinfo ti;
    int r = proc_pidinfo(getpid(), PROC_PIDTASKINFO, 0, &ti, sizeof ti);
    printf("proc_pidinfo rc=%d size=%zu virtual_size=%llu resident=%llu\n", r, sizeof ti,
           (unsigned long long)ti.pti_virtual_size, (unsigned long long)ti.pti_resident_size);
#ifdef __APPLE__
    task_vm_info_data_t vi;
    mach_msg_type_number_t cnt = TASK_VM_INFO_COUNT;
    kern_return_t kr = task_info(mach_task_self(), TASK_VM_INFO, (task_info_t)&vi, &cnt);
    printf("task_vm_info kr=%d virtual_size=%llu\n", kr, (unsigned long long)vi.virtual_size);
#endif
    status_fields();
    show("default");
    struct rlimit oneg = {1ULL << 30, 1ULL << 30};
    errno = 0;
    int rc = setrlimit(RLIMIT_DATA, &oneg);
    printf("set 1G rc=%d errno=%d(%s)\n", rc, errno, strerror(errno));
    show("after 1G");
    void *m = mmap(NULL, 128ULL << 20, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
    printf("mmap128M ok=%d errno=%d\n", m != MAP_FAILED, m == MAP_FAILED ? errno : 0);
    if (m != MAP_FAILED) munmap(m, 128ULL << 20);
    status_fields();
    unsigned long long v = ((unsigned long long)ti.pti_virtual_size + 4095) & ~4095ULL;
    struct rlimit big = {v + (256ULL << 20), v + (256ULL << 20)};
    if (big.rlim_cur < (1ULL << 30)) big.rlim_cur = big.rlim_max = (1ULL << 30);
    errno = 0;
    rc = setrlimit(RLIMIT_DATA, &big);
    printf("set v+256M(=%llu) rc=%d errno=%d(%s)\n", (unsigned long long)big.rlim_cur, rc, errno, strerror(errno));
    show("after big");
    unsigned long long len = big.rlim_max >= (2ULL << 30) ? (1ULL << 30) : ((big.rlim_max >= (1ULL << 30)) ? (512ULL << 20) : (64ULL << 20));
    m = mmap(NULL, len, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
    printf("mmap %llu ok=%d errno=%d\n", len >> 20, m != MAP_FAILED, m == MAP_FAILED ? errno : 0);
    status_fields();
    return 0;
}
