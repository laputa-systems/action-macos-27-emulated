/* Deterministic reproducer: poll() bits on a named FIFO.
 *
 * Frozen XSH case: xsh.suite.rust.integration.v1::
 *   integration::runtime::unix::unix_pid1_wake_descriptor_preserves_bytes_and_validates_readiness
 *
 * Darwin's poll reports a named FIFO's readiness from its shared buffer, identically on either
 * end: POLLIN while data is buffered, POLLOUT while the buffer has room, and never POLLHUP or
 * POLLERR (a reader whose last writer closed reports nothing for POLLIN and select() still
 * reports it readable; a write end whose buffer is full is NOT writable, whether or not its
 * readers are still open). Linux reports POLLHUP on the reader, POLLERR on a writer whose last
 * reader closed, POLLOUT only on the write end while it has room, and POLLIN only on the read
 * end. On the default runtime the frozen test's wake_descriptor check failed with the Linux
 * POLLHUP, and an earlier fix that forced POLLOUT on every FIFO made a full output FIFO look
 * writable (regressing xsh.suite.crate.oxish-client.v1 hostile tests).
 *
 * Anonymous pipes keep Linux's POLLHUP, which Darwin reports too; the reproducer checks the
 * hangup bit that both systems report.
 *
 * Runs inside the guest (zig cc -target aarch64-macos.27.0). Expected on macOS and on the fixed
 * fork runtime: every check passes (PASS fifo poll check, exit 0).
 */
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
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

static void fill(int writer) {
    char buf[4096];
    memset(buf, 'x', sizeof buf);
    for (long i = 0; i < 1024; i++) {
        if (write(writer, buf, sizeof buf) < 0) {
            break;
        }
    }
    for (long i = 0; i < (1 << 20); i++) {
        if (write(writer, "x", 1) < 0) {
            break;
        }
    }
}

int main(void) {
    const char *fifo = "/tmp/fifo-poll-repro";
    char byte;

    signal(SIGPIPE, SIG_IGN);
    unlink(fifo);
    mkfifo(fifo, 0600);

    /* Phase 1: reader with a writer, then the writer closes. */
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
    check("fifo reader after last writer closed, POLLERR|POLLHUP clear", revents_of(reader, POLLIN, 0), 0);
    close(reader);

    /* Phase 2: write end, buffer full, then readers closed while still full. */
    reader = open(fifo, O_RDONLY | O_NONBLOCK);
    writer = open(fifo, O_WRONLY | O_NONBLOCK);
    check("fifo writer with room, empty, POLLOUT", revents_of(writer, POLLOUT, 0), POLLOUT);
    check("fifo writer with room, empty, POLLIN|POLLOUT", revents_of(writer, POLLIN | POLLOUT, 0), POLLOUT);
    fill(writer);
    check("fifo writer FULL, POLLOUT", revents_of(writer, POLLOUT, 0), 0);
    check("fifo writer FULL, POLLIN", revents_of(writer, POLLIN, 0), POLLIN);
    check("fifo writer FULL, POLLIN|POLLOUT", revents_of(writer, POLLIN | POLLOUT, 0), POLLIN);
    check("fifo reader with FULL buffer, POLLIN", revents_of(reader, POLLIN, 0), POLLIN);
    check("fifo reader with FULL buffer, POLLIN|POLLOUT", revents_of(reader, POLLIN | POLLOUT, 0), POLLIN);
    {
        char drain[4096];
        if (read(reader, drain, sizeof drain) != (ssize_t)sizeof drain) {
            printf("FAIL drain full fifo\n");
            return 1;
        }
    }
    check("fifo writer after draining a page, POLLOUT", revents_of(writer, POLLOUT, 0), POLLOUT);
    fill(writer);
    check("fifo writer FULL again, POLLOUT", revents_of(writer, POLLOUT, 0), 0);
    close(reader);
    check("fifo writer FULL after readers closed, POLLOUT", revents_of(writer, POLLOUT, 0), 0);
    check("fifo writer FULL after readers closed, POLLIN|POLLOUT", revents_of(writer, POLLIN | POLLOUT, 0), POLLIN);
    close(writer);

    /* Phase 3: write end whose readers closed while the buffer is empty. */
    int reader2 = open(fifo, O_RDONLY | O_NONBLOCK);
    int writer2 = open(fifo, O_WRONLY | O_NONBLOCK);
    close(reader2);
    check("fifo writer after last reader closed, POLLOUT", revents_of(writer2, POLLOUT, 0), POLLOUT);
    check("fifo writer after last reader closed, POLLIN", revents_of(writer2, POLLIN, 0), 0);
    close(writer2);

    /* Phase 4: anonymous pipes keep Linux's POLLHUP, as Darwin reports it too. */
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
