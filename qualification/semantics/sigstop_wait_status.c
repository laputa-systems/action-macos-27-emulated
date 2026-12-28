/* Differential semantics: wait4/waitid status encodings for stops, continuations and exits.
 *
 * Run natively on macOS 27.3 (oracle) and inside Darling (guest); outputs must match.
 * Covers si_code / si_status of waitid(WSTOPPED|WCONTINUED|WEXITED), WNOWAIT peeks, and the
 * raw wait status bits of wait4 for a SIGSTOP stop, a SIGCONT continuation, an exit and a
 * fatal signal.
 */
#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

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

static const char *code_name(int code) {
    switch (code) {
    case CLD_EXITED: return "CLD_EXITED";
    case CLD_KILLED: return "CLD_KILLED";
    case CLD_DUMPED: return "CLD_DUMPED";
    case CLD_TRAPPED: return "CLD_TRAPPED";
    case CLD_STOPPED: return "CLD_STOPPED";
    case CLD_CONTINUED: return "CLD_CONTINUED";
    default: return "other";
    }
}

static void dump_si(const char *tag, siginfo_t *si) {
    printf("%s: code=%s status=%d (%s)\n", tag, code_name(si->si_code), si->si_status,
           si->si_status > 0 && si->si_status < 32 ? signame(si->si_status) : "exit");
    fflush(stdout);
}

static void dump_st(const char *tag, int st) {
    printf("%s: raw=0x%x exited=%d ex=%d signaled=%d sig=%s stopped=%d stop=%s continued=%d\n", tag,
           (unsigned)st, WIFEXITED(st) ? 1 : 0, WIFEXITED(st) ? WEXITSTATUS(st) : -1,
           WIFSIGNALED(st) ? 1 : 0, WIFSIGNALED(st) ? signame(WTERMSIG(st)) : "-",
           WIFSTOPPED(st) ? 1 : 0, WIFSTOPPED(st) ? signame(WSTOPSIG(st)) : "-",
           WIFCONTINUED(st) ? 1 : 0);
    fflush(stdout);
}

static pid_t spawn_waiter(void) {
    pid_t pid = fork();
    if (pid == 0) {
        for (int i = 0; i < 400; i++) {
            usleep(10000);
        }
        _exit(0);
    }
    return pid;
}

int main(void) {
    /* stopped then continued: waitid peek (WNOWAIT) and wait4 consumption */
    pid_t c = spawn_waiter();
    usleep(80000);
    kill(c, SIGSTOP);
    for (int i = 0; i < 200; i++) {
        siginfo_t si;
        memset(&si, 0, sizeof si);
        int r = waitid(P_PID, (id_t)c, &si, WSTOPPED | WNOWAIT | WNOHANG);
        if (r == 0 && si.si_pid == c) {
            dump_si("stop peek", &si);
            break;
        }
        usleep(5000);
    }
    siginfo_t si;
    memset(&si, 0, sizeof si);
    int r = waitid(P_PID, (id_t)c, &si, WSTOPPED | WNOWAIT);
    printf("stop peek blocking: r=%d pid=%s\n", r, si.si_pid == c ? "child" : "none");
    dump_si("stop peek blocking", &si);
    int st = 0;
    waitpid(c, &st, WUNTRACED);
    dump_st("stop wait4", st);

    kill(c, SIGCONT);
    memset(&si, 0, sizeof si);
    r = waitid(P_PID, (id_t)c, &si, WCONTINUED | WNOWAIT);
    printf("continue peek blocking: r=%d pid=%s\n", r, si.si_pid == c ? "child" : "none");
    dump_si("continue peek blocking", &si);
    waitpid(c, &st, WUNTRACED | WCONTINUED);
    dump_st("continue wait4", st);

    /* WNOHANG with a running child reports nothing */
    printf("nohang running: %d\n", waitpid(c, &st, WNOHANG) == 0 ? 0 : 1);

    kill(c, SIGTERM);
    waitpid(c, &st, 0);
    dump_st("signaled wait4", st);

    /* exit code */
    pid_t e = fork();
    if (e == 0) {
        _exit(7);
    }
    waitpid(e, &st, 0);
    dump_st("exit wait4", st);
    return 0;
}
