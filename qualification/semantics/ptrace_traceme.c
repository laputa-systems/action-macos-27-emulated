/* Differential semantics: PT_TRACE_ME exec stop, PT_CONTINUE, PT_KILL, signal on continue.
 *
 * Run natively on macOS 27.3 (oracle) and inside Darling (guest); outputs must match.
 */
#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#if __has_include(<sys/ptrace.h>)
#include <sys/ptrace.h>
#else
/* The cross toolchain's bundled macOS headers have no sys/ptrace.h; the ABI facts below are
 * the Darwin values (xnu sys/ptrace.h): PT_TRACE_ME 0, PT_CONTINUE 7, PT_KILL 8, PT_ATTACH 10,
 * PT_DETACH 11, PT_ATTACHEXC 14; int ptrace(int, pid_t, caddr_t, int). */
#include <sys/types.h>
#define PT_TRACE_ME 0
#define PT_CONTINUE 7
#define PT_KILL 8
#define PT_ATTACH 10
#define PT_DETACH 11
#define PT_ATTACHEXC 14
extern int ptrace(int request, pid_t pid, caddr_t addr, int data);
#endif
#include <sys/wait.h>
#include <unistd.h>

static const char *signame(int sig) {
    switch (sig) {
    case SIGSTOP: return "SIGSTOP";
    case SIGTERM: return "SIGTERM";
    case SIGKILL: return "SIGKILL";
    case SIGTRAP: return "SIGTRAP";
    case SIGSEGV: return "SIGSEGV";
    default: return "other";
    }
}

static void describe(const char *tag, int st) {
    if (WIFSTOPPED(st)) {
        printf("%s: stopped %s raw=0x%x\n", tag, signame(WSTOPSIG(st)), (unsigned)st);
    } else if (WIFSIGNALED(st)) {
        printf("%s: signaled %s\n", tag, signame(WTERMSIG(st)));
    } else if (WIFEXITED(st)) {
        printf("%s: exited %d\n", tag, WEXITSTATUS(st));
    } else {
        printf("%s: other 0x%x\n", tag, (unsigned)st);
    }
    fflush(stdout);
}

static pid_t spawn_traced(const char *path, char *const argv[]) {
    pid_t pid = fork();
    if (pid == 0) {
        ptrace(PT_TRACE_ME, 0, (caddr_t)0, 0);
        execv(path, argv);
        _exit(127);
    }
    return pid;
}

int main(void) {
    int st = 0;
    char *const true_argv[] = {"true", NULL};
    char *const sleep_argv[] = {"sleep", "30", NULL};

    /* PT_TRACE_ME: exec stop, then continue to exit 0 */
    pid_t c = spawn_traced("/usr/bin/true", true_argv);
    waitpid(c, &st, 0);
    describe("traceme exec stop", st);
    int r = ptrace(PT_CONTINUE, c, (caddr_t)1, 0);
    printf("traceme continue: r=%d errno=%d\n", r, r == 0 ? 0 : errno);
    waitpid(c, &st, 0);
    describe("traceme end", st);

    /* PT_KILL after the exec stop */
    pid_t k = spawn_traced("/usr/bin/true", true_argv);
    waitpid(k, &st, 0);
    describe("kill exec stop", st);
    r = ptrace(PT_KILL, k, (caddr_t)0, 0);
    printf("kill: r=%d errno=%d\n", r, r == 0 ? 0 : errno);
    waitpid(k, &st, 0);
    describe("kill end", st);

    /* PT_CONTINUE with a signal to deliver on resume */
    pid_t s = spawn_traced("/bin/sleep", sleep_argv);
    waitpid(s, &st, 0);
    describe("inject exec stop", st);
    r = ptrace(PT_CONTINUE, s, (caddr_t)1, SIGTERM);
    printf("inject continue: r=%d errno=%d\n", r, r == 0 ? 0 : errno);
    waitpid(s, &st, 0);
    describe("inject end", st);
    return 0;
}
