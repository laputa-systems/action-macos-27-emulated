/* Deterministic reproducer: poll() hangup and error bits on a named FIFO.
 *
 * Frozen XSH case: xsh.suite.rust.integration.v1::
 *   integration::runtime::unix::unix_pid1_wake_descriptor_preserves_bytes_and_validates_readiness
 *
 * Darwin: poll() never reports POLLHUP on a named FIFO whose last writer closed (a new poll
 * reports nothing; select() still reports it readable), and a FIFO descriptor is always
 * writable, whichever end it is. Linux reports POLLHUP on the reader, POLLERR on a writer
 * whose last reader closed, and never POLLOUT on the read end, and Darling passed those
 * through: the frozen test's `unix.wait_pid1_event(wake_fd: reader)` failed with "wake
 * descriptor is closed or has a terminal condition" instead of timing out.
 *
 * Anonymous pipes keep Linux's POLLHUP, which Darwin reports too (Darwin also sets POLLIN
 * with it); the reproducer checks the hangup bit that both systems report.
 *
 * Runs inside the guest (zig cc -target aarch64-macos.27.0). Expected on macOS and on the
 * fixed fork runtime: every check passes (PASS fifo poll check, exit 0). On the default
 * runtime before the fix: the FIFO reader checks fail with POLLHUP (0x10).
 */
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static int failures;

static short revents_of(int fd, short events, int timeout) {
    struct pollfd p = { fd, events, 0 };
    int r = poll(&p, 1, timeout);
    if (r < 0) {
        printf("poll error: %s\n", strerror(errno));
        return 0x7fff;
    }
    return p.revents;
}

static void check(const char *what, short got, short want) {
    int ok = (got & (POLLIN | POLLOUT | POLLERR | POLLHUP | POLLNVAL)) == want;
    printf("%s: %s revents=0x%x (want 0x%x)\n", ok ? "PASS" : "FAIL", what, got, want);
    failures += !ok;
}

int main(void) {
    const char *fifo = "/tmp/fifo-poll-repro";
    char byte;

    unlink(fifo);
    mkfifo(fifo, 0600);

    int reader = open(fifo, O_RDONLY | O_NONBLOCK);
    int writer = open(fifo, O_WRONLY | O_NONBLOCK);
    if (reader < 0 || writer < 0) {
        printf("FAIL open fifo: %s\n", strerror(errno));
        return 1;
    }

    check("fifo reader with writer, no data, POLLIN", revents_of(reader, POLLIN, 0), 0);
    check("fifo reader with writer, no data, POLLIN|POLLOUT", revents_of(reader, POLLIN | POLLOUT, 0), POLLOUT);
    write(writer, "x", 1);
    check("fifo reader with data, POLLIN", revents_of(reader, POLLIN, 0), POLLIN);
    check("fifo reader with data, POLLIN|POLLOUT", revents_of(reader, POLLIN | POLLOUT, 0), POLLIN | POLLOUT);
    if (read(reader, &byte, 1) != 1) {
        printf("FAIL read fifo\n");
        return 1;
    }
    close(writer);
    check("fifo reader after last writer closed, POLLIN", revents_of(reader, POLLIN, 0), 0);
    check("fifo reader after last writer closed, POLLIN|POLLOUT", revents_of(reader, POLLIN | POLLOUT, 0), POLLOUT);

    int reader2 = open(fifo, O_RDONLY | O_NONBLOCK);
    int writer2 = open(fifo, O_WRONLY | O_NONBLOCK);
    close(reader2);
    check("fifo writer after last reader closed, POLLOUT", revents_of(writer2, POLLOUT, 0), POLLOUT);
    check("fifo writer after last reader closed, POLLIN", revents_of(writer2, POLLIN, 0), 0);
    close(writer2);
    close(reader);

    int pp[2];
    if (pipe(pp) != 0) {
        printf("FAIL pipe: %s\n", strerror(errno));
        return 1;
    }
    close(pp[1]);
    short pipe_revents = revents_of(pp[0], POLLIN, 0);
    printf("%s: pipe reader after writer closed reports hangup revents=0x%x\n",
           (pipe_revents & POLLHUP) ? "PASS" : "FAIL", pipe_revents);
    failures += (pipe_revents & POLLHUP) ? 0 : 1;
    close(pp[0]);

    unlink(fifo);
    printf("%s fifo poll check: failures=%d\n", failures ? "FAILED" : "PASS", failures);
    return failures != 0;
}
