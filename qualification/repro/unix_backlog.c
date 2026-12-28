/* Deterministic reproducer: AF_UNIX stream connect to a full backlog.
 *
 * Frozen XSH case: xsh.suite.rust.integration.v1::
 *   integration::runtime::unix_connect_stream::unix_connect_stream_full_backlog_is_refused_at_once
 *
 * Darwin: listen(fd, 0) accepts one pending connection; the next blocking connect()
 * returns ECONNREFUSED at once (the frozen test expects `Err(is HostIo)` in <5 s).
 * Linux (and Darling today): a blocking connect() on a full queue waits for the queue
 * to drain; the frozen test hangs past the 60 s per-test warning and the suite hits its
 * rc 124 cap in every recorded matrix run.
 *
 * Runs inside the guest (zig cc -target aarch64-macos.27.0).
 * Expected on macOS: connect#1 OK, connect#2 errno=61 (ECONNREFUSED) in a few ms.
 * Expected on Darling today: SIGALRM watchdog after 3 s, or the loader timeout (rc 124).
 */
#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>

static void on_alarm(int signo) {
    (void)signo;
    static const char msg[] = "connect BLOCKED for >3s\n";
    ssize_t n = write(1, msg, sizeof(msg) - 1);
    (void)n;
    _exit(3);
}

static long long now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (long long)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

int main(void) {
    const char *path = "/tmp/unix-backlog-repro.sock";
    unlink(path);
    int lfd = socket(AF_UNIX, SOCK_STREAM, 0);
    if (lfd < 0) {
        perror("socket");
        return 2;
    }
    struct sockaddr_un sa;
    memset(&sa, 0, sizeof sa);
    sa.sun_family = AF_UNIX;
    strncpy(sa.sun_path, path, sizeof(sa.sun_path) - 1);
    if (bind(lfd, (struct sockaddr *)&sa, sizeof sa) < 0) {
        perror("bind");
        return 2;
    }
    if (listen(lfd, 0) < 0) {
        perror("listen");
        return 2;
    }

    struct sigaction act;
    memset(&act, 0, sizeof act);
    act.sa_handler = on_alarm;
    sigaction(SIGALRM, &act, NULL);

    for (int i = 1; i <= 4; i++) {
        int cfd = socket(AF_UNIX, SOCK_STREAM, 0);
        long long t0 = now_ms();
        alarm(3);
        int rc = connect(cfd, (struct sockaddr *)&sa, sizeof sa);
        alarm(0);
        long long dt = now_ms() - t0;
        if (rc == 0) {
            printf("connect#%d: OK (%lld ms)\n", i, dt);
        } else {
            printf("connect#%d: errno=%d (%s) after %lld ms\n", i, errno, strerror(errno), dt);
        }
        fflush(stdout);
        if (rc != 0) {
            break;
        }
    }
    return 0;
}
