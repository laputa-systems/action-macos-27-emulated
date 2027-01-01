/* Guest probe: concurrent first use of the compat lazy dlsym tables, and a
 * loop of the frozen xsh-root journal libtest binary.
 *
 * The compat wrappers resolve their RTLD_NEXT symbols lazily. A multi-symbol
 * table must not publish one entry as its "resolved" sentinel: another guest
 * thread then calls an entry that is still NULL and dies with SIGSEGV at
 * pc=0. Each race child starts with an uninitialized table (the parent leaves
 * it untouched or initializes the other table before forking) and releases 8
 * threads together:
 *   mode 0  fstatat/stat/fstat        fsmeta table
 *   mode 1  renameatx_np swap/excl    exfat table (parent initialized fsmeta)
 *   mode 2  both (journal test shape)
 *
 * Usage:
 *   journal_race_probe race CHILDREN MODE
 *   journal_race_probe loop JOURNAL_BINARY RUNS
 *
 * Prints one summary line per invocation:
 *   race mode=<MODE> children=<N> signaled=<N> failed=<N>
 *   journal_loop runs=<N> signaled=<N> failed=<N>
 * and one `run <i> signal <N>` / `child <i> signal <N>` line per signal death.
 *
 * Runs inside the guest (zig cc via toolchain/zigcc, -target aarch64-macos.27.0).
 */
#include <fcntl.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

#define RACE_THREADS 8

static volatile int race_go;
static char race_base[512];
static int race_mode;

static void *race_worker(void *arg) {
    long id = (long)arg;
    char a[600], b[600];
    struct stat st;
    snprintf(a, sizeof a, "%s/a%ld", race_base, id);
    snprintf(b, sizeof b, "%s/b%ld", race_base, id);
    while (!__atomic_load_n(&race_go, __ATOMIC_ACQUIRE)) {}
    for (volatile unsigned i = 0; i < 2000u + (unsigned)id * 3000u; i++) {}
    if (race_mode != 1) {
        int fd = open(a, O_CREAT | O_WRONLY, 0644);
        if (fd >= 0)
            close(fd);
        fd = open(b, O_CREAT | O_WRONLY, 0644);
        if (fd >= 0)
            close(fd);
        fstatat(AT_FDCWD, a, &st, AT_SYMLINK_NOFOLLOW);
        fstatat(AT_FDCWD, b, &st, AT_SYMLINK_NOFOLLOW);
        stat(a, &st);
        stat(b, &st);
    }
    if (race_mode != 0) {
        renameatx_np(AT_FDCWD, a, AT_FDCWD, b, 0x2 /* RENAME_SWAP */);
        renameatx_np(AT_FDCWD, a, AT_FDCWD, b, 0x4 /* RENAME_EXCL */);
    }
    return NULL;
}

static int race_child(void) {
    pthread_t threads[RACE_THREADS];
    __atomic_store_n(&race_go, 0, __ATOMIC_RELEASE);
    for (long i = 0; i < RACE_THREADS; i++)
        if (pthread_create(&threads[i], NULL, race_worker, (void *)i) != 0)
            return 3;
    for (volatile int i = 0; i < 200000; i++) {}
    __atomic_store_n(&race_go, 1, __ATOMIC_RELEASE);
    for (int i = 0; i < RACE_THREADS; i++)
        pthread_join(threads[i], NULL);
    return 0;
}

static int run_race(int children, int mode) {
    const char *tmp = getenv("TMPDIR");
    char line[128];
    struct stat st;
    race_mode = mode;
    snprintf(race_base, sizeof race_base, "%s/race-%d", tmp != NULL ? tmp : "/tmp", (int)getpid());
    if (mkdir(race_base, 0700) != 0)
        return 2;
    for (long i = 0; i < RACE_THREADS; i++) {
        char path[600];
        snprintf(path, sizeof path, "%s/a%ld", race_base, i);
        int fd = open(path, O_CREAT | O_WRONLY, 0644);
        if (fd >= 0)
            close(fd);
        snprintf(path, sizeof path, "%s/b%ld", race_base, i);
        fd = open(path, O_CREAT | O_WRONLY, 0644);
        if (fd >= 0)
            close(fd);
    }
    if (mode == 1)
        stat(race_base, &st);
    int signaled = 0;
    int failed = 0;
    for (int i = 0; i < children; i++) {
        pid_t pid = fork();
        if (pid == 0)
            _exit(race_child());
        if (pid < 0)
            return 4;
        int status = 0;
        waitpid(pid, &status, 0);
        if (WIFSIGNALED(status)) {
            signaled++;
            int n = snprintf(line, sizeof line, "child %d signal %d\n", i, WTERMSIG(status));
            if (n > 0)
                write(1, line, (size_t)n);
        } else if (!WIFEXITED(status) || WEXITSTATUS(status) != 0) {
            failed++;
        }
    }
    int n = snprintf(line, sizeof line, "race mode=%d children=%d signaled=%d failed=%d\n",
                     mode, children, signaled, failed);
    if (n > 0)
        write(1, line, (size_t)n);
    return 0;
}

static int run_loop(const char *binary, int runs) {
    char line[128];
    int signaled = 0;
    int failed = 0;
    for (int i = 0; i < runs; i++) {
        pid_t pid = fork();
        if (pid == 0) {
            int devnull = open("/dev/null", O_WRONLY);
            if (devnull >= 0) {
                dup2(devnull, 1);
                dup2(devnull, 2);
                close(devnull);
            }
            char *child_argv[] = {(char *)binary, NULL};
            execv(binary, child_argv);
            _exit(127);
        }
        if (pid < 0)
            return 4;
        int status = 0;
        waitpid(pid, &status, 0);
        if (WIFSIGNALED(status)) {
            signaled++;
            int n = snprintf(line, sizeof line, "run %d signal %d\n", i, WTERMSIG(status));
            if (n > 0)
                write(1, line, (size_t)n);
        } else if (!WIFEXITED(status) || WEXITSTATUS(status) != 0) {
            failed++;
            int n = snprintf(line, sizeof line, "run %d exit %d\n", i,
                             WIFEXITED(status) ? WEXITSTATUS(status) : -1);
            if (n > 0)
                write(1, line, (size_t)n);
        }
    }
    int n = snprintf(line, sizeof line, "journal_loop runs=%d signaled=%d failed=%d\n",
                     runs, signaled, failed);
    if (n > 0)
        write(1, line, (size_t)n);
    return 0;
}

int main(int argc, char **argv) {
    if (argc == 4 && strcmp(argv[1], "race") == 0)
        return run_race(atoi(argv[2]), atoi(argv[3]));
    if (argc == 4 && strcmp(argv[1], "loop") == 0)
        return run_loop(argv[2], atoi(argv[3]));
    fprintf(stderr, "usage: journal_race_probe race CHILDREN MODE | loop JOURNAL_BINARY RUNS\n");
    return 64;
}
