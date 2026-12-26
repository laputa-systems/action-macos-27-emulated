#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

static volatile sig_atomic_t got_signal;

static void handler(int sig) {
    got_signal = sig;
}

int main(int argc, char **argv) {
    if (argc < 2)
        return 2;
    const char *mode = argv[1];
    if (!strcmp(mode, "term")) {
        printf("before-term\n");
        fflush(stdout);
        raise(SIGTERM);
        return 1;
    }
    if (!strcmp(mode, "int")) {
        printf("before-int\n");
        fflush(stdout);
        raise(SIGINT);
        return 1;
    }
    if (!strcmp(mode, "usr1")) {
        struct sigaction sa;
        memset(&sa, 0, sizeof(sa));
        sa.sa_handler = handler;
        sigemptyset(&sa.sa_mask);
        if (sigaction(SIGUSR1, &sa, NULL) != 0)
            return 1;
        raise(SIGUSR1);
        printf("handler_ran=%d\n", got_signal == SIGUSR1 ? 1 : 0);
        return 0;
    }
    if (!strcmp(mode, "child-kill")) {
        fflush(NULL);
        pid_t p = fork();
        if (p < 0)
            return 1;
        if (p == 0) {
            pause();
            _exit(0);
        }
        struct timespec ts = {0, 50000000};
        nanosleep(&ts, NULL);
        kill(p, SIGKILL);
        int st = 0;
        waitpid(p, &st, 0);
        printf("signaled=%d\n", WIFSIGNALED(st) ? 1 : 0);
        printf("termsig=%d\n", WIFSIGNALED(st) ? WTERMSIG(st) : -1);
        return 0;
    }
    if (!strcmp(mode, "sigpipe")) {
        signal(SIGPIPE, SIG_IGN);
        int fds[2];
        if (pipe(fds) != 0)
            return 1;
        close(fds[0]);
        errno = 0;
        ssize_t n = write(fds[1], "x", 1);
        int e = errno;
        printf("write_rc=%zd\n", n);
        printf("errno=%d\n", e);
        close(fds[1]);
        return 0;
    }
    return 2;
}
