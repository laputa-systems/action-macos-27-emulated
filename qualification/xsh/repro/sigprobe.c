/* Signals SIGPIPE to self after signal(SIGPIPE, SIG_IGN): must be ignored.
 * Prints the disposition sigaction reports and whether the process survived. */
#include <signal.h>
#include <stdio.h>
#include <unistd.h>

int main(void) {
    struct sigaction sa;
    if (signal(SIGPIPE, SIG_IGN) == SIG_ERR) {
        perror("signal");
        return 80;
    }
    if (sigaction(SIGPIPE, NULL, &sa) != 0) {
        perror("sigaction");
        return 81;
    }
    const char* kind = sa.sa_handler == SIG_IGN ? "ignore" : (sa.sa_handler == SIG_DFL ? "default" : "handler");
    printf("after signal(SIG_IGN): handler=%s\n", kind);
    fflush(stdout);
    if (kill(getpid(), SIGPIPE) != 0) {
        perror("kill");
        return 82;
    }
    printf("survived SIGPIPE to self\n");
    fflush(stdout);
    return 0;
}
