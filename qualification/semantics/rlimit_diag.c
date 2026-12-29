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
static unsigned long long vmsize(void) {
    struct proc_taskinfo ti;
    int rc = proc_pidinfo(getpid(), PROC_PIDTASKINFO, 0, &ti, sizeof ti);
    return rc == (int)sizeof ti ? (unsigned long long)ti.pti_virtual_size : 0;
}
static void dump_maps(const char *tag, unsigned long long lo, unsigned long long hi) {
    FILE *f = fopen("/proc/self/maps", "r");
    if (!f) { printf("%s maps=none\n", tag); return; }
    char line[512];
    int n = 0;
    while (fgets(line, sizeof line, f)) {
        unsigned long long a = 0, b = 0;
        if (sscanf(line, "%llx-%llx", &a, &b) == 2 && b > lo && a < hi) {
            if (n < 30) printf("%s map %s", tag, line);
            n++;
        }
    }
    printf("%s maps_in_range=%d\n", tag, n);
    fclose(f);
}
static void try_map(const char *tag, unsigned long long len) {
    errno = 0;
    void *p = mmap(NULL, len, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON | MAP_NORESERVE, -1, 0);
    printf("%s len_gib=%llu ok=%d errno=%d ptr=%p vmsize=%llu\n", tag, len >> 30,
           p != MAP_FAILED, p == MAP_FAILED ? errno : 0, p, vmsize());
    if (p != MAP_FAILED) munmap(p, len);
}
int main(int argc, char **argv) {
    setvbuf(stdout, NULL, _IONBF, 0);
    if (argc > 1 && strcmp(argv[1], "exec-child") == 0) {
        struct rlimit got; getrlimit(RLIMIT_DATA, &got);
        printf("exec_child v=%llu cur=%llu about_to_map8\n", vmsize(), (unsigned long long)got.rlim_cur);
        dump_maps("exec_child", 0x400000000ULL, 0x20000000000ULL);
        try_map("exec_child_map", 8ULL * GIB);
        return 0;
    }
    unsigned long long v = vmsize();
    unsigned long long lim = ((v + 16383) & ~16383ULL) + 16ULL * GIB;
    printf("parent v=%llu lim=%llu\n", v, lim);
    dump_maps("parent", 0x400000000ULL, 0x20000000000ULL);
    struct rlimit set = {lim, lim};
    int rc = setrlimit(RLIMIT_DATA, &set);
    printf("parent set rc=%d errno=%d\n", rc, errno);
    try_map("parent_map8", 8ULL * GIB);
    try_map("parent_map15", 15ULL * GIB);
    fflush(stdout);
    pid_t pid = fork();
    if (pid == 0) {
        char *av[] = {argv[0], "exec-child", NULL};
        execv(argv[0], av);
        printf("exec failed errno=%d\n", errno);
        _exit(1);
    }
    int status; waitpid(pid, &status, 0);
    printf("exec_child_status=%d\n", status);
    return 0;
}
