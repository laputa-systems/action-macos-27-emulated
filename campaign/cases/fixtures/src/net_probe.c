#include <arpa/inet.h>
#include <netdb.h>
#include <netinet/in.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <unistd.h>

static int unix_case(void) {
    int s = socket(AF_UNIX, SOCK_STREAM, 0);
    printf("unix_socket=%d\n", s >= 0 ? 0 : -1);
    if (s < 0)
        return 1;
    unlink("unix.sock");
    struct sockaddr_un addr;
    memset(&addr, 0, sizeof(addr));
    addr.sun_family = AF_UNIX;
    strcpy(addr.sun_path, "unix.sock");
#ifdef __APPLE__
    addr.sun_len = (uint8_t)(offsetof(struct sockaddr_un, sun_path) + strlen(addr.sun_path) + 1);
#endif
    printf("unix_bind=%d\n", bind(s, (struct sockaddr *)&addr, sizeof(addr)));
    printf("unix_listen=%d\n", listen(s, 1));
    fflush(NULL);
    pid_t p = fork();
    if (p == 0) {
        int c = socket(AF_UNIX, SOCK_STREAM, 0);
        if (c < 0)
            _exit(2);
        int rc = connect(c, (struct sockaddr *)&addr, sizeof(addr));
        if (rc != 0)
            _exit(3);
        write(c, "unix-ok", 7);
        close(c);
        _exit(0);
    }
    int a = accept(s, NULL, NULL);
    printf("unix_accept=%d\n", a >= 0 ? 0 : -1);
    char buf[32] = {0};
    ssize_t n = a >= 0 ? read(a, buf, sizeof(buf) - 1) : -1;
    printf("unix_read_n=%zd\n", n);
    printf("unix_data=%s\n", n > 0 ? buf : "");
    if (a >= 0)
        close(a);
    int st = 0;
    waitpid(p, &st, 0);
    printf("unix_child_status=%d\n", WIFEXITED(st) ? WEXITSTATUS(st) : -1);
    close(s);
    unlink("unix.sock");
    return 0;
}

static int tcp_case(void) {
    int s = socket(AF_INET, SOCK_STREAM, 0);
    printf("tcp_socket=%d\n", s >= 0 ? 0 : -1);
    if (s < 0)
        return 1;
    struct sockaddr_in addr;
    memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    addr.sin_port = 0;
    printf("tcp_bind=%d\n", bind(s, (struct sockaddr *)&addr, sizeof(addr)));
    socklen_t alen = sizeof(addr);
    getsockname(s, (struct sockaddr *)&addr, &alen);
    printf("tcp_listen=%d\n", listen(s, 1));
    fflush(NULL);
    pid_t p = fork();
    if (p == 0) {
        int c = socket(AF_INET, SOCK_STREAM, 0);
        if (c < 0)
            _exit(2);
        if (connect(c, (struct sockaddr *)&addr, sizeof(addr)) != 0)
            _exit(3);
        write(c, "tcp-ok", 6);
        close(c);
        _exit(0);
    }
    int a = accept(s, NULL, NULL);
    printf("tcp_accept=%d\n", a >= 0 ? 0 : -1);
    char buf[32] = {0};
    ssize_t n = a >= 0 ? read(a, buf, sizeof(buf) - 1) : -1;
    printf("tcp_read_n=%zd\n", n);
    printf("tcp_data=%s\n", n > 0 ? buf : "");
    if (a >= 0)
        close(a);
    int st = 0;
    waitpid(p, &st, 0);
    printf("tcp_child_status=%d\n", WIFEXITED(st) ? WEXITSTATUS(st) : -1);
    close(s);
    return 0;
}

static int dns_case(void) {
    struct addrinfo hints;
    memset(&hints, 0, sizeof(hints));
    hints.ai_family = AF_UNSPEC;
    hints.ai_socktype = SOCK_STREAM;
    struct addrinfo *res = NULL;
    int rc = getaddrinfo("localhost", "80", &hints, &res);
    printf("dns_localhost_rc=%d\n", rc == 0 ? 0 : -1);
    int v4 = 0, v6 = 0;
    for (struct addrinfo *ai = res; ai; ai = ai->ai_next) {
        if (ai->ai_family == AF_INET) {
            struct sockaddr_in *s4 = (struct sockaddr_in *)ai->ai_addr;
            if (ntohl(s4->sin_addr.s_addr) == INADDR_LOOPBACK)
                v4 = 1;
        } else if (ai->ai_family == AF_INET6) {
            struct sockaddr_in6 *s6 = (struct sockaddr_in6 *)ai->ai_addr;
            if (IN6_IS_ADDR_LOOPBACK(&s6->sin6_addr))
                v6 = 1;
        }
    }
    if (res)
        freeaddrinfo(res);
    printf("dns_localhost_ipv4_loopback=%d\n", v4);
    printf("dns_localhost_ipv6_loopback=%d\n", v6);
    struct addrinfo nhints;
    memset(&nhints, 0, sizeof(nhints));
    nhints.ai_flags = AI_NUMERICHOST;
    nhints.ai_socktype = SOCK_STREAM;
    struct addrinfo *nres = NULL;
    int nrc = getaddrinfo("127.0.0.1", "0", &nhints, &nres);
    printf("dns_numeric_ok=%d\n", nrc == 0 ? 1 : 0);
    if (nres)
        freeaddrinfo(nres);
    nres = NULL;
    int brc = getaddrinfo("not.a.real.host.invalid", "0", &nhints, &nres);
    printf("dns_invalid_numeric_nonzero=%d\n", brc != 0 ? 1 : 0);
    if (nres)
        freeaddrinfo(nres);
    return 0;
}

int main(int argc, char **argv) {
    if (argc < 2)
        return 2;
    if (!strcmp(argv[1], "unix"))
        return unix_case();
    if (!strcmp(argv[1], "tcp"))
        return tcp_case();
    if (!strcmp(argv[1], "dns"))
        return dns_case();
    return 2;
}
