/* Differential semantics: ptrace attach (PT_ATTACHEXC and PT_ATTACH), continue, detach.
 *
 * Run natively on macOS 27.3 (oracle) and inside Darling (guest); outputs must match.
 * Gate for the SIGSTOP/STKFLT split: the attach stop is the one path that still goes through
 * the sigexc stop signal (sys_kill_sigexc_stop), while kill(SIGSTOP) is a real kernel stop.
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
    case SIGTSTP: return "SIGTSTP";
    case SIGCONT: return "SIGCONT";
    case SIGTERM: return "SIGTERM";
    case SIGKILL: return "SIGKILL";
    case SIGSEGV: return "SIGSEGV";
    case SIGTRAP: return "SIGTRAP";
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

static pid_t spawn_looper(void) {
    pid_t pid = fork();
    if (pid == 0) {
        for (;;) {
            usleep(10000);
        }
    }
    return pid;
}

int main(void) {
    /* A. PT_ATTACHEXC: attach stop, continue, signal-delivery stop, deliver, exit */
    pid_t a = spawn_looper();
    usleep(80000);
    errno = 0;
    int r = ptrace(PT_ATTACHEXC, a, (caddr_t)0, 0);
    printf("attachexc: r=%d errno=%d\n", r, r == 0 ? 0 : errno);
    int st = 0;
    if (r != 0) {
        kill(a, SIGTERM);
        waitpid(a, &st, 0);
        return 0;
    }
    waitpid(a, &st, 0);
    describe("attachexc attach", st);
    r = ptrace(PT_CONTINUE, a, (caddr_t)1, 0);
    printf("attachexc continue: r=%d errno=%d\n", r, r == 0 ? 0 : errno);
    printf("attachexc after continue running=%d\n", waitpid(a, &st, WNOHANG) == 0 ? 1 : 0);
    kill(a, SIGTERM);
    waitpid(a, &st, 0);
    describe("attachexc signal stop", st);
    r = ptrace(PT_CONTINUE, a, (caddr_t)1, SIGTERM);
    printf("attachexc deliver: r=%d errno=%d\n", r, r == 0 ? 0 : errno);
    waitpid(a, &st, 0);
    describe("attachexc deliver end", st);

    /* B. PT_ATTACH: attach stop, detach resumes, then plain signal kill */
    pid_t b = spawn_looper();
    usleep(80000);
    errno = 0;
    r = ptrace(PT_ATTACH, b, (caddr_t)0, 0);
    printf("attach: r=%d errno=%d\n", r, r == 0 ? 0 : errno);
    if (r != 0) {
        kill(b, SIGTERM);
        waitpid(b, &st, 0);
        return 0;
    }
    waitpid(b, &st, 0);
    describe("attach stop", st);
    r = ptrace(PT_DETACH, b, (caddr_t)1, 0);
    printf("attach detach: r=%d errno=%d\n", r, r == 0 ? 0 : errno);
    printf("attach after detach running=%d\n", waitpid(b, &st, WNOHANG) == 0 ? 1 : 0);
    kill(b, SIGTERM);
    waitpid(b, &st, 0);
    describe("attach end", st);

    /* C. a process-group sibling is not stopped by attaching to one member */
    pid_t c1 = spawn_looper();
    pid_t c2 = spawn_looper();
    setpgid(c1, c1);
    setpgid(c2, c1);
    usleep(80000);
    errno = 0;
    r = ptrace(PT_ATTACHEXC, c1, (caddr_t)0, 0);
    printf("sibling attach: r=%d errno=%d\n", r, r == 0 ? 0 : errno);
    if (r == 0) {
        waitpid(c1, &st, 0);
        describe("sibling attach stop", st);
        printf("sibling running=%d\n", waitpid(c2, &st, WNOHANG) == 0 ? 1 : 0);
        ptrace(PT_DETACH, c1, (caddr_t)1, 0);
    }
    kill(c1, SIGTERM);
    kill(c2, SIGTERM);
    waitpid(c1, &st, 0);
    waitpid(c2, &st, 0);
    describe("sibling c1 end", st);
    return 0;
}
