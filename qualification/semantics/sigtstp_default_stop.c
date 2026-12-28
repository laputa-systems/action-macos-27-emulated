/* Differential semantics: SIGTSTP default disposition stop, continue, ignore, group stop.
 *
 * Run natively on macOS 27.3 (oracle) and inside Darling (guest); outputs must match.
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
    default: return "other";
    }
}

static int is_continued(int st) {
    return WIFCONTINUED(st) || (WIFSTOPPED(st) && WSTOPSIG(st) == SIGCONT);
}

static void describe(const char *tag, int st) {
    if (WIFEXITED(st)) {
        printf("%s: exited %d\n", tag, WEXITSTATUS(st));
    } else if (WIFSIGNALED(st)) {
        printf("%s: signaled %s\n", tag, signame(WTERMSIG(st)));
    } else if (is_continued(st)) {
        printf("%s: continued raw=0x%x\n", tag, (unsigned)st);
    } else if (WIFSTOPPED(st)) {
        printf("%s: stopped %s raw=0x%x\n", tag, signame(WSTOPSIG(st)), (unsigned)st);
    } else {
        printf("%s: other 0x%x\n", tag, (unsigned)st);
    }
    fflush(stdout);
}

static pid_t spawn_looper(int ignore_tstp) {
    pid_t pid = fork();
    if (pid == 0) {
        if (ignore_tstp) {
            signal(SIGTSTP, SIG_IGN);
        }
        for (;;) {
            usleep(10000);
        }
    }
    return pid;
}

int main(void) {
    int st = 0;

    /* default disposition: SIGTSTP stops, SIGCONT continues, SIGTERM ends */
    pid_t a = spawn_looper(0);
    usleep(80000);
    kill(a, SIGTSTP);
    waitpid(a, &st, WUNTRACED);
    describe("tstp stop", st);
    kill(a, SIGCONT);
    waitpid(a, &st, WUNTRACED | WCONTINUED);
    describe("tstp continue", st);
    kill(a, SIGTERM);
    waitpid(a, &st, 0);
    describe("tstp end", st);

    /* ignored: SIGTSTP does not stop the process */
    pid_t b = spawn_looper(1);
    usleep(80000);
    kill(b, SIGTSTP);
    usleep(60000);
    printf("ignored still running=%d\n", waitpid(b, &st, WNOHANG | WUNTRACED) == 0 ? 1 : 0);
    kill(b, SIGTERM);
    waitpid(b, &st, 0);
    describe("ignored end", st);

    /* group: SIGTSTP to the group stops both members */
    pid_t g1 = spawn_looper(0);
    pid_t g2 = spawn_looper(0);
    setpgid(g1, g1);
    setpgid(g2, g1);
    usleep(80000);
    kill(-g1, SIGTSTP);
    int stopped = 0, tstp = 0;
    for (int i = 0; i < 2; i++) {
        pid_t w = waitpid(-g1, &st, WUNTRACED);
        if (w > 0 && WIFSTOPPED(st) && !is_continued(st)) {
            stopped++;
            if (WSTOPSIG(st) == SIGTSTP) {
                tstp++;
            }
        }
    }
    printf("group tstp: stopped=%d tstp=%d\n", stopped, tstp);
    kill(-g1, SIGCONT);
    int cont = 0;
    for (int i = 0; i < 2; i++) {
        pid_t w = waitpid(-g1, &st, WUNTRACED | WCONTINUED);
        if (w > 0 && is_continued(st)) {
            cont++;
        }
    }
    printf("group continue: continued=%d\n", cont);
    kill(-g1, SIGTERM);
    for (int i = 0; i < 2; i++) {
        waitpid(-g1, &st, 0);
    }
    printf("group end: reaped\n");
    fflush(stdout);
    return 0;
}
