#include <errno.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/event.h>
#include <sys/select.h>
#include <sys/time.h>
#include <unistd.h>

int main(void) {
    int p[2];
    if (pipe(p) != 0)
        return 1;
    struct pollfd pf;
    pf.fd = p[0];
    pf.events = POLLIN;
    pf.revents = 0;
    printf("poll_timeout_rc=%d\n", poll(&pf, 1, 30));
    if (write(p[1], "x", 1) != 1)
        return 1;
    pf.revents = 0;
    printf("poll_ready_rc=%d\n", poll(&pf, 1, 30));
    printf("poll_revents_in=%d\n", (pf.revents & POLLIN) ? 1 : 0);
    char c = 0;
    read(p[0], &c, 1);
    printf("poll_byte=%c\n", c);

    fd_set rfds;
    FD_ZERO(&rfds);
    FD_SET(p[0], &rfds);
    struct timeval tv;
    tv.tv_sec = 0;
    tv.tv_usec = 30000;
    printf("select_timeout_rc=%d\n", select(p[0] + 1, &rfds, NULL, NULL, &tv));
    write(p[1], "y", 1);
    FD_ZERO(&rfds);
    FD_SET(p[0], &rfds);
    tv.tv_sec = 0;
    tv.tv_usec = 30000;
    printf("select_ready_rc=%d\n", select(p[0] + 1, &rfds, NULL, NULL, &tv));
    printf("select_isset=%d\n", FD_ISSET(p[0], &rfds) ? 1 : 0);
    read(p[0], &c, 1);
    printf("select_byte=%c\n", c);

    int kq = kqueue();
    printf("kqueue_rc=%d\n", kq >= 0 ? 0 : -1);
    if (kq < 0)
        return 1;
    struct kevent ev;
    EV_SET(&ev, (uintptr_t)p[0], EVFILT_READ, EV_ADD | EV_ENABLE | EV_ONESHOT, 0, 0, NULL);
    printf("kevent_oneshot_add=%d\n", kevent(kq, &ev, 1, NULL, 0, NULL));
    write(p[1], "z", 1);
    struct kevent out;
    struct timespec ts;
    ts.tv_sec = 1;
    ts.tv_nsec = 0;
    int n = kevent(kq, NULL, 0, &out, 1, &ts);
    printf("kevent_oneshot_n=%d\n", n);
    printf("kevent_oneshot_filter_read=%d\n", (n == 1 && out.filter == EVFILT_READ) ? 1 : 0);
    printf("kevent_oneshot_ident_match=%d\n", (n == 1 && out.ident == (uintptr_t)p[0]) ? 1 : 0);
    read(p[0], &c, 1);
    printf("kevent_oneshot_byte=%c\n", c);
    ts.tv_sec = 0;
    ts.tv_nsec = 30000000;
    printf("kevent_after_oneshot_n=%d\n", kevent(kq, NULL, 0, &out, 1, &ts));

    EV_SET(&ev, (uintptr_t)p[0], EVFILT_READ, EV_ADD | EV_ENABLE | EV_CLEAR, 0, 0, NULL);
    printf("kevent_clear_add=%d\n", kevent(kq, &ev, 1, NULL, 0, NULL));
    write(p[1], "ab", 2);
    ts.tv_sec = 1;
    ts.tv_nsec = 0;
    n = kevent(kq, NULL, 0, &out, 1, &ts);
    printf("kevent_clear_n=%d\n", n);
    read(p[0], &c, 2);
    ts.tv_sec = 0;
    ts.tv_nsec = 30000000;
    printf("kevent_clear_after_read_n=%d\n", kevent(kq, NULL, 0, &out, 1, &ts));
    close(kq);
    close(p[0]);
    close(p[1]);
    return 0;
}
