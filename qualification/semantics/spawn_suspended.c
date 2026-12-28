/* Differential semantics: POSIX_SPAWN_START_SUSPENDED wait status, SIGCONT resume, ptrace attach.
 *
 * Run natively on macOS 27.3 (oracle) and inside Darling (guest); outputs must match.
 * A suspended start waits for SIGCONT; XNU reports it as a stop without a signal (status 0x7f).
 */
#include <errno.h>
#include <signal.h>
#include <spawn.h>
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

extern char **environ;

static const char *signame(int sig) {
    switch (sig) {
    case SIGSTOP: return "SIGSTOP";
    case SIGCONT: return "SIGCONT";
    case SIGTERM: return "SIGTERM";
    case SIGKILL: return "SIGKILL";
    default: return "other";
    }
}

static void describe(const char *tag, int st) {
    if (WIFEXITED(st)) {
        printf("%s: exited %d\n", tag, WEXITSTATUS(st));
    } else if (WIFSIGNALED(st)) {
        printf("%s: signaled %s\n", tag, signame(WTERMSIG(st)));
    } else if (WIFSTOPPED(st)) {
        printf("%s: stopped %s raw=0x%x\n", tag, signame(WSTOPSIG(st)), (unsigned)st);
    } else {
        printf("%s: other 0x%x\n", tag, (unsigned)st);
    }
    fflush(stdout);
}

int main(int argc, char **argv_main) {
    if (argc > 1 && strcmp(argv_main[1], "sleep") == 0) {
        for (;;) {
            sleep(30);
        }
    }
    /* Re-exec this program through its argv[0] path (the harness runs it with a usable path). */
    const char *self = argv_main[0];
#ifndef POSIX_SPAWN_START_SUSPENDED
#define POSIX_SPAWN_START_SUSPENDED 0x0080
#endif
#ifndef POSIX_SPAWN_SETPGROUP
#define POSIX_SPAWN_SETPGROUP 0x0002
#endif
    posix_spawnattr_t attr;
    posix_spawnattr_init(&attr);
    short flags = POSIX_SPAWN_START_SUSPENDED | POSIX_SPAWN_SETPGROUP;
    posix_spawnattr_setflags(&attr, flags);
    posix_spawnattr_setpgroup(&attr, 0);

    char *const argv[] = {(char *)self, "sleep", NULL};
    pid_t pid = 0;
    int r = posix_spawn(&pid, self, NULL, &attr, argv, environ);
    printf("spawn: r=%d\n", r);
    if (r != 0) {
        return 0;
    }

    int st = 0;
    /* A suspended start reports a stop without a signal (or the stop after it) */
    pid_t w = waitpid(pid, &st, WUNTRACED);
    printf("spawn wait: w=%s\n", w == pid ? "child" : "none");
    describe("spawn stop", st);

    /* SIGCONT resumes the suspended child */
    printf("spawn continue: %d\n", kill(pid, SIGCONT) == 0 ? 0 : 1);
    w = waitpid(pid, &st, WUNTRACED | WCONTINUED | WNOHANG);
    printf("spawn after continue: event=%s\n", w == pid ? (WIFSTOPPED(st) ? "stopped" : "other") : "none");
    /* let the sleep run briefly, then terminate */
    usleep(150000);
    printf("spawn running=%d\n", waitpid(pid, &st, WNOHANG) == 0 ? 1 : 0);
    kill(pid, SIGTERM);
    waitpid(pid, &st, 0);
    describe("spawn end", st);

    /* ptrace attach to a start-suspended child resumes it for the exception and stops it */
    pid_t q = 0;
    posix_spawnattr_t a2;
    posix_spawnattr_init(&a2);
    posix_spawnattr_setflags(&a2, POSIX_SPAWN_START_SUSPENDED);
    r = posix_spawn(&q, self, NULL, &a2, argv, environ);
    printf("spawn2: r=%d\n", r);
    if (r == 0) {
        usleep(80000);
        errno = 0;
        int pr = ptrace(PT_ATTACHEXC, q, (caddr_t)0, 0);
        printf("spawn2 attach: r=%d errno=%d\n", pr, pr == 0 ? 0 : errno);
        if (pr == 0) {
            waitpid(q, &st, 0);
            describe("spawn2 attach stop", st);
            ptrace(PT_DETACH, q, (caddr_t)1, 0);
        }
        kill(q, SIGTERM);
        waitpid(q, &st, 0);
        describe("spawn2 end", st);
    }
    return 0;
}
