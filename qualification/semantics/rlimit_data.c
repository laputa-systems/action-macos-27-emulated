/* RLIMIT_DATA contract differential program (macOS 27.3 oracle vs Darling).
 *
 * XNU's setrlimit(RLIMIT_DATA) hands the new soft limit to
 * vm_map_set_data_limit(), which refuses it with EINVAL when it is below the
 * process's VM map size; vm_map_enter() then fails any mapping that would
 * grow the map past the soft limit with ENOMEM. Every arm64 process's VM map
 * includes the dyld shared cache and its guards, so limits below that size
 * (1 GiB, for one: the xsh-fuzz sandbox's setrlimit) fail with EINVAL and
 * leave the limit unlimited. Raising the hard limit needs privilege (EPERM),
 * the soft limit may not exceed the hard one (EINVAL), and the state survives
 * fork and execve.
 *
 * The program reports relations against its own process virtual size
 * (proc_pidinfo(PROC_PIDTASKINFO).pti_virtual_size), never that size itself,
 * so the same lines match on macOS and in the guest wherever the process's
 * VM map sits. Run natively with qualification/semantics/run_native.sh as a
 * non-root user (the oracle is recorded as one); compare with
 * qualification/semantics/compare.py.
 */
#include <errno.h>
#include <libproc.h>
#include <mach-o/dyld.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <unistd.h>

#ifndef MAP_NORESERVE
#define MAP_NORESERVE 0
#endif

#define GIB (1ULL << 30)
#define MIB (1ULL << 20)
#define VM_PAGE 16384ULL

static unsigned long long vmsize(void) {
    struct proc_taskinfo ti;
    int rc = proc_pidinfo(getpid(), PROC_PIDTASKINFO, 0, &ti, sizeof ti);
    if (rc != (int)sizeof ti) return 0;
    return (unsigned long long)ti.pti_virtual_size;
}

static unsigned long long round_up(unsigned long long value, unsigned long long align) {
    return (value + align - 1) & ~(align - 1);
}

static void run_child(void (*fn)(void)) {
    fflush(stdout);
    pid_t pid = fork();
    if (pid == 0) {
        fn();
        fflush(stdout);
        _exit(0);
    }
    int status = 0;
    waitpid(pid, &status, 0);
}

/* The specific operation the xsh-fuzz sandbox performs: set RLIMIT_DATA to
 * 1 GiB with the default unlimited hard limit. */
static void child_one_gib(void) {
    struct rlimit lim = {1ULL * GIB, 1ULL * GIB};
    errno = 0;
    int rc = setrlimit(RLIMIT_DATA, &lim);
    printf("one_gib_set_rc=%d one_gib_set_errno=%d\n", rc, rc == 0 ? 0 : errno);

    struct rlimit after;
    errno = 0;
    rc = getrlimit(RLIMIT_DATA, &after);
    printf("one_gib_get_rc=%d one_gib_unlimited=%d\n", rc,
           rc == 0 && after.rlim_cur == RLIM_INFINITY && after.rlim_max == RLIM_INFINITY);

    void *m = mmap(NULL, 4ULL * GIB, PROT_READ | PROT_WRITE,
                   MAP_PRIVATE | MAP_ANON | MAP_NORESERVE, -1, 0);
    printf("one_gib_mmap4g_ok=%d\n", m != MAP_FAILED);
    if (m != MAP_FAILED) munmap(m, 4ULL * GIB);
}

static void child_invalid_limits(void) {
    struct rlimit lim = {RLIM_INFINITY, 1ULL * GIB};
    errno = 0;
    int rc = setrlimit(RLIMIT_DATA, &lim);
    printf("cur_inf_max_1g_rc=%d errno=%d\n", rc, rc == 0 ? 0 : errno);

    lim.rlim_cur = 100;
    lim.rlim_max = 50;
    errno = 0;
    rc = setrlimit(RLIMIT_DATA, &lim);
    printf("cur100_max50_rc=%d errno=%d\n", rc, rc == 0 ? 0 : errno);

    lim.rlim_cur = RLIM_INFINITY;
    lim.rlim_max = 384ULL * GIB;
    errno = 0;
    rc = setrlimit(RLIMIT_DATA, &lim);
    printf("cur_inf_max_384g_rc=%d errno=%d\n", rc, rc == 0 ? 0 : errno);
}

/* An accepted limit (the process's virtual size plus 16 GiB), getrlimit
 * reading it back, and the raise/lower rules around it. */
static void child_accepted(void) {
    unsigned long long v = vmsize();
    unsigned long long lim = round_up(v, VM_PAGE) + 16ULL * GIB;
    struct rlimit set = {lim, lim};
    struct rlimit got = {0, 0};
    int rc;

    errno = 0;
    rc = setrlimit(RLIMIT_DATA, &set);
    printf("accept_set_rc=%d errno=%d\n", rc, rc == 0 ? 0 : errno);

    errno = 0;
    rc = getrlimit(RLIMIT_DATA, &got);
    printf("accept_get_rc=%d eq=%d\n", rc,
           rc == 0 && got.rlim_cur == lim && got.rlim_max == lim);

    /* Raising the hard limit needs privilege. */
    struct rlimit raise_hard = {lim + GIB, lim + GIB};
    errno = 0;
    rc = setrlimit(RLIMIT_DATA, &raise_hard);
    printf("raise_hard_rc=%d errno=%d\n", rc, rc == 0 ? 0 : errno);

    struct rlimit raise_inf = {RLIM_INFINITY, RLIM_INFINITY};
    errno = 0;
    rc = setrlimit(RLIMIT_DATA, &raise_inf);
    printf("raise_inf_rc=%d errno=%d\n", rc, rc == 0 ? 0 : errno);

    /* Soft above hard is EINVAL, before the privilege check. */
    struct rlimit soft_above = {lim + GIB, lim};
    errno = 0;
    rc = setrlimit(RLIMIT_DATA, &soft_above);
    printf("soft_above_hard_rc=%d errno=%d\n", rc, rc == 0 ? 0 : errno);

    /* Lowering the soft limit stays allowed while above the map size. */
    struct rlimit lower_soft = {lim - GIB, lim};
    errno = 0;
    rc = setrlimit(RLIMIT_DATA, &lower_soft);
    printf("lower_soft_rc=%d errno=%d\n", rc, rc == 0 ? 0 : errno);

    /* ... but not below the current VM map size (EINVAL). */
    struct rlimit below_map = {v - 16ULL * MIB, lim};
    errno = 0;
    rc = setrlimit(RLIMIT_DATA, &below_map);
    printf("below_map_rc=%d errno=%d\n", rc, rc == 0 ? 0 : errno);

    /* Raising the soft limit back within the hard limit is allowed. */
    struct rlimit raise_soft = {lim, lim};
    errno = 0;
    rc = setrlimit(RLIMIT_DATA, &raise_soft);
    printf("raise_soft_rc=%d errno=%d\n", rc, rc == 0 ? 0 : errno);

    errno = 0;
    rc = getrlimit(RLIMIT_DATA, &got);
    printf("accept_restored=%d\n", rc == 0 && got.rlim_cur == lim && got.rlim_max == lim);
}

/* New mappings are bounded by the soft limit (vm_map_enter), with ENOMEM;
 * the limit is 16 GiB above the map size, so 8 GiB fits and 12 GiB more does
 * not. */
static void child_mapping_limit(void) {
    unsigned long long v = vmsize();
    unsigned long long lim = round_up(v, VM_PAGE) + 16ULL * GIB;
    struct rlimit set = {lim, lim};
    int rc = setrlimit(RLIMIT_DATA, &set);
    printf("map_limit_set_rc=%d errno=%d\n", rc, rc == 0 ? 0 : errno);

    errno = 0;
    void *m8 = mmap(NULL, 8ULL * GIB, PROT_READ | PROT_WRITE,
                    MAP_PRIVATE | MAP_ANON | MAP_NORESERVE, -1, 0);
    int e8 = errno;
    printf("map_limit_8g_ok=%d errno=%d\n", m8 != MAP_FAILED, m8 == MAP_FAILED ? e8 : 0);

    errno = 0;
    void *m12 = mmap(NULL, 12ULL * GIB, PROT_READ | PROT_WRITE,
                     MAP_PRIVATE | MAP_ANON | MAP_NORESERVE, -1, 0);
    int e12 = errno;
    printf("map_limit_after8_12g_ok=%d errno=%d\n", m12 != MAP_FAILED, m12 == MAP_FAILED ? e12 : 0);

    if (m8 != MAP_FAILED) {
        /* Lowering the soft limit below the grown map size is EINVAL. */
        struct rlimit below = {round_up(v, VM_PAGE) + 4ULL * GIB, lim};
        errno = 0;
        rc = setrlimit(RLIMIT_DATA, &below);
        printf("map_limit_lower_below_used_rc=%d errno=%d\n", rc, rc == 0 ? 0 : errno);
        munmap(m8, 8ULL * GIB);
    }

    errno = 0;
    void *m15 = mmap(NULL, 15ULL * GIB, PROT_READ | PROT_WRITE,
                     MAP_PRIVATE | MAP_ANON | MAP_NORESERVE, -1, 0);
    int e15 = errno;
    printf("map_limit_15g_ok=%d errno=%d\n", m15 != MAP_FAILED, m15 == MAP_FAILED ? e15 : 0);

    errno = 0;
    void *m2 = mmap(NULL, 2ULL * GIB, PROT_READ | PROT_WRITE,
                    MAP_PRIVATE | MAP_ANON | MAP_NORESERVE, -1, 0);
    int e2 = errno;
    printf("map_limit_after15_2g_ok=%d errno=%d\n", m2 != MAP_FAILED, m2 == MAP_FAILED ? e2 : 0);
    if (m15 != MAP_FAILED) munmap(m15, 15ULL * GIB);
}

static void child_fork_inherit(void) {
    unsigned long long v = vmsize();
    unsigned long long lim = round_up(v, VM_PAGE) + 16ULL * GIB;
    struct rlimit set = {lim, lim};
    int rc = setrlimit(RLIMIT_DATA, &set);
    printf("fork_parent_set_rc=%d errno=%d\n", rc, rc == 0 ? 0 : errno);

    fflush(stdout);
    pid_t pid = fork();
    if (pid == 0) {
        struct rlimit got = {0, 0};
        int grc = getrlimit(RLIMIT_DATA, &got);
        printf("fork_child_inherited=%d\n", grc == 0 && got.rlim_cur == lim && got.rlim_max == lim);
        errno = 0;
        void *m8 = mmap(NULL, 8ULL * GIB, PROT_READ | PROT_WRITE,
                        MAP_PRIVATE | MAP_ANON | MAP_NORESERVE, -1, 0);
        int e8 = errno;
        printf("fork_child_8g_ok=%d errno=%d\n", m8 != MAP_FAILED, m8 == MAP_FAILED ? e8 : 0);
        errno = 0;
        void *m12 = mmap(NULL, 12ULL * GIB, PROT_READ | PROT_WRITE,
                         MAP_PRIVATE | MAP_ANON | MAP_NORESERVE, -1, 0);
        int e12 = errno;
        printf("fork_child_after8_12g_ok=%d errno=%d\n", m12 != MAP_FAILED, m12 == MAP_FAILED ? e12 : 0);
        _exit(0);
    }
    int status = 0;
    waitpid(pid, &status, 0);
}

static void child_sbrk_malloc(void) {
    errno = 0;
    void *b = sbrk(0);
    printf("sbrk0_ok=%d\n", b != (void *)-1);

    int ok = 0;
    for (int i = 0; i < 4; i++) {
        errno = 0;
        if (sbrk(MIB) != (void *)-1) ok++;
    }
    printf("sbrk_four_mib_ok=%d\n", ok);

    errno = 0;
    int rc = (int)(long)brk(b);
    printf("brk_rc=%d errno=%d\n", rc, rc == 0 ? 0 : errno);

    /* A large malloc still succeeds: the allocator's zones are already mapped. */
    errno = 0;
    void *q = malloc(128ULL * MIB);
    printf("malloc128m_ok=%d errno=%d\n", q != NULL, q == NULL ? errno : 0);
    if (q != NULL) free(q);
}

static void exec_child(const char *self, const char *cur_arg, const char *max_arg) {
    unsigned long long want_cur = strtoull(cur_arg, NULL, 10);
    unsigned long long want_max = strtoull(max_arg, NULL, 10);
    struct rlimit got = {0, 0};
    int rc = getrlimit(RLIMIT_DATA, &got);
    printf("exec_child_get_rc=%d inherited=%d\n", rc,
           rc == 0 && got.rlim_cur == want_cur && got.rlim_max == want_max);

    errno = 0;
    void *m8 = mmap(NULL, 8ULL * GIB, PROT_READ | PROT_WRITE,
                    MAP_PRIVATE | MAP_ANON | MAP_NORESERVE, -1, 0);
    int e8 = errno;
    printf("exec_child_8g_ok=%d errno=%d\n", m8 != MAP_FAILED, m8 == MAP_FAILED ? e8 : 0);
    errno = 0;
    void *m12 = mmap(NULL, 12ULL * GIB, PROT_READ | PROT_WRITE,
                     MAP_PRIVATE | MAP_ANON | MAP_NORESERVE, -1, 0);
    int e12 = errno;
    printf("exec_child_after8_12g_ok=%d errno=%d\n", m12 != MAP_FAILED, m12 == MAP_FAILED ? e12 : 0);
    (void)self;
    (void)want_max;
}

static void child_exec_inherit(const char *self) {
    unsigned long long v = vmsize();
    unsigned long long lim = round_up(v, VM_PAGE) + 16ULL * GIB;
    struct rlimit set = {lim, lim};
    int rc = setrlimit(RLIMIT_DATA, &set);
    printf("exec_parent_set_rc=%d errno=%d\n", rc, rc == 0 ? 0 : errno);
    fflush(stdout);

    char cur_arg[32], max_arg[32];
    snprintf(cur_arg, sizeof cur_arg, "%llu", lim);
    snprintf(max_arg, sizeof max_arg, "%llu", lim);
    char *argv[] = {(char *)self, (char *)"exec-child", cur_arg, max_arg, NULL};
    execv(self, argv);
    printf("exec_failed_errno=%d\n", errno);
}

int main(int argc, char **argv) {
    setvbuf(stdout, NULL, _IONBF, 0);

    char self[4096];
    uint32_t self_size = sizeof self;
    if (_NSGetExecutablePath(self, &self_size) != 0) {
        fprintf(stderr, "cannot find own path\n");
        return 2;
    }

    if (argc >= 4 && strcmp(argv[1], "exec-child") == 0) {
        exec_child(self, argv[2], argv[3]);
        return 0;
    }

    /* Defaults and the resource argument encoding. */
    struct rlimit rl = {0, 0}, rl2 = {0, 0};
    int rc = getrlimit(RLIMIT_DATA, &rl);
    printf("default_get_rc=%d unlimited=%d\n", rc,
           rc == 0 && rl.rlim_cur == RLIM_INFINITY && rl.rlim_max == RLIM_INFINITY);
    rc = getrlimit(RLIMIT_DATA | 0x1000, &rl2);
    printf("posix_flag_get_rc=%d eq=%d\n", rc,
           rc == 0 && rl2.rlim_cur == rl.rlim_cur && rl2.rlim_max == rl.rlim_max);
    struct rlimit one = {1, 1};
    errno = 0;
    rc = setrlimit(RLIMIT_DATA | 0x1000, &one);
    printf("posix_flag_set_small_rc=%d errno=%d\n", rc, rc == 0 ? 0 : errno);

    errno = 0;
    rc = getrlimit(99, &rl);
    printf("get_99_rc=%d errno=%d\n", rc, rc == 0 ? 0 : errno);
    errno = 0;
    rc = getrlimit(-1, &rl);
    printf("get_neg1_rc=%d errno=%d\n", rc, rc == 0 ? 0 : errno);
    errno = 0;
    rc = getrlimit(10, &rl);
    printf("get_10_rc=%d errno=%d\n", rc, rc == 0 ? 0 : errno);
    errno = 0;
    rc = setrlimit(99, &one);
    printf("set_99_rc=%d errno=%d\n", rc, rc == 0 ? 0 : errno);
    errno = 0;
    rc = setrlimit(-1, &one);
    printf("set_neg1_rc=%d errno=%d\n", rc, rc == 0 ? 0 : errno);
    errno = 0;
    rc = getrlimit(RLIMIT_DATA, NULL);
    printf("get_null_rc=%d errno=%d\n", rc, rc == 0 ? 0 : errno);
    errno = 0;
    rc = setrlimit(RLIMIT_DATA, NULL);
    printf("set_null_rc=%d errno=%d\n", rc, rc == 0 ? 0 : errno);

    run_child(child_one_gib);

    struct { const char *name; unsigned long long cur, max; } small[] = {
        {"0", 0, 0},
        {"1", 1, 1},
        {"4096", 4096, 4096},
        {"1g", 1ULL * GIB, 1ULL * GIB},
        {"1g_inf", 1ULL * GIB, RLIM_INFINITY},
        {"16g", 16ULL * GIB, 16ULL * GIB},
        {"64g", 64ULL * GIB, 64ULL * GIB},
        {"128g", 128ULL * GIB, 128ULL * GIB},
        {"256g", 256ULL * GIB, 256ULL * GIB},
        {"384g", 384ULL * GIB, 384ULL * GIB},
    };
    for (size_t i = 0; i < sizeof(small) / sizeof(small[0]); i++) {
        fflush(stdout);
        pid_t pid = fork();
        if (pid == 0) {
            /* Fixed values below both environments' VM map sizes are EINVAL. */
            struct rlimit lim = {small[i].cur, small[i].max};
            errno = 0;
            int r = setrlimit(RLIMIT_DATA, &lim);
            printf("small_%s_rc=%d errno=%d\n", small[i].name, r, r == 0 ? 0 : errno);
            _exit(0);
        }
        int status = 0;
        waitpid(pid, &status, 0);
    }

    run_child(child_invalid_limits);
    run_child(child_accepted);
    run_child(child_mapping_limit);
    run_child(child_fork_inherit);
    run_child(child_sbrk_malloc);
    fflush(stdout);
    {
        pid_t pid = fork();
        if (pid == 0) {
            child_exec_inherit(self);
            _exit(0);
        }
        int status = 0;
        waitpid(pid, &status, 0);
    }

    return 0;
}
