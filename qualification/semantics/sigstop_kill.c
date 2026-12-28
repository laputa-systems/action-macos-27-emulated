/* Differential semantics: kill(SIGSTOP)/kill(SIGCONT), group stops, continuation.
 *
 * Run natively on macOS 27.3 (oracle) and inside Darling (guest); the normalized output must
 * be identical. This is the gate test for the real-kernel SIGSTOP change
 * (laputa-systems/darling-xnu 191d38e0), which used to deliver kill(SIGSTOP) through the
 * SIGSTKFLT sigexc path that a SIGCONT could not discard.
 */
#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

static volatile sig_atomic_t cont_seen = 0;

static void on_cont(int sig) {
    (void)sig;
    cont_seen = 1;
}

static const char *signame(int sig) {
    switch (sig) {
    case SIGSTOP: return "SIGSTOP";
    case SIGTSTP: return "SIGTSTP";
    case SIGCONT: return "SIGCONT";
    case SIGTERM: return "SIGTERM";
    case SIGKILL: return "SIGKILL";
    default: return "other";
    }
}

/* Darwin reports a continuation as a stop status whose signal is SIGCONT; Linux has WIFCONTINUED. */
static int is_continued(int st) {
    return WIFCONTINUED(st) || (WIFSTOPPED(st) && WSTOPSIG(st) == SIGCONT);
}

static void report(const char *tag, int st) {
    if (WIFEXITED(st)) {
        printf("%s: exited %d\n", tag, WEXITSTATUS(st));
    } else if (WIFSIGNALED(st)) {
        printf("%s: signaled %s\n", tag, signame(WTERMSIG(st)));
    } else if (is_continued(st)) {
        printf("%s: continued\n", tag);
    } else if (WIFSTOPPED(st)) {
        printf("%s: stopped %s\n", tag, signame(WSTOPSIG(st)));
    } else {
        printf("%s: other 0x%x\n", tag, (unsigned)st);
    }
    fflush(stdout);
}

static pid_t spawn_waiter(void) {
    pid_t pid = fork();
    if (pid != 0) {
        return pid;
    }
    struct sigaction sa;
    memset(&sa, 0, sizeof sa);
    sa.sa_handler = on_cont;
    sigaction(SIGCONT, &sa, NULL);
    for (int i = 0; i < 300; i++) {
        if (cont_seen) {
            _exit(0);
        }
        usleep(10000);
    }
    _exit(5);
}

int main(void) {
    /* 1. single process: stop, resume, exit */
    pid_t a = spawn_waiter();
    usleep(80000);
    if (kill(a, SIGSTOP) != 0) {
        printf("a kill STOP failed errno=%d\n", errno);
    }
    int st = 0;
    waitpid(a, &st, WUNTRACED);
    report("a stop", st);
    kill(a, SIGCONT);
    waitpid(a, &st, WUNTRACED | WCONTINUED);
    report("a resume", st);
    waitpid(a, &st, 0);
    report("a end", st);

    /* 2. stopped + repeated SIGSTOP + SIGCONT: one resume, no second stop */
    pid_t b = spawn_waiter();
    usleep(80000);
    kill(b, SIGSTOP);
    waitpid(b, &st, WUNTRACED);
    report("b stop", st);
    kill(b, SIGSTOP);
    usleep(20000);
    kill(b, SIGCONT);
    int extra_stop = 0, cont = 0;
    for (int round = 0; round < 200; round++) {
        pid_t w = waitpid(b, &st, WUNTRACED | WCONTINUED | WNOHANG);
        if (w == b) {
            if (is_continued(st)) {
                cont++;
            } else if (WIFSTOPPED(st)) {
                extra_stop++;
            } else {
                break;
            }
        } else if (w < 0) {
            break;
        }
        usleep(2000);
    }
    printf("b after resume: continued=%d extra_stop=%d\n", cont, extra_stop);
    waitpid(b, &st, 0);
    report("b end", st);

    /* 3. SIGSTOP immediately followed by SIGCONT while running: the pending stop is discarded */
    pid_t c = spawn_waiter();
    usleep(80000);
    kill(c, SIGSTOP);
    kill(c, SIGCONT);
    int c_stop = 0, c_cont = 0;
    for (int round = 0; round < 200; round++) {
        pid_t w = waitpid(c, &st, WUNTRACED | WCONTINUED | WNOHANG);
        if (w == c) {
            if (is_continued(st)) {
                c_cont++;
            } else if (WIFSTOPPED(st)) {
                c_stop++;
            } else {
                break;
            }
        } else if (w < 0) {
            break;
        }
        usleep(2000);
    }
    printf("c back-to-back: stopped=%d continued=%d\n", c_stop, c_cont > 0 ? 1 : 0);
    waitpid(c, &st, 0);
    report("c end", st);

    /* 4. process group: kill(-pgid, SIGSTOP) stops every member; SIGCONT resumes every member */
    pid_t g1 = spawn_waiter();
    pid_t g2 = spawn_waiter();
    setpgid(g1, g1);
    setpgid(g2, g1);
    usleep(80000);
    pid_t pgid = g1;
    kill(-pgid, SIGSTOP);
    int g_stop = 0, g_sigstop = 0;
    for (int i = 0; i < 2; i++) {
        pid_t w = waitpid(-pgid, &st, WUNTRACED);
        if (w > 0 && WIFSTOPPED(st) && !is_continued(st)) {
            g_stop++;
            if (WSTOPSIG(st) == SIGSTOP) {
                g_sigstop++;
            }
        }
    }
    printf("group stop: stopped=%d sigstop=%d\n", g_stop, g_sigstop);
    kill(-pgid, SIGCONT);
    int g_cont = 0;
    for (int i = 0; i < 2; i++) {
        pid_t w = waitpid(-pgid, &st, WUNTRACED | WCONTINUED);
        if (w > 0 && is_continued(st)) {
            g_cont++;
        }
    }
    printf("group continue: continued=%d\n", g_cont);
    for (int i = 0; i < 2; i++) {
        waitpid(-pgid, &st, 0);
    }
    printf("group end: reaped\n");
    fflush(stdout);
    return 0;
}
